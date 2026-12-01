from __future__ import annotations

import logging

from app.errors import PublishError, UpstreamError

from .base import NotificationsClient
from .http import HttpClient

log = logging.getLogger("app.integrations.notifications")


class NotificationsMock(NotificationsClient):
    """Sin CORE (tests y `NOTIFICATIONS_MODE=mock`): solo registra la notificación. `sent` guarda cada payload.

    Para ver notificaciones de verdad en pantalla se usa `NOTIFICATIONS_MODE=live` apuntando a CORE o al servicio
    `mock-core` (que además las empuja por Socket.IO)."""

    def __init__(self) -> None:
        self.sent: list[dict] = []

    def create(self, payload: dict) -> None:
        self.sent.append(payload)
        log.info("mock_notification", extra={"type": payload.get("type"), "userId": payload.get("userId")})


class NotificationsLive(NotificationsClient):
    """POST {CORE}/internal/v1/notifications with the service token."""

    def __init__(self, http: HttpClient):
        self.http = http

    def create(self, payload: dict) -> None:
        try:
            resp = self.http.request(
                "POST", "/internal/v1/notifications", json=payload, template="/internal/v1/notifications"
            )
        except UpstreamError as e:
            raise PublishError(f"CORE no disponible: {e.detail}", retryable=True) from e
        if resp.status_code == 409:
            return
        if resp.status_code in (401, 429) or resp.status_code >= 500:
            raise PublishError(f"CORE respondió {resp.status_code}", retryable=True)
        if resp.status_code >= 400:
            raise PublishError(f"CORE rechazó la notificación ({resp.status_code})", retryable=False)
