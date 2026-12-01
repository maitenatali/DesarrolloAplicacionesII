"""E2E 3/3 — Lo que SALE del módulo docente hacia el ecosistema.

nota publicada → outbox (evento + notificación al alumno, misma transacción) → dispatcher → sobre de CORE
(contrato de POST /internal/v1/events) y notificación (contrato de POST /internal/v1/notifications);
acta FINAL → `teacher.course-result-published.v1` por alumno para Analítica.

El lado de CORE (login, billetera, notificaciones, Socket.IO) se prueba en `mock-core/tests`.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import select

from app.extensions import db
from app.models import Calificacion, Examen, OutboxEvent
from app.services import event_service
from tests.conftest import TEACHER_ID, mint_token

JUAN = "ba310c57-a684-4dbf-a4a4-905fcfbefa08"
LUCAS = "c3a1e0d2-5b6f-4c7a-8d9e-0f1a2b3c4d57"
ANA = "d4b2f1e3-6c7a-4d8b-9eaf-102b3c4d5e58"


def test_e2e_events_and_notifications(e2e_app, seeded, core_key):
    _flow(e2e_app, core_key)


def _flow(app, core_key):
    c = app.test_client()
    teacher = {"Authorization": "Bearer " + mint_token(core_key, sub=TEACHER_ID, roles=("TEACHER",))}
    integ = app.extensions["integrations"]
    cid = str(uuid.uuid4())

    # ── grade publication → outbox (1 event + 1 notification per student with a new grade) ──
    with app.app_context():
        final_id = db.session.scalar(select(Examen.id).where(Examen.curso_id == 42, Examen.tipo == "FINAL"))
        # El final solo se carga con la cursada aprobada: P2 directo en la DB (seed: P1 Juan 8, Lucas 5) para
        # que el outbox de este paso tenga solo los eventos del final.
        p2_id = db.session.scalar(select(Examen.id).where(Examen.curso_id == 42, Examen.tipo == "PARCIAL_2"))
        for sid in (JUAN, LUCAS):
            db.session.add(
                Calificacion(
                    examen_id=p2_id,
                    alumno_id=sid,
                    nota=Decimal("8.00"),
                    ausente=False,
                    cargada_por="5f0a8e21-4c7b-4d19-9a3e-61b2c8d7f034",  # María
                )
            )
        db.session.commit()
    body = {
        "entries": [
            {"studentId": JUAN, "grade": 8, "absent": False},
            {"studentId": LUCAS, "grade": 3, "absent": False},
            # Ana (ausente en P1, sin P2) no tiene la cursada aprobada: no se le carga el final
        ]
    }
    r = c.put(
        f"/api/v1/courses/42/exams/{final_id}/grades", json=body, headers={**teacher, "X-Correlation-Id": cid}
    )
    assert r.status_code == 200
    with app.app_context():
        rows = db.session.scalars(select(OutboxEvent).order_by(OutboxEvent.created_at)).all()
        kinds = sorted((o.kind, o.event_type) for o in rows)
        assert kinds == [
            ("EVENT", "teacher.grade-published.v1"),
            ("NOTIFICATION", "TEACHER_EXAM_RESULT_PUBLISHED"),
            ("NOTIFICATION", "TEACHER_EXAM_RESULT_PUBLISHED"),
        ]
        stats = event_service.dispatch_due()
        assert stats == {"sent": 3, "failed": 0, "retried": 0}
    # re-saving the same grades publishes nothing new
    assert c.put(f"/api/v1/courses/42/exams/{final_id}/grades", json=body, headers=teacher).status_code == 200
    with app.app_context():
        assert db.session.query(OutboxEvent).filter(OutboxEvent.status == "PENDING").count() == 0

    # CORE envelope contract (POST /internal/v1/events): required fields, UUIDs, source = token module
    env = integ.core_events.published[0]
    assert set(env) >= {
        "specVersion",
        "eventId",
        "eventType",
        "source",
        "occurredAt",
        "subject",
        "correlationId",
        "causationId",
        "actor",
        "data",
    }
    assert env["specVersion"] == "1.0" and env["source"] == "teacher" and env["correlationId"] == cid
    assert uuid.UUID(env["eventId"]) and env["actor"]["type"] in ("user", "service", "system")
    assert {g["studentId"]: g["status"] for g in env["data"]["grades"]} == {
        JUAN: "APROBADO",
        LUCAS: "DESAPROBADO",
    }

    # ── notificación al alumno: contrato de POST /internal/v1/notifications ─────────────
    sent = integ.notifications.sent
    assert len(sent) == 2 and {n["userId"] for n in sent} == {JUAN, LUCAS}
    n = next(n for n in sent if n["userId"] == JUAN)
    assert set(n) >= {"userId", "type", "title", "message", "sourceModule", "sourceReference"}
    assert n["type"] == "TEACHER_EXAM_RESULT_PUBLISHED" and n["sourceModule"] == "teacher"
    assert n["actionUrl"] == f"/student/courses/42/exams/{final_id}" and "8" in n["message"]

    # ── FINAL acta → one course-result event per decided student (Analítica contract) ──
    acta = c.post(
        "/api/v1/actas", json={"courseId": 42, "type": "FINAL", "examId": final_id}, headers=teacher
    )
    assert acta.status_code == 201
    with app.app_context():
        event_service.dispatch_due()
    results = [
        e for e in integ.core_events.published if e["eventType"] == "teacher.course-result-published.v1"
    ]
    by_student = {e["data"]["studentId"]: e["data"] for e in results}
    assert set(by_student) == {JUAN, LUCAS}  # Ana is AUSENTE: no course result
    assert by_student[JUAN] | {"siteId": None} == {
        "studentId": JUAN,
        "courseId": 42,
        "subjectId": 15,
        "periodId": 8,
        "siteId": None,
        "teacherId": "5f0a8e21-4c7b-4d19-9a3e-61b2c8d7f034",
        "finalGrade": 8.0,
        "status": "APROBADO",
        "resultDate": "2026-10-19",
        "actaNumber": acta.get_json()["number"],
    }
    assert any(e["eventType"] == "teacher.acta-generated.v1" for e in integ.core_events.published)
