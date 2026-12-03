"""Comedor (módulo 4), conexión real: reservas del docente para su calendario.

Contrato acordado en la planilla de M4: Comedor publica `dining.reservation.created.v1` /
`dining.reservation.cancelled.v1` ({reservationId, userId, siteId, slotAt, amount, currency}).
Todavía no tenemos consumidor de eventos, así que se lee por REST con el token del DOCENTE:
  GET {DINING_BASE_URL}/reservations/me  -> [Reservation] | {items: [Reservation]}
Forma actual de M4 (Trello 02/12): {id, siteId, slot: {startAt}, cost: {amount, currency}, status}.
Se sigue aceptando la forma vieja plana (`slotAt`, `amount`, `currency`) mientras M4 la migra.
Estados de M4: RESERVED | ATTENDED | CANCELLED (RESERVED = CONFIRMED en nuestro calendario).
TODO(Comedor): confirmar si la forma plana se retira; `_pick` tolera variantes.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.errors import UpstreamError

from .base import AcademicEvent, CampusClient, DiningReservation, Purchase
from .http import HttpClient

log = logging.getLogger("app.integrations.campus_dining_live")

# TODO(Comedor): M4 todavía no confirmó si `currency` es obligatorio; mientras tanto, si no viene
# ni `cost.currency` ni `currency` plano, asumimos pesos y lo dejamos logueado.
DEFAULT_CURRENCY = "ARS"

# Tope de magnitud: un monto mayor es formato inesperado (evita exponentes enormes como "1E+999999999").
MAX_AMOUNT = Decimal("1e12")

STATUS = {"RESERVED": "CONFIRMED", "CONFIRMED": "CONFIRMED", "ATTENDED": "ATTENDED", "CANCELLED": "CANCELLED"}


def _pick(d: dict, *keys: str, default: Any = None) -> Any:
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return default


def _filled(v: Any) -> bool:
    """Un string vacío o solo con espacios cuenta como faltante; 0 no (es un valor real)."""
    return v is not None and not (isinstance(v, str) and not v.strip())


def _money(amount: Any) -> str:
    """Monto como string decimal "1500.00". NaN/Infinity, negativo o > 1e12 es formato inesperado (ValueError -> 502).
    El cero con signo ("-0", -0.0) se normaliza a "0.00"."""
    value = Decimal(str(amount).strip())
    if not value.is_finite() or value < 0 or value.copy_abs() > MAX_AMOUNT:
        raise ValueError(f"monto inválido: {amount!r}")
    if value == 0:
        value = Decimal(0)
    return f"{value:.2f}"


def _slot_at(raw: str) -> datetime:
    parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    # M4 manda UTC: si viene sin zona horaria se asume UTC, así todas son comparables al ordenar.
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _reservation(d: dict) -> DiningReservation:
    raw_site = d.get("site")
    site: dict = raw_site if isinstance(raw_site, dict) else {}
    raw_slot, raw_cost = d.get("slot"), d.get("cost")
    slot_obj: dict = raw_slot if isinstance(raw_slot, dict) else {}
    cost: dict = raw_cost if isinstance(raw_cost, dict) else {}
    # `_filled` y no `or`: un `cost.amount` en 0 es un valor real, no "faltante"; "" sí es faltante.
    start_at = slot_obj.get("startAt")
    slot = str(start_at if _filled(start_at) else _pick(d, "slotAt", "slot_at", "date", "fecha"))
    reservation_id = str(_pick(d, "reservationId", "id"))
    cost_amt = cost.get("amount")
    amount = cost_amt if _filled(cost_amt) else _pick(d, "amount", "price")
    if not _filled(amount):
        # TODO(Comedor): confirmar si una reserva puede venir sin monto; por ahora "0.00" explícito y logueado.
        log.warning("dining_amount_missing", extra={"reservationId": reservation_id})
        amount = "0"
    cost_cur = cost.get("currency")
    currency = cost_cur if _filled(cost_cur) else _pick(d, "currency")
    if not _filled(currency):
        log.warning("dining_currency_missing", extra={"reservationId": reservation_id})
        currency = DEFAULT_CURRENCY
    return DiningReservation(
        reservation_id=reservation_id,
        site_id=str(_pick(d, "siteId", default=site.get("id", ""))),
        site_name=str(_pick(d, "siteName", default=site.get("name", "Comedor"))),
        slot_at=_slot_at(slot),
        amount=_money(amount),
        currency=str(currency),
        status=STATUS.get(str(_pick(d, "status", default="RESERVED")).upper(), "CONFIRMED"),
    )


class DiningLive(CampusClient):
    """Reservas reales de Comedor. Eventos y compras se delegan en `rest` (otro adaptador)."""

    def __init__(self, http: HttpClient, rest: CampusClient, path: str = "/reservations/me"):
        self.http = http
        self._rest = rest
        self.path = path

    def list_academic_events(self, user_id: str, start: date, end: date) -> list[AcademicEvent]:
        return self._rest.list_academic_events(user_id, start, end)

    def list_purchases(self, user_id: str) -> list[Purchase]:
        return self._rest.list_purchases(user_id)

    def list_dining_reservations(self, user_id: str, start: date, end: date) -> list[DiningReservation]:
        resp = self.http.request("GET", self.path)
        if resp.status_code == 404:
            return []
        if resp.status_code >= 400:
            raise self.http.rejected(resp)
        try:
            body = resp.json()
            rows = body.get("items", []) if isinstance(body, dict) else body or []
            out = [_reservation(r) for r in rows]
            return sorted((r for r in out if start <= r.slot_at.date() <= end), key=lambda r: r.slot_at)
        except (ValueError, KeyError, TypeError, AttributeError, InvalidOperation) as e:
            raise UpstreamError(
                "dining", "Comedor respondió con un formato inesperado.", code="UPSTREAM_REJECTED"
            ) from e


class NoDining(CampusClient):
    """DINING_MODE=off: sin datos de Comedor (nunca datos de ejemplo en un entorno real)."""

    def __init__(self, rest: CampusClient):
        self._rest = rest

    def list_academic_events(self, user_id: str, start: date, end: date) -> list[AcademicEvent]:
        return self._rest.list_academic_events(user_id, start, end)

    def list_purchases(self, user_id: str) -> list[Purchase]:
        return self._rest.list_purchases(user_id)

    def list_dining_reservations(self, user_id: str, start: date, end: date) -> list[DiningReservation]:
        return []
