"""Tiempo real de notificaciones: Socket.IO, mismo contrato que el CORE real.

Cliente: io(<origen>, { path: '/socket.io', auth: { token: <accessToken> } }) sobre el namespace `/notifications`.
Evento del servidor: `notification.created` con la notificación completa (id, type, title, message, actionUrl, ...).
Cada usuario entra a su sala `user:<id>`: solo recibe sus propias notificaciones.

Un solo proceso (gunicorn -w 1 con hilos): el push en memoria alcanza. Con varios procesos haría falta un
message_queue (Redis) en SocketIO(...).
"""

from __future__ import annotations

import logging

from flask import Flask, request
from flask_socketio import Namespace, SocketIO, join_room

from .errors import AppError

log = logging.getLogger("mock_core.realtime")
NAMESPACE = "/notifications"
EVENT_CREATED = "notification.created"

socketio = SocketIO()


def room_for(user_id: str) -> str:
    return f"user:{user_id}"


def _token_from(auth, environ) -> str:
    if isinstance(auth, dict) and auth.get("token"):
        return str(auth["token"])
    header = (environ or {}).get("HTTP_AUTHORIZATION", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else ""


class NotificationsNamespace(Namespace):
    def __init__(self, app: Flask):
        super().__init__(NAMESPACE)
        self._app = app

    def on_connect(self, auth=None):
        from .auth import principal_from_token

        token = _token_from(auth, request.environ)
        if not token:
            return False  # sin token: conexión rechazada
        try:
            with self._app.app_context():
                principal = principal_from_token(token)
        except AppError:
            return False  # token inválido o vencido
        if principal.is_service:
            return False
        join_room(room_for(principal.user_id))
        return None

    def on_disconnect(self, *_):
        return None


def init_realtime(app: Flask) -> None:
    cfg = app.extensions["settings"]
    # None = solo mismo origen (Origin == Host): el navegador entra por el nginx/Vite del front, que conservan el Host público.
    # CORS_ORIGINS=* abre cualquier origen: es seguro acá porque la conexión se autentica con el token del handshake
    # (no con cookies), y sirve de salvavidas si algún proxy reescribe el Host.
    origins: list[str] | str | None = "*" if "*" in cfg.cors_origins else (list(cfg.cors_origins) or None)
    socketio.init_app(app, async_mode="threading", cors_allowed_origins=origins, path="socket.io")
    socketio.on_namespace(NotificationsNamespace(app))


def push_notification(dto) -> None:
    """Empuja la notificación a las pestañas abiertas del usuario. Nunca rompe la API si el push falla."""
    try:
        socketio.emit(EVENT_CREATED, dto.model_dump(), to=room_for(dto.userId), namespace=NAMESPACE)
    except Exception:
        log.exception("realtime_push_failed")
