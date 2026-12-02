"""Regresión I-13: con LOG_LEVEL=INFO (el default) toda llamada saliente respondía 500.

`HttpClient` logueaba con `extra={"module": ...}` y `module` es un atributo reservado de `logging.LogRecord`:
`makeRecord` lanza KeyError. Se prueba con el nivel INFO (camino feliz) y WARNING (vecino caído).
"""

from __future__ import annotations

import logging

import pytest
import requests
import requests_mock

from app.errors import UpstreamError
from app.integrations.http import HttpClient, log


class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def records():
    handler, previous, disabled = _Collect(), log.level, log.disabled
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.disabled = False  # alembic (fileConfig) deshabilita los loggers existentes al migrar la DB de test
    yield handler.records
    log.removeHandler(handler)
    log.setLevel(previous)
    log.disabled = disabled


def test_upstream_call_is_logged_at_info_without_reserved_keys(records):
    client = HttpClient("academic", "https://ga.test")
    with requests_mock.Mocker() as m:
        m.get("https://ga.test/cursos", json=[])
        assert client.request("GET", "/cursos").status_code == 200
    record = next(r for r in records if r.getMessage() == "upstream_call")
    assert record.upstream == "academic"  # type: ignore[attr-defined]


def test_unreachable_upstream_logs_warning_and_raises_upstream_error(records):
    client = HttpClient("academic", "https://ga.test", max_retries=0)
    with requests_mock.Mocker() as m:
        m.get("https://ga.test/cursos", exc=requests.ConnectionError)
        with pytest.raises(UpstreamError):
            client.request("GET", "/cursos")
    assert any(r.getMessage() == "upstream_unreachable" for r in records)
