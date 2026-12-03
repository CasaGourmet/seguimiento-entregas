"""Transiciones permitidas de una parada (SRS §10.2).

Cualquier otra transición se rechaza con `TransicionInvalida` (mensaje explícito).
"""

from seguimiento.dominio.entidades import EstadoParada, MotivoNoEntrega, OrigenEvento

E = EstadoParada
O = OrigenEvento  # noqa: E741

_CIERRES = (E.ENTREGADA, E.NO_ENTREGADA)
_ABIERTAS = (E.EN_CAMINO, E.LLEGANDO)

# (estado anterior | None para el alta, estado nuevo) -> quiénes pueden hacerla (§10.2).
TRANSICIONES: dict[tuple[EstadoParada | None, EstadoParada], frozenset[OrigenEvento]] = {
    (None, E.PROGRAMADA): frozenset({O.IMPORTACION}),
    (E.PROGRAMADA, E.EN_CAMINO): frozenset({O.PANEL, O.AUTOMATICO, O.IMPORTACION}),
    # "Voy a esta": el repartidor elige otra parada como la próxima (RN-12 bis).
    (E.EN_CAMINO, E.LLEGANDO): frozenset({O.AUTOMATICO, O.REPARTIDOR}),
    (E.LLEGANDO, E.EN_CAMINO): frozenset({O.AUTOMATICO}),
    **{(d, h): frozenset({O.REPARTIDOR, O.PANEL}) for d in _ABIERTAS for h in _CIERRES},
    **{(d, E.EN_CAMINO): frozenset({O.REPARTIDOR, O.PANEL}) for d in _CIERRES},
    **{(d, E.QUITADA): frozenset({O.IMPORTACION}) for d in (E.PROGRAMADA, *_ABIERTAS)},
    (E.QUITADA, E.PROGRAMADA): frozenset({O.IMPORTACION}),
    (E.QUITADA, E.EN_CAMINO): frozenset({O.IMPORTACION}),
    (E.ENTREGADA, E.NO_ENTREGADA): frozenset({O.PANEL}),
    (E.NO_ENTREGADA, E.ENTREGADA): frozenset({O.PANEL}),
}


class TransicionInvalida(ValueError):
    """La transición no está en la tabla §10.2 o le falta el motivo."""


def validar_transicion(
    desde: EstadoParada | None,
    hacia: EstadoParada,
    origen: OrigenEvento,
    motivo: MotivoNoEntrega | None = None,
) -> None:
    quienes = TRANSICIONES.get((desde, hacia))
    nombre_desde = desde.value if desde else "alta"
    if quienes is None or origen not in quienes:
        raise TransicionInvalida(
            f"Transición no permitida: {nombre_desde} → {hacia.value} por {origen.value}"
        )
    if hacia is E.NO_ENTREGADA and motivo is None:
        raise TransicionInvalida("NO_ENTREGADA exige un motivo")
    if hacia is not E.NO_ENTREGADA and motivo is not None:
        raise TransicionInvalida(f"El motivo solo corresponde a NO_ENTREGADA, no a {hacia.value}")
