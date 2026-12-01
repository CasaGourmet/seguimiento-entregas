"""Alertas y resoluciones registradas como eventos inmutables (HU-16 y HU-12b)."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import String, cast, func, select
from sqlalchemy.orm import Session, aliased

from seguimiento.dominio.busqueda import TEXTO_MOTIVO
from seguimiento.dominio.cobros import texto_edicion
from seguimiento.dominio.entidades import EstadoParada, OrigenEvento, ResolucionPedido
from seguimiento.dominio.eventos import hora_efectiva
from seguimiento.dominio.tiempo import formatear_art
from seguimiento.infra.modelos import Evento, Parada, Pedido, Ruta

CONFLICTO = "CONFLICTO"
REVISION = "REVISION_CONFLICTO"
RESOLUCION = "RESOLUCION_NO_ENTREGA"
EDICION_COBRO = "EDICION_COBRO"  # HU-17: la oficina corrigió el cobro de una entrega
TIPO_ALERTA = "tipo_alerta"

TEXTO_ACCION = {
    "ENTREGADA": "Entregado",
    "NO_ENTREGADA": "No entregado",
    "DESHACER": "Deshacer",
}


class AlertaNoPendiente(ValueError):
    """La parada cambió o su no entrega ya fue resuelta."""


def _ultimo_cambio(parada_id: Any):
    cambio = aliased(Evento)
    return (
        select(func.max(cambio.id))
        .where(
            cambio.parada_id == parada_id,
            cambio.estado_anterior.is_distinct_from(cambio.estado_nuevo),
        )
        .scalar_subquery()
    )


def _marcada(evento_id: Any, parada_id: Any, tipo: str):
    marca = aliased(Evento)
    return (
        select(marca.id)
        .where(
            marca.parada_id == parada_id,
            marca.datos[TIPO_ALERTA].astext == tipo,
            marca.datos["cierra_alerta"].astext == cast(evento_id, String),
        )
        .exists()
    )


def _no_entregados():
    return (
        select(Evento, Parada, Ruta, Pedido)
        .join(Parada, Parada.id == Evento.parada_id)
        .join(Ruta, Ruta.id == Parada.ruta_id)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .where(
            Parada.estado == EstadoParada.NO_ENTREGADA,
            Evento.id == _ultimo_cambio(Parada.id),
            Evento.estado_nuevo == EstadoParada.NO_ENTREGADA,
            ~_marcada(Evento.id, Evento.parada_id, RESOLUCION),
        )
    )


def _conflictos():
    return (
        select(Evento, Parada, Ruta, Pedido)
        .join(Parada, Parada.id == Evento.parada_id)
        .join(Ruta, Ruta.id == Parada.ruta_id)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .where(
            Evento.datos[TIPO_ALERTA].astext == CONFLICTO,
            ~_marcada(Evento.id, Evento.parada_id, REVISION),
        )
    )


def contar_alertas(sesion: Session) -> int:
    return sum(
        sesion.scalar(select(func.count()).select_from(consulta.subquery())) or 0
        for consulta in (_no_entregados(), _conflictos())
    )


def _datos_comunes(evento: Evento, parada: Parada, ruta: Ruta, pedido: Pedido) -> dict[str, Any]:
    return {
        "id": evento.id,
        "parada_id": parada.id,
        "orden": parada.orden,
        "ruta": ruta.repartidor,
        "fecha_ruta": ruta.fecha.isoformat(),
        "cliente": pedido.nombre,
        "comprobante": pedido.comprobante,
        "hora": formatear_art(hora_efectiva(evento.ocurrido_en, evento.recibido_en, ruta.fecha)),
    }


def listar_alertas(sesion: Session) -> dict[str, Any]:
    no_entregados = [
        {
            **_datos_comunes(e, p, r, pedido),
            "motivo": TEXTO_MOTIVO.get(e.motivo),
            "nota": p.nota_no_entrega,
        }
        for e, p, r, pedido in sesion.execute(_no_entregados().order_by(Evento.id.desc()))
    ]
    conflictos = [
        {
            **_datos_comunes(e, p, r, pedido),
            "accion": e.datos["accion"],
            "accion_texto": TEXTO_ACCION[e.datos["accion"]],
        }
        for e, p, r, pedido in sesion.execute(_conflictos().order_by(Evento.id.desc()))
    ]
    return {
        "total": len(no_entregados) + len(conflictos),
        "no_entregados": no_entregados,
        "conflictos": conflictos,
    }


def conflicto_previo(sesion: Session, parada_id: int, id_accion: UUID | None) -> bool:
    if id_accion is None:
        return False
    return bool(
        sesion.scalar(
            select(Evento.id).where(
                Evento.parada_id == parada_id,
                Evento.datos[TIPO_ALERTA].astext == CONFLICTO,
                Evento.datos["id_accion_rechazada"].astext == str(id_accion),
            )
        )
    )


def evento_neutro(
    sesion: Session,
    parada: Parada,
    recibido_en: datetime,
    datos: dict[str, Any],
    *,
    usuario_id: int | None = None,
    ocurrido_en: datetime | None = None,
) -> None:
    motivo = None
    if parada.estado is EstadoParada.NO_ENTREGADA:
        motivo = sesion.scalar(select(Evento.motivo).where(Evento.id == _ultimo_cambio(parada.id)))
    sesion.add(
        Evento(
            parada_id=parada.id,
            estado_anterior=parada.estado,
            estado_nuevo=parada.estado,
            motivo=motivo,
            origen=OrigenEvento.REPARTIDOR if usuario_id is None else OrigenEvento.PANEL,
            usuario_id=usuario_id,
            recibido_en=recibido_en,
            ocurrido_en=ocurrido_en,
            datos=datos,
        )
    )


def registrar_conflicto(
    sesion: Session,
    parada_id: int,
    id_accion: UUID | None,
    accion: str,
    recibido_en: datetime,
    ocurrido_en: datetime | None,
) -> None:
    """Se llama con el lock de la ruta que rechazó la acción todavía tomado."""
    if id_accion is None or conflicto_previo(sesion, parada_id, id_accion):
        return
    parada = sesion.get_one(Parada, parada_id, populate_existing=True)
    evento_neutro(
        sesion,
        parada,
        recibido_en,
        {TIPO_ALERTA: CONFLICTO, "accion": accion, "id_accion_rechazada": str(id_accion)},
        ocurrido_en=ocurrido_en,
    )


def _bloquear_alerta(sesion: Session, evento_id: int) -> tuple[Evento, Parada]:
    evento = sesion.get(Evento, evento_id)
    if evento is None:
        raise LookupError("No se encontró la alerta")
    ruta_id = select(Parada.ruta_id).where(Parada.id == evento.parada_id).scalar_subquery()
    sesion.execute(select(Ruta.id).where(Ruta.id == ruta_id).with_for_update()).one()
    return evento, sesion.get_one(Parada, evento.parada_id, populate_existing=True)


def resolver_no_entrega(
    sesion: Session,
    evento_id: int,
    resolucion: ResolucionPedido,
    fecha_prevista: date | None,
    usuario_id: int,
    ahora: datetime,
) -> None:
    evento, parada = _bloquear_alerta(sesion, evento_id)
    if evento.estado_nuevo is not EstadoParada.NO_ENTREGADA:
        raise LookupError("No se encontró la alerta de no entrega")
    if not sesion.execute(_no_entregados().where(Evento.id == evento.id)).first():
        raise AlertaNoPendiente("La no entrega ya no está pendiente")
    pedido = sesion.get_one(Pedido, parada.pedido_id, with_for_update=True)
    pedido.resolucion = resolucion
    datos = {
        TIPO_ALERTA: RESOLUCION,
        "cierra_alerta": str(evento.id),
        "resolucion": resolucion.value,
    }
    if fecha_prevista is not None:
        datos["fecha_prevista"] = fecha_prevista.isoformat()
    evento_neutro(sesion, parada, ahora, datos, usuario_id=usuario_id)


def revisar_conflicto(sesion: Session, evento_id: int, usuario_id: int, ahora: datetime) -> None:
    evento, parada = _bloquear_alerta(sesion, evento_id)
    if evento.datos.get(TIPO_ALERTA) != CONFLICTO:
        raise LookupError("No se encontró el conflicto")
    if sesion.scalar(select(_marcada(evento.id, parada.id, REVISION))):
        return
    evento_neutro(
        sesion,
        parada,
        ahora,
        {TIPO_ALERTA: REVISION, "cierra_alerta": str(evento.id)},
        usuario_id=usuario_id,
    )


def detalle_alerta(datos: dict[str, Any]) -> str | None:
    tipo = datos.get(TIPO_ALERTA)
    if tipo == CONFLICTO:
        return f"Conflicto de sincronización: {TEXTO_ACCION[datos['accion']]}"
    if tipo == REVISION:
        return "Conflicto revisado"
    if tipo == EDICION_COBRO:
        return texto_edicion(str(datos.get("cobro_anterior")), str(datos.get("cobro_nuevo")))
    if tipo == RESOLUCION:
        if datos["resolucion"] == ResolucionPedido.DEVUELTO.value:
            return "No entrega resuelta: Vuelve"
        fecha = datos.get("fecha_prevista")
        return f"Pedido a reprogramar ({fecha})" if fecha else "Pedido a reprogramar"
    return None
