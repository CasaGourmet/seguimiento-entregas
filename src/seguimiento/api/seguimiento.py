"""Página de seguimiento del cliente (HU-14; SRS RF-25, RF-26, RN-14, RN-15, RNF-18, RNF-19, CU-18).

- `POST /api/panel/paradas/{id}/link-seguimiento`: el panel pide el link de una parada (detrás de
  la sesión, en `main.py`). Si ya tiene uno vigente devuelve ese. HU-13 lo va a usar al mandar el
  aviso de "salió".
- `GET /api/seguimiento/{token}`: lo que ve el cliente. Solo comprobante, localidad, fecha,
  estado en lenguaje claro, franja y hora del último cambio (RN-14). Sin link válido responde
  siempre lo mismo, sea inexistente, vencido o revocado (RNF-18).
- `GET /s/{token}`: la página que abre el cliente. Igual que la del repartidor, es la misma para
  cualquier token y no lo lleva escrito: lo lee de la dirección y pide los datos a la API cada
  60 segundos (RF-25).
- `GET /robots.txt`: nada del sitio se indexa (RNF-19).
"""

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel

from seguimiento.api.limite import limitar_peticiones
from seguimiento.api.paradas import AhoraDep, SesionDep
from seguimiento.dominio.seguimiento import TEXTO_NO_DISPONIBLE, url_seguimiento
from seguimiento.infra.config import get_settings
from seguimiento.infra.servicio_seguimiento import link_de_seguimiento, seguimiento_por_token

panel = APIRouter(prefix="/api/panel/paradas", tags=["link de seguimiento"])
datos = APIRouter(
    prefix="/api/seguimiento",
    tags=["seguimiento"],
    dependencies=[Depends(limitar_peticiones)],
)
pagina = APIRouter(tags=["seguimiento"])

NO_DISPONIBLE = "Link no disponible"

_CABECERAS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",  # el token viaja en la dirección: que no se filtre
    "X-Robots-Tag": "noindex, nofollow",
}


class LinkGenerado(BaseModel):
    url: str
    creado: bool  # False si la parada ya tenía un link vigente y se devolvió ese


@panel.post("/{parada_id}/link-seguimiento")
def post_link_seguimiento(
    parada_id: int, sesion: SesionDep, ahora: AhoraDep, response: Response
) -> LinkGenerado:
    """El link de seguimiento de la parada: el vigente o uno nuevo."""
    try:
        resultado = link_de_seguimiento(sesion, parada_id, ahora)
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    response.status_code = status.HTTP_201_CREATED if resultado.creado else status.HTTP_200_OK
    return LinkGenerado(
        url=url_seguimiento(get_settings().base_publica, resultado.link.token),
        creado=resultado.creado,
    )


@datos.get("/{token}")
def get_seguimiento(
    token: str, sesion: SesionDep, ahora: AhoraDep, response: Response
) -> dict[str, Any]:
    """El estado del pedido para el cliente. Cualquier link inválido responde igual."""
    vista = seguimiento_por_token(sesion, token, ahora)
    if vista is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_DISPONIBLE, headers=_CABECERAS)
    response.headers.update(_CABECERAS)
    return asdict(vista)


@pagina.get("/robots.txt", response_class=PlainTextResponse)
def get_robots() -> PlainTextResponse:
    """Ninguna página del sitio se indexa: el panel es privado y los links son personales."""
    return PlainTextResponse("User-agent: *\nDisallow: /\n")


@pagina.get("/s/{token}", response_class=HTMLResponse)
def get_pagina(token: str) -> HTMLResponse:
    """La página del cliente. No depende del token: ver el docstring del módulo."""
    return HTMLResponse(PAGINA, headers=_CABECERAS)


PAGINA = (
    """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="no-referrer">
<title>Seguimiento de tu pedido - Casa Gourmet</title>
<style>
  :root { --fondo: #f6f3ee; --tarjeta: #ffffff; --texto: #1f1b16; --suave: #5c5448;
    --marca: #7a1f2b; --linea: #e3ddd3; --azul: #1d4f91; --verde: #1e6b3a; --ambar: #8a4b00; }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--fondo); color: var(--texto);
    font: 17px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  main { max-width: 480px; margin: 0 auto; padding: 20px 16px 32px; }
  header { display: flex; align-items: center; gap: 12px; margin-bottom: 20px; }
  .logo { width: 48px; height: 48px; border-radius: 50%; background: var(--marca); color: #fff;
    display: grid; place-items: center; font: 700 20px/1 Georgia, "Times New Roman", serif;
    flex: none; }
  .marca { font: 700 22px/1.1 Georgia, "Times New Roman", serif; color: var(--marca); }
  .sub { color: var(--suave); font-size: 15px; }
  .tarjeta { background: var(--tarjeta); border: 1px solid var(--linea); border-radius: 14px;
    padding: 20px 18px; }
  .estado { font-size: 22px; font-weight: 700; line-height: 1.3; margin: 0 0 6px;
    padding-left: 14px; border-left: 6px solid var(--azul); }
  .estado.LLEGANDO { border-color: var(--verde); }
  .estado.ENTREGADA { border-color: var(--verde); color: var(--verde); }
  .estado.NO_ENTREGADA, .estado.QUITADA { border-color: var(--ambar); }
  .franja { margin: 14px 0 0; font-size: 18px; }
  dl { margin: 18px 0 0; display: grid; grid-template-columns: auto 1fr; gap: 6px 14px; }
  dt { color: var(--suave); }
  dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
  .pie { margin-top: 14px; color: var(--suave); font-size: 15px; }
  .aviso { margin-top: 10px; color: var(--ambar); font-size: 15px; }
  [hidden] { display: none !important; }
</style>
</head><body><main>
<header><div class="logo" aria-hidden="true">CG</div>
<div><div class="marca">Casa Gourmet</div><div class="sub">Seguimiento de tu pedido</div></div>
</header>
<section class="tarjeta" id="tarjeta" aria-live="polite">
  <p id="cargando">Cargando…</p>
  <div id="datos" hidden>
    <p class="estado" id="estado"></p>
    <p class="franja" id="franja" hidden></p>
    <dl>
      <dt>Comprobante</dt><dd id="comprobante"></dd>
      <dt id="localidad-t">Localidad</dt><dd id="localidad"></dd>
      <dt>Fecha</dt><dd id="fecha"></dd>
    </dl>
    <p class="pie" id="actualizado" hidden></p>
    <p class="aviso" id="sin-conexion" hidden>Sin conexión. Mostramos lo último que vimos.</p>
  </div>
  <p id="no-disponible" hidden>"""
    + TEXTO_NO_DISPONIBLE
    + """</p>
</section>
</main>
<script>
(function () {
  "use strict";
  var CADA_MS = 60000;  // RF-25: se actualiza sola cada 60 segundos
  var partes = location.pathname.split("/");
  var token = partes[partes.length - 1] || "";
  var $ = function (id) { return document.getElementById(id); };
  var hayDatos = false;
  var terminado = false;

  function noDisponible() {
    terminado = true;
    $("cargando").hidden = true;
    $("datos").hidden = true;  // sin ningún otro dato (CU-18 FA-1)
    $("no-disponible").hidden = false;
  }

  function mostrar(d) {
    hayDatos = true;
    $("cargando").hidden = true;
    $("no-disponible").hidden = true;
    var estado = $("estado");
    estado.textContent = d.estado_texto;
    estado.className = "estado " + d.estado;
    $("franja").hidden = !d.franja;
    $("franja").textContent = d.franja ? "Llega " + d.franja + "." : "";
    $("comprobante").textContent = d.comprobante;
    $("localidad").textContent = d.localidad || "";
    $("localidad").hidden = $("localidad-t").hidden = !d.localidad;
    $("fecha").textContent = d.fecha;
    $("actualizado").hidden = !d.actualizado;
    $("actualizado").textContent = d.actualizado ? "Última actualización: " + d.actualizado : "";
    $("sin-conexion").hidden = true;
    $("datos").hidden = false;
  }

  function actualizar() {
    if (terminado) { return; }
    if (!/^[A-Za-z0-9_-]+$/.test(token)) { noDisponible(); return; }
    fetch("/api/seguimiento/" + encodeURIComponent(token),
          { cache: "no-store", credentials: "omit" })
      .then(function (r) {
        if (r.status === 404) { noDisponible(); return null; }
        if (!r.ok) { throw new Error(String(r.status)); }
        return r.json();
      })
      .then(function (d) { if (d) { mostrar(d); } })
      .catch(function () {
        if (hayDatos) { $("sin-conexion").hidden = false; }
        else {
          $("cargando").textContent = "No pudimos cargar tu pedido. Reintentamos en un minuto.";
        }
      });
  }

  actualizar();
  setInterval(actualizar, CADA_MS);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") { actualizar(); }
  });
})();
</script>
</body></html>
"""
)
