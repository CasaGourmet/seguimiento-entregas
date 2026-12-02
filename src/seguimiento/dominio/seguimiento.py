"""Página de seguimiento del cliente (HU-14; SRS RF-25, RF-26, RN-14, RN-15, CU-18).

Reglas puras, sin base de datos ni web (RNF-31): qué texto ve el cliente, cuándo vence su link y
qué datos se pueden mostrar. Lo que NO está acá no se muestra (RN-14): nombre, dirección completa,
teléfono, motivo de no entrega, repartidor ni otros pedidos.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from seguimiento.dominio.entidades import EstadoParada
from seguimiento.dominio.franja import calcular_franja
from seguimiento.dominio.tiempo import ART, a_art

# RN-15: el link de seguimiento vence 3 días después de que la parada llega a un estado final.
DURACION_DESPUES_DEL_FINAL = timedelta(days=3)

ESTADOS_FINALES = frozenset(
    {EstadoParada.ENTREGADA, EstadoParada.NO_ENTREGADA, EstadoParada.QUITADA}
)

# §10.1, columna "Lo ve el cliente como". PROGRAMADA no tiene texto en el SRS porque el cliente
# recibe el link cuando la ruta sale; si igual lo abre antes, ve que todavía no salió.
TEXTO_CLIENTE = {
    EstadoParada.PROGRAMADA: "Tu pedido todavía no salió",
    EstadoParada.EN_CAMINO: "Tu pedido salió",
    EstadoParada.LLEGANDO: "Tu pedido está llegando, sos la próxima entrega",
    EstadoParada.ENTREGADA: "Entregado",
    EstadoParada.NO_ENTREGADA: "Hubo un problema con la entrega. Te vamos a contactar.",
    EstadoParada.QUITADA: "Hubo un cambio en tu entrega. Te vamos a contactar.",
}

# CU-18 FA-1: sin ningún otro dato. Es el mismo para un link inexistente, vencido o revocado
# (RNF-18); la página agrega debajo cómo escribir a Casa Gourmet (UX-03).
TEXTO_NO_DISPONIBLE = "Este link ya no está disponible."


def vencimiento_seguimiento(
    estado: EstadoParada, llego_al_final: datetime | None, fecha_ruta: date
) -> datetime | None:
    """Cuándo deja de servir el link (RN-15). None = no vence mientras la parada siga abierta.

    Se calcula cada vez con el estado actual, así que si la parada se reabre (una corrección del
    panel o un deshacer) el vencimiento se anula solo. Si no se sabe cuándo llegó al estado final
    (no hay evento), se cuenta desde el fin del día de la ruta.
    """
    if estado not in ESTADOS_FINALES:
        return None
    desde = llego_al_final or datetime.combine(fecha_ruta, time(23, 59, 59), tzinfo=ART)
    return desde + DURACION_DESPUES_DEL_FINAL


def seguimiento_vigente(
    revocado_en: datetime | None, vence_en: datetime | None, ahora: datetime
) -> bool:
    if revocado_en is not None and revocado_en <= ahora:
        return False
    return vence_en is None or ahora <= vence_en


def url_seguimiento(base_publica: str, token: str) -> str:
    return f"{base_publica.rstrip('/')}/s/{token}"


@dataclass(frozen=True)
class VistaCliente:
    """Todo lo que la página del cliente puede mostrar. Nada más (RN-14, RNF-26)."""

    comprobante: str
    localidad: str | None
    fecha: str  # dd/mm/aaaa (RN-19)
    estado: str
    estado_texto: str
    franja: str | None  # "entre las 10:30 y las 12:30" o "durante el día"; None si ya terminó
    actualizado: str | None  # último cambio de estado en ART: "HH:MM", o con fecha si fue otro día
    final: bool


def _hora_del_cambio(momento: datetime | None, fecha_ruta: date) -> str | None:
    if momento is None:
        return None
    local = a_art(momento)
    return f"{local:%H:%M}" if local.date() == fecha_ruta else f"{local:%d/%m/%Y %H:%M}"


def vista_cliente(
    *,
    comprobante: str,
    localidad: str | None,
    fecha_ruta: date,
    estado: EstadoParada,
    hora_aprox: time | None,
    ultimo_cambio: datetime | None,
) -> VistaCliente:
    final = estado in ESTADOS_FINALES
    return VistaCliente(
        comprobante=comprobante,
        localidad=(localidad or "").strip() or None,
        fecha=f"{fecha_ruta:%d/%m/%Y}",
        estado=estado.value,
        estado_texto=TEXTO_CLIENTE[estado],
        # La franja sirve mientras se espera el pedido (RF-26); después confunde.
        franja=None if final else calcular_franja(hora_aprox).texto,
        actualizado=_hora_del_cambio(ultimo_cambio, fecha_ruta),
        final=final,
    )
