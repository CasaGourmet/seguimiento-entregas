"""Resumen de cobros en efectivo del día y edición del cobro desde el panel (HU-17).

La lectura no cambia nada. La edición guarda, en una sola transacción, el cobro nuevo en la
parada y un evento inmutable que deja el valor anterior y el nuevo (RF-33). Ese evento no cambia
el estado de la parada, no entra en el recorrido y no extiende el vencimiento del link público.
Quien llama hace `commit()` o `rollback()`.
"""

from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.dominio.cobros import TotalesCobro, totales, validar_edicion
from seguimiento.dominio.entidades import Cobro, EstadoParada, FormaPago
from seguimiento.infra.modelos import Parada, Pedido, Ruta
from seguimiento.infra.servicio_alertas import EDICION_COBRO, TIPO_ALERTA, evento_neutro


class CobroCambio(ValueError):
    """El cobro ya no es el que se veía en pantalla: alguien lo cambió antes."""


@dataclass(frozen=True)
class ParadaConCobro:
    id: int
    orden: int
    cliente: str | None
    comprobante: str
    estado: EstadoParada
    cobro: Cobro
    editable: bool


@dataclass
class RutaConCobros:
    id: int
    repartidor: str
    paradas: list[ParadaConCobro] = field(default_factory=list)

    @property
    def totales(self) -> TotalesCobro:
        return totales((p.estado, p.cobro) for p in self.paradas)


def resumen_del_dia(sesion: Session, fecha: date) -> list[RutaConCobros]:
    """Las rutas de la fecha que tienen paradas en efectivo, con esas paradas (RF-32).

    Las quitadas por la reimportación no se listan: ya no son parte de la ruta.
    """
    filas = sesion.execute(
        select(Ruta, Parada, Pedido)
        .join(Parada, Parada.ruta_id == Ruta.id)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .where(
            Ruta.fecha == fecha,
            Parada.forma_pago == FormaPago.EFECTIVO,
            Parada.estado != EstadoParada.QUITADA,
        )
        .order_by(Ruta.hora_salida.is_(None), Ruta.hora_salida, Ruta.id, Parada.orden)
    )
    rutas: dict[int, RutaConCobros] = {}
    for ruta, parada, pedido in filas:
        entrada = rutas.setdefault(ruta.id, RutaConCobros(ruta.id, ruta.repartidor))
        entrada.paradas.append(
            ParadaConCobro(
                id=parada.id,
                orden=parada.orden,
                cliente=pedido.nombre,
                comprobante=pedido.comprobante,
                estado=parada.estado,
                cobro=parada.cobro,
                editable=parada.estado is EstadoParada.ENTREGADA,
            )
        )
    return list(rutas.values())


def editar_cobro(
    sesion: Session,
    parada_id: int,
    nuevo: Cobro,
    usuario_id: int,
    ahora: datetime,
    *,
    esperado: Cobro | None = None,
) -> bool:
    """Cambia el cobro de una entrega en efectivo y lo deja en el historial (RF-33).

    Con `esperado` falla con `CobroCambio` si el cobro ya no es el que se veía en pantalla.
    Devuelve False, sin escribir nada, si el cobro ya era `nuevo` (por ejemplo, un doble clic).
    Lanza `LookupError` si la parada no existe y `CobroNoEditable` si no corresponde editarla.
    """
    ruta_id = sesion.scalar(select(Parada.ruta_id).where(Parada.id == parada_id))
    if ruta_id is None:
        raise LookupError(f"No existe la parada {parada_id}")
    # El mismo candado de ruta que usan los cambios de estado: no se cruzan con una entrega.
    sesion.execute(select(Ruta.id).where(Ruta.id == ruta_id).with_for_update()).one()
    parada = sesion.get_one(Parada, parada_id, populate_existing=True)
    validar_edicion(parada.forma_pago, parada.estado, nuevo)
    if esperado is not None and parada.cobro is not esperado:
        raise CobroCambio("El cobro cambió desde que abriste la pantalla")
    if parada.cobro is nuevo:
        return False
    anterior = parada.cobro
    parada.cobro = nuevo
    evento_neutro(
        sesion,
        parada,
        ahora,
        {TIPO_ALERTA: EDICION_COBRO, "cobro_anterior": anterior.value, "cobro_nuevo": nuevo.value},
        usuario_id=usuario_id,
    )
    sesion.flush()
    return True
