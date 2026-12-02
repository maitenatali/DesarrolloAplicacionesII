"""Comedor (módulo 4), conexión real: reservas del docente para su calendario.

Contrato acordado en la planilla de M4: Comedor publica `dining.reservation.created.v1` /
`dining.reservation.cancelled.v1` ({reservationId, userId, siteId, slotAt, amount, currency}).
Todavía no tenemos consumidor de eventos, así que se lee por REST con el token del DOCENTE:
  GET {DINING_BASE_URL}/reservations/me  -> [Reservation] | {items: [Reservation]}
Estados de M4: RESERVED | ATTENDED | CANCELLED (RESERVED = CONFIRMED en nuestro calendario).
TODO(Comedor): confirmar nombres exactos de campos de /reservations/me; `_pick` tolera variantes.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.errors import UpstreamError

from .base import AcademicEvent, CampusClient, DiningReservation, Purchase
from .http import HttpClient

STATUS = {"RESERVED": "CONFIRMED", "CONFIRMED": "CONFIRMED", "ATTENDED": "ATTENDED", "CANCELLED": "CANCELLED"}


def _pick(d: dict, *keys: str, default: Any = None) -> Any:
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return default


def _reservation(d: dict) -> DiningReservation:
    raw_site = d.get("site")
    site: dict = raw_site if isinstance(raw_site, dict) else {}
    slot = str(_pick(d, "slotAt", "slot_at", "date", "fecha"))
    return DiningReservation(
        reservation_id=str(_pick(d, "reservationId", "id")),
        site_id=str(_pick(d, "siteId", default=site.get("id", ""))),
        site_name=str(_pick(d, "siteName", default=site.get("name", "Comedor"))),
        slot_at=datetime.fromisoformat(slot.replace("Z", "+00:00")),
        amount=f"{Decimal(str(_pick(d, 'amount', 'price', default='0'))):.2f}",
        currency=str(_pick(d, "currency", default="ARS")),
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
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise UpstreamError(
                "dining", "Comedor respondió con un formato inesperado.", code="UPSTREAM_REJECTED"
            ) from e
        return sorted((r for r in out if start <= r.slot_at.date() <= end), key=lambda r: r.slot_at)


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
