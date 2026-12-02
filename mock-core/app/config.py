"""Configuración del mock-core, leída una sola vez del entorno."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


def _csv(value: str) -> tuple[str, ...]:
    return tuple(p.strip() for p in value.split(",") if p.strip())


def _neighbors_auth(value: str) -> str:
    if value not in ("service_token", "none"):
        raise RuntimeError(f"NEIGHBORS_AUTH debe ser service_token o none (recibido {value!r})")
    return value


def _bool(value: str, default: bool) -> bool:
    v = value.strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    database_url: str
    db_schema: str = ""  # opcional: usa un schema propio dentro de un Postgres compartido
    port: int = 8090
    app_env: str = "development"
    jwt_issuer: str = "uadenet-core"
    jwt_audience: str = "uadenet"
    access_token_ttl: int = 900
    refresh_token_ttl: int = 7 * 24 * 3600
    service_clients: tuple[str, ...] = ()  # "clientId:secret" (un par por módulo que llama a CORE)
    mock_dataset: str = "demo"  # base = fixtures mínimas | demo = datos realistas
    seed_on_start: bool = True
    # Gestión Académica / Backoffice simulados: service_token = exigen token de servicio de ESTE mock-core;
    # none = abiertos (para usar CORE real con GA simulado, cuyos tokens este mock no puede validar).
    neighbors_auth: str = "service_token"
    cors_origins: tuple[str, ...] = ()
    cookie_secure: bool = False
    cookie_samesite: str = "Lax"
    log_level: str = "INFO"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        env = dict(os.environ if environ is None else environ)

        def s(name: str, default: str = "") -> str:
            return (env.get(name) or default).strip()

        url = s("DATABASE_URL")
        if not url:
            raise RuntimeError("DATABASE_URL es obligatorio")
        # Railway entrega postgres:// o postgresql://; SQLAlchemy + psycopg 3 necesita el prefijo del driver.
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                url = "postgresql+psycopg://" + url[len(prefix) :]
        app_env = s("APP_ENV", "development")
        dataset = s("MOCK_DATASET", "demo")
        if dataset not in ("base", "demo"):
            raise RuntimeError(f"MOCK_DATASET debe ser base o demo (recibido {dataset!r})")
        return cls(
            database_url=url,
            db_schema=s("DB_SCHEMA"),
            port=int(s("PORT", "8090")),
            app_env=app_env,
            jwt_issuer=s("JWT_ISSUER", "uadenet-core"),
            jwt_audience=s("JWT_AUDIENCE", "uadenet"),
            access_token_ttl=int(s("ACCESS_TOKEN_TTL_SECONDS", "900")),
            refresh_token_ttl=int(s("REFRESH_TOKEN_TTL_SECONDS", str(7 * 24 * 3600))),
            service_clients=_csv(s("SERVICE_CLIENTS")),
            mock_dataset=dataset,
            seed_on_start=_bool(s("SEED_ON_START"), True),
            neighbors_auth=_neighbors_auth(s("NEIGHBORS_AUTH", "service_token")),
            cors_origins=_csv(s("CORS_ORIGINS")),
            cookie_secure=_bool(s("COOKIE_SECURE"), app_env == "production"),
            cookie_samesite=s("COOKIE_SAMESITE", "Lax"),
            log_level=s("LOG_LEVEL", "INFO").upper(),
        )
