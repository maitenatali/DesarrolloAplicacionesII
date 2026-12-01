from __future__ import annotations

import pytest

from app import create_app, keys
from app.config import Settings

STUDENT_CLIENT = ("student-service", "student-secret")
TEACHER_CLIENT = ("teacher-service", "teacher-secret")
PASSWORD = "Uade2026!"
MARIA = "5f0a8e21-4c7b-4d19-9a3e-61b2c8d7f034"
JUAN = "ba310c57-a684-4dbf-a4a4-905fcfbefa08"


@pytest.fixture()
def app(tmp_path):
    keys.reset_cache()
    cfg = Settings(
        database_url=f"sqlite:///{tmp_path / 'mock_core.db'}",
        mock_dataset="base",
        service_clients=tuple(f"{a}:{b}" for a, b in (STUDENT_CLIENT, TEACHER_CLIENT)),
    )
    return create_app(cfg)


@pytest.fixture()
def client(app):
    return app.test_client()


def login(c, email: str, password: str = PASSWORD):
    r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.get_json()
    return r


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def user_token(c, email: str) -> str:
    return login(c, email).get_json()["accessToken"]


def service_token(c, creds=TEACHER_CLIENT) -> str:
    r = c.post("/internal/v1/service-auth/token", json={"clientId": creds[0], "clientSecret": creds[1]})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["accessToken"]
