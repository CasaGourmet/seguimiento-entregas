"""Los logs del servidor no llevan tokens ni datos de clientes (HU-06, TT-08; SRS RNF-17, RNF-25).

uvicorn escribe cada petición en el log de acceso con su ruta completa, y el token viaja en la
ruta (`/r/<token>`, `/api/repartidor/<token>/...` y, desde HU-14, `/s/<token>` y
`/api/seguimiento/<token>`). Este filtro lo tapa antes de que se escriba. También quita el
detalle de las excepciones, que puede traer los datos de la fila que falló.
"""

import logging
import re
from typing import Any

# Los tokens son base64url de 22 caracteres o más. Se tapa lo que viene después del prefijo.
_RUTA_CON_TOKEN = re.compile(r"(/(?:r|s|api/repartidor|api/seguimiento)/)[A-Za-z0-9_-]{16,}")


def _sin_detalle_del_error(record: logging.LogRecord) -> None:
    """Un error no atrapado escribe su traceback, y el mensaje de una excepción de base de datos
    trae los valores de la consulta (nombre, teléfono, dirección: RNF-25). Se deja solo el tipo."""
    if record.exc_info and record.exc_info[0] is not None:
        tipo = record.exc_info[0].__name__
        record.exc_text = f"{tipo} (detalle omitido: puede traer datos de clientes)"
        record.exc_info = None
    elif record.exc_text:
        record.exc_text = "(detalle omitido: puede traer datos de clientes)"


def _tapar(valor: Any) -> Any:
    return _RUTA_CON_TOKEN.sub(r"\1***", valor) if isinstance(valor, str) else valor


class FiltroTokens(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        _sin_detalle_del_error(record)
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
