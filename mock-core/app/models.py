"""Tablas del mock-core (usuarios, sesiones, billetera, notificaciones, eventos recibidos).

Usa tipos genéricos (JSON, DateTime con zona forzada) para poder correr los tests con SQLite y producción en Postgres.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Numeric,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import db


class UTCDateTime(TypeDecorator):
    """DateTime(timezone=True) que siempre devuelve datetimes con zona UTC (SQLite los devuelve sin zona)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class SigningKey(db.Model):
    __tablename__ = "core_signing_key"

    kid: Mapped[str] = mapped_column(String(64), primary_key=True)
    private_pem: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, server_default=func.now())


class User(db.Model):
    __tablename__ = "core_user"
    __table_args__ = (
        CheckConstraint("status in ('INVITED','ACTIVE','SUSPENDED','DISABLED')", name="core_user_status_ck"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # UUID de Backoffice = sub del JWT
    email: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    first_name: Mapped[str] = mapped_column(String(80), nullable=False)
    last_name: Mapped[str] = mapped_column(String(80), nullable=False)
    roles: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    permissions: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    career_ids: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(15), nullable=False, server_default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, server_default=func.now())


class Session(db.Model):
    """Una fila por refresh token (rota en cada /auth/refresh y se revoca en logout)."""

    __tablename__ = "core_session"

    jti: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, server_default=func.now())


class WalletTx(db.Model):
    __tablename__ = "core_wallet_tx"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="core_wallet_tx_idem_uk"),
        CheckConstraint("type in ('CREDIT','DEBIT','REVERSAL')", name="core_wallet_tx_type_ck"),
        Index("core_wallet_tx_user_idx", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    type: Mapped[str] = mapped_column(String(10), nullable=False)
    concept: Mapped[str] = mapped_column(String(30), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="ARS")
    balance_after: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    source_module: Mapped[str] = mapped_column(String(30), nullable=False)
    external_reference: Mapped[str] = mapped_column(String(150), nullable=False)
    original_tx_id: Mapped[str | None] = mapped_column(String(36))
    idempotency_key: Mapped[str | None] = mapped_column(String(64))
    request_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, server_default=func.now())


class Notification(db.Model):
    __tablename__ = "core_notification"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "type", "source_module", "source_reference", name="core_notification_source_uk"
        ),
        Index("core_notification_user_idx", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    type: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    action_url: Mapped[str | None] = mapped_column(String(300))
    source_module: Mapped[str] = mapped_column(String(30), nullable=False)
    source_reference: Mapped[str] = mapped_column(String(200), nullable=False)
    read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, server_default=func.now())


class EventLog(db.Model):
    """Bitácora de POST /internal/v1/events: permite ver qué publica cada módulo (GET /internal/v1/events)."""

    __tablename__ = "core_event_log"

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    envelope: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, server_default=func.now())
