"""Ingreso al panel (HU-01; SRS RF-01..RF-03, RNF-20): login, logout y protección de la API.

La sesión vive en la base; en la cookie va solo un token al azar (HttpOnly, Secure, SameSite=Lax).
CSRF: el formulario de login lleva un token que también viaja en una cookie corta; una vez
adentro, cada sesión tiene su propio token, que los formularios mandan en el campo `csrf` y la
API en la cabecera `X-CSRF-Token` (solo en los métodos que cambian datos).
"""

import hmac
import secrets
from datetime import UTC, datetime
from html import escape
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from seguimiento.api.limite import limitar_login
from seguimiento.dominio.acceso import DURACION_SESION
from seguimiento.infra.config import get_settings
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import SesionPanel, Usuario
from seguimiento.infra.servicio_acceso import (
    MENSAJE_CREDENCIALES,
    CredencialesIncorrectas,
    UsuarioBloqueado,
    cerrar_sesion,
    iniciar_sesion,
    sesion_activa,
)

# Mismo aviso para clave mala, usuario inexistente y usuario bloqueado (TT-08): si no, el bloqueo
# delataría qué usuarios existen.
AVISO_LOGIN = f"{MENSAJE_CREDENCIALES}. Tras 5 intentos fallidos el usuario se bloquea 15 minutos."
COOKIE_SESION = "sesion"
COOKIE_CSRF_LOGIN = "csrf_login"
METODOS_SEGUROS = {"GET", "HEAD", "OPTIONS"}

router = APIRouter(tags=["acceso"])


def reloj() -> datetime:
    """Hora actual. Se puede reemplazar en las pruebas."""
    return datetime.now(UTC)


SesionDep = Annotated[Session, Depends(get_session)]
RelojDep = Annotated[datetime, Depends(reloj)]
TokenDep = Annotated[str | None, Cookie(alias=COOKIE_SESION)]


def _iguales(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a.encode(), b.encode())  # type: ignore[union-attr]


def _sesion_de(
    sesion: Session, token: str | None, ahora: datetime
) -> tuple[Usuario, SesionPanel] | None:
    return sesion_activa(sesion, token, ahora) if token else None


def exigir_sesion_api(
    request: Request, sesion: SesionDep, ahora: RelojDep, token: TokenDep = None
) -> Usuario:
    """Para la API: 401 sin sesión válida y 403 si falta el token CSRF en un cambio de datos."""
    encontrada = _sesion_de(sesion, token, ahora)
    if encontrada is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Iniciá sesión para continuar")
    usuario, fila = encontrada
    if request.method not in METODOS_SEGUROS and not _iguales(
        request.headers.get("x-csrf-token"), fila.csrf
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Falta el token CSRF")
    return usuario


_NAVEGACION_ALERTAS = """<nav aria-label="Secciones del panel">
<a href="/">Inicio</a>
<a href="/tablero">Tablero del día</a>
<a href="/buscar">Buscar un pedido</a>
<a href="/cobros">Cobros</a>
<a href="/importar">Importar hoja</a>
<a href="/alertas" class="alertas">Alertas:
<span id="contador-alertas" aria-live="polite">consultando…</span></a>
</nav>
<script>
(() => {
  // UX-01: la sección en la que se está queda marcada.
  document.querySelectorAll('nav a').forEach((a) => {
    if (a.getAttribute('href') === location.pathname) a.setAttribute('aria-current', 'page');
  });
  const contador = document.getElementById('contador-alertas');
  async function actualizar() {
    try {
      const r = await fetch('/api/panel/alertas/contador', { cache: 'no-store' });
      if (!r.ok) throw new Error();
      const total = (await r.json()).total;
      contador.textContent = total === 0 ? 'ninguna pendiente'
        : total === 1 ? '1 pendiente' : total + ' pendientes';
      contador.className = total === 0 ? '' : 'hay';
    } catch {
      contador.textContent = 'no se pudo consultar';
      contador.className = '';
    }
  }
  actualizar();
  setInterval(actualizar, 25000);
  window.addEventListener('alertas-actualizadas', actualizar);
})();
</script>"""


def _pagina(titulo: str, cuerpo: str, extra_head: str = "", *, panel: bool = False) -> HTMLResponse:
    navegacion = _NAVEGACION_ALERTAS if panel else ""
    html = f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(titulo)}</title>{extra_head}
<style>body{{font:16px system-ui,sans-serif;max-width:24rem;margin:3rem auto;padding:0 1rem}}
label{{display:block;margin:.8rem 0 .2rem}}
input{{width:100%;padding:.5rem;font-size:1rem;box-sizing:border-box}}
button{{margin-top:1rem;padding:.6rem 1rem;font-size:1rem;cursor:pointer}}
button:disabled{{opacity:.55;cursor:not-allowed}}
:focus-visible{{outline:3px solid #0b57d0;outline-offset:2px}}
nav{{display:flex;flex-wrap:wrap;gap:.3rem 1.1rem;align-items:center;margin:0 0 1rem;
padding:.45rem .7rem;background:#f1f1f1;border-radius:4px;font-size:.9rem}}
nav a[aria-current]{{color:#111;font-weight:700;text-decoration:none}}
nav .alertas{{margin-left:auto}}nav .hay{{font-weight:700;color:#8a2f00}}
.ingreso button{{width:100%;background:#0b57d0;color:#fff;border:1px solid #0b57d0;
border-radius:4px;font-weight:600}}
.ingreso .error{{padding:.5rem .7rem;border:1px solid #b00020;border-radius:4px;
background:#fdf1f2}}
.bajada{{color:#555;margin-top:-.4rem}}
.error{{color:#b00020}}
.accion-principal{{display:block;padding:.8rem 1rem;background:#0b57d0;color:#fff;border-radius:4px;
text-align:center;font-weight:600;text-decoration:none}}
.tareas{{list-style:none;margin:.4rem 0 1.2rem;padding:0}}
.tareas a{{display:block;padding:.55rem 0;border-top:1px solid #ddd}}
.sutil{{margin:1.2rem 0 .2rem;color:#555;font-size:.9rem}}
</style>
  </head><body>{navegacion}{cuerpo}</body></html>"""
    respuesta = HTMLResponse(html)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


def _formulario_login(csrf: str, error: str | None = None, estado: int = 200) -> HTMLResponse:
    aviso = f'<p class="error" role="alert">{escape(error)}</p>' if error else ""
    respuesta = _pagina(
        "Ingresar - Casa Gourmet",
        f"""<div class="ingreso"><h1>Casa Gourmet</h1>
<p class="bajada">Panel de seguimiento de entregas</p>{aviso}
<form method="post" action="/login">
<input type="hidden" name="csrf" value="{escape(csrf)}">
<label for="usuario">Usuario</label>
<input id="usuario" name="usuario" autocomplete="username" required autofocus>
<label for="clave">Contraseña</label>
<input id="clave" name="clave" type="password" autocomplete="current-password" required>
<button type="submit">Ingresar</button>
</form></div>""",
    )
    respuesta.status_code = estado
    respuesta.set_cookie(
        COOKIE_CSRF_LOGIN,
        csrf,
        httponly=True,
        secure=get_settings().cookie_seguro,
        samesite="lax",
        max_age=3600,
    )
    return respuesta


@router.get("/login")
def get_login() -> HTMLResponse:
    return _formulario_login(secrets.token_urlsafe(32))


@router.post("/login", dependencies=[Depends(limitar_login)])
def post_login(
    sesion: SesionDep,
    ahora: RelojDep,
    usuario: Annotated[str, Form()],
    clave: Annotated[str, Form()],
    csrf: Annotated[str, Form()],
    csrf_login: Annotated[str | None, Cookie()] = None,
) -> Response:
    if not _iguales(csrf, csrf_login):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Falta el token CSRF")
    nuevo_csrf = secrets.token_urlsafe(32)
    try:
        nueva = iniciar_sesion(sesion, usuario, clave, ahora)
    except (CredencialesIncorrectas, UsuarioBloqueado):
        sesion.commit()  # deja anotado el fallo (RF-03)
        return _formulario_login(nuevo_csrf, AVISO_LOGIN, status.HTTP_401_UNAUTHORIZED)
    sesion.commit()
    respuesta = RedirectResponse("/", status.HTTP_303_SEE_OTHER)
    respuesta.set_cookie(
        COOKIE_SESION,
        nueva.token,
        httponly=True,
        secure=get_settings().cookie_seguro,
        samesite="lax",
        max_age=int(DURACION_SESION.total_seconds()),
    )
    respuesta.delete_cookie(COOKIE_CSRF_LOGIN)
    return respuesta


@router.get("/")
def portada(sesion: SesionDep, ahora: RelojDep, token: TokenDep = None) -> Response:
    encontrada = _sesion_de(sesion, token, ahora)
    if encontrada is None:
        return RedirectResponse("/login", status.HTTP_303_SEE_OTHER)
    usuario, fila = encontrada
    return _pagina(
        "Panel - Casa Gourmet",
        f"""<h1>Casa Gourmet</h1>
<p>Hola, {escape(usuario.username)}.</p>
<p><a class="accion-principal" href="/tablero">Ir al tablero del día</a></p>
<p class="sutil">Otras tareas</p>
<ul class="tareas">
<li><a href="/buscar">Buscar un pedido</a></li>
<li><a href="/cobros">Cobros en efectivo</a></li>
<li><a href="/importar">Importar hoja de ruta</a></li>
</ul>
<form method="post" action="/logout">
<input type="hidden" name="csrf" value="{escape(fila.csrf)}">
<button type="submit">Cerrar sesión</button>
</form>""",
        extra_head=f'<meta name="csrf-token" content="{escape(fila.csrf)}">',
        panel=True,
    )


@router.post("/logout")
def post_logout(
    sesion: SesionDep, ahora: RelojDep, csrf: Annotated[str, Form()], token: TokenDep = None
) -> Response:
    encontrada = _sesion_de(sesion, token, ahora)
    if encontrada is not None:
        if not _iguales(csrf, encontrada[1].csrf):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Falta el token CSRF")
        cerrar_sesion(sesion, token or "")
        sesion.commit()
    respuesta = RedirectResponse("/login", status.HTTP_303_SEE_OTHER)
    respuesta.delete_cookie(COOKIE_SESION)
    return respuesta
