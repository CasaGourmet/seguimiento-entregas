"""Avisos al cliente: pendientes, enviar, desmarcar y activar (HU-13, HU-13c; CU-07, RN-22).

Con la ruta sin salir el aviso es el de "en preparación"; con la ruta en camino, el de "salió".
Es un solo aviso por parada (`aviso_enviado_en`), así que quien recibió el de preparación no
vuelve a aparecer como pendiente cuando la ruta sale.

Igual que los otros servicios, NO hace commit: lo confirma quien lo llama.
"""

from dataclasses import dataclass
from datetime import datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.dominio.aviso import (
    TipoAviso,
    es_pendiente,
    motivo_no_avisable,
    nombre_para_aviso,
    texto_aviso,
    texto_aviso_preparacion,
    tipo_de_aviso,
    tipo_de_mensaje,
    url_whatsapp,
)
from seguimiento.dominio.entidades import EstadoParada
from seguimiento.dominio.franja import calcular_franja
from seguimiento.dominio.seguimiento import url_seguimiento
from seguimiento.dominio.telefono import telefono_whatsapp
from seguimiento.dominio.tiempo import a_art
from seguimiento.dominio.tipo_cliente import GrupoAviso, grupo_de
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
    tipo: TipoAviso


@dataclass(frozen=True)
class AvisoEnviado:
    url_whatsapp: str
    url_seguimiento: str
    texto: str
    enviado_en: datetime
    tipo: TipoAviso


@dataclass(frozen=True)
class MensajeDeParada:
    url_seguimiento: str
    texto: str | None  # None si la parada ya no tiene un aviso que mandar (solo sirve el link)
    tipo: TipoAviso | None
    tiene_telefono: bool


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


def avisos_pendientes(sesion: Session, ruta_id: int, ahora: datetime) -> list[AvisoPendiente]:
    """Las paradas de la ruta a las que falta mandarles el aviso, en orden de parada (RF-23)."""
    ruta = sesion.get(Ruta, ruta_id)
    if ruta is None:
        raise LookupError(f"No existe la ruta {ruta_id}")
    hoy = a_art(ahora).date()
    tipo = tipo_de_aviso(ruta.estado)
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
            tipo=tipo,
        )
        for p, nombre, telefono in filas
        if tipo is not None
        and es_pendiente(
            estado_ruta=ruta.estado,
            estado_parada=p.estado,
            telefono=telefono,
            aviso_activo=p.aviso_activo,
            enviado=p.aviso_enviado_en is not None,
            fecha_ruta=ruta.fecha,
            hoy=hoy,
        )
    ]


def _tipo_pendiente(parada: Parada, ruta: Ruta, pedido: Pedido, ahora: datetime) -> TipoAviso:
    motivo = motivo_no_avisable(
        estado_ruta=ruta.estado,
        estado_parada=parada.estado,
        telefono=pedido.telefono,
        aviso_activo=parada.aviso_activo,
        enviado=parada.aviso_enviado_en is not None,
        fecha_ruta=ruta.fecha,
        hoy=a_art(ahora).date(),
    )
    if motivo is not None:
        raise AvisoNoDisponible(motivo)
    tipo = tipo_de_aviso(ruta.estado)
    assert tipo is not None  # motivo_no_avisable ya descartó la ruta cerrada
    return tipo


def _registrar_envio(
    sesion: Session, parada: Parada, ahora: datetime, usuario_id: int | None
) -> None:
    parada.aviso_enviado_en = ahora
    parada.aviso_enviado_por = usuario_id
    sesion.flush()


def confirmar_envio_kommo(
    sesion: Session, parada_id: int, ahora: datetime, usuario_id: int
) -> None:
    """Registra la confirmación explícita del operador después de enviar en Kommo."""
    parada, ruta, pedido = _cargar(sesion, parada_id)
    if grupo_de(parada.tipo_cliente) is not GrupoAviso.AUTOMATICO:
        raise AvisoNoDisponible("Este cliente no usa el flujo de avisos en Kommo")
    _tipo_pendiente(parada, ruta, pedido, ahora)
    _registrar_envio(sesion, parada, ahora, usuario_id)


def enviar_aviso(
    sesion: Session, parada_id: int, ahora: datetime, base_publica: str, usuario_id: int | None
) -> AvisoEnviado:
    """Prepara el WhatsApp manual y conserva el registro de envío de ese flujo (CU-07)."""
    parada, ruta, pedido = _cargar(sesion, parada_id)
    tipo = _tipo_pendiente(parada, ruta, pedido, ahora)
    hoy = a_art(ahora).date()
    link = url_seguimiento(base_publica, link_de_seguimiento(sesion, parada.id, ahora).link.token)
    nombre = nombre_para_aviso(pedido.nombre)
    if tipo is TipoAviso.PREPARACION:
        texto = texto_aviso_preparacion(
            nombre, ruta.fecha, hoy, link, tipo_cliente=parada.tipo_cliente
        )
    else:
        texto = texto_aviso(
            nombre, calcular_franja(parada.hora_aprox), link, tipo_cliente=parada.tipo_cliente
        )
    wa = url_whatsapp(pedido.telefono, texto)
    assert wa is not None  # motivo_no_avisable ya controló el teléfono
    _registrar_envio(sesion, parada, ahora, usuario_id)
    return AvisoEnviado(
        url_whatsapp=wa, url_seguimiento=link, texto=texto, enviado_en=ahora, tipo=tipo
    )


def mensaje_de_parada(
    sesion: Session, parada_id: int, ahora: datetime, base_publica: str
) -> MensajeDeParada:
    """Link de seguimiento y texto del aviso de una parada, para copiarlos y mandarlos a mano.

    Sirve cuando el teléfono falta o está mal cargado y el aviso no se puede abrir en WhatsApp.
    NO marca el aviso como enviado: lo que se haga con el texto es cosa de quien lo copia. Usa el
    mismo link vigente de la parada (RN-22): si no había, lo crea; nunca hace uno distinto.
    """
    parada, ruta, pedido = _cargar(sesion, parada_id)
    if parada.estado is EstadoParada.QUITADA:
        raise AvisoNoDisponible("La parada se quitó de la ruta: ya no tiene link")
    hoy = a_art(ahora).date()
    link = url_seguimiento(base_publica, link_de_seguimiento(sesion, parada.id, ahora).link.token)
    tipo = tipo_de_mensaje(ruta.estado, parada.estado, ruta.fecha, hoy)
    nombre = nombre_para_aviso(pedido.nombre)
    texto: str | None = None
    if tipo is TipoAviso.PREPARACION:
        texto = texto_aviso_preparacion(
            nombre, ruta.fecha, hoy, link, tipo_cliente=parada.tipo_cliente
        )
    elif tipo is TipoAviso.SALIO:
        texto = texto_aviso(
            nombre, calcular_franja(parada.hora_aprox), link, tipo_cliente=parada.tipo_cliente
        )
    return MensajeDeParada(
        url_seguimiento=link,
        texto=texto,
        tipo=tipo,
        tiene_telefono=telefono_whatsapp(pedido.telefono) is not None,
    )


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
