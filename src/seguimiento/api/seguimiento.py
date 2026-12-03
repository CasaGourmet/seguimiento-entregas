"""Página de seguimiento del cliente (HU-14; SRS RF-25, RF-26, RN-14, RN-15, RNF-18, RNF-19, CU-18).

- `POST /api/panel/paradas/{id}/link-seguimiento`: el panel pide el link de una parada (detrás de
  la sesión, en `main.py`). Si ya tiene uno vigente devuelve ese. HU-13 lo va a usar al mandar el
  aviso de "salió".
- `GET /api/seguimiento/{token}`: lo que ve el cliente. Solo comprobante, localidad, fecha,
  estado en lenguaje claro, franja y hora del último cambio (RN-14). Sin link válido responde
  siempre lo mismo, sea inexistente, vencido o revocado (RNF-18).
- `GET /s/{token}`: la página que abre el cliente. Igual que la del repartidor, es la misma para
  cualquier token y no lo lleva escrito: lo lee de la dirección y pide los datos a la API cada
  60 segundos (RF-25). Lo único que cambia la página es el número de WhatsApp de consultas
  (`WHATSAPP_CONSULTAS`), que es uno para todo el sitio (UX-03).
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
from seguimiento.dominio.telefono import telefono_whatsapp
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
    return HTMLResponse(pagina_cliente(get_settings().whatsapp_consultas), headers=_CABECERAS)


def pagina_cliente(whatsapp: str | None) -> str:
    """El HTML de la página (UX-03).

    Es el mismo para cualquier token (TT-08): solo cambia con el número de WhatsApp de consultas,
    que es uno para todo el sitio. Sin un número válido no hay botón: la página pide responder el
    mensaje donde llegó el link.
    """
    numero = telefono_whatsapp(whatsapp) or ""  # solo dígitos: no hace falta escaparlo
    return PAGINA.replace("__WHATSAPP__", numero)


# El tilde blanco de los pasos ya hechos (SVG dibujado, no un carácter).
_TILDE = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E"
    "%3Cpath d='M3.5 8.5l3 3 6-7' fill='none' stroke='%23fff' stroke-width='2.2' "
    "stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E"
)

PAGINA = (
    """<!doctype html>
<html lang="es-AR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="no-referrer">
<meta property="og:title" content="Seguimiento de tu pedido · Casa Gourmet">
<meta property="og:description" content="Mirá en qué anda tu pedido.">
<meta property="og:site_name" content="Casa Gourmet">
<meta name="theme-color" content="#7a1f2b">
<title>Seguimiento de tu pedido · Casa Gourmet</title>
<style>
  :root { --fondo: #f6f3ee; --tarjeta: #ffffff; --texto: #1f1b16; --suave: #5c5448;
    --marca: #7a1f2b; --marca-suave: #f3e6e8; --linea: #e3ddd3; --verde: #1e6b3a;
    --verde-oscuro: #17552e; --verde-suave: #edf5ef; --ambar: #8a4b00; --ambar-fondo: #fdf3e4;
    --ambar-linea: #ecd3ad; }
  * { box-sizing: border-box; }
  ::selection { background: var(--marca); color: #fff; }
  body { margin: 0; background: var(--fondo); color: var(--texto);
    font: 17px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  main { max-width: 480px; margin: 0 auto; padding: 20px 16px 32px; }
  header { display: flex; align-items: center; gap: 12px; margin-bottom: 20px; }
  .logo { width: 48px; height: 48px; border-radius: 50%; background: var(--marca); color: #fff;
    display: grid; place-items: center; font: 700 20px/1 Georgia, "Times New Roman", serif;
    flex: none; }
  .marca { font: 700 22px/1.1 Georgia, "Times New Roman", serif; color: var(--marca); }
  .sub { color: var(--suave); font-size: 16px; }
  .tarjeta { background: var(--tarjeta); border: 1px solid var(--linea); border-radius: 14px;
    padding: 20px 18px; }
  p, h1 { margin: 0; }

  /* Tres pasos: el actual se marca con relleno, aro, negrita y aria-current; no solo color. */
  .pasos { list-style: none; margin: 0 0 20px; padding: 0; display: grid;
    grid-template-columns: repeat(3, 1fr); text-align: center; font-size: 15px;
    color: var(--suave); }
  .pasos li { position: relative; padding-top: 32px; }
  .pasos li::before { content: ""; position: absolute; top: 4px; left: 50%; width: 22px;
    height: 22px; margin-left: -11px; border-radius: 50%; border: 2px solid var(--linea);
    background: var(--tarjeta); z-index: 1; }
  .pasos li + li::after { content: ""; position: absolute; top: 14px; right: 50%; width: 100%;
    height: 2px; background: var(--linea); }
  .pasos li.hecho::before, .pasos li.actual::before { border-color: var(--marca);
    background-color: var(--marca); }
  .pasos li.hecho + li::after, .pasos li.actual::after, .pasos li.hecho::after {
    background: var(--marca); }
  .pasos li.hecho::before { background-image: url(\""""
    + _TILDE
    + """\");
    background-position: center; background-size: 14px; background-repeat: no-repeat; }
  .pasos li.actual::before { box-shadow: 0 0 0 4px var(--marca-suave); }
  .pasos li.actual { color: var(--texto); font-weight: 700; }

  .estado { font-size: 23px; font-weight: 700; line-height: 1.3; text-wrap: balance; }
  .estado.ENTREGADA { color: var(--verde); }
  .problema { background: var(--ambar-fondo); border: 1px solid var(--ambar-linea);
    border-radius: 10px; padding: 14px; }
  .problema .estado { color: var(--ambar); font-size: 21px; }
  .detalle { margin-top: 8px; }
  .franja { margin-top: 16px; }
  .franja span { display: block; color: var(--suave); font-size: 16px; }
  .franja strong { display: block; font-size: 19px; font-weight: 700; }
  .demora { margin-top: 10px; padding: 10px 12px; border-radius: 10px;
    background: var(--ambar-fondo); border: 1px solid var(--ambar-linea); color: var(--ambar);
    font-weight: 600; }
  /* Etiqueta arriba del dato: el comprobante entra entero en 360 px */
  dl { margin: 18px 0 0; padding-top: 16px; border-top: 1px solid var(--linea); display: grid;
    grid-template-columns: 1fr 1fr; gap: 12px 14px; }
  dl .ancho { grid-column: 1 / -1; }
  dt { color: var(--suave); font-size: 16px; }
  dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
  .pie { margin-top: 14px; color: var(--suave); font-size: 16px; }
  .pie:not([hidden]) + .pie { margin-top: 2px; }
  .aviso { margin-top: 10px; color: var(--ambar); font-size: 16px; font-weight: 600; }

  .contacto { margin-top: 20px; }
  .ayuda { color: var(--suave); font-size: 16px; margin-bottom: 8px; }
  .boton { display: flex; align-items: center; justify-content: center; gap: 10px;
    min-height: 52px; width: 100%; padding: 12px 16px; border-radius: 12px;
    font: 700 17px/1.2 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    text-decoration: none; cursor: pointer; border: 2px solid var(--verde);
    background: var(--tarjeta); color: var(--verde); }
  .boton svg { width: 22px; height: 22px; flex: none; }
  .boton:hover { background: var(--verde-suave); }
  .boton.principal { background: var(--verde); color: #fff; }
  .boton.principal:hover { background: var(--verde-oscuro); border-color: var(--verde-oscuro); }
  .reintentar { margin-top: 14px; border-color: var(--marca); color: var(--marca); }
  .reintentar:hover { background: var(--marca-suave); }
  :focus-visible { outline: 3px solid var(--marca); outline-offset: 3px; border-radius: 6px; }
  .boton:focus-visible { border-radius: 12px; }
  [hidden] { display: none !important; }
</style>
</head><body><main data-whatsapp="__WHATSAPP__">
<header><div class="logo" aria-hidden="true">CG</div>
<div><div class="marca">Casa Gourmet</div><div class="sub">Seguimiento de tu pedido</div></div>
</header>
<section class="tarjeta" id="tarjeta">
  <div id="cargando" role="status">
    <p id="cargando-texto">Buscando tu pedido…</p>
    <button type="button" class="boton reintentar" id="reintentar" hidden>Reintentar ahora</button>
  </div>
  <div id="datos" hidden>
    <ol class="pasos" id="pasos" aria-label="En qué paso está tu pedido">
      <li id="paso-1">Preparando</li>
      <li id="paso-2">En camino</li>
      <li id="paso-3">Entregado</li>
    </ol>
    <div id="caja-estado">
      <div aria-live="polite"><h1 class="estado" id="estado"></h1></div>
      <p class="detalle" id="detalle" hidden></p>
    </div>
    <p class="franja" id="franja" hidden><span>Horario estimado</span>
      <strong id="franja-texto"></strong></p>
    <p class="demora" id="demora" hidden></p>
    <dl>
      <div class="ancho"><dt>Comprobante</dt><dd id="comprobante"></dd></div>
      <div id="localidad-par"><dt>Localidad</dt><dd id="localidad"></dd></div>
      <div><dt>Fecha de entrega</dt><dd id="fecha"></dd></div>
    </dl>
    <p class="pie" id="movimiento" hidden></p>
    <p class="pie" id="se-actualiza">Esta página se actualiza sola, no hace falta recargarla.</p>
    <p class="aviso" id="sin-conexion" hidden></p>
  </div>
  <div id="no-disponible" hidden>
    <h1 class="estado">"""
    + TEXTO_NO_DISPONIBLE
    + """</h1>
  </div>
  <div class="contacto" id="contacto" hidden>
    <p class="ayuda" id="contacto-ayuda" hidden></p>
    <a class="boton" id="whatsapp" hidden rel="noopener noreferrer">
      <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor"
        stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path
        d="M20 11.5a8 8 0 0 1-11.8 7L4 20l1.5-4.1A8 8 0 1 1 20 11.5z"/></svg>
      <span>Escribinos por WhatsApp</span>
    </a>
  </div>
</section>
</main>
<script>
(function () {
  "use strict";
  var CADA_MS = 60000;  // RF-25: se actualiza sola cada 60 segundos
  var ZONA = "America/Argentina/Buenos_Aires";
  var partes = location.pathname.split("/");
  var token = partes[partes.length - 1] || "";
  var $ = function (id) { return document.getElementById(id); };
  var WHATSAPP = document.querySelector("main").getAttribute("data-whatsapp") || "";
  var hayDatos = false;
  var terminado = false;
  var ultimaVez = "";

  // Solo se escribe lo que cambió: así un lector de pantalla no repite todo cada minuto.
  function poner(el, texto) { if (el.textContent !== texto) { el.textContent = texto; } }
  function ver(el, visible) { if (el.hidden === visible) { el.hidden = !visible; } }

  // Fecha y hora de Argentina, sin depender de la zona configurada en el celular.
  function ahoraArt() {
    var p = {};
    new Intl.DateTimeFormat("en-GB", { timeZone: ZONA, year: "numeric", month: "2-digit",
      day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
      .formatToParts(new Date()).forEach(function (x) { p[x.type] = x.value; });
    return { dia: p.year + p.month + p.day, minutos: Number(p.hour) * 60 + Number(p.minute),
      hora: p.hour + ":" + p.minute };
  }

  // ¿Ya pasó el horario estimado y el pedido sigue abierto?
  function demorado(d, ahora) {
    if (d.final) { return false; }
    var f = /^(\\d{2})\\/(\\d{2})\\/(\\d{4})$/.exec(d.fecha || "");
    if (!f) { return false; }
    var dia = f[3] + f[2] + f[1];
    if (dia !== ahora.dia) { return dia < ahora.dia; }
    var fin = /y las (\\d{2}):(\\d{2})$/.exec(d.franja || "");
    return !!fin && ahora.minutos > Number(fin[1]) * 60 + Number(fin[2]);
  }

  // destacado = botón lleno: algo salió distinto de lo esperado.
  function contacto(ayuda, destacado, comprobante) {
    var boton = $("whatsapp");
    var texto = ayuda;
    if (WHATSAPP) {
      var mensaje = "Hola, tengo una consulta sobre mi pedido" +
        (comprobante ? " " + comprobante : "") + ".";
      var url = "https://wa.me/" + WHATSAPP + "?text=" + encodeURIComponent(mensaje);
      if (boton.getAttribute("href") !== url) { boton.setAttribute("href", url); }
      var clase = destacado ? "boton principal" : "boton";
      if (boton.className !== clase) { boton.className = clase; }
    } else {
      // Sin número cargado: "escribinos" pasa a "respondé el mensaje donde te llegó este link".
      var responder = "espondé el mensaje de WhatsApp donde te llegó este link.";
      texto = /scribinos\\.$/.test(ayuda)
        ? ayuda.replace(/([Ee])scribinos\\.$/, function (_, e) {
          return (e === "E" ? "R" : "r") + responder; })
        : (ayuda ? ayuda + " " : "") + "R" + responder;
    }
    ver(boton, !!WHATSAPP);
    poner($("contacto-ayuda"), texto);
    ver($("contacto-ayuda"), !!texto);
    ver($("contacto"), true);
  }

  function noDisponible() {
    terminado = true;
    ver($("cargando"), false);
    ver($("datos"), false);  // sin ningún otro dato (CU-18 FA-1)
    ver($("no-disponible"), true);
    contacto("Si tenés una consulta sobre tu pedido, escribinos.", true, "");
  }

  function pasos(estado) {
    var actual = { PROGRAMADA: 1, EN_CAMINO: 2, LLEGANDO: 2, ENTREGADA: 3 }[estado] || 0;
    ver($("pasos"), actual > 0);
    poner($("paso-2"), estado === "LLEGANDO" ? "Llegando" : "En camino");
    for (var i = 1; i <= 3; i++) {
      var li = $("paso-" + i);
      var clase = i < actual || actual === 3 ? "hecho" : i === actual ? "actual" : "";
      if (li.className !== clase) { li.className = clase; }
      if (i === actual) { li.setAttribute("aria-current", "step"); }
      else { li.removeAttribute("aria-current"); }
    }
  }

  // "04/12/2026" -> "jueves 04/12". La fecha ya viene en Argentina (RN-19).
  function diaDeEntrega(fecha) {
    var f = /^(\\d{2})\\/(\\d{2})\\/(\\d{4})$/.exec(fecha || "");
    if (!f) { return fecha || ""; }
    var dias = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
    var dia = new Date(Date.UTC(Number(f[3]), Number(f[2]) - 1, Number(f[1]))).getUTCDay();
    return dias[dia] + " " + f[1] + "/" + f[2];
  }

  function textoDetalle(d) {
    if (d.estado === "PROGRAMADA") {
      return "Lo entregamos el " + diaDeEntrega(d.fecha) +
        ". Cuando salga, acá vas a ver el horario estimado.";
    }
    if (d.estado === "LLEGANDO") { return "Asegurate de que haya alguien para recibirlo."; }
    if (d.estado === "ENTREGADA" && d.actualizado) {
      // "HH:MM" si fue el día de la entrega; "dd/mm/aaaa HH:MM" si fue otro día.
      var partes = d.actualizado.split(" ");
      return partes.length > 1
        ? "Lo entregamos el " + partes[0] + " a las " + partes[1] + "."
        : "Lo entregamos a las " + d.actualizado + ".";
    }
    if (d.estado === "NO_ENTREGADA" || d.estado === "QUITADA") {
      return "Va a ser por WhatsApp, para contarte cómo seguimos.";
    }
    return "";
  }

  function mostrar(d) {
    hayDatos = true;
    var ahora = ahoraArt();
    ultimaVez = ahora.hora;
    ver($("cargando"), false);
    ver($("no-disponible"), false);
    var problema = d.estado === "NO_ENTREGADA" || d.estado === "QUITADA";
    var estado = $("estado");
    poner(estado, d.estado_texto);  // el título de §10.1 del SRS, tal cual llega
    if (estado.className !== "estado " + d.estado) { estado.className = "estado " + d.estado; }
    var caja = problema ? "problema" : "";
    if ($("caja-estado").className !== caja) { $("caja-estado").className = caja; }
    pasos(d.estado);

    var detalle = textoDetalle(d);
    poner($("detalle"), detalle);
    ver($("detalle"), !!detalle);

    poner($("franja-texto"), d.franja || "");
    ver($("franja"), !!d.franja);
    var tarde = demorado(d, ahora);
    poner($("demora"), tarde
      ? "Viene más demorado de lo previsto. Apenas haya una novedad la vas a ver acá." : "");
    ver($("demora"), tarde);

    poner($("comprobante"), d.comprobante);
    poner($("localidad"), d.localidad || "");
    ver($("localidad-par"), !!d.localidad);
    poner($("fecha"), d.fecha);
    var movimiento = d.actualizado && d.estado !== "ENTREGADA";  // ahí ya está en el detalle
    poner($("movimiento"), movimiento ? "Último movimiento: " + d.actualizado : "");
    ver($("movimiento"), !!movimiento);
    ver($("se-actualiza"), !d.final);
    ver($("sin-conexion"), false);
    ver($("datos"), true);

    if (problema) { contacto("Si querés adelantarte, escribinos.", true, d.comprobante); }
    else if (tarde) { contacto("¿Necesitás saber algo más? Escribinos.", true, d.comprobante); }
    else if (d.estado === "ENTREGADA") {
      contacto("¿No lo recibiste? Escribinos.", false, d.comprobante);
    } else { contacto("¿Tenés una consulta?", false, d.comprobante); }
  }

  function fallo() {
    if (hayDatos) {
      poner($("sin-conexion"),
        "Sin conexión. Te mostramos lo último que vimos, a las " + ultimaVez + ".");
      ver($("sin-conexion"), true);
    } else {
      poner($("cargando-texto"),
        "No pudimos cargar tu pedido. Revisá tu conexión; probamos de nuevo en un minuto.");
      ver($("reintentar"), true);
    }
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
      .catch(fallo);
  }

  $("reintentar").addEventListener("click", function () {
    poner($("cargando-texto"), "Buscando tu pedido…");
    ver($("reintentar"), false);
    actualizar();
  });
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
