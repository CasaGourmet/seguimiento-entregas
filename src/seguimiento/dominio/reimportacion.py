"""Comparar una ruta ya guardada con la hoja nueva (CU-03, RF-08). Python puro.

La clave es el comprobante (RN-07). Todo lo que sigue en la hoja se actualiza conservando su
estado y su historial; lo que ya no está se quita (QUITADA), salvo lo ya entregado o no
entregado, que se conserva con una advertencia (D11).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import time

from seguimiento.dominio.entidades import EstadoParada, FormaPago
from seguimiento.dominio.hoja_ruta import ParadaLeida
from seguimiento.dominio.tipo_cliente import TipoCliente

_CERRADAS = (EstadoParada.ENTREGADA, EstadoParada.NO_ENTREGADA)

# Campos que se comparan, en el orden en que se informan (los nombres van a los eventos).
CAMPOS = (
    "orden",
    "hora",
    "direccion",
    "telefono",
    "comentario",
    "cliente",
    "localidad",
    "forma_pago",
    "tipo_cliente",
)

# Las paradas que ya no están y no se tocan se "estacionan" lejos de los órdenes de la hoja.
DESPLAZAMIENTO_ORDEN = 1_000_000


@dataclass(frozen=True, slots=True)
class ParadaGuardada:
    """Lo guardado de una parada de la ruta, con los datos de su pedido."""

    parada_id: int
    comprobante: str
    orden: int
    estado: EstadoParada
    cliente: str | None
    hora: time | None
    direccion: str | None
    localidad: str | None
    telefono: str | None
    comentario: str | None
    forma_pago: FormaPago
    tipo_cliente: TipoCliente | None = None


@dataclass(frozen=True, slots=True)
class Cambio:
    """Una parada que sigue en la hoja pero con datos distintos."""

    parada: ParadaGuardada
    hoja: ParadaLeida
    campos: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PlanReimportacion:
    nuevas: tuple[ParadaLeida, ...] = ()
    # Estaban QUITADA y vuelven a aparecer: se reactivan (misma parada, mismo historial).
    reaparecen: tuple[tuple[ParadaGuardada, ParadaLeida], ...] = ()
    quitadas: tuple[ParadaGuardada, ...] = ()
    # ENTREGADA o NO_ENTREGADA que ya no están en la hoja: se mantienen (D11).
    cerradas_ausentes: tuple[ParadaGuardada, ...] = ()
    con_cambios: tuple[Cambio, ...] = ()
    # Paradas que siguen igual (incluye las QUITADA que siguen sin estar).
    sin_cambios: tuple[ParadaGuardada, ...] = ()
    ya_salio: bool = False

    @property
    def hay_cambios(self) -> bool:
        return bool(
            self.nuevas
            or self.reaparecen
            or self.quitadas
            or self.cerradas_ausentes
            or self.con_cambios
        )


def _vacio_a_none(valor: str | None) -> str | None:
    return valor or None


def campos_distintos(guardada: ParadaGuardada, hoja: ParadaLeida) -> tuple[str, ...]:
    """Qué campos de la parada cambiaron respecto de la hoja nueva."""
    nuevos = {
        "orden": hoja.orden,
        "hora": hoja.hora,
        "direccion": _vacio_a_none(hoja.direccion),
        "telefono": hoja.telefono,
        "comentario": _vacio_a_none(hoja.comentario),
        "cliente": _vacio_a_none(hoja.cliente),
        "localidad": _vacio_a_none(hoja.localidad),
        "forma_pago": hoja.forma_pago,
        "tipo_cliente": hoja.tipo_cliente,
    }
    actuales = {
        "orden": guardada.orden,
        "hora": guardada.hora,
        "direccion": _vacio_a_none(guardada.direccion),
        "telefono": guardada.telefono,
        "comentario": _vacio_a_none(guardada.comentario),
        "cliente": _vacio_a_none(guardada.cliente),
        "localidad": _vacio_a_none(guardada.localidad),
        "forma_pago": guardada.forma_pago,
        "tipo_cliente": guardada.tipo_cliente,
    }
    return tuple(c for c in CAMPOS if actuales[c] != nuevos[c])


def comparar(
    guardadas: Sequence[ParadaGuardada], leidas: Sequence[ParadaLeida], *, ya_salio: bool = False
) -> PlanReimportacion:
    por_comprobante = {g.comprobante: g for g in guardadas}
    en_hoja = {p.comprobante for p in leidas}

    nuevas: list[ParadaLeida] = []
    reaparecen: list[tuple[ParadaGuardada, ParadaLeida]] = []
    con_cambios: list[Cambio] = []
    sin_cambios: list[ParadaGuardada] = []
    for hoja in leidas:
        guardada = por_comprobante.get(hoja.comprobante)
        if guardada is None:
            nuevas.append(hoja)
        elif guardada.estado is EstadoParada.QUITADA:
            reaparecen.append((guardada, hoja))
        else:
            campos = campos_distintos(guardada, hoja)
            if campos:
                con_cambios.append(Cambio(guardada, hoja, campos))
            else:
                sin_cambios.append(guardada)

    quitadas: list[ParadaGuardada] = []
    cerradas_ausentes: list[ParadaGuardada] = []
    for guardada in sorted(guardadas, key=lambda g: (g.orden, g.parada_id)):
        if guardada.comprobante in en_hoja:
            continue
        if guardada.estado is EstadoParada.QUITADA:
            sin_cambios.append(guardada)
        elif guardada.estado in _CERRADAS:
            cerradas_ausentes.append(guardada)
        else:
            quitadas.append(guardada)

    return PlanReimportacion(
        nuevas=tuple(nuevas),
        reaparecen=tuple(reaparecen),
        quitadas=tuple(quitadas),
        cerradas_ausentes=tuple(cerradas_ausentes),
        con_cambios=tuple(con_cambios),
        sin_cambios=tuple(sin_cambios),
        ya_salio=ya_salio,
    )


def ordenes_finales(
    guardadas: Sequence[ParadaGuardada], leidas: Sequence[ParadaLeida]
) -> dict[int, int]:
    """Orden que queda en cada parada ya guardada (id -> orden), sin repetir ninguno.

    Las que siguen en la hoja toman el orden de la hoja. Las que ya no están conservan el suyo
    si nadie lo usa; si no, pasan a un orden libre al final, para no chocar con la restricción
    de orden único por ruta (una parada quitada no se borra, pero tampoco debe estorbar).
    """
    de_la_hoja = {p.comprobante: p.orden for p in leidas}
    usados = set(de_la_hoja.values())
    finales: dict[int, int] = {}
    ausentes: list[ParadaGuardada] = []
    for g in guardadas:
        if g.comprobante in de_la_hoja:
            finales[g.parada_id] = de_la_hoja[g.comprobante]
        else:
            ausentes.append(g)
    siguiente = max([*usados, *(g.orden for g in guardadas)], default=-1) + 1
    for g in sorted(ausentes, key=lambda g: (g.orden, g.parada_id)):
        if g.orden in usados:
            finales[g.parada_id] = siguiente
            usados.add(siguiente)
            siguiente += 1
        else:
            finales[g.parada_id] = g.orden
            usados.add(g.orden)
    return finales
