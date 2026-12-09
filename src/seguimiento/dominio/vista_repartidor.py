"""Vista del recorrido del repartidor (HU-08; SRS RF-16, RF-21): enlaces y etiquetas.

Funciones puras: sin base de datos ni web (RNF-31).
"""

import re
from urllib.parse import quote, urlencode

from seguimiento.dominio.entidades import EstadoParada, FormaPago
from seguimiento.dominio.telefono import normalizar_telefono

_NO_DIGITO = re.compile(r"\D")
_MIN_DIGITOS_LLAMABLES = 6
_ABIERTAS = (EstadoParada.PROGRAMADA, EstadoParada.EN_CAMINO, EstadoParada.LLEGANDO)


def url_maps(direccion: str | None, localidad: str | None) -> str | None:
    """Navegación de Google Maps hacia `<dirección>, <localidad>, Buenos Aires, Argentina`.

    Sin dirección no hay a dónde ir: devuelve None. Sin localidad usa solo la dirección.
    """
    calle = (direccion or "").strip()
    if not calle:
        return None
    lugar = (localidad or "").strip()
    if lugar and calle.casefold().endswith(lugar.casefold()):
        lugar = ""  # "Calle 1, Pilar" ya la trae: no repetirla
    partes = [calle, lugar, "Buenos Aires", "Argentina"]
    destino = ", ".join(p for p in partes if p)
    consulta = urlencode({"api": "1", "destination": destino}, quote_via=quote)
    return f"https://www.google.com/maps/dir/?{consulta}"


def url_telefono(crudo: str | None) -> str | None:
    """Enlace `tel:` para llamar con un toque, o None si no hay un número que se pueda marcar.

    Un número válido (RN-09) se marca con +54; uno que no lo es (por ejemplo sin código de
    área) se marca tal cual si tiene dígitos suficientes, porque el repartidor igual puede
    llamar.
    """
    diez = normalizar_telefono(crudo)
    if diez is not None:
        return f"tel:+54{diez}"
    digitos = _NO_DIGITO.sub("", crudo or "")
    return f"tel:{digitos}" if len(digitos) >= _MIN_DIGITOS_LLAMABLES else None


def cobrar_efectivo(forma_pago: FormaPago, estado: EstadoParada) -> bool:
    """La etiqueta "COBRAR EFECTIVO" va en las paradas de efectivo que todavía están abiertas."""
    return forma_pago is FormaPago.EFECTIVO and estado in _ABIERTAS


def puede_entregar(estado: EstadoParada) -> bool:
    """El botón "Entregado" va en las paradas abiertas (CU-13).

    Incluye PROGRAMADA: si la ruta todavía no salió, la primera entrega la hace salir (HU-04).
    """
    return estado in _ABIERTAS
