"""Registro del aviso de "salió" enviado al cliente (HU-13; CU-07, RF-23).

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "parada", sa.Column("aviso_enviado_en", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "parada",
        sa.Column(
            "aviso_enviado_por",
            sa.Integer,
            sa.ForeignKey("usuario.id", ondelete="SET NULL", name="fk_parada_aviso_usuario"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_constraint("fk_parada_aviso_usuario", "parada", type_="foreignkey")
    op.drop_column("parada", "aviso_enviado_por")
    op.drop_column("parada", "aviso_enviado_en")
