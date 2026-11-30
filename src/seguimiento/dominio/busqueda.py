"""Buscar un pedido y ver su historial (HU-15; SRS RF-27, RF-28, CU-08).

Reglas puras, sin base de datos ni web (RNF-31): cuándo una consulta es válida, qué cuenta como
coincidencia y cómo se leen los eventos de una parada.
"""

import re
from datetime import date, timedelta

from seguimiento.dominio.entidades import MotivoNoEntrega, OrigenEvento
from seguimiento.dominio.telefono import normalizar_telefono
from seguimiento.dominio.texto import normalizar

MINIMO_CARACTERES = 3  # CU-08
DIAS_HACIA_ATRAS = 60  # CU-08; coincide con la purga de RN-18
MAXIMO_RESULTADOS = 20  # CU-08

_SOLO_TELEFONO = re.compile(r"[\d\s+().-]+")
_NO_DIGITO = re.compile(r"\D")
_NO_ALFANUMERICO = re.compile(r"[^a-z0-9]")

TEXTO_ORIGEN = {
    OrigenEvento.IMPORTACION: "Importación",
    OrigenEvento.PANEL: "Panel",
    OrigenEvento.REPARTIDOR: "Repartidor",
    OrigenEvento.AUTOMATICO: "Automático",
}

# Mismos textos que ve el repartidor al marcar "No entregado".
TEXTO_MOTIVO = {
    MotivoNoEntrega.NO_HABIA_NADIE: "No responde",
    MotivoNoEntrega.DIRECCION_INCORRECTA: "Dirección incorrecta o no encontrada",
    MotivoNoEntrega.RECHAZO: "Rechazó el pedido",
    MotivoNoEntrega.OTRO: "Otro",
}

TEXTO_CAMPO = {
    "orden": "orden",
    "hora": "hora",
    "direccion": "dirección",
    "telefono": "teléfono",
    "comentario": "comentario",
    "cliente": "cliente",
    "nombre": "cliente",
    "localidad": "localidad",
    "forma_pago": "forma de pago",
}


def consulta_valida(texto: str | None) -> str | None:
    """La consulta sin espacios sobrantes, o None si tiene menos de 3 caracteres (CU-08).

    Los espacios no cuentan: "a b" no alcanza.
    """
    limpia = " ".join((texto or "").split())
    return limpia if len(limpia.replace(" ", "")) >= MINIMO_CARACTERES else None


def primera_fecha(hoy: date) -> date:
    """La ruta más vieja que entra en la búsqueda: hoy menos 60 días (CU-08)."""
    return hoy - timedelta(days=DIAS_HACIA_ATRAS)


def _digitos(texto: str) -> str:
    return _NO_DIGITO.sub("", texto)


def _alfanumerico(texto: str) -> str:
    return _NO_ALFANUMERICO.sub("", normalizar(texto))


def coincide(consulta: str, nombre: str | None, telefono: str | None, comprobante: str) -> bool:
    """¿La consulta encuentra este pedido? Coincidencia parcial en tres lugares (RF-27).

    - Nombre: sin mayúsculas ni acentos ("maria" encuentra "María").
    - Teléfono: por dígitos, solo si la consulta parece un número ("0000001" encuentra
      "1100000001"). Una consulta con letras no se compara contra teléfonos.
    - Comprobante: sin guiones ni espacios ("FB0010-00009001" o "fb001000009001").
    """
    buscada = normalizar(consulta)
    if nombre and buscada in normalizar(nombre):
        return True
    clave = _alfanumerico(consulta)
    if clave and clave in _alfanumerico(comprobante):
        return True
    if telefono and _SOLO_TELEFONO.fullmatch(consulta):
        digitos = _digitos(consulta)
        if len(digitos) >= MINIMO_CARACTERES and digitos in _digitos(telefono):
            return True
        completo = normalizar_telefono(consulta)
        return completo is not None and completo in _digitos(telefono)
    return False


def texto_cambios(campos: object) -> str | None:
    """'Cambió: dirección, teléfono' para un evento de reimportación (CU-03); None si no hay."""
    if not isinstance(campos, list) or not campos:
        return None
    nombres = [TEXTO_CAMPO.get(str(c), str(c)) for c in campos]
    return "Cambió: " + ", ".join(nombres)
