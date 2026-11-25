"""Sesiones del panel (HU-01): una fila por sesión abierta, con el hash del token.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sesion_panel",
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=False),
        sa.Column("csrf", sa.String(64), nullable=False),
        sa.Column("creada_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("vence_en", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("token_hash", name="pk_sesion_panel"),
        sa.ForeignKeyConstraint(
            ["usuario_id"],
            ["usuario.id"],
            name="fk_sesion_panel_usuario_id_usuario",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_sesion_panel_usuario_id", "sesion_panel", ["usuario_id"])


def downgrade() -> None:
    op.drop_index("ix_sesion_panel_usuario_id", table_name="sesion_panel")
    op.drop_table("sesion_panel")
