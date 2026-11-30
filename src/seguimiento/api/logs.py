"""Los tokens de los links no deben aparecer en los logs del servidor (HU-06; SRS RNF-17).

uvicorn escribe cada petición en el log de acceso con su ruta completa, y el token viaja en la
ruta (`/r/<token>`, `/api/repartidor/<token>/...` y, desde HU-14, `/s/<token>` y
`/api/seguimiento/<token>`). Este filtro lo tapa antes de que se escriba.
"""

import logging
import re
from typing import Any

# Los tokens son base64url de 22 caracteres o más. Se tapa lo que viene después del prefijo.
_RUTA_CON_TOKEN = re.compile(r"(/(?:r|s|api/repartidor|api/seguimiento)/)[A-Za-z0-9_-]{16,}")


def _tapar(valor: Any) -> Any:
    return _RUTA_CON_TOKEN.sub(r"\1***", valor) if isinstance(valor, str) else valor


class FiltroTokens(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _tapar(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_tapar(a) for a in record.args)
        return True


def proteger_logs() -> None:
    """Instala el filtro en los logs de uvicorn (idempotente)."""
    for nombre in ("uvicorn.access", "uvicorn.error", "uvicorn"):
        logger = logging.getLogger(nombre)
        if not any(isinstance(f, FiltroTokens) for f in logger.filters):
            logger.addFilter(FiltroTokens())
