"""Lee del día lo que muestra el tablero (HU-03; SRS RF-10).

Solo lectura y dos consultas por pedido, sin importar cuántas rutas haya (RNF-08).
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import Cobro, EstadoParada, EstadoRuta, FormaPago, OrigenEvento
from seguimiento.dominio.tablero import EstadoAviso, estado_aviso
from seguimiento.dominio.tipo_cliente import TipoCliente
from seguimiento.infra.modelos import Evento, Parada, Pedido, Ruta


@dataclass(frozen=True)
class ParadaDelDia:
    id: int
    orden: int
    hora: time | None
    cliente: str | None
    localidad: str | None
    estado: EstadoParada
    forma_pago: FormaPago
    cobro: Cobro
    aviso: EstadoAviso
    reprogramado: bool
    aviso_enviado_en: datetime | None = None
    tipo_cliente: TipoCliente | None = None


@dataclass
class RutaDelDia:
    id: int
    repartidor: str
    salida: time | None
    lugar_salida: str | None
    estado: EstadoRuta
    salida_automatica: bool
    paradas: list[ParadaDelDia] = field(default_factory=list)

    @property
    def conteo(self) -> Counter[EstadoParada]:
        return Counter(p.estado for p in self.paradas)


def tablero_del_dia(sesion: Session, fecha: date) -> list[RutaDelDia]:
    """Las rutas de esa fecha (las que salen más temprano, primero) con todas sus paradas."""
    salida_automatica = (
        select(1)
        .select_from(Parada)
        .join(Evento, Evento.parada_id == Parada.id)
        .where(
            Parada.ruta_id == Ruta.id,
            Evento.estado_anterior == EstadoParada.PROGRAMADA,
            Evento.estado_nuevo == EstadoParada.EN_CAMINO,
            Evento.origen == OrigenEvento.AUTOMATICO,
        )
        .exists()
    )
    rutas = sesion.execute(
        select(Ruta, salida_automatica)
        .where(Ruta.fecha == fecha)
        .order_by(Ruta.hora_salida.is_(None), Ruta.hora_salida, Ruta.repartidor_normalizado)
    ).all()
    por_id = {
        r.id: RutaDelDia(r.id, r.repartidor, r.hora_salida, r.lugar_salida, r.estado, automatica)
        for r, automatica in rutas
    }
    if not por_id:
        return []
    filas = sesion.execute(
        select(Parada, Pedido.nombre, Pedido.telefono)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .where(Parada.ruta_id.in_(por_id))
        .order_by(Parada.ruta_id, Parada.orden)
    )
    for p, nombre, telefono in filas:
        por_id[p.ruta_id].paradas.append(
            ParadaDelDia(
                id=p.id,
                orden=p.orden,
                hora=p.hora_aprox,
                cliente=nombre,
                localidad=p.localidad,
                estado=p.estado,
                forma_pago=p.forma_pago,
                cobro=p.cobro,
                aviso=estado_aviso(
                    tiene_telefono=bool(telefono),
                    aviso_activo=p.aviso_activo,
                    enviado=p.aviso_enviado_en is not None,
                ),
                reprogramado=p.reprogramado,
                aviso_enviado_en=p.aviso_enviado_en,
                tipo_cliente=p.tipo_cliente,
            )
        )
    return list(por_id.values())
