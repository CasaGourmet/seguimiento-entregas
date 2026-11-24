"""Intérprete de la columna Comentario (RN-05).

Funciones puras: sin base de datos ni web (RNF-31).
"""

import re
from dataclasses import dataclass
from enum import StrEnum

_COMPROBANTE = re.compile(r"\b[A-Z]{2,3}\d{4}-\d{8}\b")
_REPROGRAMADO = re.compile(r"\breprogramado\b", re.IGNORECASE)


class FormaPago(StrEnum):
    EFECTIVO = "EFECTIVO"
    TRANSFERENCIA = "TRANSFERENCIA"
    ABONADO = "ABONADO"
    SIN_DATO = "SIN_DATO"


class ComentarioInvalido(ValueError):
    """El comentario no cumple RN-04/RN-05 (es un error de la fila)."""


@dataclass(frozen=True)
class ComentarioInterpretado:
    comprobante: str
    forma_pago: FormaPago
    reprogramado: bool
    texto: str  # el comentario completo, tal cual (RN-05 d)


def extraer_comprobante(comentario: str) -> str | None:
    """Primer texto con formato de comprobante, o None."""
    m = _COMPROBANTE.search(comentario)
    return m.group(0) if m else None


def detectar_forma_pago(comentario: str) -> FormaPago:
    bajo = comentario.casefold()
    if "efectivo" in bajo:
        return FormaPago.EFECTIVO
    if "transfiere" in bajo or "transferencia" in bajo:
        return FormaPago.TRANSFERENCIA
    if "abonado" in bajo:
        return FormaPago.ABONADO
    return FormaPago.SIN_DATO


def es_reprogramado(comentario: str) -> bool:
    return _REPROGRAMADO.search(comentario) is not None


def interpretar_comentario(comentario: str | None) -> ComentarioInterpretado:
    """Interpreta el comentario. Sin comprobante lanza ComentarioInvalido."""
    texto = comentario or ""
    comprobante = extraer_comprobante(texto)
    if comprobante is None:
        raise ComentarioInvalido("falta el comprobante")
    return ComentarioInterpretado(
        comprobante=comprobante,
        forma_pago=detectar_forma_pago(texto),
        reprogramado=es_reprogramado(texto),
        texto=texto,
    )
