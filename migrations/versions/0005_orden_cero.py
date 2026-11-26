"""La parada puede tener orden 0: un viaje previo antes de salir con la ruta (HU-02b).

La hoja real del 24/11/2026 tiene una entrega con Orden 0 que el chofer lleva antes de cargar
el resto. Antes la base exigía orden >= 1.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("orden_positivo", "parada", type_="check")
    op.create_check_constraint("orden_no_negativo", "parada", "orden >= 0")


def downgrade() -> None:
    op.drop_constraint("orden_no_negativo", "parada", type_="check")
    op.create_check_constraint("orden_positivo", "parada", "orden >= 1")
