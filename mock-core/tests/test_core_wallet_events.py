"""Billetera (carga, cobro con saldo institucional, reversa), notificaciones y eventos."""

from __future__ import annotations

import uuid

from .conftest import JUAN, MARIA, TEACHER_CLIENT, bearer, service_token, user_token

TOP = {"amount": "5000.00", "currency": "ARS", "paymentMethodToken": "mock-approved"}


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def test_wallet_top_up_idempotency_and_errors(client):
    t = bearer(user_token(client, "maria.gomez@uade.edu.ar"))
    assert client.get("/api/v1/wallets/me", headers=t).get_json()["balance"] == "15000.00"
    key = {"Idempotency-Key": str(uuid.uuid4())}
    t1 = client.post("/api/v1/wallets/me/top-ups", json=TOP, headers={**t, **key})
    assert t1.status_code == 201 and t1.get_json()["balanceAfter"] == "20000.00"
    t2 = client.post("/api/v1/wallets/me/top-ups", json=TOP, headers={**t, **key})
    assert t2.get_json()["transactionId"] == t1.get_json()["transactionId"]  # replay: no acredita dos veces
    conflict = client.post("/api/v1/wallets/me/top-ups", json={**TOP, "amount": "1.00"}, headers={**t, **key})
    assert conflict.status_code == 409 and conflict.get_json()["code"] == "IDEMPOTENCY_CONFLICT"
    assert client.post("/api/v1/wallets/me/top-ups", json=TOP, headers=t).get_json()["code"] == (
        "IDEMPOTENCY_KEY_REQUIRED"
    )
    rejected = client.post(
        "/api/v1/wallets/me/top-ups",
        json={**TOP, "paymentMethodToken": "mock-rejected"},
        headers={**t, **_idem()},
    )
    assert rejected.status_code == 422 and rejected.get_json()["code"] == "WALLET_TOPUP_REJECTED"
    assert client.get("/api/v1/wallets/me", headers=t).get_json()["balance"] == "20000.00"
    txs = client.get("/api/v1/wallets/me/transactions?limit=10", headers=t).get_json()["items"]
    assert [x["concept"] for x in txs] == ["TOP_UP", "TOP_UP"]


def test_admin_cannot_top_up(client):
    admin = bearer(user_token(client, "secretaria.academica@uade.edu.ar"))
    assert (
        client.post("/api/v1/wallets/me/top-ups", json=TOP, headers={**admin, **_idem()}).status_code == 403
    )


def test_store_purchase_is_paid_only_with_institutional_balance(client):
    """Las compras son un DÉBITO de la billetera (concepto STORE_PURCHASE); no existe un medio de pago alternativo."""
    t = bearer(user_token(client, "maria.gomez@uade.edu.ar"))
    svc = bearer(service_token(client, TEACHER_CLIENT))
    body = {
        "amount": "3500.00",
        "currency": "ARS",
        "concept": "STORE_PURCHASE",
        "sourceModule": "store",
        "externalReference": "purchase/1",
    }
    key = _idem()
    d1 = client.post(f"/internal/v1/wallets/{MARIA}/debits", json=body, headers={**svc, **key})
    assert (
        d1.status_code == 201
        and d1.get_json()["balanceAfter"] == "11500.00"
        and d1.get_json()["type"] == "DEBIT"
    )
    d2 = client.post(f"/internal/v1/wallets/{MARIA}/debits", json=body, headers={**svc, **key})
    assert d2.get_json()["transactionId"] == d1.get_json()["transactionId"]
    # sin saldo suficiente no hay compra: no se financia con otro medio
    big = {**body, "amount": "999999.00", "externalReference": "purchase/2"}
    short = client.post(f"/internal/v1/wallets/{MARIA}/debits", json=big, headers={**svc, **_idem()})
    assert short.status_code == 422 and short.get_json()["code"] == "WALLET_INSUFFICIENT_FUNDS"
    assert client.get("/api/v1/wallets/me", headers=t).get_json()["balance"] == "11500.00"
    # reversa: devuelve el total
    rev = client.post(
        f"/internal/v1/wallet-transactions/{d1.get_json()['transactionId']}/reversals",
        json={"reason": "devolución"},
        headers={**svc, **_idem()},
    )
    assert rev.status_code == 201 and rev.get_json()["type"] == "REVERSAL"
    assert client.get("/api/v1/wallets/me", headers=t).get_json()["balance"] == "15000.00"
    # un usuario común no puede cobrarse a sí mismo por la vía interna
    assert (
        client.post(f"/internal/v1/wallets/{MARIA}/debits", json=body, headers={**t, **_idem()}).status_code
        == 403
    )


def test_notifications_read_flow(client):
    teacher = bearer(service_token(client))  # teacher-service no tiene notifications:write (como CORE real)
    svc = bearer(service_token(client, ("student-service", "student-secret")))
    student = bearer(user_token(client, "juan.perez@uade.edu.ar"))
    other = bearer(user_token(client, "maria.gomez@uade.edu.ar"))
    note = {
        "userId": JUAN,
        "type": "TEACHER_EXAM_RESULT_PUBLISHED",
        "title": "Nota publicada",
        "message": "Sacaste 8",
        "actionUrl": "/student/courses/42",
        "sourceModule": "teacher",
        "sourceReference": "grade/1",
    }
    assert client.post("/internal/v1/notifications", json=note, headers=teacher).status_code == 403
    assert client.post("/internal/v1/notifications", json=note, headers=svc).status_code == 201
    assert client.get("/api/v1/notifications/unread-count", headers=student).get_json() == {"count": 1}
    n = client.get("/api/v1/notifications?read=false", headers=student).get_json()["items"][0]
    assert n["sourceModule"] == "teacher" and n["readAt"] is None
    assert (
        client.patch(f"/api/v1/notifications/{n['id']}", json={"read": True}, headers=other).status_code
        == 404
    )
    assert client.patch(f"/api/v1/notifications/{n['id']}", json={"read": True}, headers=student).get_json()[
        "readAt"
    ]
    assert (
        client.patch(f"/api/v1/notifications/{n['id']}", json={"read": False}, headers=student).status_code
        == 200
    )
    assert client.post("/api/v1/notifications/read-all", headers=student).status_code == 204
    assert client.get("/api/v1/notifications/unread-count", headers=student).get_json() == {"count": 0}


def test_events_sink_validates_source(client):
    teacher = bearer(service_token(client, TEACHER_CLIENT))
    student = bearer(service_token(client, ("student-service", "student-secret")))
    env = {
        "specVersion": "1.0",
        "eventId": str(uuid.uuid4()),
        "eventType": "teacher.exam-result.published.v1",
        "source": "teacher",
        "data": {
            "studentId": JUAN,
            "subjectId": 15,
            "grade": 8.0,
            "result": "APROBADO",
            "publishedAt": "2026-10-19T15:00:00Z",
            "examId": 7,
        },
    }
    # fuera del catálogo o con campos faltantes -> 400, como CORE
    old = {**env, "eventId": str(uuid.uuid4()), "eventType": "teacher.grade-published.v1"}
    assert client.post("/internal/v1/events", json=old, headers=teacher).get_json()["code"] == "EVENT_SCHEMA_INVALID"
    partial = {**env, "eventId": str(uuid.uuid4()), "data": {"studentId": JUAN}}
    assert client.post("/internal/v1/events", json=partial, headers=teacher).status_code == 400
    ok = client.post("/internal/v1/events", json=env, headers=teacher)
    assert ok.status_code == 202 and ok.get_json()["status"] == "ACCEPTED"
    assert (
        client.post("/internal/v1/events", json=env, headers=teacher).status_code == 202
    )  # idempotente por eventId
    spoof = client.post("/internal/v1/events", json={**env, "eventId": str(uuid.uuid4())}, headers=student)
    assert spoof.status_code == 403 and spoof.get_json()["code"] == "EVENT_SOURCE_MISMATCH"
    items = client.get(
        "/internal/v1/events?eventType=teacher.exam-result.published.v1", headers=teacher
    ).get_json()["items"]
    assert [e["eventId"] for e in items] == [env["eventId"]]
    # como el broker de CORE: el evento se convierte en UN aviso EXAM_RESULT_PUBLISHED al alumno
    student = bearer(user_token(client, "juan.perez@uade.edu.ar"))
    notes = client.get("/api/v1/notifications", headers=student).get_json()["items"]
    assert [(n["type"], n["actionUrl"]) for n in notes] == [
        ("EXAM_RESULT_PUBLISHED", "/student/subjects/15/results/7")
    ]
