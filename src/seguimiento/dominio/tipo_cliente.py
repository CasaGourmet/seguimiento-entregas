"""Tipo de cliente de cada parada (columna "Tipo" de la hoja de ruta) y su grupo de aviso.

P particular y C consumidor final reciben el aviso automático; M mayorista y R revendedor, y
toda parada sin tipo claro, reciben el aviso manual (wa.me). Ante la duda siempre es manual:
nunca sale un aviso automático sin una P o una C clara. Funciones puras: sin base ni web.
"""

import re
from enum import StrEnum


class TipoCliente(StrEnum):
    PARTICULAR = "P"
    CONSUMIDOR_FINAL = "C"
    MAYORISTA = "M"
    REVENDEDOR = "R"


class GrupoAviso(StrEnum):
    AUTOMATICO = "AUTOMATICO"
    MANUAL = "MANUAL"


_PALABRAS = {
    "particular": TipoCliente.PARTICULAR,
    "consumidor final": TipoCliente.CONSUMIDOR_FINAL,
    "consumidorfinal": TipoCliente.CONSUMIDOR_FINAL,
    "mayorista": TipoCliente.MAYORISTA,
    "revendedor": TipoCliente.REVENDEDOR,
}
_POR_LETRA = {t.value.casefold(): t for t in TipoCliente}

# Marca explícita dentro del comentario: [M], (m), "Tipo: R". Nunca una letra suelta.
_ETIQUETA = re.compile(
    r"(?:\[\s*([A-Za-z])\s*\]|\(\s*([A-Za-z])\s*\)|\btipo\s*[:=]\s*([A-Za-z]+(?:\s+final)?))",
    re.IGNORECASE,
)

_GRUPO = {
    TipoCliente.PARTICULAR: GrupoAviso.AUTOMATICO,
    TipoCliente.CONSUMIDOR_FINAL: GrupoAviso.AUTOMATICO,
    TipoCliente.MAYORISTA: GrupoAviso.MANUAL,
    TipoCliente.REVENDEDOR: GrupoAviso.MANUAL,
}


def interpretar_tipo(texto: str | None) -> TipoCliente | None:
    """La letra (o palabra) de la celda "Tipo". None si está vacía o no se entiende."""
    limpio = " ".join((texto or "").split()).casefold().rstrip(".")
    if not limpio:
        return None
    return _POR_LETRA.get(limpio) or _PALABRAS.get(limpio)


def tipo_en_comentario(comentario: str | None) -> TipoCliente | None:
    """Tipo marcado de forma explícita en el comentario; None si no hay o hay dos distintas."""
    encontrados = set()
    for m in _ETIQUETA.finditer(comentario or ""):
        tipo = interpretar_tipo(next(g for g in m.groups() if g))
        if tipo is not None:
            encontrados.add(tipo)
    return encontrados.pop() if len(encontrados) == 1 else None


def resolver_tipo(
    columna: str | None, comentario: str | None
) -> tuple[TipoCliente | None, str | None]:
    """Tipo final y, si no se pudo fijar, el motivo (para la advertencia de la vista previa).

    La columna manda. Si la columna está vacía se usa la marca del comentario. Si ambas existen
    y no coinciden, o la columna trae algo que no se entiende, queda sin clasificar.
    """
    de_columna = interpretar_tipo(columna)
    hay_texto = bool(" ".join((columna or "").split()))
    if hay_texto and de_columna is None:
        return None, f"tipo de cliente no reconocido ({columna.strip()}): se avisa a mano"  # type: ignore[union-attr]
    de_comentario = tipo_en_comentario(comentario)
    if de_columna is not None:
        if de_comentario is not None and de_comentario is not de_columna:
            return None, "el tipo de la columna y el del comentario no coinciden: se avisa a mano"
        return de_columna, None
    if de_comentario is not None:
        return de_comentario, None
    return None, "sin tipo de cliente: se avisa a mano"


def grupo_de(tipo: TipoCliente | None) -> GrupoAviso:
    """P y C: automático. M, R y sin clasificar: manual."""
    return _GRUPO.get(tipo, GrupoAviso.MANUAL) if tipo is not None else GrupoAviso.MANUAL
