"""Publish acta results to Gestión Académica after commit (design §11.7).

Worker threads receive plain values only and never touch db.session.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, wait
from contextvars import copy_context
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from app.constants import ActaType, Result
from app.errors import UpstreamError
from app.integrations.factory import get_integrations
from app.models import Acta
from app.time import now_utc

log = logging.getLogger("app.acta_sync")

_FINAL_SENT = {Result.APROBADO, Result.DESAPROBADO, Result.LIBRE}  # AUSENTE is never sent [OPEN: GA]
_CURSADA_SENT = {Result.REGULAR, Result.LIBRE, Result.DESAPROBADO}
# GA (M9) exige nota y fecha para APROBADO/DESAPROBADO y responde 400 si llegan sin nota. Una cursada no tiene nota
# final, así que la cursada DESAPROBADA se informa como LIBRE (no regularizó).
# TODO(GA): si GA acepta DESAPROBADO sin nota en CURSADA, mandar DESAPROBADO tal cual.
_CURSADA_STATUS = {Result.DESAPROBADO: Result.LIBRE}
# 400 de G9 que no se arregla reintentando el mismo body (plan D13): la fila queda marcada y el resync la saltea.
_REJECTION_CODES = {"BUSINESS_RULE_VIOLATION"}


@dataclass(frozen=True)
class SyncTarget:
    student_id: str
    status: str
    final_grade: Decimal | None


@dataclass(frozen=True)
class SyncOutcome:
    ok: int
    error: int
    at: datetime
    # alumnoId → code de G9 de los rechazos por regla de negocio (también cuentan en `error`)
    rejected: dict[str, str] = field(default_factory=dict)


def targets_for(acta: Acta) -> list[SyncTarget]:
    out = []
    for r in acta.detalles:
        if r.sync_rechazo:  # G9 ya lo rechazó por regla de negocio: mandar lo mismo da el mismo 400
            continue
        res = Result(r.resultado)
        if acta.tipo == ActaType.FINAL and res in _FINAL_SENT:
            out.append(SyncTarget(r.alumno_id, res.value, r.nota))
        elif acta.tipo == ActaType.CURSADA and res in _CURSADA_SENT:
            out.append(SyncTarget(r.alumno_id, _CURSADA_STATUS.get(res, res).value, None))
    return out


def run_sync(
    course_id: int, result_date: date, targets: list[SyncTarget], *, deadline_s: float = 20, workers: int = 4
) -> SyncOutcome:
    """Counters describe THIS attempt only. Unfinished calls count as errors (they are retriable)."""
    academic = get_integrations().academic
    ok = err = 0
    rejected: dict[str, str] = {}
    if targets:
        pool = ThreadPoolExecutor(workers)
        try:
            futures = {
                pool.submit(
                    copy_context().run,  # el hilo ve el request (X-Correlation-Id); GA va con token de servicio
                    academic.update_enrollment_result,
                    course_id,
                    t.student_id,
                    status=t.status,
                    final_grade=t.final_grade,
                    result_date=result_date,
                ): t
                for t in targets
            }
            done, not_done = wait(futures, timeout=deadline_s)
            for f in done:
                exc = f.exception()
                if exc is None:
                    ok += 1
                else:
                    err += 1
                    sid = futures[f].student_id
                    code = exc.upstream_code if isinstance(exc, UpstreamError) else None
                    if (
                        isinstance(exc, UpstreamError)
                        and exc.upstream_status == 400
                        and code in _REJECTION_CODES
                    ):
                        rejected[sid] = code
                    log.warning(
                        "acta_sync_failed",
                        extra={"studentId": sid, "upstreamCode": code, "error": str(exc)[:200]},
                    )
            err += len(not_done)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    return SyncOutcome(ok, err, now_utc(), rejected)
