"""Teléfono válido (RN-09).

Funciones puras: sin base de datos ni web (RNF-31).
"""

import re

_NO_DIGITO = re.compile(r"\D")
_LARGO_FINAL = 10
_LARGO_CON_15 = 12  # código de área (2 a 4) + "15" + abonado, sin 54, 9 ni 0


def normalizar_telefono(crudo: str | None) -> str | None:
    """Devuelve los 10 dígitos (código de área + abonado) o None si es inválido.

    Pasos de RN-09, en orden: quitar lo que no es dígito; quitar un 54 inicial;
    quitar un 9 inicial; quitar un 0 inicial; quitar el 15 que sigue a un código
    de área de 2 a 4 dígitos cuando el total es de 12 dígitos.
    """
    digitos = _NO_DIGITO.sub("", crudo or "")
    if digitos.startswith("54"):
        digitos = digitos[2:]
    if digitos.startswith("9"):
        digitos = digitos[1:]
    if digitos.startswith("0"):
        digitos = digitos[1:]
    if len(digitos) == _LARGO_CON_15:
        for largo_area in (2, 3, 4):
            if digitos[largo_area : largo_area + 2] == "15":
                digitos = digitos[:largo_area] + digitos[largo_area + 2 :]
                break
    return digitos if len(digitos) == _LARGO_FINAL else None


def telefono_whatsapp(crudo: str | None) -> str | None:
    """Número para WhatsApp (phone= de WhatsApp Web o wa.me/<número>): 549 + 10 dígitos.

    None si es inválido.
    """
    diez = normalizar_telefono(crudo)
    return None if diez is None else "549" + diez
