"""Avisos de "salió": lista de pendientes, enviar, desmarcar y activar (HU-13; CU-07, RF-23, RF-24).

Igual que los otros servicios, NO hace commit: lo confirma quien lo llama.
"""

from dataclasses import dataclass
from datetime import datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.dominio.aviso import (
    es_pendiente,
    motivo_no_avisable,
    nombre_para_aviso,
    texto_aviso,
    url_whatsapp,
)
from seguimiento.dominio.entidades import EstadoParada
from seguimiento.dominio.franja import calcular_franja
from seguimiento.dominio.seguimiento import url_seguimiento
from seguimiento.dominio.telefono import telefono_whatsapp
from seguimiento.infra.modelos import Parada, Pedido, Ruta
from seguimiento.infra.servicio_seguimiento import link_de_seguimiento


class AvisoNoDisponible(Exception):
    """La parada no cumple las condiciones de CU-07 (o del cambio pedido). El texto lo explica."""


@dataclass(frozen=True)
class AvisoPendiente:
    parada_id: int
    orden: int
    hora: time | None
    cliente: str | None
    localidad: str | None
    estado: EstadoParada
    franja: str


@dataclass(frozen=True)
class AvisoEnviado:
    url_whatsapp: str
    url_seguimiento: str
    texto: str
    enviado_en: datetime


def _cargar(sesion: Session, parada_id: int) -> tuple[Parada, Ruta, Pedido]:
    fila = sesion.execute(
        select(Parada, Ruta, Pedido)
        .join(Ruta, Ruta.id == Parada.ruta_id)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .where(Parada.id == parada_id)
        .with_for_update(of=Parada)
    ).one_or_none()
    if fila is None:
        raise LookupError(f"No existe la parada {parada_id}")
    return fila[0], fila[1], fila[2]


def avisos_pendientes(sesion: Session, ruta_id: int) -> list[AvisoPendiente]:
    """Las paradas de la ruta a las que falta mandarles el aviso, en orden de parada (RF-23)."""
    ruta = sesion.get(Ruta, ruta_id)
    if ruta is None:
        raise LookupError(f"No existe la ruta {ruta_id}")
    filas = sesion.execute(
        select(Parada, Pedido.nombre, Pedido.telefono)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .where(Parada.ruta_id == ruta_id)
        .order_by(Parada.orden)
    )
    return [
        AvisoPendiente(
            parada_id=p.id,
            orden=p.orden,
            hora=p.hora_aprox,
            cliente=nombre,
            localidad=p.localidad,
            estado=p.estado,
            franja=calcular_franja(p.hora_aprox).texto,
        )
        for p, nombre, telefono in filas
        if es_pendiente(
            estado_ruta=ruta.estado,
            estado_parada=p.estado,
            telefono=telefono,
            aviso_activo=p.aviso_activo,
            enviado=p.aviso_enviado_en is not None,
        )
    ]


def enviar_aviso(
    sesion: Session, parada_id: int, ahora: datetime, base_publica: str, usuario_id: int | None
) -> AvisoEnviado:
    """Arma el aviso (con el link de seguimiento de HU-14) y lo deja registrado como enviado.

    El mensaje lo manda una persona desde WhatsApp: acá solo se devuelve el link wa.me. Si la
    parada ya tenía link vigente se reutiliza, así el cliente no recibe dos links distintos.
    """
    parada, ruta, pedido = _cargar(sesion, parada_id)
    motivo = motivo_no_avisable(
        estado_ruta=ruta.estado,
        estado_parada=parada.estado,
        telefono=pedido.telefono,
        aviso_activo=parada.aviso_activo,
        enviado=parada.aviso_enviado_en is not None,
    )
    if motivo is not None:
        raise AvisoNoDisponible(motivo)
    link = url_seguimiento(base_publica, link_de_seguimiento(sesion, parada.id, ahora).link.token)
    texto = texto_aviso(nombre_para_aviso(pedido.nombre), calcular_franja(parada.hora_aprox), link)
    wa = url_whatsapp(pedido.telefono, texto)
    assert wa is not None  # motivo_no_avisable ya controló el teléfono
    parada.aviso_enviado_en = ahora
    parada.aviso_enviado_por = usuario_id
    sesion.flush()
    return AvisoEnviado(url_whatsapp=wa, url_seguimiento=link, texto=texto, enviado_en=ahora)


def desmarcar_enviado(sesion: Session, parada_id: int) -> None:
    """Vuelve la parada a pendiente (CU-07 FA-1): el sistema no sabe si el mensaje salió."""
    parada, _, _ = _cargar(sesion, parada_id)
    if parada.aviso_enviado_en is None:
        raise AvisoNoDisponible("El aviso de esta parada no estaba marcado como enviado")
    parada.aviso_enviado_en = None
    parada.aviso_enviado_por = None
    sesion.flush()


def cambiar_aviso_activo(sesion: Session, parada_id: int, activo: bool) -> None:
    """Activa o desactiva el aviso de una parada antes de mandarlo (RF-24, RN-08, CU-07 FA-2)."""
    parada, _, pedido = _cargar(sesion, parada_id)
    if parada.aviso_enviado_en is not None:
        raise AvisoNoDisponible("El aviso de esta parada ya se envió")
    if activo and telefono_whatsapp(pedido.telefono) is None:
        raise AvisoNoDisponible("La parada no tiene un teléfono válido")
    parada.aviso_activo = activo
    sesion.flush()
