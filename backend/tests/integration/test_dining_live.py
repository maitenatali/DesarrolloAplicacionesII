"""Comedor (I-23): reservas reales del docente por REST con su token, o ninguna; nunca las mismas fijas para todos."""

import datetime as dt

import pytest
import requests_mock

from app.errors import UpstreamError
from app.integrations.campus_dining_live import DiningLive, NoDining
from app.integrations.campus_mock import CampusMock
from app.integrations.campus_store_live import StoreLive
from app.integrations.http import HttpClient
from app.integrations.outbound_auth import ForwardUserToken
from tests.conftest import make_app

BASE = "https://dining.test/api/v1"
START, END = dt.date(2026, 10, 1), dt.date(2026, 10, 31)


def _client() -> DiningLive:
    return DiningLive(HttpClient("dining", BASE, ForwardUserToken(), max_retries=0), rest=CampusMock())


def test_reservations_are_mapped_filtered_and_use_the_teachers_token(app):
    rows = [
        {
            "id": "r1",
            "siteId": "s1",
            "siteName": "Sede Monserrat",
            "slotAt": "2026-10-15T15:00:00.000Z",
            "amount": "1500.00",
            "currency": "ARS",
            "status": "RESERVED",
        },
        {
            "reservationId": "r2",
            "site": {"id": "s2", "name": "Sede Belgrano"},
            "slotAt": "2026-10-02T15:00:00Z",
            "amount": 1500,
            "status": "CANCELLED",
        },
        {
            "id": "r3",
            "siteId": "s1",
            "slotAt": "2026-12-01T15:00:00Z",
            "status": "ATTENDED",
        },  # fuera de rango
    ]
    with requests_mock.Mocker() as m, app.test_request_context(headers={"Authorization": "Bearer docente"}):
        m.get(f"{BASE}/reservations/me", json={"items": rows})
        got = _client().list_dining_reservations("u1", START, END)
        assert m.request_history[0].headers["Authorization"] == "Bearer docente"
    assert [(r.reservation_id, r.site_name, r.status, r.amount) for r in got] == [
        ("r2", "Sede Belgrano", "CANCELLED", "1500.00"),
        ("r1", "Sede Monserrat", "CONFIRMED", "1500.00"),  # RESERVED de M4 = CONFIRMED
    ]


def test_unexpected_shape_or_rejection_degrades(app):
    with requests_mock.Mocker() as m, app.test_request_context():
        m.get(f"{BASE}/reservations/me", json=[{"id": "x"}])  # sin slotAt
        with pytest.raises(UpstreamError):
            _client().list_dining_reservations("u1", START, END)
        m.get(f"{BASE}/reservations/me", status_code=403)
        with pytest.raises(UpstreamError):
            _client().list_dining_reservations("u1", START, END)
        m.get(f"{BASE}/reservations/me", status_code=404)
        assert _client().list_dining_reservations("u1", START, END) == []


def test_dining_modes_are_wired_by_config(database_url):
    live = make_app(
        database_url,
        DINING_MODE="live",
        DINING_BASE_URL=BASE,
        STORE_MODE="live",
        STORE_BASE_URL="https://store.test",
    )
    integ = live.extensions["integrations"]
    assert isinstance(integ.campus, StoreLive) and isinstance(integ.campus._rest, DiningLive)
    assert integ.modes["campus"] == "store:live,dining:live"
    off = make_app(database_url, DINING_MODE="off").extensions["integrations"].campus
    assert isinstance(off, NoDining) and off.list_dining_reservations("u1", START, END) == []
    assert (
        "DINING_BASE_URL"
        in make_app(database_url, DINING_MODE="live").extensions["settings"].unconfigured_integrations()
    )
