"""Vista del recorrido del repartidor (HU-08; SRS RF-16, RF-21, RF-21 bis): enlaces y etiquetas.

Funciones puras: sin base de datos ni web (RNF-31).
"""

import re
from urllib.parse import quote, urlencode

from seguimiento.dominio.entidades import EstadoParada, FormaPago
from seguimiento.dominio.telefono import normalizar_telefono
from seguimiento.dominio.texto import normalizar

_NO_DIGITO = re.compile(r"\D")
_MIN_DIGITOS_LLAMABLES = 6
_ABIERTAS = (EstadoParada.PROGRAMADA, EstadoParada.EN_CAMINO, EstadoParada.LLEGANDO)


# Google Maps abre como mucho 9 paradas intermedias más el destino en la app y en la web de
# escritorio (en el navegador del celular, solo 3). Y una dirección de Maps no puede pasar de
# 2.048 caracteres. Ver https://developers.google.com/maps/documentation/urls/get-started
MAX_PARADAS_MAPS = 10
MAX_LARGO_URL_MAPS = 2048


# Lo que identifica la unidad dentro del edificio o del barrio ("piso 3", "Dpto. 8", "9° A",
# "UF 191"). Al repartidor le sirve, pero a Google Maps lo confunde: en la hoja real del
# 11/12/2026 una dirección de CABA con "9° A" terminó en una calle de nombre parecido en
# Hurlingham, y con "piso 3" o "12° A o B" Maps no encontró la dirección. Va solo en el destino
# de Maps; la vista sigue mostrando la dirección completa.
_UNIDAD = r"(?:(?:piso|pb|dpto|depto|dto|departamento|uf|lote)\b\.?|p\.|u\.f\.|\d+\s*[°º])"
_SEGMENTO_UNIDAD = re.compile(rf"^{_UNIDAD}", re.IGNORECASE)
_UNIDAD_AL_FINAL = re.compile(rf"\s+{_UNIDAD}.*$", re.IGNORECASE)
# "CABA, Buenos Aires" hace que Maps busque también en la provincia; así no hay dudas.
_CABA = {"caba", "c.a.b.a.", "capital", "capital federal", "ciudad autonoma de buenos aires"}
_CIUDAD = "Ciudad Autónoma de Buenos Aires"


def _sin_unidad(calle: str) -> str:
    """Saca piso, departamento, UF y similares: los segmentos entre comas que empiezan con eso
    y lo que venga a partir de eso dentro de un segmento ("Bº Altos del Sol UF 191")."""
    segmentos = [s.strip() for s in calle.split(",")]
    quedan = [segmentos[0]]
    for segmento in segmentos[1:]:
        if segmento and not _SEGMENTO_UNIDAD.match(segmento):
            quedan.append(segmento)
    quedan = [_UNIDAD_AL_FINAL.sub("", s).strip() or s for s in quedan]
    return ", ".join(s for s in quedan if s)


def _es_caba(lugar: str) -> bool:
    return normalizar(lugar) in _CABA


def destino_maps(direccion: str | None, localidad: str | None) -> str | None:
    """`<calle y número>, <localidad>, Buenos Aires, Argentina`, como lo busca Google Maps.

    La localidad que viene después de " - " en la dirección no se repite, el piso y el
    departamento no van, y CABA se escribe "Ciudad Autónoma de Buenos Aires, Argentina".
    Sin dirección no hay a dónde ir: devuelve None. Sin localidad usa solo la dirección.
    """
    calle = " ".join((direccion or "").split())
    if not calle:
        return None
    lugar = (localidad or "").strip()
    if " - " in calle:
        calle, al_final = (parte.strip() for parte in calle.rsplit(" - ", 1))
        lugar = lugar or al_final
    elif lugar and calle.casefold().endswith(lugar.casefold()):
        calle = calle[: -len(lugar)].rstrip(" ,")  # "Calle 1, Pilar" ya la trae
    calle = _sin_unidad(calle) or calle
    if lugar and _es_caba(lugar):
        return ", ".join([calle, _CIUDAD, "Argentina"])
    partes = [calle, lugar, "Buenos Aires", "Argentina"]
    return ", ".join(p for p in partes if p)


def url_maps(direccion: str | None, localidad: str | None) -> str | None:
    """Navegación de Google Maps hacia el destino de `destino_maps`, o None sin dirección."""
    destino = destino_maps(direccion, localidad)
    if destino is None:
        return None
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
