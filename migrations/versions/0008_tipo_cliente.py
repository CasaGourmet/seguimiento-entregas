"""Tipo de cliente de la parada (columna "Tipo" de la hoja de ruta: P, C, M, R).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "parada",
        sa.Column(
            "tipo_cliente",
            sa.Enum(
                "P",
                "C",
                "M",
                "R",
                name="tipo_cliente",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("parada", "tipo_cliente")
