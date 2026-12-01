"""drop the in-process CORE simulator tables (now the external `mock-core` service)

El simulador de CORE salió del teacher-service: corre como servicio aparte con su propia base/schema.
Estas tablas ya no las lee ni las escribe nadie.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
drop table if exists mock_core_notification;
drop table if exists mock_core_wallet_tx;
drop table if exists mock_core_session;
drop table if exists mock_core_user;
drop table if exists mock_core_signing_key;
"""
    )


def downgrade() -> None:
    # Las tablas eran datos de demo del simulador; no se recrean (viven en el servicio mock-core).
    pass
