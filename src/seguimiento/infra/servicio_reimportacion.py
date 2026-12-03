"""Reimportar una ruta que ya existe, conservando estados e historial (CU-03, RF-08, RF-09).

Trabaja dentro de la transacción de la sesión que recibe y NO confirma: quien llama hace
`commit()` o `rollback()`. La ruta se bloquea (`FOR UPDATE`, igual que el resto de los cambios
de estado) y los estados salen del motor `dominio.recorrido`, así que RN-12 se cumple al final.
"""

from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import (
    Cobro,
    EstadoRuta,
    FormaPago,
    OrigenEvento,
    ResolucionPedido,
)
from seguimiento.dominio.hoja_ruta import ParadaLeida, RutaLeida
from seguimiento.dominio.reimportacion import (
    DESPLAZAMIENTO_ORDEN,
    ParadaGuardada,
    PlanReimportacion,
    comparar,
    ordenes_finales,
)
from seguimiento.infra.modelos import Evento, Parada, Pedido, Ruta
from seguimiento.infra.servicio_recorrido import _cargar, _guardar


def pedido_de(sesion: Session, parada: ParadaLeida) -> Pedido:
    """El pedido de esa fila (identidad = comprobante, RN-07), con nombre y teléfono al día.

    RF-09: si el pedido estaba A_REPROGRAMAR, que su comprobante aparezca en una hoja cierra la
    resolución; la parada nueva queda vinculada al mismo pedido.
    """
    pedido = sesion.scalar(select(Pedido).where(Pedido.comprobante == parada.comprobante))
    if pedido is None:
        pedido = Pedido(comprobante=parada.comprobante)
        sesion.add(pedido)
    pedido.nombre = parada.cliente
    pedido.telefono = parada.telefono
    if pedido.resolucion is ResolucionPedido.A_REPROGRAMAR:
        pedido.resolucion = ResolucionPedido.NINGUNA
    sesion.flush()
    return pedido


def cobro_inicial(forma_pago: FormaPago) -> Cobro:
    """RN-13: solo el efectivo tiene cobro, y empieza sin dato."""
    return Cobro.SIN_DATO if forma_pago is FormaPago.EFECTIVO else Cobro.NO_APLICA


def _guardadas(sesion: Session, ruta_id: int) -> list[ParadaGuardada]:
    filas = sesion.execute(
        select(Parada, Pedido)
        .join(Pedido, Pedido.id == Parada.pedido_id)
        .where(Parada.ruta_id == ruta_id)
        .order_by(Parada.orden)
        .execution_options(populate_existing=True)
    ).all()
    return [
        ParadaGuardada(
            parada_id=p.id,
            comprobante=pedido.comprobante,
            orden=p.orden,
            estado=p.estado,
            cliente=pedido.nombre,
            hora=p.hora_aprox,
            direccion=p.direccion,
            localidad=p.localidad,
            telefono=pedido.telefono,
            comentario=p.comentario,
            forma_pago=p.forma_pago,
            tipo_cliente=p.tipo_cliente,
        )
        for p, pedido in filas
    ]


def plan_para(sesion: Session, ruta: Ruta, leida: RutaLeida) -> PlanReimportacion:
    """Qué cambiaría reimportar `leida` sobre `ruta`. No escribe nada (vista previa)."""
    return comparar(
        _guardadas(sesion, ruta.id),
        leida.paradas,
        ya_salio=ruta.estado is not EstadoRuta.PROGRAMADA,
    )


def reimportar_ruta(
    sesion: Session, ruta_id: int, leida: RutaLeida, recibido_en: datetime
) -> PlanReimportacion:
    ruta, recorrido = _cargar(sesion, ruta_id)  # bloquea la ruta
    guardadas = _guardadas(sesion, ruta_id)
    plan = comparar(guardadas, leida.paradas, ya_salio=ruta.estado is not EstadoRuta.PROGRAMADA)

    ruta.hora_salida = leida.hora_salida
    ruta.lugar_salida = leida.lugar_salida
    ruta.entregas_declaradas = leida.entregas_declaradas

    # 1) Los órdenes: todo se corre fuera de rango y después cada parada toma el suyo, para que
    #    intercambiar dos paradas no choque con la restricción de orden único por ruta.
    finales = ordenes_finales(guardadas, leida.paradas)
    sesion.execute(
        update(Parada)
        .where(Parada.ruta_id == ruta_id)
        .values(orden=Parada.orden + DESPLAZAMIENTO_ORDEN)
        .execution_options(synchronize_session=False)
    )
    paradas = {
        p.id: p
        for p in sesion.scalars(
            select(Parada)
            .where(Parada.ruta_id == ruta_id)
            .execution_options(populate_existing=True)
        )
    }
    for parada_id, orden in finales.items():
        paradas[parada_id].orden = orden
    sesion.flush()
    recorrido.reordenar(finales)

    # 2) Datos de las paradas que siguen en la hoja (incluye las que reaparecen).
    siguen = [(c.parada, c.hoja) for c in plan.con_cambios] + list(plan.reaparecen)
    for guardada, hoja in siguen:
        _actualizar(sesion, paradas[guardada.parada_id], hoja)

    # 3) Eventos. Los cambios de datos no cambian el estado: el evento queda con el mismo estado
    #    antes y después y con los nombres de los campos (sin datos personales, RN-18).
    for cambio in plan.con_cambios:
        sesion.add(
            Evento(
                parada_id=cambio.parada.parada_id,
                estado_anterior=cambio.parada.estado,
                estado_nuevo=cambio.parada.estado,
                origen=OrigenEvento.IMPORTACION,
                recibido_en=recibido_en,
                datos={"cambios": list(cambio.campos)},
            )
        )
    sesion.flush()

    nuevos = [recorrido.quitar(g.parada_id, recibido_en) for g in plan.quitadas]
    nuevos += [recorrido.reaparecer(g.parada_id, recibido_en) for g, _ in plan.reaparecen]
    for hoja in plan.nuevas:
        pedido = pedido_de(sesion, hoja)
        parada = Parada(
            ruta_id=ruta_id,
            pedido_id=pedido.id,
            orden=hoja.orden,
            **_datos_de(hoja),
            cobro=cobro_inicial(hoja.forma_pago),
            aviso_activo=hoja.telefono is not None,  # RN-08
        )
        sesion.add(parada)
        sesion.flush()
        nuevos += recorrido.alta_reimportada(parada.id, hoja.orden, recibido_en)
    nuevos += recorrido.reaplicar_llegando(recibido_en)
    _guardar(sesion, ruta, recorrido, nuevos)
    return plan


def _datos_de(hoja: ParadaLeida) -> dict[str, object]:
    return {
        "hora_aprox": hoja.hora,
        "direccion": hoja.direccion,
        "localidad": hoja.localidad,
        "comentario": hoja.comentario,
        "forma_pago": hoja.forma_pago,
        "reprogramado": hoja.reprogramado,
        "tipo_cliente": hoja.tipo_cliente,
    }


def _actualizar(sesion: Session, parada: Parada, hoja: ParadaLeida) -> None:
    """Pone los datos de la hoja en la parada y su pedido, sin tocar estado ni historial."""
    pedido = sesion.get(Pedido, parada.pedido_id)
    assert pedido is not None
    tenia_telefono = pedido.telefono is not None
    pedido.nombre = hoja.cliente
    pedido.telefono = hoja.telefono
    for campo, valor in _datos_de(hoja).items():
        setattr(parada, campo, valor)
    # RN-13: el cobro que ya cargó el repartidor (SI/NO) se respeta; solo se ajusta el inicial.
    if hoja.forma_pago is FormaPago.EFECTIVO and parada.cobro is Cobro.NO_APLICA:
        parada.cobro = Cobro.SIN_DATO
    elif hoja.forma_pago is not FormaPago.EFECTIVO and parada.cobro is Cobro.SIN_DATO:
        parada.cobro = Cobro.NO_APLICA
    # RN-08: el aviso lo decide el panel; solo se apaga si se quedó sin teléfono y se prende
    # cuando aparece el teléfono de una parada que no lo tenía.
    if hoja.telefono is None:
        parada.aviso_activo = False
    elif not tenia_telefono:
        parada.aviso_activo = True
    sesion.flush()
