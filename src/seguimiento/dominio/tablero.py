"""Tablero del día (HU-03; SRS RF-10): textos y estados que se muestran por ruta y por parada.

Funciones puras: sin base de datos ni web (RNF-31).
"""

from collections.abc import Mapping
from enum import StrEnum

from seguimiento.dominio.entidades import Cobro, EstadoParada, FormaPago


class EstadoAviso(StrEnum):
    PENDIENTE = "PENDIENTE"
    ENVIADO = "ENVIADO"
    DESACTIVADO = "DESACTIVADO"
    SIN_TELEFONO = "SIN_TELEFONO"


TEXTO_AVISO = {
    EstadoAviso.PENDIENTE: "Pendiente",
    EstadoAviso.ENVIADO: "Enviado",
    EstadoAviso.DESACTIVADO: "Desactivado",
    EstadoAviso.SIN_TELEFONO: "Sin teléfono",
}

TEXTO_ESTADO = {
    EstadoParada.PROGRAMADA: "Programada",
    EstadoParada.EN_CAMINO: "En camino",
    EstadoParada.LLEGANDO: "Llegando",
    EstadoParada.ENTREGADA: "Entregada",
    EstadoParada.NO_ENTREGADA: "No entregada",
    EstadoParada.QUITADA: "Quitada",
}

# Orden y texto (singular, plural) del resumen: "3 entregadas, 1 llegando, 22 en camino".
_RESUMEN: tuple[tuple[EstadoParada, str, str], ...] = (
    (EstadoParada.ENTREGADA, "entregada", "entregadas"),
    (EstadoParada.NO_ENTREGADA, "no entregada", "no entregadas"),
    (EstadoParada.LLEGANDO, "llegando", "llegando"),
    (EstadoParada.EN_CAMINO, "en camino", "en camino"),
    (EstadoParada.PROGRAMADA, "programada", "programadas"),
    (EstadoParada.QUITADA, "quitada", "quitadas"),
)


def estado_aviso(*, tiene_telefono: bool, aviso_activo: bool, enviado: bool = False) -> EstadoAviso:
    """Estado del aviso de una parada (RN-08).

    Sin teléfono válido el aviso no existe. Con teléfono, "enviado" gana sobre lo demás;
    después se distingue el desactivado a mano del pendiente. El envío lo registra HU-13:
    hasta entonces nadie pasa `enviado=True`.
    """
    if not tiene_telefono:
        return EstadoAviso.SIN_TELEFONO
    if enviado:
        return EstadoAviso.ENVIADO
    return EstadoAviso.PENDIENTE if aviso_activo else EstadoAviso.DESACTIVADO


def texto_pago(forma_pago: FormaPago, cobro: Cobro) -> str:
    """Forma de pago y, solo en efectivo, cómo va el cobro (RN-13)."""
    if forma_pago is FormaPago.EFECTIVO:
        detalle = {Cobro.SI: "cobrado", Cobro.NO: "no cobrado"}.get(cobro, "cobro sin dato")
        return f"Efectivo · {detalle}"
    return {
        FormaPago.TRANSFERENCIA: "Transferencia",
        FormaPago.ABONADO: "Abonado",
    }.get(forma_pago, "Sin dato")


def resumen_estados(conteo: Mapping[EstadoParada, int]) -> str:
    """'3 entregadas, 1 llegando, 22 en camino'; los estados en cero no se nombran."""
    partes = [
        f"{n} {singular if n == 1 else plural}"
        for estado, singular, plural in _RESUMEN
        if (n := conteo.get(estado, 0)) > 0
    ]
    return ", ".join(partes) if partes else "Sin paradas"
