"""Cabeceras de seguridad y HTTPS (TT-08; SRS RNF-15, RNF-19, RNF-20).

Se aplican a TODAS las respuestas de la app. Las que una ruta ya fijó por su cuenta
(por ejemplo `Cache-Control` o `Referrer-Policy`) se respetan.

- HTTPS: Railway termina el TLS y avisa con `X-Forwarded-Proto`. Si llega `http`, se redirige a la
  dirección pública https (`BASE_PUBLICA`); `/health` queda afuera porque lo consulta el hosting.
  Con `https` se manda HSTS.
- No se indexa nada, tampoco el panel ni las API (`X-Robots-Tag`).
- El token de un link no se filtra por `Referer` y la app no se puede meter en un marco.
"""

from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import Request, Response
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import ValidationError

from seguimiento.infra.config import get_settings

HSTS = "max-age=31536000"  # un año; sin includeSubDomains ni preload a propósito
_POR_DEFECTO = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    # Las pantallas usan scripts y estilos propios dentro de la página, así que no se limita
    # `script-src`; sí se cierran los marcos, las bases y los formularios hacia afuera.
    "Content-Security-Policy": (
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
    ),
}
_SIN_REDIRECCION = {"/health"}


def _proxies_de_confianza() -> int:
    """Cuántos proxies propios hay. Sin configuración válida, 0: la app ni arrancaría así, pero
    el middleware no debe romper pedidos que no la necesitan (por ejemplo en pruebas)."""
    try:
        return get_settings().proxies_de_confianza
    except ValidationError:
        return 0


def _protocolo(request: Request) -> str:
    """Esquema real, o "" si no se sabe.

    Solo se sabe con un proxy propio delante (PROXIES_DE_CONFIANZA > 0), que avisa con
    X-Forwarded-Proto. Sin eso la app no ve el https (Railway lo termina antes) y redirigir
    mandaría a cada pedido a un bucle; por eso en la duda no se redirige ni se manda HSTS.
    Si llegan varios valores se usa el último: es el que agregó nuestro proxy.
    """
    if _proxies_de_confianza() > 0:
        reenviado = request.headers.get("x-forwarded-proto", "").split(",")[-1].strip().lower()
        return reenviado if reenviado in ("http", "https") else ""
    return ""


def _direccion_https(request: Request) -> str | None:
    """A dónde mandar un pedido http: la dirección pública https, o None si no hay."""
    base = urlsplit(get_settings().base_publica)
    if base.scheme != "https" or not base.netloc:
        return None
    destino = f"https://{base.netloc}{request.url.path}"
    return f"{destino}?{request.url.query}" if request.url.query else destino


def poner_cabeceras(request: Request, respuesta: Response) -> Response:
    """Agrega las cabeceras de seguridad que la respuesta no haya fijado ya."""
    for nombre, valor in _POR_DEFECTO.items():
        respuesta.headers.setdefault(nombre, valor)
    if _protocolo(request) == "https":
        respuesta.headers.setdefault("Strict-Transport-Security", HSTS)
    return respuesta


async def cabeceras_de_seguridad(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if (
        _protocolo(request) == "http"
        and get_settings().forzar_https
        and request.url.path not in _SIN_REDIRECCION
    ):
        destino = _direccion_https(request)
        if destino is not None:
            return RedirectResponse(destino, status_code=308)
    return poner_cabeceras(request, await call_next(request))


def error_interno(request: Request, error: Exception) -> Response:
    """Los errores no atrapados los arma ServerErrorMiddleware, por fuera de este middleware: sin
    este manejador saldrían sin cabeceras. La excepción se vuelve a lanzar después de responder,
    así que uvicorn la sigue registrando (ya sin el detalle, ver `api/logs.py`)."""
    return poner_cabeceras(request, PlainTextResponse("Internal Server Error", status_code=500))
