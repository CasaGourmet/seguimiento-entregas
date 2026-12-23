"""Link de seguimiento del cliente: crear y leer lo que ve el cliente (HU-14; RN-14, RN-15, CU-18).

Igual que `servicio_links`, NO hace commit: lo confirma quien lo llama.
"""

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import EstadoParada, TipoLink
from seguimiento.dominio.eventos import hora_efectiva
from seguimiento.dominio.links import generar_token
from seguimiento.dominio.seguimiento import (
    ESTADOS_FINALES,
    VistaCliente,
    seguimiento_vigente,
    vencimiento_seguimiento,
    vista_cliente,
)
from seguimiento.infra.modelos import Evento, LinkAcceso, Parada, Pedido, Ruta
from seguimiento.infra.servicio_alertas import TIPO_ALERTA


@dataclass(frozen=True)
class LinkDeSeguimiento:
    link: LinkAcceso
    creado: bool  # False si ya había uno vigente y se devolvió ese


def _ultimo_cambio(sesion: Session, parada: Parada, ruta: Ruta) -> datetime | None:
    """Hora del último evento de seguimiento. Las alertas internas no extienden el link."""
    evento = sesion.scalars(
        select(Evento)
        .where(
            Evento.parada_id == parada.id,
            Evento.datos[TIPO_ALERTA].astext.is_(None),
        )
        .order_by(Evento.id.desc())
        .limit(1)
    ).one_or_none()
    if evento is None:
        return None
    return hora_efectiva(evento.ocurrido_en, evento.recibido_en, ruta.fecha)


def _vigente(sesion: Session, link: LinkAcceso, ahora: datetime) -> bool:
    parada = sesion.get(Parada, link.parada_id) if link.parada_id is not None else None
    if parada is None:
        return False
    ruta = sesion.get(Ruta, parada.ruta_id)
    assert ruta is not None
    return seguimiento_vigente(link.revocado_en, _vencimiento(sesion, parada, ruta), ahora)


def _vencimiento(sesion: Session, parada: Parada, ruta: Ruta) -> datetime | None:
    return vencimiento_seguimiento(parada.estado, _ultimo_cambio(sesion, parada, ruta), ruta.fecha)


def parada_admite_seguimiento(sesion: Session, parada: Parada, ruta: Ruta, ahora: datetime) -> bool:
    """Indica si un link nuevo serviría para esta parada."""
    return seguimiento_vigente(None, _vencimiento(sesion, parada, ruta), ahora)


# De estas paradas el link se puede pasar a otra parada del mismo pedido (RN-22): la quitaron de
# una hoja o no se pudo entregar, y el pedido vuelve a salir otro día. Una ENTREGADA nunca.
_ESTADOS_QUE_CEDEN_EL_LINK = frozenset({EstadoParada.QUITADA, EstadoParada.NO_ENTREGADA})


def _link_de_otro_dia(sesion: Session, parada_id: int, ahora: datetime) -> LinkAcceso | None:
    """Si el pedido ya tenía link en otra parada que se cayó, lo pasa a esta (RN-22).

    Así, si el pedido se mueve de día o se reprograma, el cliente sigue con el mismo link y la
    página pasa sola a mostrar la fecha nueva. Solo se pasa un link todavía vigente.
    """
    parada = sesion.get(Parada, parada_id)
    assert parada is not None
    candidatos = sesion.scalars(
        select(LinkAcceso)
        .join(Parada, Parada.id == LinkAcceso.parada_id)
        .where(
            LinkAcceso.tipo == TipoLink.SEGUIMIENTO,
            Parada.pedido_id == parada.pedido_id,
            Parada.id != parada_id,
            Parada.estado.in_(_ESTADOS_QUE_CEDEN_EL_LINK),
        )
        .order_by(LinkAcceso.id.desc())
    )
    for link in candidatos:
        if _vigente(sesion, link, ahora):
            link.parada_id = parada_id
            sesion.flush()
            return link
    return None


def link_vigente_de_parada(sesion: Session, parada_id: int, ahora: datetime) -> LinkAcceso | None:
    """Consulta el link vigente de la parada sin crearlo ni moverlo."""
    existentes = sesion.scalars(
        select(LinkAcceso)
        .where(LinkAcceso.tipo == TipoLink.SEGUIMIENTO, LinkAcceso.parada_id == parada_id)
        .order_by(LinkAcceso.id.desc())
    )
    for link in existentes:
        if _vigente(sesion, link, ahora):
            return link
    return None


def tokens_vigentes_por_parada(
    sesion: Session, paradas: list[Parada], fecha: date, ahora: datetime
) -> dict[int, str]:
    """Lee los links vigentes del tablero en bloque, con la misma vigencia que la página pública."""
    if not paradas:
        return {}
    finales = [p.id for p in paradas if p.estado in ESTADOS_FINALES]
    ultimos = {}
    if finales:
        ids = (
            select(func.max(Evento.id))
            .where(Evento.parada_id.in_(finales), Evento.datos[TIPO_ALERTA].astext.is_(None))
            .group_by(Evento.parada_id)
        )
        ultimos = {
            e.parada_id: hora_efectiva(e.ocurrido_en, e.recibido_en, fecha)
            for e in sesion.scalars(select(Evento).where(Evento.id.in_(ids)))
        }
    vigentes = [
        p.id
        for p in paradas
        if seguimiento_vigente(
            None, vencimiento_seguimiento(p.estado, ultimos.get(p.id), fecha), ahora
        )
    ]
    if not vigentes:
        return {}
    links = sesion.scalars(
        select(LinkAcceso)
        .where(LinkAcceso.tipo == TipoLink.SEGUIMIENTO, LinkAcceso.parada_id.in_(vigentes))
        .order_by(LinkAcceso.id.desc())
    )
    tokens = {}
    for link in links:
        if link.parada_id is not None and seguimiento_vigente(link.revocado_en, None, ahora):
            tokens.setdefault(link.parada_id, link.token)
    return tokens


def link_de_seguimiento(sesion: Session, parada_id: int, ahora: datetime) -> LinkDeSeguimiento:
    """Reutiliza el link vigente de la parada o del mismo pedido y, si falta, lo crea."""
    # Serializa la primera creación si la preparación de Kommo coincide con «Copiar link».
    if sesion.get(Parada, parada_id, with_for_update=True, populate_existing=True) is None:
        raise LookupError(f"No existe la parada {parada_id}")
    vigente = link_vigente_de_parada(sesion, parada_id, ahora)
    if vigente is not None:
        return LinkDeSeguimiento(link=vigente, creado=False)
    movido = _link_de_otro_dia(sesion, parada_id, ahora)
    if movido is not None:
        return LinkDeSeguimiento(link=movido, creado=False)
    link = LinkAcceso(tipo=TipoLink.SEGUIMIENTO, token=generar_token(), parada_id=parada_id)
    sesion.add(link)
    sesion.flush()
    return LinkDeSeguimiento(link=link, creado=True)


def seguimiento_por_token(sesion: Session, token: str, ahora: datetime) -> VistaCliente | None:
    """Lo que ve el cliente, o None si el link no existe, venció o se revocó.

    Los tres casos son indistinguibles para quien llama (RNF-18). Un token de repartidor no
    sirve acá: solo se buscan links de tipo SEGUIMIENTO.
    """
    link = sesion.scalars(
        select(LinkAcceso).where(LinkAcceso.token == token, LinkAcceso.tipo == TipoLink.SEGUIMIENTO)
    ).one_or_none()
    if link is None or link.parada_id is None:
        return None
    fila = sesion.execute(
        select(Parada, Ruta, Pedido.comprobante)
        .join(Ruta, Ruta.id == Parada.ruta_id)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .where(Parada.id == link.parada_id)
    ).one_or_none()
    if fila is None:
        return None
    parada, ruta, comprobante = fila
    ultimo = _ultimo_cambio(sesion, parada, ruta)
    vence = vencimiento_seguimiento(parada.estado, ultimo, ruta.fecha)
    if not seguimiento_vigente(link.revocado_en, vence, ahora):
        return None
    return vista_cliente(
        comprobante=comprobante,
        localidad=parada.localidad,
        fecha_ruta=ruta.fecha,
        estado=parada.estado,
        hora_aprox=parada.hora_aprox,
        ultimo_cambio=ultimo,
    )
