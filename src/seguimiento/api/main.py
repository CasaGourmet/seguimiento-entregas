import os
from typing import Annotated

from fastapi import Depends, FastAPI, Response, status

from seguimiento.api.acceso import exigir_sesion_api
from seguimiento.api.acceso import router as acceso
from seguimiento.api.acciones_repartidor import router as repartidor_acciones
from seguimiento.api.alertas import pagina as alertas_pagina
from seguimiento.api.alertas import router as alertas
from seguimiento.api.avisos import router as avisos
from seguimiento.api.busqueda import pagina as busqueda_pagina
from seguimiento.api.busqueda import router as busqueda
from seguimiento.api.cabeceras import cabeceras_de_seguridad, error_interno
from seguimiento.api.cobros import pagina as cobros_pagina
from seguimiento.api.cobros import router as cobros
from seguimiento.api.importacion import pagina as importacion_pagina
from seguimiento.api.importacion import router as importacion
from seguimiento.api.kommo import router as kommo
from seguimiento.api.links import panel as links_panel
from seguimiento.api.links import repartidor as links_repartidor
from seguimiento.api.logs import proteger_logs
from seguimiento.api.paradas import router as paradas
from seguimiento.api.seguimiento import datos as seguimiento_datos
from seguimiento.api.seguimiento import pagina as seguimiento_pagina
from seguimiento.api.seguimiento import panel as seguimiento_panel
from seguimiento.api.tablero import pagina as tablero_pagina
from seguimiento.api.tablero import router as tablero
from seguimiento.api.vista_repartidor import datos as repartidor_datos
from seguimiento.api.vista_repartidor import pantalla as repartidor_pantalla
from seguimiento.infra.db import base_disponible

# TT-08: sin /docs, /redoc ni /openapi.json salvo que se pida (solo local). Se lee del entorno
# acá porque la app se arma al importar el módulo, antes de que haya configuración completa.
_DOCS = os.environ.get("DOCS_ABIERTAS", "").strip().lower() in ("1", "true", "yes", "si")
app = FastAPI(
    title="Seguimiento de entregas - Casa Gourmet",
    version="0.1.0",
    docs_url="/docs" if _DOCS else None,
    redoc_url="/redoc" if _DOCS else None,
    openapi_url="/openapi.json" if _DOCS else None,
)
app.middleware("http")(cabeceras_de_seguridad)
app.add_exception_handler(Exception, error_interno)
app.include_router(acceso)
# Toda la API del panel exige sesión (RF-01). La del repartidor entra por su link, sin sesión.
app.include_router(paradas, dependencies=[Depends(exigir_sesion_api)])
app.include_router(links_panel, dependencies=[Depends(exigir_sesion_api)])
app.include_router(seguimiento_panel, dependencies=[Depends(exigir_sesion_api)])
app.include_router(importacion, dependencies=[Depends(exigir_sesion_api)])
app.include_router(importacion_pagina)  # la pantalla redirige al login si no hay sesión
app.include_router(tablero, dependencies=[Depends(exigir_sesion_api)])
app.include_router(kommo)
app.include_router(tablero_pagina)  # idem: sin sesión redirige al login
app.include_router(avisos, dependencies=[Depends(exigir_sesion_api)])  # HU-13
app.include_router(busqueda, dependencies=[Depends(exigir_sesion_api)])  # HU-15
app.include_router(busqueda_pagina)  # /buscar: sin sesión redirige al login
app.include_router(alertas, dependencies=[Depends(exigir_sesion_api)])
app.include_router(alertas_pagina)
app.include_router(cobros, dependencies=[Depends(exigir_sesion_api)])  # HU-17
app.include_router(cobros_pagina)  # /cobros: sin sesión redirige al login
app.include_router(links_repartidor)
app.include_router(repartidor_datos)  # HU-08: la ruta del repartidor, por su link
app.include_router(repartidor_acciones)  # HU-09: entregas que registra el repartidor
app.include_router(repartidor_pantalla)  # /r/{token}: la pantalla del celular
app.include_router(seguimiento_datos)  # HU-14: lo que ve el cliente, por su link
app.include_router(seguimiento_pagina)  # /s/{token} y /robots.txt
proteger_logs()


def verificar_base() -> bool:
    return base_disponible()


@app.get("/health")
def health(response: Response, base_ok: Annotated[bool, Depends(verificar_base)]) -> dict[str, str]:
    """Estado del servicio. Responde 503 si la base no está disponible."""
    if not base_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "error", "database": "no disponible"}
    return {"status": "ok", "database": "ok"}
