"""Lógica de negocio del simulador de CORE.

Copia el contrato público de CORE (https://core-api-production-e458.up.railway.app/docs): pasar al CORE real
es cambiar la URL base. NO es un proveedor de identidad de producción.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from flask import current_app
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash

from .auth import Principal
from .auth import decode as _decode
from .auth import sign as _sign
from .clock import now_utc
from .db import db
from .errors import (
    BadRequest,
    Conflict,
    Forbidden,
    NotFound,
    Unauthorized,
    Unprocessable,
)
from .models import EventLog, Notification, Session, User, WalletTx
from .schemas import (
    CoreUser,
    DebitRequest,
    EventEnvelope,
    LoginResponse,
    NotificationCreateRequest,
    NotificationDto,
    NotificationPage,
    ReversalRequest,
    ServiceTokenResponse,
    TopUpRequest,
    UnreadCount,
    WalletDto,
    WalletTxDto,
    WalletTxPage,
)

# Permisos de los tokens de servicio, como el seed de CORE real (prisma/seed.ts): teacher NO tiene
# notifications:write (su aviso de nota sale del evento del catálogo).
DEFAULT_SERVICE_PERMISSIONS = ("notifications:write", "events:publish", "wallet:debit", "wallet:credit")
SERVICE_PERMISSIONS = {"teacher": ("events:publish", "backoffice:people:read")}

# Catálogo de eventos de CORE (contracts/events/catalog.json) para los tipos teacher.*: campos obligatorios.
TEACHER_EVENT_CATALOG = {
    "teacher.exam-result.published.v1": ("studentId", "subjectId", "grade", "result", "publishedAt"),
    "teacher.attendance.recorded.v1": ("studentId", "classDate", "present"),
}


def _cfg():
    return current_app.extensions["settings"]


def _iso(d: datetime | None) -> str | None:
    return d.astimezone(UTC).isoformat().replace("+00:00", "Z") if d else None


def _money(v: Decimal) -> str:
    return f"{v.quantize(Decimal('0.01'))}"


# ── tokens ──────────────────────────────────────────────────────────────────────────────
def _core_user(u: User) -> CoreUser:
    return CoreUser(
        id=u.id,
        email=u.email,
        careerIds=list(u.career_ids or []),
        roles=list(u.roles or []),
        permissions=list(u.permissions or []),
        status=u.status,  # type: ignore[arg-type]
    )


def _access_token(u: User) -> str:
    return _sign(
        {
            "sub": u.id,
            "kind": "user",
            "email": u.email,
            "name": f"{u.first_name} {u.last_name}",
            "roles": list(u.roles or []),
            "permissions": list(u.permissions or []),
            "careerIds": list(u.career_ids or []),
            "status": u.status,
            "typ": "access",
        },
        _cfg().access_token_ttl,
    )


def _new_session(u: User) -> str:
    jti = str(uuid.uuid4())
    ttl = _cfg().refresh_token_ttl
    db.session.add(Session(jti=jti, user_id=u.id, expires_at=now_utc() + timedelta(seconds=ttl)))
    return _sign({"sub": u.id, "typ": "refresh", "sid": jti}, ttl)


def login(email: str, password: str) -> tuple[LoginResponse, str]:
    u = db.session.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
    if u is None or not check_password_hash(u.password_hash, password):
        raise Unauthorized("Email o contraseña incorrectos.", code="AUTH_INVALID_CREDENTIALS")
    if u.status != "ACTIVE":
        raise Forbidden("La cuenta no está activa.", code="AUTH_ACCOUNT_NOT_ACTIVE", accountStatus=u.status)
    refresh = _new_session(u)
    db.session.commit()
    cfg = _cfg()
    return LoginResponse(
        accessToken=_access_token(u), expiresIn=cfg.access_token_ttl, user=_core_user(u)
    ), refresh


def refresh(refresh_token: str | None) -> tuple[LoginResponse, str]:
    if not refresh_token:
        raise Unauthorized("Falta la sesión.", code="AUTH_REFRESH_INVALID")
    claims = _decode(refresh_token)
    if claims.get("typ") != "refresh":
        raise Unauthorized("Sesión inválida.", code="AUTH_REFRESH_INVALID")
    s = db.session.get(Session, claims.get("sid"), with_for_update=True)
    if s is None or s.revoked_at is not None or s.expires_at <= now_utc():
        raise Unauthorized("La sesión fue cerrada o venció.", code="AUTH_REFRESH_INVALID")
    u = db.session.get(User, s.user_id)
    if u is None or u.status != "ACTIVE":
        raise Unauthorized("La cuenta no está activa.", code="AUTH_REFRESH_INVALID")
    s.revoked_at = now_utc()  # rotation: each refresh token works once
    new_refresh = _new_session(u)
    db.session.commit()
    cfg = _cfg()
    return LoginResponse(
        accessToken=_access_token(u), expiresIn=cfg.access_token_ttl, user=_core_user(u)
    ), new_refresh


def logout(refresh_token: str | None) -> None:
    if not refresh_token:
        return
    try:
        claims = _decode(refresh_token)
    except Unauthorized:
        return
    db.session.execute(
        update(Session)
        .where(Session.jti == claims.get("sid"), Session.revoked_at.is_(None))
        .values(revoked_at=now_utc())
    )
    db.session.commit()


def me(principal: Principal) -> CoreUser:
    u = db.session.get(User, principal.user_id)
    if u is None:
        raise Unauthorized("Usuario inexistente.", code="AUTH_TOKEN_INVALID")
    return _core_user(u)


def service_token(client_id: str, client_secret: str) -> ServiceTokenResponse:
    allowed = dict(p.split(":", 1) for p in _cfg().service_clients if ":" in p)
    expected = allowed.get(client_id)
    if expected is None or not hmac.compare_digest(expected.encode(), client_secret.encode()):
        raise Unauthorized("Credenciales de servicio inválidas.", code="AUTH_INVALID_CLIENT")
    module = client_id.removesuffix("-service")
    ttl = _cfg().access_token_ttl
    # Igual que CORE real: sub=service:<módulo>, claim `service`, sin `kind`, y permisos por módulo.
    token = _sign(
        {
            "sub": f"service:{module}",
            "service": module,
            "roles": [],
            "permissions": list(SERVICE_PERMISSIONS.get(module, DEFAULT_SERVICE_PERMISSIONS)),
            "typ": "access",
        },
        ttl,
    )
    return ServiceTokenResponse(accessToken=token, expiresIn=ttl)


# ── wallet ──────────────────────────────────────────────────────────────────────────────
def _require_perm(principal: Principal, perm: str) -> None:
    if perm not in principal.permissions:
        raise Forbidden(f"Falta el permiso {perm}.", code="AUTH_FORBIDDEN")


def _balance(user_id: str) -> tuple[Decimal, datetime | None]:
    last = db.session.scalar(
        select(WalletTx)
        .where(WalletTx.user_id == user_id, WalletTx.status == "POSTED")
        .order_by(WalletTx.created_at.desc(), WalletTx.id.desc())
        .limit(1)
    )
    return (last.balance_after, last.created_at) if last else (Decimal("0.00"), None)


def _tx_dto(t: WalletTx) -> WalletTxDto:
    return WalletTxDto(
        transactionId=t.id,
        status=t.status,  # type: ignore[arg-type]
        type=t.type,  # type: ignore[arg-type]
        concept=t.concept,
        amount=_money(t.amount),
        currency=t.currency,
        balanceAfter=_money(t.balance_after),
        externalReference=t.external_reference,
        createdAt=_iso(t.created_at) or "",
    )


def _wallet_user(principal: Principal) -> User:
    u = db.session.get(User, principal.user_id)
    if u is None:
        raise NotFound("El usuario no tiene billetera.", code="WALLET_NOT_FOUND")
    return u


def wallet(principal: Principal) -> WalletDto:
    _require_perm(principal, "wallet:read:self")
    u = _wallet_user(principal)
    bal, updated = _balance(u.id)
    return WalletDto(
        walletId=str(uuid.uuid5(uuid.NAMESPACE_URL, f"wallet/{u.id}")),
        userId=u.id,
        balance=_money(bal),
        currency="ARS",
        updatedAt=_iso(updated or u.created_at) or "",
    )


def transactions(principal: Principal, limit: int) -> WalletTxPage:
    _require_perm(principal, "wallet:read:self")
    u = _wallet_user(principal)
    rows = db.session.scalars(
        select(WalletTx)
        .where(WalletTx.user_id == u.id)
        .order_by(WalletTx.created_at.desc(), WalletTx.id.desc())
        .limit(limit)
    ).all()
    return WalletTxPage(items=[_tx_dto(t) for t in rows], nextCursor=None)


def post_tx(
    user_id: str,
    *,
    type_: str,
    concept: str,
    amount: Decimal,
    source_module: str,
    external_reference: str,
    idempotency_key: str | None = None,
    request_hash: str | None = None,
    status: str = "POSTED",
) -> WalletTx:
    """Append a movement. Serialised per user with a row lock on the user (no lost updates)."""
    db.session.execute(select(User.id).where(User.id == user_id).with_for_update())
    bal, _ = _balance(user_id)
    delta = amount if type_ == "CREDIT" else -amount
    new_bal = bal + delta if status == "POSTED" else bal
    if new_bal < 0:
        raise Unprocessable("Saldo insuficiente.", code="WALLET_INSUFFICIENT_FUNDS")
    t = WalletTx(
        id=str(uuid.uuid4()),
        user_id=user_id,
        status=status,
        type=type_,
        concept=concept,
        amount=amount,
        currency="ARS",
        balance_after=new_bal,
        source_module=source_module,
        external_reference=external_reference,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        created_at=now_utc(),
    )
    db.session.add(t)
    return t


def top_up(principal: Principal, body: TopUpRequest, idempotency_key: str | None) -> tuple[WalletTxDto, int]:
    _require_perm(principal, "wallet:credit:self")
    try:
        key = str(uuid.UUID(idempotency_key or ""))
    except ValueError:
        raise BadRequest("Falta el header Idempotency-Key (UUID).", code="IDEMPOTENCY_KEY_REQUIRED") from None
    amount = Decimal(body.amount)
    if amount <= 0 or amount > Decimal("1000000"):
        raise BadRequest("El monto debe ser mayor a 0 y menor a 1.000.000.", code="WALLET_INVALID_AMOUNT")
    u = _wallet_user(principal)
    req_hash = hashlib.sha256(json.dumps(body.model_dump(), sort_keys=True).encode()).hexdigest()
    prev = db.session.scalar(
        select(WalletTx).where(WalletTx.user_id == u.id, WalletTx.idempotency_key == key)
    )
    if prev is not None:
        if prev.request_hash != req_hash:
            raise Conflict("La Idempotency-Key ya se usó con otro contenido.", code="IDEMPOTENCY_CONFLICT")
        return _tx_dto(prev), 201
    if body.paymentMethodToken == "mock-rejected":
        raise Unprocessable("El medio de pago rechazó la carga.", code="WALLET_TOPUP_REJECTED")
    status = "PENDING" if body.paymentMethodToken == "mock-pending" else "POSTED"
    t = post_tx(
        u.id,
        type_="CREDIT",
        concept="TOP_UP",
        amount=amount,
        source_module="core",
        external_reference=f"top-up/{key}",
        idempotency_key=key,
        request_hash=req_hash,
        status=status,
    )
    try:
        db.session.commit()
    except IntegrityError:  # concurrent replay of the same key
        db.session.rollback()
        raise Conflict("La Idempotency-Key ya se usó.", code="IDEMPOTENCY_CONFLICT") from None
    return _tx_dto(t), 201


# ── notifications ───────────────────────────────────────────────────────────────────────
def _notif_dto(n: Notification) -> NotificationDto:
    return NotificationDto(
        id=n.id,
        userId=n.user_id,
        type=n.type,
        title=n.title,
        message=n.message,
        actionUrl=n.action_url,
        sourceModule=n.source_module,
        sourceReference=n.source_reference,
        readAt=_iso(n.read_at),
        expiresAt=_iso(n.expires_at),
        createdAt=_iso(n.created_at) or "",
    )


def list_notifications(principal: Principal, read: bool | None, limit: int) -> NotificationPage:
    stmt = select(Notification).where(Notification.user_id == principal.user_id)
    if read is not None:
        stmt = stmt.where(Notification.read.is_(read))
    rows = db.session.scalars(
        stmt.order_by(Notification.created_at.desc(), Notification.id).limit(limit)
    ).all()
    return NotificationPage(items=[_notif_dto(n) for n in rows], nextCursor=None)


def unread_count(principal: Principal) -> UnreadCount:
    n = db.session.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == principal.user_id, Notification.read.is_(False))
    )
    return UnreadCount(count=int(n or 0))


def mark(principal: Principal, notification_id: str, read: bool) -> NotificationDto:
    n = db.session.get(Notification, notification_id)
    if n is None or n.user_id != principal.user_id:
        raise NotFound("La notificación no existe.", code="NOTIFICATION_NOT_FOUND")
    n.read, n.read_at = read, (now_utc() if read else None)
    db.session.commit()
    return _notif_dto(n)


def read_all(principal: Principal) -> None:
    db.session.execute(
        update(Notification)
        .where(Notification.user_id == principal.user_id, Notification.read.is_(False))
        .values(read=True, read_at=now_utc())
    )
    db.session.commit()


def create_notification(body: NotificationCreateRequest) -> NotificationDto:
    """POST /internal/v1/notifications. La tupla (user, type, sourceModule, sourceReference) es única.

    Después del commit se empuja `notification.created` por Socket.IO al usuario destino (tiempo real).
    """
    if db.session.get(User, body.userId) is None:
        raise NotFound("La identidad destino no existe.", code="IDENTITY_NOT_FOUND")
    dup = db.session.scalar(
        select(Notification).where(
            Notification.user_id == body.userId,
            Notification.type == body.type,
            Notification.source_module == body.sourceModule,
            Notification.source_reference == body.sourceReference,
        )
    )
    if dup is not None:
        raise Conflict("La notificación ya existe.", code="NOTIFICATION_ALREADY_EXISTS")
    n = Notification(
        id=str(uuid.uuid4()),
        user_id=body.userId,
        type=body.type,
        title=body.title,
        message=body.message,
        action_url=body.actionUrl,
        source_module=body.sourceModule,
        source_reference=body.sourceReference,
        expires_at=datetime.fromisoformat(body.expiresAt.replace("Z", "+00:00")) if body.expiresAt else None,
        created_at=now_utc(),
    )
    db.session.add(n)
    db.session.commit()
    dto = _notif_dto(n)
    from . import (
        realtime,  # import tardío: realtime importa este módulo para validar tokens
    )

    realtime.push_notification(dto)
    return dto


# ── wallet interno (módulos de cobro: Tienda, Comedor, Eventos, Biblioteca) ────────────────────
def _internal_tx(
    user_id: str, type_: str, body: DebitRequest, idempotency_key: str | None, *, principal: Principal
) -> tuple[WalletTxDto, int]:
    if db.session.get(User, user_id) is None:
        raise NotFound("El usuario no tiene billetera.", code="WALLET_NOT_FOUND")
    try:
        key = str(uuid.UUID(idempotency_key or ""))
    except ValueError:
        raise BadRequest("Falta el header Idempotency-Key (UUID).", code="IDEMPOTENCY_KEY_REQUIRED") from None
    amount = Decimal(body.amount)
    if amount <= 0:
        raise BadRequest("El monto debe ser mayor a 0.", code="WALLET_INVALID_AMOUNT")
    req_hash = hashlib.sha256(json.dumps(body.model_dump(), sort_keys=True).encode()).hexdigest()
    prev = db.session.scalar(
        select(WalletTx).where(WalletTx.user_id == user_id, WalletTx.idempotency_key == key)
    )
    if prev is not None:
        if prev.request_hash != req_hash:
            raise Conflict("La Idempotency-Key ya se usó con otro contenido.", code="IDEMPOTENCY_CONFLICT")
        return _tx_dto(prev), 201
    t = post_tx(
        user_id,
        type_=type_,
        concept=body.concept,
        amount=amount,
        source_module=body.sourceModule or (principal.service or "unknown"),
        external_reference=body.externalReference,
        idempotency_key=key,
        request_hash=req_hash,
    )
    db.session.commit()
    return _tx_dto(t), 201


def debit(user_id: str, body: DebitRequest, idempotency_key: str | None, principal: Principal):
    """POST /internal/v1/wallets/{userId}/debits: cobro con saldo institucional (único medio de pago de compras)."""
    return _internal_tx(user_id, "DEBIT", body, idempotency_key, principal=principal)


def credit(user_id: str, body: DebitRequest, idempotency_key: str | None, principal: Principal):
    """POST /internal/v1/wallets/{userId}/credits (acreditaciones de Backoffice: sueldos, becas)."""
    return _internal_tx(user_id, "CREDIT", body, idempotency_key, principal=principal)


def reverse(tx_id: str, body: ReversalRequest, idempotency_key: str | None) -> tuple[WalletTxDto, int]:
    """POST /internal/v1/wallet-transactions/{id}/reversals: devuelve el total del movimiento original."""
    try:
        key = str(uuid.UUID(idempotency_key or ""))
    except ValueError:
        raise BadRequest("Falta el header Idempotency-Key (UUID).", code="IDEMPOTENCY_KEY_REQUIRED") from None
    orig = db.session.get(WalletTx, tx_id)
    if orig is None or orig.status != "POSTED" or orig.type == "REVERSAL":
        raise NotFound(
            "El movimiento a revertir no existe o ya no es revertible.", code="WALLET_TX_NOT_FOUND"
        )
    prev = db.session.scalar(
        select(WalletTx).where(WalletTx.user_id == orig.user_id, WalletTx.idempotency_key == key)
    )
    if prev is not None:
        return _tx_dto(prev), 201
    amount = Decimal(body.amount) if body.amount else orig.amount
    if amount > orig.amount:
        raise BadRequest("El monto a revertir supera el original.", code="WALLET_INVALID_AMOUNT")
    # Un débito se revierte con crédito (y al revés); el movimiento original queda marcado como REVERSED.
    t = post_tx(
        orig.user_id,
        type_="CREDIT" if orig.type == "DEBIT" else "DEBIT",
        concept="REFUND",
        amount=amount,
        source_module=orig.source_module,
        external_reference=f"reversal/{orig.id}",
        idempotency_key=key,
        request_hash=hashlib.sha256(f"{orig.id}:{amount}".encode()).hexdigest(),
    )
    t.type = "REVERSAL"
    t.original_tx_id = orig.id
    orig.status = "REVERSED"
    db.session.commit()
    return _tx_dto(t), 201


# ── eventos (POST /internal/v1/events) ────────────────────────────────────────────────────
def record_event(envelope: EventEnvelope, principal: Principal) -> dict[str, str]:
    """Valida el sobre y lo guarda. `source` debe coincidir con el módulo del token de servicio."""
    if principal.service and envelope.source != principal.service:
        raise Forbidden(
            f"El source del evento ({envelope.source}) no coincide con el módulo del token ({principal.service}).",
            code="EVENT_SOURCE_MISMATCH",
        )
    try:
        uuid.UUID(envelope.eventId)
    except ValueError:
        raise BadRequest("eventId debe ser un UUID.", code="EVENT_INVALID") from None
    if envelope.source == "teacher":
        required = TEACHER_EVENT_CATALOG.get(envelope.eventType)
        missing = [f for f in required or () if f not in envelope.data]
        if required is None or missing:
            raise BadRequest(
                f"Evento fuera del catálogo o con campos faltantes: {envelope.eventType} {missing}",
                code="EVENT_SCHEMA_INVALID",
            )
    if db.session.get(EventLog, envelope.eventId) is None:
        db.session.add(
            EventLog(
                event_id=envelope.eventId,
                event_type=envelope.eventType,
                source=envelope.source,
                envelope=envelope.model_dump(),
                received_at=now_utc(),
            )
        )
        db.session.commit()
        _notification_from_event(envelope)
    return {"eventId": envelope.eventId, "status": "ACCEPTED"}


def _notification_from_event(envelope: EventEnvelope) -> None:
    """Como el broker de CORE: el resultado de examen publicado se convierte en aviso al alumno (Socket.IO)."""
    if envelope.eventType != "teacher.exam-result.published.v1":
        return
    d = envelope.data
    try:
        create_notification(
            NotificationCreateRequest(
                userId=str(d["studentId"]),
                type="EXAM_RESULT_PUBLISHED",
                title="Nueva calificación publicada",
                message=f"Se publicó tu nota: {d['grade']} ({d['result']}).",
                actionUrl=f"/student/subjects/{d['subjectId']}/results/{d.get('examId', '')}".rstrip("/"),
                sourceModule="teacher",
                sourceReference=envelope.eventId,
            )
        )
    except (NotFound, Conflict):  # alumno desconocido para este CORE simulado, o aviso ya creado
        pass


def list_events(event_type: str | None, limit: int) -> list[dict]:
    stmt = select(EventLog).order_by(EventLog.received_at.desc())
    if event_type:
        stmt = stmt.where(EventLog.event_type == event_type)
    return [e.envelope for e in db.session.scalars(stmt.limit(limit)).all()]
