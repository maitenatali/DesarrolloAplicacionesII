"""How WE authenticate to other modules (design §9.4)."""

from __future__ import annotations

from abc import ABC, abstractmethod

from flask import has_request_context, request

from app.constants import SERVICE_NAME

from .token_provider import TokenProvider


class OutboundAuth(ABC):
    @abstractmethod
    def headers(self) -> dict[str, str]: ...

    def on_unauthorized(self) -> None:  # pragma: no cover - default no-op
        return None


class StaticBearer(OutboundAuth):
    def __init__(self, token: str):
        self._token = token

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"} if self._token else {}


class ServiceTokenAuth(OutboundAuth):
    """Token de servicio de CORE. Contrato CORE §2: en llamadas de servicio va `X-Service-Name`, que debe
    coincidir con el claim `service` del token."""

    def __init__(self, provider: TokenProvider, service_name: str = SERVICE_NAME):
        self._provider = provider
        self._service_name = service_name

    def headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._provider.get_token()}",
            "X-Service-Name": self._service_name,
        }

    def on_unauthorized(self) -> None:
        self._provider.invalidate()


class NoAuth(OutboundAuth):
    def headers(self) -> dict[str, str]:
        return {}


def _request_bearer() -> str:
    if has_request_context():
        auth = request.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            return auth
    return ""


class ForwardUserToken(OutboundAuth):
    """Reenvía el `Authorization` del request que estamos atendiendo (el token del usuario logueado).

    Lo usan Comedor y Tienda. Gestión Académica NO: G9 exige el token de servicio (plan D11).
    Fuera de un request (worker, reintentos) usa `fallback` (p. ej. el token de servicio), si hay.
    Para usarlo desde un hilo, el hilo tiene que correr con `contextvars.copy_context()` del request.
    Un 401 con el token del usuario NO invalida el token de servicio compartido.
    """

    def __init__(self, fallback: OutboundAuth | None = None):
        self._fallback = fallback

    def headers(self) -> dict[str, str]:
        bearer = _request_bearer()
        if bearer:
            return {"Authorization": bearer}
        return self._fallback.headers() if self._fallback else {}

    def on_unauthorized(self) -> None:
        if not _request_bearer() and self._fallback:
            self._fallback.on_unauthorized()
