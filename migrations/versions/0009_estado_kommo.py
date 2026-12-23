"""Estado de sincronización con Kommo por parada."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("parada", sa.Column("kommo_lead_id", sa.Integer(), nullable=True))
    op.add_column("parada", sa.Column("kommo_identidad", sa.String(64), nullable=True))
    op.add_column("parada", sa.Column("kommo_huella_verificada", sa.String(64), nullable=True))
    op.add_column("parada", sa.Column("kommo_verificado_en", sa.DateTime(timezone=True)))
    op.add_column(
        "parada",
        sa.Column("kommo_no_sincronizado", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("parada", "kommo_no_sincronizado")
    op.drop_column("parada", "kommo_verificado_en")
    op.drop_column("parada", "kommo_huella_verificada")
    op.drop_column("parada", "kommo_identidad")
    op.drop_column("parada", "kommo_lead_id")
