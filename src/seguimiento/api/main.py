from typing import Annotated

from fastapi import Depends, FastAPI, Response, status

from seguimiento.api.paradas import router as paradas
from seguimiento.infra.db import base_disponible

app = FastAPI(title="Seguimiento de entregas - Casa Gourmet", version="0.1.0")
app.include_router(paradas)


def verificar_base() -> bool:
    return base_disponible()


@app.get("/health")
def health(response: Response, base_ok: Annotated[bool, Depends(verificar_base)]) -> dict[str, str]:
    """Estado del servicio. Responde 503 si la base no está disponible."""
    if not base_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "error", "database": "no disponible"}
    return {"status": "ok", "database": "ok"}
