"""I-19: GA (M9) rechaza con 400 un DESAPROBADO sin nota. En un acta de CURSADA se informa como LIBRE."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from app.services.acta_sync_service import targets_for


def _acta(tipo: str, *rows: tuple[str, str, Decimal | None]):
    return SimpleNamespace(
        tipo=tipo, detalles=[SimpleNamespace(alumno_id=a, resultado=r, nota=n) for a, r, n in rows]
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
