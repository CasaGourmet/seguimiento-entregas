"""RN-12: como máximo una parada LLEGANDO por ruta. Función pura, sin estado.

RN-12 bis ("Voy a esta"): si el repartidor eligió a mano cuál es la próxima, esa se respeta
hasta que cierre otra parada; después vuelve a mandar el orden de la hoja.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from seguimiento.dominio.entidades import EstadoParada

_ABIERTAS = (EstadoParada.EN_CAMINO, EstadoParada.LLEGANDO)


@dataclass(frozen=True, slots=True)
class ParadaAbierta:
    """Foto de una parada: id, orden en la ruta y estado actual."""

    id: int
    orden: int
    estado: EstadoParada


def cambios_llegando(
    paradas: Sequence[ParadaAbierta],
    ultima_cerrada: int | None,
    preferida: int | None = None,
) -> list[tuple[int, EstadoParada]]:
    """Cambios de estado (parada, estado nuevo) que deja RN-12 cumplida.

    `ultima_cerrada` es el orden de la última parada cerrada (k); `None` al salir la ruta.
    Elige la primera abierta con orden > k; si no hay, la primera abierta; si no hay
    ninguna, ninguna. Una LLEGANDO que no es la elegida vuelve a EN_CAMINO (primero, así
    nunca hay dos LLEGANDO a la vez). Si ya está todo bien devuelve una lista vacía.

    `preferida` es el id de la parada que el repartidor eligió con "Voy a esta": si sigue
    abierta, es la elegida aunque no le toque por orden.
    """
    abiertas = sorted((p for p in paradas if p.estado in _ABIERTAS), key=lambda p: p.orden)
    if not abiertas:
        return []
    mayores = [p for p in abiertas if ultima_cerrada is not None and p.orden > ultima_cerrada]
    elegida = next(
        (p for p in abiertas if p.id == preferida), mayores[0] if mayores else abiertas[0]
    )
    cambios = [
        (p.id, EstadoParada.EN_CAMINO)
        for p in abiertas
        if p.estado is EstadoParada.LLEGANDO and p.id != elegida.id
    ]
    if elegida.estado is not EstadoParada.LLEGANDO:
        cambios.append((elegida.id, EstadoParada.LLEGANDO))
    return cambios
