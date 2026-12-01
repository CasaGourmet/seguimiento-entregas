"""Resumen y edición de cobros en efectivo (HU-17; SRS RF-32, RF-33, RN-13, CU-11).

Reglas puras, sin base de datos ni web (RNF-31): qué paradas cuentan en los totales, cuándo se
puede editar un cobro y cómo se escribe el cambio en el historial.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from seguimiento.dominio.entidades import Cobro, EstadoParada, FormaPago

TEXTO_COBRO = {
    Cobro.SI: "Sí",
    Cobro.NO: "No",
    Cobro.SIN_DATO: "Sin dato",
    Cobro.NO_APLICA: "No aplica",
}

# El repartidor responde Sí o No; "Sin dato" es lo que deja el panel al cerrar en tanda (RN-13).
# Volver a "Sin dato" también se puede: es deshacer una carga equivocada.
COBROS_EDITABLES = (Cobro.SI, Cobro.NO, Cobro.SIN_DATO)


class CobroNoEditable(ValueError):
    """El cobro de esa parada no se puede editar (RN-13)."""


@dataclass(frozen=True, slots=True)
class TotalesCobro:
    """Cuántas entregas en efectivo hay por cada respuesta, más las que todavía no se entregaron.

    Solo las ENTREGADA cuentan en Sí / No / Sin dato: el cobro de una parada que sigue abierta o
    que no se entregó no es un dato de lo que rinde el repartidor.
    """

    si: int = 0
    no: int = 0
    sin_dato: int = 0
    sin_entregar: int = 0

    @property
    def entregadas(self) -> int:
        return self.si + self.no + self.sin_dato


def totales(paradas: Iterable[tuple[EstadoParada, Cobro]]) -> TotalesCobro:
    si = no = sin_dato = sin_entregar = 0
    for estado, cobro in paradas:
        if estado is not EstadoParada.ENTREGADA:
            sin_entregar += 1
        elif cobro is Cobro.SI:
            si += 1
        elif cobro is Cobro.NO:
            no += 1
        else:
            sin_dato += 1
    return TotalesCobro(si, no, sin_dato, sin_entregar)


def validar_edicion(forma_pago: FormaPago, estado: EstadoParada, nuevo: Cobro) -> None:
    """RN-13: solo las paradas en EFECTIVO tienen cobro, y solo tiene sentido si se entregó."""
    if forma_pago is not FormaPago.EFECTIVO:
        raise CobroNoEditable("Solo las paradas en efectivo tienen cobro")
    if estado is not EstadoParada.ENTREGADA:
        raise CobroNoEditable("El cobro se edita cuando la parada está entregada")
    if nuevo not in COBROS_EDITABLES:
        raise CobroNoEditable("El cobro tiene que ser Sí, No o Sin dato")


def texto_edicion(anterior: str, nuevo: str) -> str:
    """'Cobro editado: Sin dato → Sí' para el historial de la parada."""

    def _texto(valor: str) -> str:
        try:
            return TEXTO_COBRO[Cobro(valor)]
        except (ValueError, KeyError):
            return valor

    return f"Cobro editado: {_texto(anterior)} → {_texto(nuevo)}"
