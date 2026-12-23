"""Tablas del modelo de dominio (SRS §16), con SQLAlchemy.

Decisiones que hace cumplir la base misma (no solo la aplicación):
  * Pedido único por comprobante, Ruta única por fecha + repartidor normalizado (RN-07).
  * Todas las fechas y horas son `timestamptz` guardadas en UTC (RN-19).
  * Los campos personales llevan `info={"purgable": True}` y aceptan NULL (RN-18, RNF-22);
    la lista oficial está en `dominio.entidades.CAMPOS_PURGABLES` y una prueba las cruza.
  * Evento es inmutable: la migración instala un trigger que rechaza UPDATE, DELETE y
    TRUNCATE, y el ORM rechaza cambiar o borrar uno (§10.3).
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time
from enum import Enum as PyEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Time,
    UniqueConstraint,
    Uuid,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates
from sqlalchemy.types import TypeDecorator

from seguimiento.dominio.entidades import (
    Cobro,
    EstadoParada,
    EstadoRuta,
    FormaPago,
    MotivoNoEntrega,
    OrigenEvento,
    ResolucionPedido,
    TipoLink,
    normalizar_repartidor,
)
from seguimiento.dominio.tiempo import a_utc
from seguimiento.dominio.tipo_cliente import TipoCliente
from seguimiento.infra.db import Base

# Un token de 128 bits en base64url ocupa 22 caracteres (RN-15).
LARGO_MINIMO_TOKEN = 22


class FechaHoraUTC(TypeDecorator[datetime]):
    """`timestamptz` que solo acepta fechas con zona y las guarda y devuelve en UTC (RN-19)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return None if value is None else a_utc(value)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return None if value is None else value.astimezone(UTC)


def _enum(clase: type[PyEnum], nombre: str) -> Enum:
    """Texto con CHECK (no tipo nativo de Postgres): agregar un valor es una migración simple."""
    return Enum(
        clase,
        name=nombre,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda e: [m.value for m in e],
    )


def _ahora() -> Any:
    return func.now()


class Usuario(Base):
    """Cuenta del panel. Todos con los mismos permisos (RF-04)."""

    __tablename__ = "usuario"
    __table_args__ = (
        Index("uq_usuario_username_minusculas", func.lower(text("username")), unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(60))
    password_hash: Mapped[str] = mapped_column(String(255))  # Argon2id o bcrypt (RNF-16)
    activo: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    intentos_fallidos: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    bloqueado_hasta: Mapped[datetime | None] = mapped_column(FechaHoraUTC, nullable=True)
    creado_en: Mapped[datetime] = mapped_column(FechaHoraUTC, server_default=_ahora())


class SesionPanel(Base):
    """Sesión abierta de un usuario del panel (HU-01). Se guarda el hash del token, no el token."""

    __tablename__ = "sesion_panel"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id", ondelete="CASCADE"))
    csrf: Mapped[str] = mapped_column(String(64))
    creada_en: Mapped[datetime] = mapped_column(FechaHoraUTC)
    vence_en: Mapped[datetime] = mapped_column(FechaHoraUTC)

    __table_args__ = (Index("ix_sesion_panel_usuario_id", "usuario_id"),)


class Importacion(Base):
    """Quién subió qué y cuándo. No guarda el archivo (RNF-23)."""

    __tablename__ = "importacion"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id", ondelete="RESTRICT"))
    nombre_archivo: Mapped[str | None] = mapped_column(String(255), nullable=True)
    realizada_en: Mapped[datetime] = mapped_column(FechaHoraUTC, server_default=_ahora())


class Ruta(Base):
    __tablename__ = "ruta"
    __table_args__ = (
        UniqueConstraint("fecha", "repartidor_normalizado", name="uq_ruta_fecha_repartidor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fecha: Mapped[date] = mapped_column(Date)  # día de reparto, no un instante
    repartidor: Mapped[str] = mapped_column(String(120))
    repartidor_normalizado: Mapped[str] = mapped_column(String(120))
    hora_salida: Mapped[time | None] = mapped_column(Time, nullable=True)
    lugar_salida: Mapped[str | None] = mapped_column(String(120), nullable=True)
    entregas_declaradas: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estado: Mapped[EstadoRuta] = mapped_column(
        _enum(EstadoRuta, "estado_ruta"),
        default=EstadoRuta.PROGRAMADA,
        server_default=EstadoRuta.PROGRAMADA.value,
    )
    importacion_id: Mapped[int | None] = mapped_column(
        ForeignKey("importacion.id", ondelete="RESTRICT"), nullable=True
    )
    creada_en: Mapped[datetime] = mapped_column(FechaHoraUTC, server_default=_ahora())

    paradas: Mapped[list[Parada]] = relationship(back_populates="ruta", order_by="Parada.orden")

    @validates("repartidor")
    def _normalizar(self, _clave: str, valor: str) -> str:
        limpio = " ".join(valor.split())
        self.repartidor_normalizado = normalizar_repartidor(limpio)
        return limpio


class Pedido(Base):
    """Identificado por comprobante (RN-07)."""

    __tablename__ = "pedido"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    comprobante: Mapped[str] = mapped_column(String(30), unique=True)
    nombre: Mapped[str | None] = mapped_column(String(200), nullable=True, info={"purgable": True})
    telefono: Mapped[str | None] = mapped_column(String(40), nullable=True, info={"purgable": True})
    resolucion: Mapped[ResolucionPedido] = mapped_column(
        _enum(ResolucionPedido, "resolucion_pedido"),
        default=ResolucionPedido.NINGUNA,
        server_default=ResolucionPedido.NINGUNA.value,
    )
    creado_en: Mapped[datetime] = mapped_column(FechaHoraUTC, server_default=_ahora())

    paradas: Mapped[list[Parada]] = relationship(back_populates="pedido")


class Parada(Base):
    """Una vez que un pedido sale en una ruta. Su estado sale de sus Eventos (§10.3)."""

    __tablename__ = "parada"
    __table_args__ = (
        UniqueConstraint("ruta_id", "orden", name="uq_parada_ruta_orden"),
        UniqueConstraint("ruta_id", "pedido_id", name="uq_parada_ruta_pedido"),
        # 0 = viaje previo antes de salir (hoja real del 24/11); desde la migración 0005.
        CheckConstraint("orden >= 0", name="orden_no_negativo"),
        Index("ix_parada_pedido_id", "pedido_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ruta_id: Mapped[int] = mapped_column(ForeignKey("ruta.id", ondelete="RESTRICT"))
    pedido_id: Mapped[int] = mapped_column(ForeignKey("pedido.id", ondelete="RESTRICT"))
    orden: Mapped[int] = mapped_column(Integer)
    hora_aprox: Mapped[time | None] = mapped_column(Time, nullable=True)
    direccion: Mapped[str | None] = mapped_column(
        String(300), nullable=True, info={"purgable": True}
    )
    localidad: Mapped[str | None] = mapped_column(String(120), nullable=True)
    comentario: Mapped[str | None] = mapped_column(
        String(1000), nullable=True, info={"purgable": True}
    )
    nota_no_entrega: Mapped[str | None] = mapped_column(
        String(1000), nullable=True, info={"purgable": True}
    )
    forma_pago: Mapped[FormaPago] = mapped_column(
        _enum(FormaPago, "forma_pago"),
        default=FormaPago.SIN_DATO,
        server_default=FormaPago.SIN_DATO.value,
    )
    cobro: Mapped[Cobro] = mapped_column(
        _enum(Cobro, "cobro"),
        default=Cobro.NO_APLICA,
        server_default=Cobro.NO_APLICA.value,
    )
    # P, C, M o R de la columna "Tipo" de la hoja; NULL = sin clasificar. El grupo de aviso
    # (automático / manual) se deriva en `dominio.tipo_cliente.grupo_de`, no se guarda.
    tipo_cliente: Mapped[TipoCliente | None] = mapped_column(
        _enum(TipoCliente, "tipo_cliente"), nullable=True
    )
    reprogramado: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    aviso_activo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # Aviso de "salió" (HU-13, CU-07): cuándo y quién tocó "Enviar". NULL = no enviado.
    # El sistema no sabe si el mensaje salió de verdad: "Desmarcar enviado" lo vuelve a NULL.
    aviso_enviado_en: Mapped[datetime | None] = mapped_column(FechaHoraUTC, nullable=True)
    aviso_enviado_por: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="SET NULL", name="fk_parada_aviso_usuario"),
        nullable=True,
    )
    kommo_lead_id: Mapped[int | None] = mapped_column(nullable=True, info={"purgable": True})
    kommo_identidad: Mapped[str | None] = mapped_column(
        String(64), nullable=True, info={"purgable": True}
    )
    kommo_huella_verificada: Mapped[str | None] = mapped_column(
        String(64), nullable=True, info={"purgable": True}
    )
    kommo_verificado_en: Mapped[datetime | None] = mapped_column(
        FechaHoraUTC, nullable=True, info={"purgable": True}
    )
    kommo_no_sincronizado: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    # Copia del `estado_nuevo` del último evento, para consultar rápido. La verdad es el historial.
    estado: Mapped[EstadoParada] = mapped_column(
        _enum(EstadoParada, "estado_parada"),
        default=EstadoParada.PROGRAMADA,
        server_default=EstadoParada.PROGRAMADA.value,
    )

    ruta: Mapped[Ruta] = relationship(back_populates="paradas")
    pedido: Mapped[Pedido] = relationship(back_populates="paradas")
    eventos: Mapped[list[Evento]] = relationship(back_populates="parada", order_by="Evento.id")


class Evento(Base):
    """Cambio de estado de una parada. Inmutable: una corrección es otro evento (§10.3)."""

    __tablename__ = "evento"
    __table_args__ = (
        CheckConstraint(
            "estado_nuevo <> 'NO_ENTREGADA' OR motivo IS NOT NULL",
            name="motivo_si_no_entregada",
        ),
        Index("ix_evento_parada_id", "parada_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    parada_id: Mapped[int] = mapped_column(ForeignKey("parada.id", ondelete="RESTRICT"))
    estado_anterior: Mapped[EstadoParada | None] = mapped_column(
        _enum(EstadoParada, "estado_anterior"), nullable=True
    )
    estado_nuevo: Mapped[EstadoParada] = mapped_column(_enum(EstadoParada, "estado_nuevo"))
    motivo: Mapped[MotivoNoEntrega | None] = mapped_column(
        _enum(MotivoNoEntrega, "motivo"), nullable=True
    )
    origen: Mapped[OrigenEvento] = mapped_column(_enum(OrigenEvento, "origen"))
    usuario_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="RESTRICT"), nullable=True
    )
    # RN-20: hora del celular (si vino) y hora de recepción en el servidor; se guardan las dos.
    ocurrido_en: Mapped[datetime | None] = mapped_column(FechaHoraUTC, nullable=True)
    recibido_en: Mapped[datetime] = mapped_column(FechaHoraUTC, server_default=_ahora())
    # Clave de idempotencia de la acción del celular (CU-17): una acción repetida no duplica.
    id_accion: Mapped[uuid.UUID | None] = mapped_column(Uuid, unique=True, nullable=True)
    # Sin datos personales (§10.3, RN-18).
    datos: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )

    parada: Mapped[Parada] = relationship(back_populates="eventos")


def rechazar_cambio_de_evento(_mapper: Any, _conexion: Any, evento: Evento) -> None:
    raise RuntimeError(f"Un Evento es inmutable: no se modifica ni se borra (id={evento.id})")


event.listen(Evento, "before_update", rechazar_cambio_de_evento)
event.listen(Evento, "before_delete", rechazar_cambio_de_evento)


class LinkAcceso(Base):
    """Acceso sin cuenta: REPARTIDOR a una Ruta, SEGUIMIENTO a una Parada (RN-15)."""

    __tablename__ = "link_acceso"
    __table_args__ = (
        CheckConstraint(f"length(token) >= {LARGO_MINIMO_TOKEN}", name="token_128_bits"),
        CheckConstraint(
            "(tipo = 'REPARTIDOR' AND ruta_id IS NOT NULL AND parada_id IS NULL)"
            " OR (tipo = 'SEGUIMIENTO' AND parada_id IS NOT NULL AND ruta_id IS NULL)",
            name="destino_segun_tipo",
        ),
        Index("ix_link_acceso_ruta_id", "ruta_id"),
        Index("ix_link_acceso_parada_id", "parada_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tipo: Mapped[TipoLink] = mapped_column(_enum(TipoLink, "tipo_link"))
    token: Mapped[str] = mapped_column(String(64), unique=True)
    ruta_id: Mapped[int | None] = mapped_column(
        ForeignKey("ruta.id", ondelete="RESTRICT"), nullable=True
    )
    parada_id: Mapped[int | None] = mapped_column(
        ForeignKey("parada.id", ondelete="RESTRICT"), nullable=True
    )
    creado_en: Mapped[datetime] = mapped_column(FechaHoraUTC, server_default=_ahora())
    vence_en: Mapped[datetime | None] = mapped_column(FechaHoraUTC, nullable=True)
    revocado_en: Mapped[datetime | None] = mapped_column(FechaHoraUTC, nullable=True)
