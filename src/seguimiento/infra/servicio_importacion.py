"""Guarda en la base una hoja de ruta ya leída y validada (CU-02, RF-05, RF-06).

`importar` trabaja dentro de la transacción de la sesión que recibe y NO confirma: quien llama
hace `commit()` o `rollback()`. Con cualquiera de los dos queda todo o no queda nada (la
importación es atómica). El archivo original nunca llega acá: solo los datos extraídos (RNF-23).
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import Cobro, EstadoRuta, FormaPago, normalizar_repartidor
from seguimiento.dominio.hoja_ruta import Advertencia, ErrorImportacion, Lectura, RutaLeida
from seguimiento.infra.modelos import Importacion, Parada, Pedido, Ruta
from seguimiento.infra.servicio_recorrido import alta_parada

ADVERTENCIAS_POR_SOLAPA = dict[str, list[Advertencia]]


def _como_dd_mm(ruta: RutaLeida) -> str:
    return f"{ruta.fecha:%d/%m} de {ruta.repartidor}"


def revisar_contra_la_base(
    sesion: Session, lectura: Lectura
) -> tuple[list[ErrorImportacion], ADVERTENCIAS_POR_SOLAPA]:
    """Lo que solo se sabe mirando la base.

    Error: ya existe una ruta de esa fecha y repartidor (CU-03, la reimportación, todavía no
    está disponible). Advertencia (RN-06): el comprobante ya está en otra ruta no cerrada.
    """
    errores: list[ErrorImportacion] = []
    advertencias: ADVERTENCIAS_POR_SOLAPA = {}
    for ruta in lectura.rutas:
        existente = sesion.scalar(
            select(Ruta.id).where(
                Ruta.fecha == ruta.fecha,
                Ruta.repartidor_normalizado == normalizar_repartidor(ruta.repartidor),
            )
        )
        if existente is not None:
            errores.append(
                ErrorImportacion(
                    ruta.solapa,
                    None,
                    f"ya existe la ruta del {_como_dd_mm(ruta)}: reimportarla todavía no está "
                    "disponible (CU-03)",
                )
            )
        por_comprobante = {p.comprobante: p.fila for p in ruta.paradas}
        if not por_comprobante:
            continue
        abiertas = sesion.execute(
            select(Pedido.comprobante, Ruta.fecha, Ruta.repartidor)
            .join(Parada, Parada.pedido_id == Pedido.id)
            .join(Ruta, Ruta.id == Parada.ruta_id)
            .where(Pedido.comprobante.in_(por_comprobante), Ruta.estado != EstadoRuta.CERRADA)
        ).all()
        for comprobante, fecha, repartidor in abiertas:
            if (fecha, repartidor) == (ruta.fecha, ruta.repartidor):
                continue
            advertencias.setdefault(ruta.solapa, []).append(
                Advertencia(
                    por_comprobante[comprobante],
                    f"el comprobante {comprobante} ya está en otra ruta abierta "
                    f"({fecha:%d/%m} de {repartidor})",
                )
            )
    return errores, advertencias


def importar(
    sesion: Session,
    lectura: Lectura,
    usuario_id: int,
    nombre_archivo: str | None,
    recibido_en: datetime,
) -> list[Ruta]:
    """Crea la importación, las rutas, los pedidos que no existían y las paradas PROGRAMADA.

    Cada parada nace con su evento de alta (origen IMPORTACION). No confirma la transacción.
    """
    if not lectura.importable:
        raise ValueError("La lectura tiene errores: no se puede importar (RF-06)")
    importacion = Importacion(usuario_id=usuario_id, nombre_archivo=nombre_archivo)
    sesion.add(importacion)
    sesion.flush()
    creadas = []
    for leida in lectura.rutas:
        ruta = Ruta(
            fecha=leida.fecha,
            repartidor=leida.repartidor,
            hora_salida=leida.hora_salida,
            lugar_salida=leida.lugar_salida,
            entregas_declaradas=leida.entregas_declaradas,
            importacion_id=importacion.id,
        )
        sesion.add(ruta)
        sesion.flush()
        for p in leida.paradas:
            pedido = sesion.scalar(select(Pedido).where(Pedido.comprobante == p.comprobante))
            if pedido is None:
                pedido = Pedido(comprobante=p.comprobante)
                sesion.add(pedido)
            pedido.nombre = p.cliente
            pedido.telefono = p.telefono
            sesion.flush()
            alta_parada(
                sesion,
                ruta.id,
                pedido.id,
                p.orden,
                recibido_en,
                hora_aprox=p.hora,
                direccion=p.direccion,
                localidad=p.localidad,
                comentario=p.comentario,
                forma_pago=p.forma_pago,
                # RN-13: solo el efectivo tiene cobro, y empieza sin dato.
                cobro=Cobro.SIN_DATO if p.forma_pago is FormaPago.EFECTIVO else Cobro.NO_APLICA,
                reprogramado=p.reprogramado,
                # RN-08: aviso activo por defecto con teléfono válido.
                aviso_activo=p.telefono is not None,
            )
        creadas.append(ruta)
    return creadas
