"""Comedor (I-23): reservas reales del docente por REST con su token, o ninguna; nunca las mismas fijas para todos."""

import contextlib
import datetime as dt
import logging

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


LOGGER = "app.integrations.campus_dining_live"


@contextlib.contextmanager
def _captured(caplog):
    """La app reemplaza los handlers del root y el fileConfig de alembic deshabilita loggers existentes:
    se cuelga el handler de caplog directo del logger del adaptador."""
    logger = logging.getLogger(LOGGER)
    disabled, logger.disabled = logger.disabled, False
    logger.addHandler(caplog.handler)
    try:
        yield
    finally:
        logger.removeHandler(caplog.handler)
        logger.disabled = disabled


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


def test_new_reservation_shape_slot_and_cost(app):
    """AC-13/AC-14: forma nueva de M4 (`slot.startAt`, `cost.amount`, `cost.currency`); la vieja sigue andando."""
    row = {
        "id": "r9",
        "siteId": "s1",
        "slot": {"startAt": "2026-12-03T12:30:00Z"},
        "cost": {"amount": 1500, "currency": "ARS"},
        "status": "RESERVED",
    }
    with requests_mock.Mocker() as m, app.test_request_context(headers={"Authorization": "Bearer docente"}):
        m.get(f"{BASE}/reservations/me", json=[row])
        (got,) = _client().list_dining_reservations("u1", dt.date(2026, 12, 1), dt.date(2026, 12, 31))
    assert got.slot_at == dt.datetime(2026, 12, 3, 12, 30, tzinfo=dt.UTC)
    assert (got.amount, got.currency, got.status) == ("1500.00", "ARS", "CONFIRMED")


def test_cost_amount_zero_wins_over_flat_amount(app):
    """T12: `cost.amount == 0` es un valor real (comida gratis), no "faltante": no cae al `amount` plano."""
    row = {
        "id": "r10",
        "siteId": "s1",
        "slot": {"startAt": "2026-12-03T12:30:00Z"},
        "cost": {"amount": 0, "currency": "ARS"},
        "amount": 999,
        "status": "RESERVED",
    }
    with requests_mock.Mocker() as m, app.test_request_context(headers={"Authorization": "Bearer docente"}):
        m.get(f"{BASE}/reservations/me", json=[row])
        (got,) = _client().list_dining_reservations("u1", dt.date(2026, 12, 1), dt.date(2026, 12, 31))
    assert (got.amount, got.currency) == ("0.00", "ARS")


def _one(app, row):
    with requests_mock.Mocker() as m, app.test_request_context(headers={"Authorization": "Bearer docente"}):
        m.get(f"{BASE}/reservations/me", json=[row])
        (got,) = _client().list_dining_reservations("u1", dt.date(2026, 12, 1), dt.date(2026, 12, 31))
    return got


def test_missing_currency_defaults_to_ars(app, caplog):
    """T12: sin `cost.currency` ni `currency` plano se asume ARS (default explícito, TODO(Comedor)) y se loguea."""
    row = {"id": "r11", "siteId": "s1", "slot": {"startAt": "2026-12-03T12:30:00Z"}, "cost": {"amount": 1500}}
    with _captured(caplog):
        got = _one(app, row)
    assert (got.amount, got.currency) == ("1500.00", "ARS")
    warn = [r for r in caplog.records if r.message == "dining_currency_missing"]
    assert warn and warn[0].reservationId == "r11"


def test_empty_strings_count_as_missing(app, caplog):
    """`slot.startAt` y `cost.currency` vacíos caen a los campos planos / al default con warning."""
    row = {
        "id": "r12",
        "siteId": "s1",
        "slot": {"startAt": ""},
        "slotAt": "2026-12-04T12:30:00Z",
        "cost": {"amount": 800, "currency": ""},
        "currency": "USD",
    }
    got = _one(app, row)
    assert got.slot_at == dt.datetime(2026, 12, 4, 12, 30, tzinfo=dt.UTC)
    assert (got.amount, got.currency) == ("800.00", "USD")
    row = {
        "id": "r13",
        "siteId": "s1",
        "slot": {"startAt": "2026-12-04T12:30:00Z"},
        "cost": {"amount": 800, "currency": ""},
    }
    with _captured(caplog):
        got = _one(app, row)
    assert got.currency == "ARS"
    assert any(r.message == "dining_currency_missing" for r in caplog.records)


@pytest.mark.parametrize(
    "amount", ["abc", "NaN", "Infinity", "-Infinity", "-5", -5, "1E+999999999", "1000000000000.01"]
)
def test_malformed_amount_is_upstream_error(app, amount):
    """Monto no numérico, no finito (NaN/Infinity), negativo o desmesurado (> 1e12) de M4 es formato inesperado (502), no un 500 nuestro."""
    row = {
        "id": "r14",
        "siteId": "s1",
        "slot": {"startAt": "2026-12-03T12:30:00Z"},
        "cost": {"amount": amount},
    }
    with pytest.raises(UpstreamError) as e:
        _one(app, row)
    assert e.value.status == 502 and e.value.code == "UPSTREAM_REJECTED"


def test_whitespace_only_strings_count_as_missing(app, caplog):
    """Strings con solo espacios valen como faltantes: caen al campo plano o al default con warning."""
    row = {
        "id": "r16",
        "siteId": "s1",
        "slot": {"startAt": " "},
        "slotAt": "2026-12-05T12:30:00Z",
        "cost": {"amount": "  ", "currency": "  "},
        "amount": "  ",
    }
    with _captured(caplog):
        got = _one(app, row)
    assert got.slot_at == dt.datetime(2026, 12, 5, 12, 30, tzinfo=dt.UTC)
    assert (got.amount, got.currency) == ("0.00", "ARS")
    messages = {r.message for r in caplog.records}
    assert {"dining_amount_missing", "dining_currency_missing"} <= messages


def test_empty_cost_amount_falls_back_to_flat_amount(app):
    row = {
        "id": "r17",
        "siteId": "s1",
        "slot": {"startAt": "2026-12-03T12:30:00Z"},
        "cost": {"amount": "", "currency": "ARS"},
        "amount": 700,
    }
    assert _one(app, row).amount == "700.00"


def test_missing_amount_is_zero_with_warning(app, caplog):
    """Sin monto en ninguna forma: "0.00" explícito y warning `dining_amount_missing` (TODO(Comedor))."""
    row = {"id": "r15", "siteId": "s1", "slot": {"startAt": "2026-12-03T12:30:00Z"}, "currency": "ARS"}
    with _captured(caplog):
        got = _one(app, row)
    assert got.amount == "0.00"
    warn = [r for r in caplog.records if r.message == "dining_amount_missing"]
    assert warn and warn[0].reservationId == "r15"


@pytest.mark.parametrize("amount", ["-0", "-0.00", -0.0, "0"])
def test_negative_zero_amount_is_normalized(app, amount):
    """Un cero con signo ("-0", -0.0) es cero: se muestra "0.00", nunca "-0.00"."""
    row = {
        "id": "r18",
        "siteId": "s1",
        "slot": {"startAt": "2026-12-03T12:30:00Z"},
        "cost": {"amount": amount},
    }
    assert _one(app, row).amount == "0.00"


def test_mixed_naive_and_aware_slots_are_sorted_as_utc(app):
    """Un `startAt` sin zona horaria se toma como UTC (M4 manda UTC): se puede ordenar junto a los que traen `Z`."""
    rows = [
        {"id": "r20", "siteId": "s1", "slot": {"startAt": "2026-12-04T12:30:00"}, "cost": {"amount": 1}},
        {"id": "r19", "siteId": "s1", "slot": {"startAt": "2026-12-03T12:30:00Z"}, "cost": {"amount": 1}},
    ]
    with requests_mock.Mocker() as m, app.test_request_context(headers={"Authorization": "Bearer docente"}):
        m.get(f"{BASE}/reservations/me", json=rows)
        got = _client().list_dining_reservations("u1", dt.date(2026, 12, 1), dt.date(2026, 12, 31))
    assert [r.reservation_id for r in got] == ["r19", "r20"]
    assert all(r.slot_at.tzinfo is not None for r in got)
    assert got[1].slot_at == dt.datetime(2026, 12, 4, 12, 30, tzinfo=dt.UTC)
