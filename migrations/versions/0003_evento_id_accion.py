"""Clave de idempotencia de las acciones del repartidor (CU-17, TT-10).

`evento.id_accion` es el UUID que genera el celular por cada acción. Es único: si el celular
reenvía una acción cuya respuesta se perdió, el servidor la reconoce y no duplica el evento.
Es NULL en los eventos que no vienen de una acción del celular (importación, automáticos).

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("evento", sa.Column("id_accion", sa.Uuid(), nullable=True))
    op.create_unique_constraint("uq_evento_id_accion", "evento", ["id_accion"])


def downgrade() -> None:
    op.drop_constraint("uq_evento_id_accion", "evento", type_="unique")
    op.drop_column("evento", "id_accion")
