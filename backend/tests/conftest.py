"""Test fixtures. Tests need a REAL PostgreSQL (partial indexes, views, advisory locks, ON CONFLICT).

Database source, in order: $TEST_DATABASE_URL -> testcontainers (postgres:16, needs Docker) -> pixeltable-pgserver
(pip-installable embedded Postgres, handy where Docker is unavailable).
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt as pyjwt
import pytest
from flask_migrate import upgrade
from freezegun import freeze_time
from sqlalchemy import text

from app import MIGRATIONS_DIR, create_app
from app.constants import EVENT_TYPES
from app.extensions import db
from app.integrations.factory import build_integrations

FROZEN_NOW = "2026-10-19 15:00:00"  # 12:00 America/Argentina/Buenos_Aires
SERVICE_TOKEN = "svc-token-1"
_server = None  # keep the embedded server alive for the whole session


def _psycopg_url(url: str) -> str:
    return (
        url.replace("postgresql://", "postgresql+psycopg://", 1) if url.startswith("postgresql://") else url
    )


@pytest.fixture(scope="session")
def database_url(tmp_path_factory):
    global _server
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield _psycopg_url(url)
        return
    try:
        from testcontainers.postgres import PostgresContainer

        container = PostgresContainer("postgres:16")
        container.start()
    except Exception:
        container = None
    if container is not None:
        yield _psycopg_url(container.get_connection_url().replace("+psycopg2", ""))
        container.stop()
        return
    try:
        import pixeltable_pgserver
    except ImportError:
        pytest.skip(
            "No PostgreSQL available: set TEST_DATABASE_URL, start Docker, or `pip install pixeltable-pgserver`"
        )
    _server = pixeltable_pgserver.get_server(str(tmp_path_factory.mktemp("pg")), cleanup_mode="stop")
    import psycopg

    base = _server.get_uri()
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute("create database teacher_test")
    yield _psycopg_url(base.rsplit("/", 1)[0] + "/teacher_test")


def make_app(database_url: str, **env: str):
    environ = {
        "DATABASE_URL": database_url,
        "SERVICE_TOKENS": f"{SERVICE_TOKEN},svc-token-2",
        # los tests cubren también los eventos que CORE todavía no cataloga (en producción no se encolan)
        "CORE_EVENT_CATALOG": ",".join(vars(EVENT_TYPES).values()),
        **env,
    }
    return create_app("test", environ)


@pytest.fixture(scope="session")
def app(database_url):
    application = make_app(database_url)
    with application.app_context():
        upgrade(directory=MIGRATIONS_DIR)
    return application


TABLES = "acta_detalle, acta, calificacion, examen, asistencia, clase, outbox_event"


@pytest.fixture(autouse=True)
def _clean(app):
    with app.app_context():
        db.session.execute(text(f"truncate {TABLES} restart identity cascade"))
        db.session.commit()
    app.extensions["integrations"] = build_integrations(app.extensions["settings"])
    from app.security import decorators

    decorators._limiter = decorators.InvalidTokenLimiter()
    yield


@pytest.fixture(autouse=True)
def _frozen_clock():
    with freeze_time(FROZEN_NOW, tick=True):
        yield


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def integ(app):
    return app.extensions["integrations"]


@pytest.fixture()
def seeded(app):
    """Course 42 with attendance, exams and grades (no acta, so nothing is locked)."""
    from app.seed import load_seed

    with app.app_context():
        load_seed(include_acta=False)


@pytest.fixture()
def seeded_with_acta(app):
    from app.seed import load_seed

    with app.app_context():
        load_seed(include_acta=True)


@pytest.fixture()
def db_session(app):
    with app.app_context():
        yield db.session


# ---------------------------------------------------------------- end-to-end (JWT RS256 reales)
# CORE (real o el servicio `mock-core`) vive FUERA de este proceso. Los E2E firman tokens RS256 con una clave de
# test y el JwtVerifier los valida igual que en producción (firma + exp + iss/aud); solo cambia de dónde sale la
# clave pública (acá un resolver local, allá el JWKS de CORE). El contrato de CORE se prueba en mock-core/tests.
STUDENT_SERVICE = {"sub": "student-service", "service": "student"}
TEACHER_ID = "5f0a8e21-4c7b-4d19-9a3e-61b2c8d7f034"
OTHER_TEACHER_ID = "7c2f1a90-3d55-4e21-9b8c-0a1f4d6e2b34"
STUDENT_ID = "ba310c57-a684-4dbf-a4a4-905fcfbefa08"
ADMIN_ID = "a0000000-0000-4000-8000-000000000001"
TEST_KID = "test-core-key"


@pytest.fixture(scope="session")
def core_key():
    from cryptography.hazmat.primitives.asymmetric import rsa

    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def mint_token(
    core_key,
    *,
    sub: str,
    roles: tuple[str, ...] = (),
    permissions: tuple[str, ...] = (),
    kind: str = "user",
    service: str | None = None,
    ttl: int = 900,
    typ: str = "access",
) -> str:
    """Token con la forma de los que emite CORE (claims de POST /auth/login y /internal/v1/service-auth/token)."""
    now = datetime.now(UTC)
    claims = {
        "iss": "uadenet-core",
        "aud": "uadenet",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        "jti": str(uuid4()),
        "sub": sub,
        "kind": kind,
        "roles": list(roles),
        "permissions": list(permissions),
        "status": "ACTIVE",
        "typ": typ,
    }
    if service:
        claims["service"] = service
    return pyjwt.encode(claims, core_key, algorithm="RS256", headers={"kid": TEST_KID})


@pytest.fixture()
def e2e_app(app, database_url, core_key):
    """App como corre en producción: AUTH_VERIFIER=jwt, todos los vecinos por sus adaptadores (acá en mock)."""
    from app.security.verifiers.jwt import JwtVerifier

    application = make_app(
        database_url,
        APP_ENV="development",
        AUTH_VERIFIER="jwt",
        CORE_JWKS_URL="http://core.test/.well-known/jwks.json",
        EVENTS_INLINE_DISPATCH="false",
    )
    public = core_key.public_key()
    application.extensions["verifier"] = JwtVerifier(
        "",
        ("RS256",),
        "uadenet-core",
        "uadenet",
        30,
        key_resolver=lambda kid: public if kid == TEST_KID else None,
    )
    return application
