"""Normalización de texto para comparar nombres y búsquedas.

Ejemplo de código de dominio puro. Se usa, por ejemplo, para que buscar
"maria" encuentre "María" (§12.6) o para comparar repartidores (RN-07).
"""

import unicodedata


def normalizar(texto: str) -> str:
    """Pasa a minúsculas, quita tildes y colapsa espacios.

    >>> normalizar("  María   PÉREZ ")
    'maria perez'
    """
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    )
    return " ".join(sin_tildes.casefold().split())
