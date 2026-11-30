"""Aviso de "salió" al cliente por WhatsApp (HU-13; SRS CU-07, RF-23, RF-24, RN-08, RN-09, RN-16).

El sistema NO manda mensajes: arma el texto aprobado y el link https://wa.me/..., y una persona
aprieta Enviar en el WhatsApp de Casa Gourmet (SRS §14.2). Funciones puras: sin base ni web.
"""

from urllib.parse import quote

from seguimiento.dominio.entidades import EstadoParada, EstadoRuta
from seguimiento.dominio.franja import Franja
from seguimiento.dominio.telefono import telefono_whatsapp

_PREFIJO_PARTICULAR = "particular "
ESTADOS_AVISABLES = frozenset({EstadoParada.EN_CAMINO, EstadoParada.LLEGANDO})


def nombre_para_aviso(razon_social: str | None) -> str | None:
    """Razón social sin el prefijo "Particular " (RN-16). None si no queda nada."""
    nombre = " ".join((razon_social or "").split())
    if nombre.casefold() == _PREFIJO_PARTICULAR.strip():
        return None
    if nombre.casefold().startswith(_PREFIJO_PARTICULAR):
        nombre = nombre[len(_PREFIJO_PARTICULAR) :].strip()
    return nombre or None


def texto_aviso(nombre: str | None, franja: Franja, link: str) -> str:
    """Texto aprobado por Alejo el 19/11/2026 (RN-16).

    Sin nombre se saluda con "¡Hola!". Después del link no va punto: algunos teléfonos lo pegan
    al link y el cliente abriría una dirección que no existe. Sin el emoji del camión de RN-16:
    WhatsApp Desktop para Windows lo recibe roto ("�") cuando llega por wa.me (prueba del 30/11).
    """
    saludo = f"¡Hola {nombre}!" if nombre else "¡Hola!"
    return (
        f"{saludo} Tu pedido de Casa Gourmet ya salió. "
        f"Llega hoy {franja.texto}. Podés seguirlo acá: {link}"
    )


def url_whatsapp(telefono: str | None, texto: str) -> str | None:
    """https://wa.me/549XXXXXXXXXX?text=... o None si el teléfono no es válido (RN-09)."""
    numero = telefono_whatsapp(telefono)
    if numero is None:
        return None
    return f"https://wa.me/{numero}?text={quote(texto, safe='')}"


def motivo_no_avisable(
    *,
    estado_ruta: EstadoRuta,
    estado_parada: EstadoParada,
    telefono: str | None,
    aviso_activo: bool,
    enviado: bool,
) -> str | None:
    """Por qué no se puede mandar el aviso de esta parada, o None si se puede (CU-07).

    El orden importa: se informa la primera condición que falla.
    """
    if estado_ruta is not EstadoRuta.EN_CAMINO:
        return "La ruta todavía no salió o ya se cerró"
    if estado_parada not in ESTADOS_AVISABLES:
        return "La parada ya no está en camino"
    if telefono_whatsapp(telefono) is None:
        return "La parada no tiene un teléfono válido"
    if not aviso_activo:
        return "El aviso de esta parada está desactivado"
    if enviado:
        return "El aviso de esta parada ya se envió"
    return None


def es_pendiente(
    *,
    estado_ruta: EstadoRuta,
    estado_parada: EstadoParada,
    telefono: str | None,
    aviso_activo: bool,
    enviado: bool,
) -> bool:
    """Va en la lista "Avisos pendientes" (RF-23): se puede mandar y todavía no se mandó."""
    return (
        motivo_no_avisable(
            estado_ruta=estado_ruta,
            estado_parada=estado_parada,
            telefono=telefono,
            aviso_activo=aviso_activo,
            enviado=enviado,
        )
        is None
    )
