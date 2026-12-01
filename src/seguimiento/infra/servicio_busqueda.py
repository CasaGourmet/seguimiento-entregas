"""Buscar un pedido y ver su historial completo (HU-15; CU-08, RF-27, RF-28).

Solo lee: no cambia nada ni hace commit. El panel es el único que lo usa (RF-01).
"""

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.dominio.busqueda import (
    MAXIMO_RESULTADOS,
    TEXTO_MOTIVO,
    TEXTO_ORIGEN,
    coincide,
    consulta_valida,
    primera_fecha,
    texto_cambios,
)
from seguimiento.dominio.entidades import EstadoParada, OrigenEvento
from seguimiento.dominio.eventos import hora_efectiva
from seguimiento.dominio.franja import calcular_franja
from seguimiento.dominio.tablero import TEXTO_ESTADO, texto_pago
from seguimiento.dominio.tiempo import a_art, formatear_art
from seguimiento.infra.modelos import Evento, Parada, Pedido, Ruta, Usuario
from seguimiento.infra.servicio_alertas import detalle_alerta


class ConsultaCorta(ValueError):
    """La consulta tiene menos de 3 caracteres (CU-08)."""


@dataclass(frozen=True)
class Resultado:
    parada_id: int
    comprobante: str
    cliente: str | None
    localidad: str | None
    fecha: str  # dd/mm/aaaa (RN-19)
    ruta: str  # nombre del repartidor
    estado: EstadoParada
    estado_texto: str
    franja: str
    ultimo_evento: str | None  # dd/mm/aaaa HH:MM en ART


@dataclass(frozen=True)
class Busqueda:
    resultados: list[Resultado]
    hay_mas: bool  # hubo más de 20 coincidencias: se muestran las 20 más nuevas


@dataclass(frozen=True)
class EventoDelHistorial:
    cuando: str  # dd/mm/aaaa HH:MM en ART (RN-19)
    anterior: str | None  # None en el alta de la parada
    nuevo: str
    estado_nuevo: EstadoParada
    origen: str
    quien: str
    motivo: str | None
    detalle: str | None


@dataclass(frozen=True)
class Detalle:
    resultado: Resultado
    telefono: str | None
    direccion: str | None
    comentario: str | None
    nota_no_entrega: str | None
    pago: str  # mismo texto que el tablero: 'Abonado', 'Efectivo · cobrado'...
    historial: list[EventoDelHistorial]


def _hora_del_evento(evento: Evento, fecha_ruta: date) -> datetime:
    return hora_efectiva(evento.ocurrido_en, evento.recibido_en, fecha_ruta)


def _resultado(parada: Parada, pedido: Pedido, ruta: Ruta, ultimo: Evento | None) -> Resultado:
    cuando = None if ultimo is None else formatear_art(_hora_del_evento(ultimo, ruta.fecha))
    return Resultado(
        parada_id=parada.id,
        comprobante=pedido.comprobante,
        cliente=pedido.nombre,
        localidad=parada.localidad,
        fecha=f"{ruta.fecha:%d/%m/%Y}",
        ruta=ruta.repartidor,
        estado=parada.estado,
        estado_texto=TEXTO_ESTADO[parada.estado],
        franja=calcular_franja(parada.hora_aprox).texto,
        ultimo_evento=cuando,
    )


def _ultimos_eventos(sesion: Session, ids: list[int]) -> dict[int, Evento]:
    if not ids:
        return {}
    eventos = sesion.scalars(select(Evento).where(Evento.parada_id.in_(ids)).order_by(Evento.id))
    return {e.parada_id: e for e in eventos}  # el último por parada pisa a los anteriores


def buscar(sesion: Session, consulta: str | None, ahora: datetime) -> Busqueda:
    """Paradas de los últimos 60 días que coinciden, de la más nueva a la más vieja (RF-27)."""
    texto = consulta_valida(consulta)
    if texto is None:
        raise ConsultaCorta("Escribí al menos 3 caracteres")
    filas = sesion.execute(
        select(Parada, Pedido, Ruta)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .join(Ruta, Ruta.id == Parada.ruta_id)
        .where(Ruta.fecha >= primera_fecha(a_art(ahora).date()))
        .order_by(Ruta.fecha.desc(), Parada.id.desc())
    )
    halladas: list[tuple[Parada, Pedido, Ruta]] = []
    for parada, pedido, ruta in filas:
        if coincide(texto, pedido.nombre, pedido.telefono, pedido.comprobante):
            halladas.append((parada, pedido, ruta))
            if len(halladas) > MAXIMO_RESULTADOS:
                break
    hay_mas = len(halladas) > MAXIMO_RESULTADOS
    halladas = halladas[:MAXIMO_RESULTADOS]
    ultimos = _ultimos_eventos(sesion, [p.id for p, _, _ in halladas])
    return Busqueda(
        resultados=[_resultado(p, pe, r, ultimos.get(p.id)) for p, pe, r in halladas],
        hay_mas=hay_mas,
    )


def _quien(evento: Evento, ruta: Ruta, usuarios: dict[int, str]) -> str:
    if evento.origen is OrigenEvento.REPARTIDOR:
        return ruta.repartidor
    if evento.origen is OrigenEvento.AUTOMATICO:
        return "Sistema"
    if evento.usuario_id is None:
        return "—"
    return usuarios.get(evento.usuario_id, "—")


def detalle(sesion: Session, parada_id: int) -> Detalle:
    """La parada con todos sus eventos, del más viejo al más nuevo (RF-28)."""
    fila = sesion.execute(
        select(Parada, Pedido, Ruta)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .join(Ruta, Ruta.id == Parada.ruta_id)
        .where(Parada.id == parada_id)
    ).one_or_none()
    if fila is None:
        raise LookupError(f"No existe la parada {parada_id}")
    parada, pedido, ruta = fila
    eventos = list(
        sesion.scalars(select(Evento).where(Evento.parada_id == parada_id).order_by(Evento.id))
    )
    ids = {e.usuario_id for e in eventos if e.usuario_id is not None}
    usuarios = (
        dict(sesion.execute(select(Usuario.id, Usuario.username).where(Usuario.id.in_(ids))).all())
        if ids
        else {}
    )
    historial = [
        EventoDelHistorial(
            cuando=formatear_art(_hora_del_evento(e, ruta.fecha)),
            anterior=None if e.estado_anterior is None else TEXTO_ESTADO[e.estado_anterior],
            nuevo=TEXTO_ESTADO[e.estado_nuevo],
            estado_nuevo=e.estado_nuevo,
            origen=TEXTO_ORIGEN[e.origen],
            quien=_quien(e, ruta, usuarios),
            motivo=None if e.motivo is None else TEXTO_MOTIVO[e.motivo],
            detalle=detalle_alerta(e.datos) or texto_cambios(e.datos.get("cambios")),
        )
        for e in eventos
    ]
    return Detalle(
        resultado=_resultado(parada, pedido, ruta, eventos[-1] if eventos else None),
        telefono=pedido.telefono,
        direccion=parada.direccion,
        comentario=parada.comentario,
        nota_no_entrega=parada.nota_no_entrega,
        pago=texto_pago(parada.forma_pago, parada.cobro),
        historial=historial,
    )
