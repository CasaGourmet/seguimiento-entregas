"""Lee la ruta tal como la ve el repartidor (HU-08; SRS RF-16). Solo lectura."""

from dataclasses import dataclass
from datetime import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import Cobro, EstadoParada, FormaPago
from seguimiento.infra.modelos import Parada, Pedido


@dataclass(frozen=True)
class ParadaDelRepartidor:
    id: int
    orden: int
    hora: time | None
    cliente: str | None
    direccion: str | None
    localidad: str | None
    telefono: str | None
    comentario: str | None
    estado: EstadoParada
    forma_pago: FormaPago
    cobro: Cobro


def paradas_de_la_ruta(sesion: Session, ruta_id: int) -> list[ParadaDelRepartidor]:
    """Las paradas de la ruta en orden, sin las QUITADAS (ya no se visitan). Una consulta."""
    filas = sesion.execute(
        select(Parada, Pedido.nombre, Pedido.telefono)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .where(Parada.ruta_id == ruta_id, Parada.estado != EstadoParada.QUITADA)
        .order_by(Parada.orden)
    )
    return [
        ParadaDelRepartidor(
            id=p.id,
            orden=p.orden,
            hora=p.hora_aprox,
            cliente=nombre,
            direccion=p.direccion,
            localidad=p.localidad,
            telefono=telefono,
            comentario=p.comentario,
            estado=p.estado,
            forma_pago=p.forma_pago,
            cobro=p.cobro,
        )
        for p, nombre, telefono in filas
    ]
