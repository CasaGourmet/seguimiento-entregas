"""Modelo de dominio (SRS §16): usuario, importacion, ruta, pedido, parada, evento, link_acceso.

Incluye el trigger que vuelve inmutable a `evento` (§10.3): rechaza UPDATE, DELETE y TRUNCATE.
Los enums son texto con CHECK (no tipos nativos) para que agregar un valor sea una migración
simple. Los valores están copiados a propósito: una migración no debe cambiar si cambia el código.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ESTADOS_PARADA = (
    "PROGRAMADA",
    "EN_CAMINO",
    "LLEGANDO",
    "ENTREGADA",
    "NO_ENTREGADA",
    "QUITADA",
)


def _enum(nombre: str, *valores: str) -> sa.Enum:
    return sa.Enum(*valores, name=nombre, native_enum=False, create_constraint=True, length=20)


def _fecha_hora(nombre: str, **kw: object) -> sa.Column:
    return sa.Column(nombre, sa.DateTime(timezone=True), **kw)


def upgrade() -> None:
    op.create_table(
        "usuario",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(60), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("activo", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("intentos_fallidos", sa.Integer(), nullable=False, server_default=sa.text("0")),
        _fecha_hora("bloqueado_hasta", nullable=True),
        _fecha_hora("creado_en", nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "uq_usuario_username_minusculas", "usuario", [sa.text("lower(username)")], unique=True
    )

    op.create_table(
        "importacion",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "usuario_id",
            sa.Integer(),
            sa.ForeignKey("usuario.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("nombre_archivo", sa.String(255), nullable=True),
        _fecha_hora("realizada_en", nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "ruta",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("fecha", sa.Date(), nullable=False),
        sa.Column("repartidor", sa.String(120), nullable=False),
        sa.Column("repartidor_normalizado", sa.String(120), nullable=False),
        sa.Column("hora_salida", sa.Time(), nullable=True),
        sa.Column("lugar_salida", sa.String(120), nullable=True),
        sa.Column("entregas_declaradas", sa.Integer(), nullable=True),
        sa.Column(
            "estado",
            _enum("estado_ruta", "PROGRAMADA", "EN_CAMINO", "CERRADA"),
            nullable=False,
            server_default="PROGRAMADA",
        ),
        sa.Column(
            "importacion_id",
            sa.Integer(),
            sa.ForeignKey("importacion.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        _fecha_hora("creada_en", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("fecha", "repartidor_normalizado", name="uq_ruta_fecha_repartidor"),
    )

    op.create_table(
        "pedido",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("comprobante", sa.String(30), nullable=False),
        # <<purgable>> (RN-18)
        sa.Column("nombre", sa.String(200), nullable=True),
        sa.Column("telefono", sa.String(40), nullable=True),
        sa.Column(
            "resolucion",
            _enum("resolucion_pedido", "NINGUNA", "A_REPROGRAMAR", "DEVUELTO"),
            nullable=False,
            server_default="NINGUNA",
        ),
        _fecha_hora("creado_en", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("comprobante", name="uq_pedido_comprobante"),
    )

    op.create_table(
        "parada",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "ruta_id", sa.Integer(), sa.ForeignKey("ruta.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "pedido_id",
            sa.Integer(),
            sa.ForeignKey("pedido.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("orden", sa.Integer(), nullable=False),
        sa.Column("hora_aprox", sa.Time(), nullable=True),
        # <<purgable>> (RN-18)
        sa.Column("direccion", sa.String(300), nullable=True),
        sa.Column("localidad", sa.String(120), nullable=True),
        sa.Column("comentario", sa.String(1000), nullable=True),
        sa.Column(
            "forma_pago",
            _enum("forma_pago", "EFECTIVO", "TRANSFERENCIA", "ABONADO", "SIN_DATO"),
            nullable=False,
            server_default="SIN_DATO",
        ),
        sa.Column(
            "cobro",
            _enum("cobro", "SI", "NO", "SIN_DATO", "NO_APLICA"),
            nullable=False,
            server_default="NO_APLICA",
        ),
        sa.Column("reprogramado", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("aviso_activo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "estado",
            _enum("estado_parada", *ESTADOS_PARADA),
            nullable=False,
            server_default="PROGRAMADA",
        ),
        sa.UniqueConstraint("ruta_id", "orden", name="uq_parada_ruta_orden"),
        sa.UniqueConstraint("ruta_id", "pedido_id", name="uq_parada_ruta_pedido"),
        sa.CheckConstraint("orden >= 1", name="orden_positivo"),
    )
    op.create_index("ix_parada_pedido_id", "parada", ["pedido_id"])

    op.create_table(
        "evento",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "parada_id",
            sa.Integer(),
            sa.ForeignKey("parada.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("estado_anterior", _enum("estado_anterior", *ESTADOS_PARADA), nullable=True),
        sa.Column("estado_nuevo", _enum("estado_nuevo", *ESTADOS_PARADA), nullable=False),
        sa.Column(
            "motivo",
            _enum("motivo", "NO_HABIA_NADIE", "DIRECCION_INCORRECTA", "RECHAZO", "OTRO"),
            nullable=True,
        ),
        sa.Column(
            "origen",
            _enum("origen", "IMPORTACION", "PANEL", "REPARTIDOR", "AUTOMATICO"),
            nullable=False,
        ),
        sa.Column(
            "usuario_id",
            sa.Integer(),
            sa.ForeignKey("usuario.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        _fecha_hora("ocurrido_en", nullable=True),
        _fecha_hora("recibido_en", nullable=False, server_default=sa.func.now()),
        sa.Column(
            "datos",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.CheckConstraint(
            "estado_nuevo <> 'NO_ENTREGADA' OR motivo IS NOT NULL", name="motivo_si_no_entregada"
        ),
    )
    op.create_index("ix_evento_parada_id", "evento", ["parada_id"])

    op.create_table(
        "link_acceso",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tipo", _enum("tipo_link", "REPARTIDOR", "SEGUIMIENTO"), nullable=False),
        sa.Column("token", sa.String(64), nullable=False),
        sa.Column(
            "ruta_id", sa.Integer(), sa.ForeignKey("ruta.id", ondelete="RESTRICT"), nullable=True
        ),
        sa.Column(
            "parada_id",
            sa.Integer(),
            sa.ForeignKey("parada.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        _fecha_hora("creado_en", nullable=False, server_default=sa.func.now()),
        _fecha_hora("vence_en", nullable=True),
        _fecha_hora("revocado_en", nullable=True),
        sa.UniqueConstraint("token", name="uq_link_acceso_token"),
        sa.CheckConstraint("length(token) >= 22", name="token_128_bits"),
        sa.CheckConstraint(
            "(tipo = 'REPARTIDOR' AND ruta_id IS NOT NULL AND parada_id IS NULL)"
            " OR (tipo = 'SEGUIMIENTO' AND parada_id IS NOT NULL AND ruta_id IS NULL)",
            name="destino_segun_tipo",
        ),
    )
    op.create_index("ix_link_acceso_ruta_id", "link_acceso", ["ruta_id"])
    op.create_index("ix_link_acceso_parada_id", "link_acceso", ["parada_id"])

    # Evento inmutable (§10.3): la base lo rechaza aunque alguien salte la aplicación.
    op.execute(
        """
        CREATE FUNCTION evento_inmutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'evento es inmutable: no se permite % (una correccion es un evento nuevo)', TG_OP
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER evento_sin_update_ni_delete BEFORE UPDATE OR DELETE ON evento "
        "FOR EACH ROW EXECUTE FUNCTION evento_inmutable()"
    )
    op.execute(
        "CREATE TRIGGER evento_sin_truncate BEFORE TRUNCATE ON evento "
        "FOR EACH STATEMENT EXECUTE FUNCTION evento_inmutable()"
    )


def downgrade() -> None:
    # Bajar la migración sí puede borrar eventos: es deshacer el esquema, no una operación de la app.
    op.execute("DROP TRIGGER IF EXISTS evento_sin_truncate ON evento")
    op.execute("DROP TRIGGER IF EXISTS evento_sin_update_ni_delete ON evento")
    op.execute("DROP FUNCTION IF EXISTS evento_inmutable()")
    for tabla in ("link_acceso", "evento", "parada", "pedido", "ruta", "importacion", "usuario"):
        op.drop_table(tabla)
