"""Purga de datos personales (TT-07; SRS RN-18, RF-34, RNF-22, RNF-24, CU-20).

Pone en NULL (no borra filas):
  * Parada de una ruta con fecha anterior al corte: dirección, comentario y nota de no entrega.
  * Pedido SIN ninguna parada de fecha igual o posterior al corte: nombre y teléfono. Un pedido
    reprogramado conserva su nombre y teléfono mientras su parada más nueva siga vigente.
  * Pedido sin paradas: se mira su fecha de alta (hora de Argentina).

No toca eventos, comprobante, localidad, fechas, horas, estados, forma de pago, cobro,
resolución ni el nombre del repartidor. Es idempotente: solo cuenta lo que todavía tenía datos.
No hace commit: lo confirma quien lo llama, así una falla no deja la purga a medias.
"""

from dataclasses import dataclass
from datetime import date, datetime, time

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, update
from sqlalchemy.orm import Session

from seguimiento.dominio.purga import fecha_de_corte, hoy_en_argentina
from seguimiento.dominio.tiempo import ART
from seguimiento.infra.modelos import Parada, Pedido, Ruta


@dataclass(frozen=True)
class ResultadoPurga:
    corte: date  # primera fecha de ruta que se conserva
    paradas: int  # paradas a las que se les borraron datos
    pedidos: int  # pedidos a los que se les borró nombre y/o teléfono
    simulada: bool

    def resumen(self) -> str:
        """Solo cantidades y la fecha de corte: nunca datos de clientes."""
        modo = "simulación (no se borró nada)" if self.simulada else "listo"
        return (
            f"purga {modo}: {self.paradas} paradas, {self.pedidos} pedidos, "
            f"se conservan rutas desde el {self.corte:%d/%m/%Y}"
        )


def _paradas_a_purgar(corte: date) -> ColumnElement[bool]:
    con_datos = or_(
        Parada.direccion.is_not(None),
        Parada.comentario.is_not(None),
        Parada.nota_no_entrega.is_not(None),
        Parada.kommo_lead_id.is_not(None),
        Parada.kommo_identidad.is_not(None),
        Parada.kommo_huella_verificada.is_not(None),
        Parada.kommo_verificado_en.is_not(None),
        Parada.kommo_no_sincronizado.is_(True),
    )
    ruta_vieja = Parada.ruta_id.in_(select(Ruta.id).where(Ruta.fecha < corte))
    return and_(ruta_vieja, con_datos)


def _pedidos_a_purgar(corte: date) -> ColumnElement[bool]:
    con_datos = or_(Pedido.nombre.is_not(None), Pedido.telefono.is_not(None))
    tiene_parada_vigente = exists().where(
        Parada.pedido_id == Pedido.id,
        Parada.ruta_id == Ruta.id,
        Ruta.fecha >= corte,
    )
    tiene_paradas = exists().where(Parada.pedido_id == Pedido.id)
    alta_reciente = Pedido.creado_en >= datetime.combine(corte, time(0, 0), tzinfo=ART)
    # Con paradas manda la más nueva; sin ninguna, manda la fecha de alta.
    return and_(
        con_datos,
        ~tiene_parada_vigente,
        or_(tiene_paradas, ~alta_reciente),
    )


def purgar(sesion: Session, ahora: datetime, *, simular: bool = False) -> ResultadoPurga:
    corte = fecha_de_corte(hoy_en_argentina(ahora))
    donde_paradas = _paradas_a_purgar(corte)
    donde_pedidos = _pedidos_a_purgar(corte)

    if simular:
        paradas = sesion.scalar(select(func.count()).select_from(Parada).where(donde_paradas))
        pedidos = sesion.scalar(select(func.count()).select_from(Pedido).where(donde_pedidos))
        return ResultadoPurga(corte, paradas or 0, pedidos or 0, simulada=True)

    resultado_paradas = sesion.execute(
        update(Parada)
        .where(donde_paradas)
        .values(
            direccion=None,
            comentario=None,
            nota_no_entrega=None,
            kommo_lead_id=None,
            kommo_identidad=None,
            kommo_huella_verificada=None,
            kommo_verificado_en=None,
            kommo_no_sincronizado=False,
        )
        .execution_options(synchronize_session=False)
    )
    resultado_pedidos = sesion.execute(
        update(Pedido)
        .where(donde_pedidos)
        .values(nombre=None, telefono=None)
        .execution_options(synchronize_session=False)
    )
    return ResultadoPurga(
        corte, resultado_paradas.rowcount, resultado_pedidos.rowcount, simulada=False
    )
