"""Rutas del CORE simulado. Mismos paths y payloads que el CORE real (https://core-api-production-e458.up.railway.app/docs)."""

from __future__ import annotations

from flask import Blueprint, Response, current_app, g, jsonify, request
from pydantic import BaseModel

from . import keys, service
from .auth import require_auth, require_service_token
from .schemas import (
    DebitRequest,
    EventEnvelope,
    ForgotPasswordRequest,
    Jwks,
    LimitQuery,
    LoginRequest,
    MarkReadRequest,
    NotificationCreateRequest,
    NotificationQuery,
    ReversalRequest,
    ServiceTokenRequest,
    TopUpRequest,
)

bp = Blueprint("core", __name__)
REFRESH_COOKIE = "refreshToken"


def _json(model: BaseModel, status: int = 200) -> Response:
    resp = jsonify(model.model_dump(mode="json"))
    resp.status_code = status
    return resp


def _body(model: type[BaseModel]):
    return model.model_validate(request.get_json(silent=True) or {})


def _query(model: type[BaseModel]):
    return model.model_validate(request.args.to_dict())


def _with_refresh_cookie(body: BaseModel, refresh: str) -> Response:
    r = _json(body)
    cfg = current_app.extensions["settings"]
    r.set_cookie(
        REFRESH_COOKIE,
        refresh,
        max_age=cfg.refresh_token_ttl,
        httponly=True,
        secure=cfg.cookie_secure,
        samesite=cfg.cookie_samesite,
        path="/api/v1/auth",
    )
    return r


@bp.get("/health")
@bp.get("/api/v1/health")
def health():
    return jsonify({"status": "ok", "service": "mock-core"})


# ── auth ────────────────────────────────────────────────────────────────────────────────
@bp.post("/api/v1/auth/login")
def login():
    body = _body(LoginRequest)
    data, refresh = service.login(body.email, body.password)
    return _with_refresh_cookie(data, refresh)


@bp.post("/api/v1/auth/refresh")
def refresh():
    data, new_refresh = service.refresh(request.cookies.get(REFRESH_COOKIE))
    return _with_refresh_cookie(data, new_refresh)


@bp.post("/api/v1/auth/logout")
@require_auth
def logout():
    service.logout(request.cookies.get(REFRESH_COOKIE))
    r = Response(status=204)
    r.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")
    return r


@bp.post("/api/v1/auth/password/forgot")
def forgot_password():
    _body(ForgotPasswordRequest)
    return Response(status=202)  # CORE responde 202 exista o no el mail; el simulador no envía correos


@bp.get("/api/v1/auth/me")
@require_auth
def me():
    return _json(service.me(g.principal))


@bp.get("/.well-known/jwks.json")
def jwks():
    return _json(Jwks.model_validate(keys.jwks()))


@bp.post("/internal/v1/service-auth/token")
def service_token():
    body = _body(ServiceTokenRequest)
    return _json(service.service_token(body.clientId, body.clientSecret))


# ── wallet ──────────────────────────────────────────────────────────────────────────────
@bp.get("/api/v1/wallets/me")
@require_auth
def wallet_me():
    return _json(service.wallet(g.principal))


@bp.get("/api/v1/wallets/me/transactions")
@require_auth
def wallet_transactions():
    return _json(service.transactions(g.principal, _query(LimitQuery).limit))


@bp.post("/api/v1/wallets/me/top-ups")
@require_auth
def wallet_top_up():
    dto, status = service.top_up(g.principal, _body(TopUpRequest), request.headers.get("Idempotency-Key"))
    return _json(dto, status)


@bp.post("/internal/v1/wallets/<string:user_id>/debits")
@require_service_token
def wallet_debit(user_id: str):
    dto, status = service.debit(
        user_id, _body(DebitRequest), request.headers.get("Idempotency-Key"), g.principal
    )
    return _json(dto, status)


@bp.post("/internal/v1/wallets/<string:user_id>/credits")
@require_service_token
def wallet_credit(user_id: str):
    dto, status = service.credit(
        user_id, _body(DebitRequest), request.headers.get("Idempotency-Key"), g.principal
    )
    return _json(dto, status)


@bp.post("/internal/v1/wallet-transactions/<string:tx_id>/reversals")
@require_service_token
def wallet_reverse(tx_id: str):
    dto, status = service.reverse(tx_id, _body(ReversalRequest), request.headers.get("Idempotency-Key"))
    return _json(dto, status)


# ── notificaciones ──────────────────────────────────────────────────────────────────────
@bp.get("/api/v1/notifications")
@require_auth
def notifications():
    q = _query(NotificationQuery)
    return _json(service.list_notifications(g.principal, q.read, q.limit))


@bp.get("/api/v1/notifications/unread-count")
@require_auth
def unread_count():
    return _json(service.unread_count(g.principal))


@bp.patch("/api/v1/notifications/<string:notification_id>")
@require_auth
def mark_notification(notification_id: str):
    return _json(service.mark(g.principal, notification_id, _body(MarkReadRequest).read))


@bp.post("/api/v1/notifications/read-all")
@require_auth
def read_all():
    service.read_all(g.principal)
    return Response(status=204)


@bp.post("/internal/v1/notifications")
@require_service_token
def create_notification():
    service._require_perm(g.principal, "notifications:write")  # CORE: @RequirePermissions('notifications:write')
    return _json(service.create_notification(_body(NotificationCreateRequest)), 201)


# ── eventos ─────────────────────────────────────────────────────────────────────────────
@bp.post("/internal/v1/events")
@require_service_token
def publish_event():
    return jsonify(service.record_event(_body(EventEnvelope), g.principal)), 202


@bp.get("/internal/v1/events")
@require_service_token
def search_events():
    limit = min(int(request.args.get("limit", "50")), 200)
    return jsonify({"items": service.list_events(request.args.get("eventType"), limit)})
