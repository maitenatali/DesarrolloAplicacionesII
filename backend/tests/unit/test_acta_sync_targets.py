"""I-19: GA (M9) rechaza con 400 un DESAPROBADO sin nota. En un acta de CURSADA se informa como LIBRE."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.errors import UpstreamError
from app.services import acta_sync_service
from app.services.acta_sync_service import run_sync, targets_for

GA_STATES = {"REGULAR", "LIBRE", "APROBADO", "DESAPROBADO"}


def _acta(tipo: str, *rows: tuple[str, str, Decimal | None], rejected: tuple[str, ...] = ()):
    return SimpleNamespace(
        tipo=tipo,
        detalles=[
            SimpleNamespace(
                alumno_id=a,
                resultado=r,
                nota=n,
                sync_rechazo="BUSINESS_RULE_VIOLATION" if a in rejected else None,
            )
            for a, r, n in rows
        ],
    )


def test_cursada_desaprobada_is_sent_as_libre_without_grade():
    acta = _acta("CURSADA", ("a", "REGULAR", None), ("b", "DESAPROBADO", Decimal(2)), ("c", "LIBRE", None))
    assert [(t.student_id, t.status, t.final_grade) for t in targets_for(acta)] == [
        ("a", "REGULAR", None),
        ("b", "LIBRE", None),
        ("c", "LIBRE", None),
    ]


def test_final_keeps_desaprobado_with_its_grade():
    acta = _acta("FINAL", ("a", "DESAPROBADO", Decimal(2)), ("b", "AUSENTE", None))
    assert [(t.student_id, t.status, t.final_grade) for t in targets_for(acta)] == [
        ("a", "DESAPROBADO", Decimal(2))
    ]


def test_sent_states_are_the_ones_ga_accepts():
    every = [
        (f"s{i}", r, Decimal(5))
        for i, r in enumerate(("APROBADO", "DESAPROBADO", "REGULAR", "LIBRE", "AUSENTE"))
    ]
    for tipo in ("FINAL", "CURSADA"):
        sent = {t.status for t in targets_for(_acta(tipo, *every))}
        assert sent, tipo  # sin esto el subconjunto pasaría vacío
        assert sent <= GA_STATES


def test_rows_rejected_by_ga_are_not_sent_again():
    """Plan D13: el resync no vuelve a mandar el body que G9 ya rechazó por regla de negocio."""
    acta = _acta("FINAL", ("a", "APROBADO", Decimal(8)), ("b", "APROBADO", Decimal(7)), rejected=("b",))
    assert [t.student_id for t in targets_for(acta)] == ["a"]


def test_run_sync_reports_business_rule_rejections(monkeypatch):
    def update(course_id, student_id, **_):
        if student_id == "b":
            raise UpstreamError("academic", upstream_status=400, upstream_code="BUSINESS_RULE_VIOLATION")
        if student_id == "c":
            raise UpstreamError("academic", status=504)

    fake = SimpleNamespace(academic=SimpleNamespace(update_enrollment_result=update))
    monkeypatch.setattr(acta_sync_service, "get_integrations", lambda: fake)
    targets = [acta_sync_service.SyncTarget(s, "APROBADO", Decimal(8)) for s in ("a", "b", "c")]
    out = run_sync(42, date(2026, 12, 3), targets)
    assert (out.ok, out.error) == (1, 2)
    assert out.rejected == {"b": "BUSINESS_RULE_VIOLATION"}  # el 504 se reintenta; el 400 de negocio, no
