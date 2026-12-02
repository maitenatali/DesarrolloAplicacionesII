"""Emisión y validación de JWT RS256 + decoradores de autenticación."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from functools import wraps
from typing import Any

import jwt as pyjwt
from flask import current_app, g, request

from . import keys
from .clock import now_utc
from .errors import Forbidden, Unauthorized


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: frozenset[str] = field(default_factory=frozenset)
    permissions: frozenset[str] = field(default_factory=frozenset)
    is_service: bool = False
    service: str | None = None


def _cfg():
    return current_app.extensions["settings"]


def sign(claims: dict[str, Any], ttl: int) -> str:
    kid, key = keys.signing_key()
    now = now_utc()
    cfg = _cfg()
    payload = {
        "iss": cfg.jwt_issuer,
        "aud": cfg.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        "jti": str(uuid.uuid4()),
        **claims,
    }
    return pyjwt.encode(payload, key, algorithm="RS256", headers={"kid": kid})


def decode(token: str) -> dict[str, Any]:
    cfg = _cfg()
    try:
        kid = pyjwt.get_unverified_header(token).get("kid")
        key = keys.public_key_for(kid)
        if key is None:
            raise pyjwt.InvalidKeyError("kid desconocido")
        return pyjwt.decode(
            token, key, algorithms=["RS256"], audience=cfg.jwt_audience, issuer=cfg.jwt_issuer, leeway=30
        )
    except pyjwt.ExpiredSignatureError as e:
        raise Unauthorized("La sesión venció.", code="AUTH_TOKEN_EXPIRED") from e
    except pyjwt.PyJWTError as e:
        raise Unauthorized("Token inválido.", code="AUTH_TOKEN_INVALID") from e


def principal_from_token(token: str) -> Principal:
    claims = decode(token)
    if claims.get("typ") == "refresh":
        raise Unauthorized("Token inválido.", code="AUTH_TOKEN_INVALID")
    # CORE real: un token de servicio trae `service=<módulo>` y `sub=service:<módulo>` (no trae `kind`).
    sub = str(claims.get("sub", ""))
    service = claims.get("service") or (sub.split(":", 1)[1] if sub.startswith("service:") else None)
    is_service = bool(service) or claims.get("kind") == "service"
    return Principal(
        user_id=sub,
        roles=frozenset(claims.get("roles") or []),
        permissions=frozenset(claims.get("permissions") or []),
        is_service=is_service,
        service=service if is_service else None,
    )


def _bearer() -> str:
    header = request.headers.get("Authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else ""


def _authenticate() -> Principal:
    token = _bearer()
    if not token:
        raise Unauthorized("Falta el token de autenticación.", code="AUTH_TOKEN_MISSING")
    principal = principal_from_token(token)
    g.principal = principal
    return principal


def require_auth(fn):
    """Token de usuario (no de servicio)."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if _authenticate().is_service:
            raise Forbidden("Esta ruta es para usuarios, no para servicios.")
        return fn(*args, **kwargs)

    return wrapper


def require_service_token(fn):
    """Cualquier token de servicio (claim `service`), emitido por /internal/v1/service-auth/token."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not _authenticate().is_service:
            raise Forbidden("Solo disponible para tokens de servicio.")
        return fn(*args, **kwargs)

    return wrapper
