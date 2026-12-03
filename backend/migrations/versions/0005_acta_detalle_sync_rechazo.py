"""acta_detalle.sync_rechazo: alumnos que Gestión Académica rechazó por regla de negocio

Guarda el `code` con el que G9 rechazó el resultado del alumno (p. ej. BUSINESS_RULE_VIOLATION).
El resync manual (`POST /actas/{id}/sync`) saltea esas filas: volver a mandar el mismo body da el mismo 400.
Aditiva y sin backfill: NULL = no rechazado.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("alter table acta_detalle add column sync_rechazo varchar(60) null")


def downgrade() -> None:
    op.execute("alter table acta_detalle drop column sync_rechazo")
