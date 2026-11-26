"""Nota purgable de la no entrega, fuera del historial inmutable (CU-14, RN-18).

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("parada", sa.Column("nota_no_entrega", sa.String(1000), nullable=True))


def downgrade() -> None:
    op.drop_column("parada", "nota_no_entrega")
