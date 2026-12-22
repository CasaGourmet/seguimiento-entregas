"""Aviso al cliente por WhatsApp (HU-13, HU-13c; SRS CU-07, RF-23, RF-24, RN-08, RN-16, RN-22).

Un solo aviso por parada, con un solo link que se actualiza solo (RN-22):

- Con la ruta todavía sin salir (la hoja se cargó el día anterior o temprano), el aviso es el de
  "en preparación", con la fecha de entrega y sin horario (el de la hoja todavía puede cambiar).
- Con la ruta en camino, a una parada que no recibió el de preparación, va el de "salió" de HU-13.

Quien recibió el de preparación no recibe el de "salió": la página del link ya muestra "salió",
"llegando" y "entregado". El sistema NO manda mensajes: arma el texto y el link de WhatsApp Web
(https://web.whatsapp.com/send?...), y una persona aprieta Enviar en el WhatsApp de Casa Gourmet
(SRS §14.2). Funciones puras.
"""

from datetime import date, timedelta
from enum import StrEnum
from urllib.parse import quote

from seguimiento.dominio.entidades import EstadoParada, EstadoRuta
from seguimiento.dominio.franja import Franja
from seguimiento.dominio.telefono import telefono_whatsapp
from seguimiento.dominio.tipo_cliente import GrupoAviso, TipoCliente, grupo_de

_PREFIJO_PARTICULAR = "particular "
ESTADOS_AVISABLES = frozenset({EstadoParada.EN_CAMINO, EstadoParada.LLEGANDO})

_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


class TipoAviso(StrEnum):
    PREPARACION = "PREPARACION"  # ruta sin salir: "tu pedido está en preparación"
    SALIO = "SALIO"  # ruta en camino: "tu pedido ya salió" (HU-13)


def tipo_de_aviso(estado_ruta: EstadoRuta) -> TipoAviso | None:
    """Qué aviso corresponde según la ruta; None si la ruta ya se cerró."""
    return {
        EstadoRuta.PROGRAMADA: TipoAviso.PREPARACION,
        EstadoRuta.EN_CAMINO: TipoAviso.SALIO,
    }.get(estado_ruta)


def tipo_de_mensaje(
    estado_ruta: EstadoRuta, estado_parada: EstadoParada, fecha_ruta: date, hoy: date
) -> TipoAviso | None:
    """Qué texto de aviso corresponde a esta parada para COPIARLO a mano, o None si ninguno.

    Misma lógica que el aviso, pero sin mirar teléfono, si está activo ni si ya se mandó: sirve
    justamente cuando el teléfono falta o está mal cargado. Para una parada ya entregada, no
    entregada o de una ruta cerrada no hay texto que mandar; queda solo el link.
    """
    tipo = tipo_de_aviso(estado_ruta)
    if tipo is TipoAviso.PREPARACION:
        listo = fecha_ruta >= hoy and estado_parada is EstadoParada.PROGRAMADA
    else:
        listo = tipo is TipoAviso.SALIO and estado_parada in ESTADOS_AVISABLES
    return tipo if listo else None


def cuando_se_entrega(fecha_ruta: date, hoy: date) -> str:
    """'hoy', 'mañana, jueves 04/12' o 'el jueves 04/12' (fechas en Argentina, RN-19)."""
    if fecha_ruta == hoy:
        return "hoy"
    dia = f"{_DIAS[fecha_ruta.weekday()]} {fecha_ruta:%d/%m}"
    return f"mañana, {dia}" if fecha_ruta == hoy + timedelta(days=1) else f"el {dia}"


def nombre_para_aviso(razon_social: str | None) -> str | None:
    """Razón social sin el prefijo "Particular " (RN-16). None si no queda nada."""
    nombre = " ".join((razon_social or "").split())
    if nombre.casefold() == _PREFIJO_PARTICULAR.strip():
        return None
    if nombre.casefold().startswith(_PREFIJO_PARTICULAR):
        nombre = nombre[len(_PREFIJO_PARTICULAR) :].strip()
    return nombre or None


def _pie_aviso(tipo_cliente: TipoCliente | None) -> str:
    numero = (
        "+54 9 11 5016-2191"
        if grupo_de(tipo_cliente) is GrupoAviso.AUTOMATICO
        else "+54 9 11 5610-2677"
    )
    return (
        "\n\n🤖 Aviso automático de Logística de Casa Gourmet. Por favor, no respondas a este chat."
        f"\n\nSi tenés alguna consulta, comunicate al {numero}."
    )


def texto_aviso(
    nombre: str | None, franja: Franja, link: str, *, tipo_cliente: TipoCliente | None
) -> str:
    """Texto aprobado por Alejo el 19/11/2026 (RN-16).

    Sin nombre se saluda con "¡Hola!". El pie va en otro párrafo para que el enlace
    de seguimiento se pueda abrir completo.
    """
    saludo = f"¡Hola {nombre}!" if nombre else "¡Hola!"
    return (
        f"{saludo} Tu pedido de Casa Gourmet ya salió. "
        f"Llega hoy {franja.texto}. Podés seguirlo acá: {link}{_pie_aviso(tipo_cliente)}"
    )


def texto_aviso_preparacion(
    nombre: str | None, fecha_ruta: date, hoy: date, link: str, *, tipo_cliente: TipoCliente | None
) -> str:
    """Aviso de "en preparación" (RN-22). Sin horario: se ve en el link cuando el pedido sale.

    Usa el mismo pie de Logística que el aviso de "salió".
    """
    saludo = f"¡Hola {nombre}!" if nombre else "¡Hola!"
    return (
        f"{saludo} Tu pedido de Casa Gourmet está en preparación y lo entregamos "
        f"{cuando_se_entrega(fecha_ruta, hoy)}. Acá vas a ver cuándo sale y cuándo llega: {link}"
        f"{_pie_aviso(tipo_cliente)}"
    )


def url_whatsapp(telefono: str | None, texto: str) -> str | None:
    """https://web.whatsapp.com/send?phone=549XXXXXXXXXX&text=... o None si el teléfono no es
    válido (RN-09).

    Va directo a WhatsApp Web y no a wa.me: wa.me abre la app de WhatsApp instalada en la PC
    (WhatsApp Desktop), que no es el WhatsApp de Casa Gourmet (pedido de Toto, 09/12/2026).
    """
    numero = telefono_whatsapp(telefono)
    if numero is None:
        return None
    return f"https://web.whatsapp.com/send?phone={numero}&text={quote(texto, safe='')}"


def motivo_no_avisable(
    *,
    estado_ruta: EstadoRuta,
    estado_parada: EstadoParada,
    telefono: str | None,
    aviso_activo: bool,
    enviado: bool,
    fecha_ruta: date,
    hoy: date,
) -> str | None:
    """Por qué no se puede mandar el aviso de esta parada, o None si se puede (CU-07, RN-22).

    El orden importa: se informa la primera condición que falla.
    """
    tipo = tipo_de_aviso(estado_ruta)
    if tipo is None:
        return "La ruta ya se cerró"
    if tipo is TipoAviso.PREPARACION:
        if fecha_ruta < hoy:
            return "La ruta es de un día que ya pasó"
        if estado_parada is not EstadoParada.PROGRAMADA:
            return "La parada ya no está programada"
    elif estado_parada not in ESTADOS_AVISABLES:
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
    fecha_ruta: date,
    hoy: date,
) -> bool:
    """Va en la lista de avisos pendientes (RF-23): se puede mandar y todavía no se mandó."""
    return (
        motivo_no_avisable(
            estado_ruta=estado_ruta,
            estado_parada=estado_parada,
            telefono=telefono,
            aviso_activo=aviso_activo,
            enviado=enviado,
            fecha_ruta=fecha_ruta,
            hoy=hoy,
        )
        is None
    )
