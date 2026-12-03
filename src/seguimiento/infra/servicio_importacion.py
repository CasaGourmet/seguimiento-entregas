"""Guarda en la base una hoja de ruta ya leída y validada (CU-02, RF-05, RF-06).

`importar` trabaja dentro de la transacción de la sesión que recibe y NO confirma: quien llama
hace `commit()` o `rollback()`. Con cualquiera de los dos queda todo o no queda nada (la
importación es atómica). El archivo original nunca llega acá: solo los datos extraídos (RNF-23).
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import EstadoRuta, normalizar_repartidor
from seguimiento.dominio.hoja_ruta import Advertencia, ErrorImportacion, Lectura, RutaLeida
from seguimiento.dominio.reimportacion import PlanReimportacion
from seguimiento.infra.modelos import Importacion, Parada, Pedido, Ruta
from seguimiento.infra.servicio_recorrido import alta_parada
from seguimiento.infra.servicio_reimportacion import (
    cobro_inicial,
    pedido_de,
    plan_para,
    reimportar_ruta,
)

ADVERTENCIAS_POR_SOLAPA = dict[str, list[Advertencia]]


def _existente(sesion: Session, ruta: RutaLeida) -> Ruta | None:
    """La ruta ya guardada con esa fecha y repartidor (RN-07), si hay."""
    return sesion.scalar(
        select(Ruta).where(
            Ruta.fecha == ruta.fecha,
            Ruta.repartidor_normalizado == normalizar_repartidor(ruta.repartidor),
        )
    )


def planes_de_reimportacion(sesion: Session, lectura: Lectura) -> dict[str, PlanReimportacion]:
    """Por solapa, qué cambiaría en las rutas que ya existen (CU-03). No escribe nada."""
    planes: dict[str, PlanReimportacion] = {}
    for ruta in lectura.rutas:
        existente = _existente(sesion, ruta)
        if existente is not None:
            planes[ruta.solapa] = plan_para(sesion, existente, ruta)
    return planes


def revisar_contra_la_base(
    sesion: Session, lectura: Lectura
) -> tuple[list[ErrorImportacion], ADVERTENCIAS_POR_SOLAPA]:
    """Lo que solo se sabe mirando la base.

    Una ruta que ya existe no es un error: se reimporta (CU-03, ver `planes_de_reimportacion`).
    Advertencia (RN-06): el comprobante ya está en otra ruta no cerrada.
    """
    errores: list[ErrorImportacion] = []
    advertencias: ADVERTENCIAS_POR_SOLAPA = {}
    for ruta in lectura.rutas:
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
            if fecha == ruta.fecha and normalizar_repartidor(repartidor) == normalizar_repartidor(
                ruta.repartidor
            ):
                continue
            advertencias.setdefault(ruta.solapa, []).append(
                Advertencia(
                    por_comprobante[comprobante],
                    f"el comprobante {comprobante} ya está en otra ruta abierta "
                    f"({fecha:%d/%m} de {repartidor})",
                )
            )
    return errores, advertencias


@dataclass(frozen=True, slots=True)
class ResultadoRuta:
    ruta: Ruta
    # None si la ruta es nueva; si ya existía, qué se cambió en ella (CU-03).
    reimportacion: PlanReimportacion | None


def importar(
    sesion: Session,
    lectura: Lectura,
    usuario_id: int,
    nombre_archivo: str | None,
    recibido_en: datetime,
) -> list[Ruta]:
    """Crea la importación y guarda cada ruta; ver `importar_con_resumen`."""
    return [
        r.ruta
        for r in importar_con_resumen(sesion, lectura, usuario_id, nombre_archivo, recibido_en)
    ]


def importar_con_resumen(
    sesion: Session,
    lectura: Lectura,
    usuario_id: int,
    nombre_archivo: str | None,
    recibido_en: datetime,
) -> list[ResultadoRuta]:
    """Crea la importación y, por cada solapa, la ruta nueva o la reimportación de la existente.

    En una ruta nueva cada parada nace PROGRAMADA con su evento de alta (origen IMPORTACION);
    una ruta que ya existía se reimporta conservando estados e historial (CU-03). No confirma
    la transacción.
    """
    if not lectura.importable:
        raise ValueError("La lectura tiene errores: no se puede importar (RF-06)")
    importacion = Importacion(usuario_id=usuario_id, nombre_archivo=nombre_archivo)
    sesion.add(importacion)
    sesion.flush()
    resultados = []
    for leida in lectura.rutas:
        existente = _existente(sesion, leida)
        if existente is not None:
            plan = reimportar_ruta(sesion, existente.id, leida, recibido_en)
            resultados.append(ResultadoRuta(existente, plan))
            continue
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
            pedido = pedido_de(sesion, p)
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
                cobro=cobro_inicial(p.forma_pago),
                reprogramado=p.reprogramado,
                tipo_cliente=p.tipo_cliente,
                # RN-08: aviso activo por defecto con teléfono válido.
                aviso_activo=p.telefono is not None,
            )
        resultados.append(ResultadoRuta(ruta, None))
    return resultados
