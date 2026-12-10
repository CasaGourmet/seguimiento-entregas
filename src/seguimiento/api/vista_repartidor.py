"""Ver mi recorrido en el celular (HU-08; SRS RF-16, RF-21, RNF-01, RNF-04, RNF-06).

- `GET /api/repartidor/{token}/paradas`: los datos de la ruta a la que da acceso el link.
- `GET /r/{token}`: la pantalla que abre el repartidor. Es la misma para cualquier token y no
  lo lleva escrito: lo lee de la dirección y pide los datos a la API, que es quien decide si el
  link sirve. Así un link inexistente, vencido o revocado se ve igual que uno bueno hasta ahí
  (RNF-18) y la página no queda guardada con un token adentro.

La pantalla registra el resultado de cada parada con "Entregado" (y "¿Cobraste?" si es efectivo,
HU-09) o "No entregado" con su motivo (HU-10), por `acciones_repartidor`. Después de cada toque
muestra "Deshacer" durante 2 minutos (HU-11): solo para la última acción y una sola vez.
En las otras paradas abiertas hay un botón "Voy a esta" (RN-12 bis): si el repartidor cambia el
orden, toca ahí y esa pasa a ser la "Llegando". No ofrece "Deshacer": para volver, toca "Voy a
esta" en la que corresponde.
Arriba, "Abrir en Maps las próximas N paradas" (RF-21 bis) carga en Google Maps de una sola vez
hasta 10 paradas abiertas en el orden de la hoja (la "Llegando" primero). Se arma en el celular con
lo que se ve, así que al tocarlo de nuevo trae las siguientes que quedan.

Sin señal (HU-12, RF-20, CU-17): un service worker (`GET /r/sw.js`) guarda la pantalla en la
primera visita y la sirve cuando no hay conexión; la página guarda en IndexedDB la última ruta, la
cola de acciones, el último toque y los avisos, y reenvía la cola sola (cada 30 s, al volver la
señal y al abrir la pantalla) con la misma `id_accion`, de a una y en orden.
"""

import hashlib
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from seguimiento.api.limite import limitar_peticiones
from seguimiento.api.links import LINK_NO_DISPONIBLE
from seguimiento.api.paradas import AhoraDep, SesionDep
from seguimiento.dominio.entidades import EstadoParada, FormaPago
from seguimiento.dominio.tablero import TEXTO_ESTADO
from seguimiento.dominio.vista_repartidor import (
    MAX_LARGO_URL_MAPS,
    MAX_PARADAS_MAPS,
    cobrar_efectivo,
    destino_maps,
    puede_entregar,
    url_maps,
    url_telefono,
)
from seguimiento.infra.modelos import Ruta
from seguimiento.infra.servicio_links import buscar_ruta_por_token
from seguimiento.infra.servicio_repartidor import ParadaDelRepartidor, paradas_de_la_ruta

datos = APIRouter(
    prefix="/api/repartidor",
    tags=["repartidor"],
    dependencies=[Depends(limitar_peticiones)],
)
pantalla = APIRouter(tags=["repartidor"])


def _parada(p: ParadaDelRepartidor) -> dict[str, Any]:
    return {
        "id": p.id,
        "orden": p.orden,
        "hora": None if p.hora is None else f"{p.hora:%H:%M}",
        "cliente": p.cliente,
        "direccion": p.direccion,
        "localidad": p.localidad,
        "telefono": p.telefono,
        "telefono_url": url_telefono(p.telefono),
        "comentario": p.comentario,
        "maps_url": url_maps(p.direccion, p.localidad),
        "maps_destino": destino_maps(p.direccion, p.localidad),  # para "próximas paradas"
        "estado": p.estado.value,
        "estado_texto": TEXTO_ESTADO[p.estado],
        "cobrar_efectivo": cobrar_efectivo(p.forma_pago, p.estado),
        "cobro": p.cobro.value,
        "efectivo": p.forma_pago is FormaPago.EFECTIVO,  # al entregar pregunta "¿Cobraste?"
        "puede_entregar": puede_entregar(p.estado),
    }


def recorrido_del_repartidor(sesion: Session, ruta: Ruta) -> dict[str, Any]:
    """La ruta con sus paradas en orden, tal como la muestra el celular."""
    paradas = paradas_de_la_ruta(sesion, ruta.id)
    llegando = next((p.id for p in paradas if p.estado is EstadoParada.LLEGANDO), None)
    return {
        "ruta": {"fecha": ruta.fecha.isoformat(), "repartidor": ruta.repartidor},
        "llegando_id": llegando,
        "paradas": [_parada(p) for p in paradas],
    }


@datos.get("/{token}/paradas")
def get_paradas(
    token: str, sesion: SesionDep, ahora: AhoraDep, response: Response
) -> dict[str, Any]:
    """La ruta del repartidor con sus paradas en orden. Cualquier link inválido responde igual."""
    ruta = buscar_ruta_por_token(sesion, token, ahora)
    if ruta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, LINK_NO_DISPONIBLE)
    response.headers["Cache-Control"] = "no-store"
    return recorrido_del_repartidor(sesion, ruta)


_CABECERAS_PAGINA = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",  # el token viaja en la dirección: que no se filtre
    "X-Robots-Tag": "noindex, nofollow",
}


@pantalla.get("/r/sw.js")
def get_service_worker() -> Response:
    """El service worker que deja abrir la pantalla sin señal (HU-12, RF-20).

    Vive bajo /r/ para que su alcance sea justo ese: solo toca la pantalla del repartidor.
    Se declara antes que `/r/{token}`; un token real (base64url, sin puntos) nunca se llama así.
    """
    return Response(
        SERVICE_WORKER,
        media_type="text/javascript",
        headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex, nofollow"},
    )


@pantalla.get("/r/shell", response_class=HTMLResponse)
def get_cascara() -> HTMLResponse:
    """La misma pantalla, para que el service worker la guarde al instalarse (HU-12)."""
    return HTMLResponse(PAGINA, headers=_CABECERAS_PAGINA)


@pantalla.get("/r/{token}", response_class=HTMLResponse)
def get_pantalla(token: str) -> HTMLResponse:
    """La pantalla del repartidor. No depende del token: ver el docstring del módulo."""
    return HTMLResponse(PAGINA, headers=_CABECERAS_PAGINA)


PAGINA = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="theme-color" content="#1a1a1a">
<title>Mi recorrido - Casa Gourmet</title>
<style>
:root{--texto:#1a1a1a;--suave:#4a4a4a;--fondo:#f2f2f2;--borde:#767676;--rojo:#b00020;
--ambar:#7a4a00;--ambar-fondo:#fff3d6;--verde:#146c2e;--azul:#0b57d0;--cerrada:#e6e6e6}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--fondo);color:var(--texto);font:18px/1.4 system-ui,sans-serif}
::selection{background:#0b57d0;color:#fff}
:focus-visible{outline:3px solid var(--azul);outline-offset:2px}
header{padding:12px 16px 14px;background:#1a1a1a;color:#fff}
header h1{margin:0;font-size:1.25rem;line-height:1.2}
header p{margin:2px 0 0;font-size:1rem}
#progreso{margin-top:8px;font-weight:700}
#progreso[hidden],#ir-proxima[hidden],#maps-tramo[hidden],#maps-nota[hidden]{display:none}
#ir-proxima{display:block;width:100%;min-height:48px;margin-top:10px;padding:8px 12px;
border:2px solid #fff;border-radius:10px;background:transparent;color:#fff;font-weight:700;
text-align:left}
#ir-proxima:focus-visible{outline-color:#fff}
#maps-tramo{display:flex;flex-direction:column;justify-content:center;min-height:52px;
margin-top:10px;padding:8px 12px;border-radius:10px;background:var(--azul);color:#fff;
font-weight:700;line-height:1.25;text-decoration:none}
#maps-tramo small{font-size:.9375rem;font-weight:600}
#maps-tramo:focus-visible{outline-color:#fff}
#maps-nota{margin:6px 0 0;font-size:1rem}
main{padding:12px 16px 176px;max-width:36rem;margin:0 auto}
#mensaje{margin:0;padding:24px 8px 8px;font-size:1.125rem;text-align:center}
#reintentar[hidden],#mensaje[hidden]{display:none}
#reintentar{max-width:20rem;margin:12px auto 0}
#estado{position:sticky;top:0;z-index:6;display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;
margin:0 -16px 12px;padding:10px 16px;background:#333;color:#fff;font-size:1rem;font-weight:700}
#estado[hidden]{display:none}
#estado .punto{flex:none;width:12px;height:12px;border-radius:50%;background:#ffb74d}
#estado.enviando .punto{background:#8fd19e}
#estado .texto{flex:1 1 12rem}
#estado button{flex:none;min-height:48px;padding:0 16px;border:2px solid #fff;border-radius:8px;
background:transparent;color:#fff;font-weight:700}
#estado button:focus-visible{outline-color:#fff}
#aviso{margin:0 0 12px;padding:12px;border-radius:10px;background:var(--ambar-fondo);
border:2px solid var(--ambar);color:var(--texto)}
#aviso[hidden],#fin[hidden]{display:none}
#aviso h2,#fin h2{margin:0 0 6px;font-size:1.125rem}
#aviso p{margin:0 0 8px}
#fin{margin:0 0 12px;padding:16px;border-radius:10px;background:#fff;border:3px solid var(--verde)}
#fin p{margin:4px 0 0}
ol{list-style:none;margin:0;padding:0}
li{background:#fff;border:2px solid var(--borde);border-radius:12px;padding:14px;margin:0 0 14px;
overflow-wrap:anywhere;scroll-margin-top:72px}
li.llegando{border-color:var(--ambar);border-width:4px;background:var(--ambar-fondo)}
li.cerrada{background:var(--cerrada);border-color:#b0b0b0;padding:10px 14px}
.llegando-texto{margin:0 0 6px;color:var(--ambar);font-weight:800;font-size:1rem}
.fila{display:flex;gap:8px;align-items:baseline;justify-content:space-between}
.cliente{font-size:1.25rem;font-weight:800;line-height:1.25}
li.cerrada .cliente{font-size:1.0625rem;font-weight:700}
.hora{font-weight:700;white-space:nowrap}
.etiquetas{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 0}
.estado{display:inline-flex;align-items:center;gap:4px;padding:2px 10px;border-radius:999px;
border:2px solid var(--texto);font-size:1rem;font-weight:700;background:#fff}
.estado.ok{border-color:var(--verde);color:var(--verde)}
.estado.mal{border-color:var(--rojo);color:var(--rojo)}
li.llegando .estado{background:var(--ambar);border-color:var(--ambar);color:#fff}
.pendiente{display:inline-flex;align-items:center;gap:4px;padding:2px 10px;border-radius:999px;
border:2px dashed var(--ambar);background:var(--ambar-fondo);color:var(--ambar);font-size:1rem;
font-weight:700}
.icono{width:1.1em;height:1.1em;flex:none;fill:none;stroke:currentColor;stroke-width:3;
stroke-linecap:round;stroke-linejoin:round}
.cobrar{display:block;margin:10px 0 0;padding:10px 12px;background:var(--rojo);color:#fff;
font-size:1.125rem;font-weight:800;text-align:center;border-radius:8px;letter-spacing:.02em}
.cobro{margin:6px 0 0;font-weight:700}
.direccion{margin:10px 0 0;font-weight:700}
.comentario{margin:8px 0 0;padding:8px 10px;border-radius:8px;background:#f4f4f4;
white-space:pre-wrap}
li.llegando .comentario{background:#fff}
.botones{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
a.boton{display:flex;flex-direction:column;align-items:center;justify-content:center;
min-height:52px;min-width:48px;padding:6px 16px;border-radius:10px;background:var(--azul);
color:#fff;font-size:1.0625rem;font-weight:700;line-height:1.2;text-decoration:none;
flex:1 1 9rem;text-align:center}
a.boton.llamar{background:var(--verde)}
a.boton small{font-size:.875rem;font-weight:600}
button{font:inherit;cursor:pointer;touch-action:manipulation}
button:disabled{cursor:not-allowed}
button.grande{display:flex;align-items:center;justify-content:center;gap:8px;width:100%;
min-height:56px;margin-top:12px;padding:8px 16px;border:0;border-radius:12px;
background:var(--verde);color:#fff;font-size:1.25rem;font-weight:800;line-height:1.2;text-align:center}
button.grande.secundario{background:#fff;color:var(--texto);border:2px solid var(--borde)}
button.grande.peligro{background:#fff;color:var(--rojo);border:3px solid var(--rojo)}
button.grande:disabled{background:#d6d6d6;color:#4a4a4a;border-color:#d6d6d6}
button.enlace{display:block;min-height:48px;margin:6px 0 -6px;padding:0;border:0;background:none;
color:var(--azul);font-weight:700;text-decoration:underline;text-underline-offset:3px}
.acciones{margin-top:14px}
.acciones button.entregar{min-height:64px;margin-top:0}
.acciones button.noentregar{margin-top:16px}
.voy{margin-top:14px;padding-top:12px;border-top:2px dashed #b0b0b0}
.voy button.grande{margin-top:0;border-color:var(--ambar);color:var(--ambar)}
.voy p{margin:6px 0 0;color:var(--suave);font-size:1rem}
.dialogo{position:fixed;inset:0;z-index:10;display:flex;align-items:flex-start;
justify-content:center;padding:16px;background:rgba(0,0,0,.6);overflow-y:auto}
.dialogo[hidden]{display:none}
.dialogo .caja{width:100%;max-width:24rem;margin:auto 0;padding:20px;border-radius:14px;
background:#fff}
.dialogo h2{margin:0 0 4px;font-size:1.5rem;line-height:1.2}
.dialogo .quien{margin:0 0 4px;font-weight:700}
#motivo fieldset{border:0;margin:12px 0 0;padding:0}
#motivo legend{padding:0;font-weight:700}
#motivo label.opcion{display:flex;align-items:center;gap:12px;min-height:56px;margin:8px 0 0;
padding:8px 12px;border:2px solid var(--borde);border-radius:10px;font-size:1.125rem}
#motivo label.opcion:has(input:checked){border-color:var(--rojo);border-width:3px;
background:#fdeef0}
#motivo label.opcion input{width:28px;height:28px;margin:0;flex:none;accent-color:var(--rojo)}
#motivo-nota-caja{display:block;margin-top:12px;font-weight:700}
#motivo-nota-caja[hidden]{display:none}
#motivo textarea{display:block;width:100%;min-height:96px;margin-top:6px;padding:8px;font:inherit;
font-weight:400;border:2px solid var(--borde);border-radius:10px}
#motivo-falta{margin:8px 0 0;color:var(--suave);font-size:1rem;text-align:center}
#motivo-falta:empty{display:none}
#deshacer{position:fixed;left:0;right:0;bottom:0;z-index:8;padding:10px 16px;
padding-bottom:max(10px,env(safe-area-inset-bottom));background:#1a1a1a;color:#fff;
box-shadow:0 -4px 12px rgba(0,0,0,.35)}
#deshacer[hidden]{display:none}
#deshacer .dentro{display:flex;align-items:center;gap:12px;max-width:36rem;margin:0 auto}
#deshacer p{flex:1 1 auto;margin:0;font-size:1rem;font-weight:700}
#deshacer-boton{flex:none;min-height:48px;min-width:8.5rem;padding:0 14px;border:2px solid #fff;
border-radius:10px;background:transparent;color:#fff;font-size:1rem;font-weight:700;
font-variant-numeric:tabular-nums}
#deshacer-boton:focus-visible{outline-color:#fff}
</style></head><body>
<header><h1>Mi recorrido</h1><p id="encabezado"></p>
<p id="progreso" hidden></p>
<button type="button" id="ir-proxima" hidden></button>
<a id="maps-tramo" hidden></a><p id="maps-nota" hidden></p></header>
<main><div id="estado" role="status" hidden></div>
<p id="mensaje" role="status">Cargando tu ruta…</p>
<button type="button" class="grande secundario" id="reintentar" hidden>Reintentar</button>
<div id="aviso" role="alert" hidden></div>
<div id="fin" role="status" hidden></div><ol id="paradas"></ol></main>
<div id="deshacer" hidden><div class="dentro"><p id="deshacer-texto" aria-live="polite"></p>
<button type="button" id="deshacer-boton">Deshacer</button></div></div>
<div id="cobro" class="dialogo" role="dialog" aria-modal="true" aria-labelledby="cobro-titulo"
hidden><div class="caja"><h2 id="cobro-titulo">¿Cobraste el efectivo?</h2>
<p class="quien" id="cobro-cliente"></p>
<button type="button" class="grande" id="cobro-si">Sí, cobré el efectivo</button>
<button type="button" class="grande secundario" id="cobro-no">No cobré, pero lo entregué</button>
<button type="button" class="enlace" id="cobro-volver">Volver sin marcar nada</button>
</div></div>
<div id="motivo" class="dialogo" role="dialog" aria-modal="true" aria-labelledby="motivo-titulo"
hidden><div class="caja"><h2 id="motivo-titulo">No entregado</h2>
<p class="quien" id="motivo-cliente"></p>
<fieldset><legend>¿Por qué no se pudo entregar?</legend>
<label class="opcion">
<input type="radio" name="motivo" value="NO_HABIA_NADIE">No responde</label>
<label class="opcion">
<input type="radio" name="motivo" value="DIRECCION_INCORRECTA">
Dirección incorrecta o no encontrada</label>
<label class="opcion">
<input type="radio" name="motivo" value="RECHAZO">Rechazó el pedido</label>
<label class="opcion">
<input type="radio" name="motivo" value="OTRO">Otro</label></fieldset>
<label id="motivo-nota-caja" hidden>Contanos qué pasó (obligatorio)
<textarea id="motivo-nota" maxlength="1000"></textarea></label>
<button type="button" class="grande peligro" id="motivo-confirmar" disabled
aria-describedby="motivo-falta">Confirmar: no entregado</button>
<p id="motivo-falta" aria-live="polite"></p>
<button type="button" class="enlace" id="motivo-volver">Volver sin marcar nada</button>
</div></div>
<script>
(function () {
  var token = location.pathname.split("/").filter(Boolean).pop();
  var api = "/api/repartidor/" + encodeURIComponent(token);
  var mensaje = document.getElementById("mensaje");
  var reintentar = document.getElementById("reintentar");
  var aviso = document.getElementById("aviso");
  var estadoEl = document.getElementById("estado");
  var fin = document.getElementById("fin");
  var lista = document.getElementById("paradas");
  var progreso = document.getElementById("progreso");
  var irProxima = document.getElementById("ir-proxima");
  var mapsTramo = document.getElementById("maps-tramo");
  var mapsNota = document.getElementById("maps-nota");
  var dialogo = document.getElementById("cobro");
  var dialogoMotivo = document.getElementById("motivo");
  // servidor: la última ruta que mandó el servidor. cola: acciones tocadas que el servidor
  // todavía no confirmó, en orden; se muestran ya hechas (RNF-07) y se envían de a una.
  // Las dos (y el último toque y los avisos) quedan guardadas en el celular (HU-12).
  var servidor = null;
  var cola = [];
  var avisos = [];
  var enviando = false;
  var refrescando = false;
  var linkMuerto = false;
  var sinSenal = false;  // el último intento de hablar con el servidor falló
  var sinAlmacen = false;  // el celular no deja guardar datos: la cola solo vive en pantalla
  var version = 0;  // sube cada vez que cambia `servidor`: descarta respuestas viejas
  var paradaEnCobro = null;
  var paradaEnMotivo = null;
  var abiertas = {};  // paradas cerradas que el repartidor desplegó para ver sus datos
  var proxima = null;  // la parada abierta que sigue: la "Llegando" o la primera en orden
  var volverA = null;  // el botón que abrió un diálogo: el foco vuelve ahí al cerrarlo
  // ultima: el último toque, que se puede deshacer durante 2 minutos (HU-11, CU-15).
  var ultima = null;
  var reloj = null;
  var PLAZO_DESHACER = 2 * 60 * 1000;
  var ESPERA_RED = 20 * 1000;  // sin respuesta en 20 s: se da por perdido y se reintenta
  var CADA = 30 * 1000;  // reintento automático (CU-17)
  var SIN_LINK = "Este link ya no funciona. Pedile uno nuevo a Administración.";
  var SVG = "http://www.w3.org/2000/svg";
  var TRAZOS = {
    bien: "M5 12.5l4.5 4.5L19 7",
    mal: "M6 6l12 12M18 6L6 18",
    reloj: "M12 7v5l3 2M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18"
  };

  function el(tag, clase, texto) {
    var nodo = document.createElement(tag);
    if (clase) nodo.className = clase;
    if (texto != null) nodo.textContent = texto;
    return nodo;
  }
  function icono(nombre) {
    var svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("class", "icono");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    var trazo = document.createElementNS(SVG, "path");
    trazo.setAttribute("d", TRAZOS[nombre]);
    svg.appendChild(trazo);
    return svg;
  }
  function conIcono(nodo, nombre) {
    nodo.insertBefore(icono(nombre), nodo.firstChild);
    return nodo;
  }
  function boton(texto, url, clase, detalle) {
    var a = el("a", "boton " + (clase || ""), texto);
    a.href = url;
    if (detalle) a.appendChild(el("small", "", detalle));
    return a;
  }
  function nombre(p) { return p.orden + ". " + (p.cliente || "Sin nombre"); }
  function cerrada(p) { return p.estado === "ENTREGADA" || p.estado === "NO_ENTREGADA"; }
  function nuevaClave() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    var b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 15) | 64;
    b[8] = (b[8] & 63) | 128;
    var h = Array.prototype.map.call(b, function (x) { return (x + 256).toString(16).slice(1); });
    return [h.slice(0, 4), h.slice(4, 6), h.slice(6, 8), h.slice(8, 10), h.slice(10)]
      .map(function (g) { return g.join(""); }).join("-");
  }

  // --- Lo que queda guardado en el celular (RF-20, RNF-13) ----------------------------------
  // Una sola entrada por link en IndexedDB: la cola, el último toque, los avisos y la última
  // ruta recibida. Así reabrir la pantalla (con o sin señal) no pierde nada.
  var almacen = null;
  var escritura = Promise.resolve();
  function conAlmacen() {
    if (!almacen) {
      almacen = new Promise(function (ok, fallo) {
        if (!window.indexedDB) return fallo(new Error("sin IndexedDB"));
        var pedido = indexedDB.open("repartidor", 1);
        pedido.onupgradeneeded = function () { pedido.result.createObjectStore("rutas"); };
        pedido.onsuccess = function () { ok(pedido.result); };
        pedido.onerror = function () { fallo(pedido.error); };
        pedido.onblocked = function () { fallo(new Error("bloqueada")); };
      });
    }
    return almacen;
  }
  function leerGuardado() {
    return conAlmacen().then(function (bd) {
      return new Promise(function (ok, fallo) {
        var q = bd.transaction("rutas", "readonly").objectStore("rutas").get(token);
        q.onsuccess = function () { ok(q.result || null); };
        q.onerror = function () { fallo(q.error); };
      });
    }).catch(function () { sinAlmacen = true; return null; });
  }
  function escribir(valor) {  // valor null = borrar
    return conAlmacen().then(function (bd) {
      return new Promise(function (ok, fallo) {
        var tx = bd.transaction("rutas", "readwrite");
        if (valor) tx.objectStore("rutas").put(valor, token);
        else tx.objectStore("rutas").delete(token);
        tx.oncomplete = function () { ok(); };
        tx.onerror = function () { fallo(tx.error); };
        tx.onabort = function () { fallo(tx.error); };
      });
    });
  }
  function guardar() {
    var foto = linkMuerto ? null : JSON.parse(JSON.stringify({
      cola: cola, ultima: ultima, avisos: avisos, servidor: servidor, guardado: Date.now()
    }));
    escritura = escritura.then(function () { return escribir(foto); }).catch(function () {
      if (!sinAlmacen) { sinAlmacen = true; pintarEstado(); }
    });
    return escritura;
  }
  function limpiarViejos() {  // lo de otros días ya no sirve: los links vencen a la medianoche
    conAlmacen().then(function (bd) {
      var q = bd.transaction("rutas", "readwrite").objectStore("rutas").openCursor();
      q.onsuccess = function () {
        var c = q.result;
        if (!c) return;
        var v = c.value;
        if (c.key !== token && (!v || !v.guardado || Date.now() - v.guardado > 3 * 86400000)) {
          c.delete();
        }
        c.continue();
      };
    }).catch(function () {});
  }

  // --- Avisos y estado de la conexión (CU-17) -----------------------------------------------
  // La conexión va en una franja oscura fija arriba; los avisos de algo que salió mal, en una
  // caja ámbar aparte que dice qué pasó, cómo quedó y qué hacer.
  function avisar(texto) {
    if (texto === null) avisos = [];
    else if (avisos.indexOf(texto) < 0) avisos.push(texto);
    pintarAvisos();
    guardar();
  }
  function pintarAvisos() {
    aviso.textContent = "";
    if (avisos.length) {
      aviso.appendChild(el("h2", "", avisos.length === 1 ? "Atención" : "Atención (" +
        avisos.length + ")"));
    }
    avisos.forEach(function (t) { aviso.appendChild(el("p", "", t)); });
    if (avisos.length) {
      var b = el("button", "grande secundario", "Entendido");
      b.type = "button";
      b.addEventListener("click", function () { avisar(null); });
      aviso.appendChild(b);
    }
    aviso.hidden = !avisos.length;
  }
  function pintarEstado() {
    var n = cola.length;
    var texto = "";
    if (n) {
      texto = (sinSenal ? "Sin señal · " : "Enviando · ") + n +
        (n === 1 ? " pendiente" : " pendientes") + " de enviar." +
        (sinSenal ? " Se envían solas cuando vuelva la señal." : "");
    } else if (sinSenal && servidor) {
      texto = "Sin señal · Estás viendo la última ruta guardada en este celular.";
    }
    if (sinAlmacen) {
      texto += (texto ? " " : "") + "Este celular no guarda datos sin señal: no cierres esta " +
        "pantalla hasta que se envíe todo.";
    }
    estadoEl.textContent = "";
    estadoEl.className = sinSenal ? "" : "enviando";
    if (texto) {
      estadoEl.appendChild(el("span", "punto"));
      estadoEl.appendChild(el("span", "texto", texto));
    }
    if (n && !linkMuerto) {
      var b = el("button", "", "Enviar ahora");
      b.type = "button";
      b.addEventListener("click", function () { enviar(); });
      estadoEl.appendChild(b);
    }
    estadoEl.hidden = !texto;
  }

  // Lo que se ve: lo del servidor con las acciones de la cola ya aplicadas.
  function vista() {
    var pendientes = {};
    var elegida = null;  // "Voy a esta" pendiente que sigue siendo lo último de su parada
    cola.forEach(function (a) { pendientes[a.parada_id] = a; });
    cola.forEach(function (a) {
      if (a.tipo === "estado" && a.cuerpo.estado === "LLEGANDO" && pendientes[a.parada_id] === a) {
        elegida = a.parada_id;
      }
    });
    var paradas = servidor.paradas.map(function (original) {
      if (elegida !== null && original.id !== elegida && original.estado === "LLEGANDO" &&
          !pendientes[original.id]) {
        return Object.assign({}, original, {estado: "EN_CAMINO", estado_texto: "En camino"});
      }
      var a = pendientes[original.id];
      if (!a) return original;
      if (a.tipo === "deshacer") {
        return Object.assign({}, original, {
          estado: "EN_CAMINO", estado_texto: "En camino", cobro: "SIN_DATO",
          cobrar_efectivo: original.efectivo, puede_entregar: false, pendiente: true
        });
      }
      if (a.cuerpo.estado === "LLEGANDO") {
        return Object.assign({}, original, {
          estado: "LLEGANDO", estado_texto: "Llegando", pendiente: true
        });
      }
      var fallida = a.cuerpo.estado === "NO_ENTREGADA";
      var p = Object.assign({}, original, {
        estado: a.cuerpo.estado, estado_texto: fallida ? "No entregada" : "Entregada",
        cobrar_efectivo: false, puede_entregar: false, pendiente: true
      });
      if (a.cuerpo.cobrado === true) p.cobro = "SI";
      if (a.cuerpo.cobrado === false) p.cobro = "NO";
      return p;
    });
    return paradas;
  }
  function datos(li, p) {  // dirección, comentario, llamar y cómo llegar
    var donde = [p.direccion, p.localidad].filter(Boolean).join(", ");
    li.appendChild(el("p", "direccion", donde || "Sin dirección"));
    if (p.comentario) li.appendChild(el("p", "comentario", p.comentario));
    var botones = el("div", "botones");
    if (p.telefono_url) {
      botones.appendChild(boton("Llamar", p.telefono_url, "llamar", p.telefono));
    }
    if (p.maps_url) botones.appendChild(boton("Cómo llegar", p.maps_url));
    if (botones.firstChild) li.appendChild(botones);
    if (!p.telefono_url && p.telefono) li.appendChild(el("p", "", "Teléfono: " + p.telefono));
  }
  function tarjeta(p) {
    var hecha = cerrada(p);
    var li = el("li", p.estado === "LLEGANDO" ? "llegando" : hecha ? "cerrada" : "");
    li.dataset.parada = p.id;
    li.id = "parada-" + p.id;
    li.tabIndex = -1;
    if (p.estado === "LLEGANDO") li.appendChild(el("p", "llegando-texto", "Estás llegando"));
    var fila = el("div", "fila");
    fila.appendChild(el("span", "cliente", nombre(p)));
    if (p.hora) fila.appendChild(el("span", "hora", p.hora));
    li.appendChild(fila);
    var etiquetas = el("div", "etiquetas");
    var estado = el("span", "estado", p.estado_texto);
    if (p.estado === "ENTREGADA") { estado.className += " ok"; conIcono(estado, "bien"); }
    if (p.estado === "NO_ENTREGADA") { estado.className += " mal"; conIcono(estado, "mal"); }
    etiquetas.appendChild(estado);
    if (p.pendiente) {
      etiquetas.appendChild(conIcono(el("span", "pendiente", sinSenal
        ? "Guardado en el celular, falta enviar" : "Enviando…"), "reloj"));
    }
    li.appendChild(etiquetas);
    if (p.cobrar_efectivo) li.appendChild(el("span", "cobrar", "COBRAR EFECTIVO"));
    if (p.estado === "ENTREGADA" && p.cobro === "SI") {
      li.appendChild(el("p", "cobro", "Efectivo cobrado"));
    }
    if (p.estado === "ENTREGADA" && p.cobro === "NO") {
      li.appendChild(el("p", "cobro", "Efectivo sin cobrar"));
    }
    if (hecha) {  // compacta: los datos se despliegan solo si hacen falta
      var ver = el("button", "enlace", abiertas[p.id] ? "Ocultar datos" : "Ver datos");
      ver.type = "button";
      ver.setAttribute("aria-expanded", abiertas[p.id] ? "true" : "false");
      ver.addEventListener("click", function () {
        abiertas[p.id] = !abiertas[p.id];
        dibujar(false);
        var mismo = lista.querySelector("[data-parada='" + p.id + "'] button.enlace");
        if (mismo) mismo.focus();
      });
      li.appendChild(ver);
      if (abiertas[p.id]) datos(li, p);
      return li;
    }
    datos(li, p);
    if (p.puede_entregar && !linkMuerto) {
      var acciones = el("div", "acciones");
      var entregado = conIcono(el("button", "grande entregar", "Entregado"), "bien");
      entregado.type = "button";
      entregado.setAttribute("aria-label", "Entregado: " + nombre(p));
      entregado.addEventListener("click", function () { tocarEntregado(p, entregado); });
      var noEntregado = conIcono(el("button", "grande peligro noentregar", "No entregado"), "mal");
      noEntregado.type = "button";
      noEntregado.setAttribute("aria-label", "No entregado: " + nombre(p));
      noEntregado.addEventListener("click", function () { tocarNoEntregado(p, noEntregado); });
      acciones.appendChild(entregado);
      acciones.appendChild(noEntregado);
      li.appendChild(acciones);
      if (p.estado !== "LLEGANDO") {  // RN-12 bis: cambiar cuál es la próxima
        var voy = el("div", "voy");
        var botonVoy = el("button", "grande secundario", "Voy a esta");
        botonVoy.type = "button";
        botonVoy.setAttribute("aria-label", "Voy a esta: " + nombre(p));
        botonVoy.addEventListener("click", function () { tocarVoy(p); });
        voy.appendChild(botonVoy);
        voy.appendChild(el("p", "", "Tocalo si vas a esta antes que a la marcada como Llegando."));
        li.appendChild(voy);
      }
    }
    return li;
  }
  function pintarProgreso(paradas) {
    var total = paradas.length;
    var hechas = paradas.filter(cerrada);
    var abiertasYa = paradas.filter(function (p) { return p.puede_entregar; });
    proxima = null;
    abiertasYa.forEach(function (p) {
      if (!proxima || (p.estado === "LLEGANDO" && proxima.estado !== "LLEGANDO")) proxima = p;
    });
    progreso.textContent = total ? "Hechas " + hechas.length + " de " + total : "";
    progreso.hidden = !total;
    irProxima.hidden = !proxima || linkMuerto;
    irProxima.textContent = proxima ? "Ir a la próxima: " + nombre(proxima) : "";
    pintarTramo(paradas);
    // Ruta terminada: nada abierto y al menos una parada.
    fin.textContent = "";
    fin.hidden = !total || hechas.length !== total;
    if (fin.hidden) return;
    var entregadas = hechas.filter(function (p) { return p.estado === "ENTREGADA"; });
    var cobradas = entregadas.filter(function (p) { return p.cobro === "SI"; }).length;
    var sinCobrar = entregadas.filter(function (p) { return p.cobro === "NO"; }).length;
    var resumen = entregadas.length + (entregadas.length === 1 ? " entregada" : " entregadas") +
      " · " + (total - entregadas.length) +
      (total - entregadas.length === 1 ? " no entregada" : " no entregadas");
    fin.appendChild(el("h2", "", "Ruta terminada"));
    fin.appendChild(el("p", "", resumen));
    if (cobradas || sinCobrar) {
      fin.appendChild(el("p", "", "Efectivo: cobrado en " + cobradas +
        (sinCobrar ? ", sin cobrar en " + sinCobrar : "") + "."));
    }
    if (cola.length) {
      fin.appendChild(el("p", "", "Falta enviar " + cola.length +
        (cola.length === 1 ? " parada" : " paradas") + ": se envían solas con señal."));
    }
  }
  function dibujar(irALlegando) {
    if (!servidor) return;
    var paradas = vista();
    lista.textContent = "";
    var llegando = null;
    paradas.forEach(function (p) {
      var li = tarjeta(p);
      if (p.estado === "LLEGANDO") llegando = li;
      lista.appendChild(li);
    });
    pintarProgreso(paradas);
    pintarEstado();
    if (irALlegando && llegando) llegando.scrollIntoView({block: "center"});
  }
  // --- Próximas paradas en Google Maps (RF-21 bis) -------------------------------------------
  // Maps carga como mucho 9 paradas intermedias más el destino, en el orden en que van; sin
  // origen, sale desde donde está el celular. Las paradas sin dirección no pueden ir.
  // inicio-tramo-maps
  var MAX_PARADAS_MAPS = __MAX_PARADAS_MAPS__;
  var MAX_LARGO_URL_MAPS = __MAX_LARGO_URL_MAPS__;
  function urlMaps(destinos) {
    var url = "https://www.google.com/maps/dir/?api=1&destination=" +
      encodeURIComponent(destinos[destinos.length - 1]);
    if (destinos.length > 1) {
      url += "&waypoints=" + encodeURIComponent(destinos.slice(0, -1).join("|"));
    }
    return url;
  }
  // Las próximas abiertas en el orden de la hoja, con la "Llegando" primero (RN-12 bis).
  function tramoMaps(paradas) {
    var abiertasYa = paradas.filter(function (p) { return p.puede_entregar; });
    var primera = null;
    abiertasYa.forEach(function (p) { if (!primera && p.estado === "LLEGANDO") primera = p; });
    if (primera) {
      abiertasYa = [primera].concat(abiertasYa.filter(function (p) { return p !== primera; }));
    }
    var van = [];
    var hasta = 0;  // cuántas abiertas se miraron: las de después quedan para el próximo tramo
    while (hasta < abiertasYa.length && van.length < MAX_PARADAS_MAPS) {
      if (abiertasYa[hasta].maps_destino) van.push(abiertasYa[hasta]);
      hasta++;
    }
    var url = null;
    while (van.length) {  // una dirección de Maps muy larga no abre: se sacan las últimas
      url = urlMaps(van.map(function (p) { return p.maps_destino; }));
      if (url.length <= MAX_LARGO_URL_MAPS) break;
      url = null;
      hasta = abiertasYa.indexOf(van.pop());
    }
    var miradas = abiertasYa.slice(0, hasta);
    return {
      paradas: van,
      url: url,
      sinDireccion: miradas.filter(function (p) { return !p.maps_destino; }),
      quedan: abiertasYa.length - hasta
    };
  }
  // fin-tramo-maps
  function pintarTramo(paradas) {
    var t = tramoMaps(paradas);
    var notas = [];
    if (t.sinDireccion.length) {
      notas.push("Sin dirección, no van en Maps: " +
        t.sinDireccion.map(nombre).join(", ") + ".");
    }
    mapsTramo.textContent = "";
    mapsTramo.hidden = t.paradas.length < 2 || linkMuerto;  // una sola: "Cómo llegar"
    if (!mapsTramo.hidden) {
      mapsTramo.href = t.url;
      mapsTramo.appendChild(document.createTextNode(
        "Abrir en Maps las próximas " + t.paradas.length + " paradas"));
      mapsTramo.appendChild(el("small", "", "Paradas " +
        t.paradas.map(function (p) { return p.orden; }).join(", ")));
      if (t.quedan) {
        notas.push("Cuando las termines, tocalo de nuevo y carga las siguientes.");
      }
    }
    mapsNota.textContent = notas.join(" ");
    mapsNota.hidden = !notas.length || linkMuerto;
  }
  irProxima.addEventListener("click", function () {
    if (!proxima) return;
    var li = document.getElementById("parada-" + proxima.id);
    if (!li) return;
    li.scrollIntoView({block: "start"});
    li.focus({preventScroll: true});
  });

  // --- Diálogos: Atrás del celular los cierra sin marcar nada --------------------------------
  // Al abrir uno se agrega un paso al historial (misma dirección); Atrás lo saca y cierra el
  // diálogo como "Volver". Cerrarlo con un botón saca ese paso.
  function abrirDialogo(caja, desde) {
    volverA = desde || null;
    caja.hidden = false;
    if (window.history && history.pushState) history.pushState({dialogo: true}, "");
  }
  function cerrarDialogo(caja, devolverFoco) {
    if (caja.hidden) return;
    caja.hidden = true;
    if (history.state && history.state.dialogo) history.back();
    if (devolverFoco && volverA && document.body.contains(volverA)) volverA.focus();
    volverA = null;
  }
  window.addEventListener("popstate", function () {
    if (!dialogo.hidden) { paradaEnCobro = null; cerrarDialogo(dialogo, true); }
    if (!dialogoMotivo.hidden) { paradaEnMotivo = null; cerrarDialogo(dialogoMotivo, true); }
  });

  // --- Entregado y "¿Cobraste?" (CU-13, RN-13) ---------------------------------------------
  function tocarEntregado(p, desde) {
    if (!p.efectivo) return registrar(p, {estado: "ENTREGADA"});
    paradaEnCobro = p;
    document.getElementById("cobro-cliente").textContent = nombre(p);
    abrirDialogo(dialogo, desde);
    document.getElementById("cobro-si").focus();
  }
  function responderCobro(cobrado) {
    var p = paradaEnCobro;
    paradaEnCobro = null;
    cerrarDialogo(dialogo, cobrado === undefined);
    if (p && cobrado !== undefined) registrar(p, {estado: "ENTREGADA", cobrado: cobrado});
  }
  document.getElementById("cobro-si").addEventListener("click", function () {
    responderCobro(true);
  });
  document.getElementById("cobro-no").addEventListener("click", function () {
    responderCobro(false);
  });
  document.getElementById("cobro-volver").addEventListener("click", function () {
    responderCobro(undefined);  // no marca nada: sin respuesta no se entrega
  });

  // --- No entregado y su motivo (CU-14) ------------------------------------------------------
  var opciones = document.querySelectorAll("#motivo input[name=motivo]");
  var cajaNota = document.getElementById("motivo-nota-caja");
  var nota = document.getElementById("motivo-nota");
  var confirmar = document.getElementById("motivo-confirmar");
  var falta = document.getElementById("motivo-falta");
  function motivoElegido() {
    var elegido = document.querySelector("#motivo input[name=motivo]:checked");
    return elegido ? elegido.value : null;
  }
  function revisarMotivo() {
    var motivo = motivoElegido();
    cajaNota.hidden = motivo !== "OTRO";
    // Confirmar solo con motivo y, si es "Otro", con una nota escrita.
    confirmar.disabled = !motivo || (motivo === "OTRO" && !nota.value.trim());
    falta.textContent = !motivo ? "Elegí un motivo para confirmar."
      : confirmar.disabled ? "Escribí qué pasó para confirmar." : "";
  }
  function tocarNoEntregado(p, desde) {
    paradaEnMotivo = p;
    opciones.forEach(function (o) { o.checked = false; });
    nota.value = "";
    revisarMotivo();
    document.getElementById("motivo-cliente").textContent = nombre(p);
    abrirDialogo(dialogoMotivo, desde);
    opciones[0].focus();
  }
  opciones.forEach(function (o) { o.addEventListener("change", revisarMotivo); });
  nota.addEventListener("input", revisarMotivo);
  confirmar.addEventListener("click", function () {
    var p = paradaEnMotivo;
    var motivo = motivoElegido();
    if (!p || !motivo || confirmar.disabled) return;
    paradaEnMotivo = null;  // un solo toque: el botón no puede registrar dos veces
    cerrarDialogo(dialogoMotivo, false);
    var cuerpo = {estado: "NO_ENTREGADA", motivo: motivo};
    if (motivo === "OTRO") cuerpo.nota = nota.value.trim();
    registrar(p, cuerpo);
  });
  document.getElementById("motivo-volver").addEventListener("click", function () {
    paradaEnMotivo = null;  // no marca nada
    cerrarDialogo(dialogoMotivo, true);
  });

  // --- "Voy a esta" (RN-12 bis) --------------------------------------------------------------
  // Pasa a ser la "Llegando" al instante. No reemplaza el "Deshacer" de la última entrega.
  function tocarVoy(p) {
    var cuerpo = {id_accion: nuevaClave(), ocurrido_en: new Date().toISOString(),
      estado: "LLEGANDO"};
    cola.push({tipo: "estado", parada_id: p.id, orden: p.orden, cuerpo: cuerpo});
    dibujar(true);
    var li = document.getElementById("parada-" + p.id);
    if (li) li.focus({preventScroll: true});
    guardar().then(enviar);
  }

  function registrar(p, resultado) {
    // Un toque = una acción con su clave; si se reenvía, el servidor no la duplica (CU-17).
    var cuerpo = Object.assign({id_accion: nuevaClave(), ocurrido_en: new Date().toISOString()},
      resultado);
    cola.push({tipo: "estado", parada_id: p.id, orden: p.orden, cuerpo: cuerpo});
    ofrecerDeshacer(p, cuerpo);
    dibujar(false);  // se ve al instante, sin esperar al celular ni al servidor (RNF-07)
    guardar().then(enviar);  // primero queda guardada en el celular, después sale (RNF-13)
  }

  // --- Deshacer el último toque durante 2 minutos (CU-15) -----------------------------------
  // Solo el último: un toque nuevo reemplaza al anterior. Una sola vez: deshacer no se deshace.
  // El servidor vuelve a controlar el plazo con la hora de los dos toques (RN-20).
  var barra = document.getElementById("deshacer");
  var barraTexto = document.getElementById("deshacer-texto");
  var barraBoton = document.getElementById("deshacer-boton");
  function ofrecerDeshacer(p, cuerpo) {
    var que = cuerpo.estado === "NO_ENTREGADA" ? "No entregado" : "Entregado";
    ultima = {parada_id: p.id, orden: p.orden, clave: cuerpo.id_accion,
      texto: "Marcaste " + nombre(p) + " como " + que + ".",
      hasta: Date.now() + PLAZO_DESHACER};
    if (!reloj) reloj = setInterval(mostrarDeshacer, 1000);
    mostrarDeshacer();
  }
  function quitarDeshacer() {
    var habia = !!ultima;
    ultima = null;
    if (reloj) { clearInterval(reloj); reloj = null; }
    barra.hidden = true;
    if (habia) guardar();
  }
  function mostrarDeshacer() {
    var queda = ultima ? ultima.hasta - Date.now() : 0;
    if (queda <= 0 || linkMuerto) return quitarDeshacer();
    var segundos = Math.ceil(queda / 1000);
    var mmss = Math.floor(segundos / 60) + ":" + ("0" + (segundos % 60)).slice(-2);
    if (barraTexto.textContent !== ultima.texto) barraTexto.textContent = ultima.texto;
    barraBoton.textContent = "Deshacer " + mmss;
    barraBoton.setAttribute("aria-label", "Deshacer: " + ultima.texto);
    barra.hidden = false;
  }
  barraBoton.addEventListener("click", function () {
    if (!ultima || ultima.hasta <= Date.now()) return quitarDeshacer();
    var u = ultima;
    quitarDeshacer();  // un solo toque: no se puede deshacer dos veces
    var i = -1;
    cola.forEach(function (a, j) { if (a.cuerpo.id_accion === u.clave) i = j; });
    if (i >= 0 && !cola[i].intentada) {
      cola.splice(i, 1);  // nunca salió del celular: se borra de la cola y listo
    } else {
      // Ya se mandó (aunque no se sepa si llegó): se manda el deshacer detrás, en orden.
      cola.push({tipo: "deshacer", parada_id: u.parada_id, orden: u.orden, cuerpo: {
        id_accion: nuevaClave(), deshace: u.clave, ocurrido_en: new Date().toISOString()}});
    }
    dibujar(false);
    guardar().then(enviar);
  });
  // Si una acción se descarta, también su deshacer pendiente y la barra que la ofrece.
  function descartar(accion) {
    cola = cola.filter(function (a) { return a.cuerpo.deshace !== accion.cuerpo.id_accion; });
    if (ultima && ultima.clave === accion.cuerpo.id_accion) quitarDeshacer();
  }

  // --- Hablar con el servidor ----------------------------------------------------------------
  function pedir(url, opciones) {
    var control = window.AbortController ? new AbortController() : null;
    var corte = setTimeout(function () { if (control) control.abort(); }, ESPERA_RED);
    opciones.cache = "no-store";
    if (control) opciones.signal = control.signal;
    return fetch(url, opciones).then(function (r) {
      clearTimeout(corte);
      return r;
    }, function (e) {
      clearTimeout(corte);
      throw e;
    });
  }
  function morir() {  // el link ya no sirve: se borra todo lo guardado
    linkMuerto = true;
    cola = [];
    avisos = [];
    servidor = null;
    quitarDeshacer();
    enviando = false;
    lista.textContent = "";
    mensaje.hidden = false;
    mensaje.textContent = SIN_LINK;
    reintentar.hidden = true;
    estadoEl.hidden = true;
    aviso.hidden = true;
    fin.hidden = true;
    progreso.hidden = true;
    irProxima.hidden = true;
    mapsTramo.hidden = true;
    mapsNota.hidden = true;
    escritura = escritura.then(function () { return escribir(null); }).catch(function () {});
  }

  // Envío de a una acción y en orden. Sin señal queda en la cola y se reintenta sola: cada
  // 30 s, al volver la conexión y al volver a abrir la pantalla (CU-17).
  function enviar() {
    if (enviando || !cola.length || linkMuerto) return;
    if (navigator.onLine === false) {  // el celular sabe que no hay red: ni se intenta
      sinSenal = true;
      return dibujar(false);
    }
    enviando = true;
    var accion = cola[0];
    var deshacer = accion.tipo === "deshacer";
    accion.intentada = true;  // desde acá el servidor pudo recibirla: el deshacer va detrás
    guardar().then(function () {
      return pedir(api + "/paradas/" + accion.parada_id + (deshacer ? "/deshacer" : "/estado"), {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(accion.cuerpo)
      });
    }).then(function (r) {
      sinSenal = false;
      if (r.ok) {
        return r.json().then(function (datos) {
          cola.shift();
          servidor = datos;
          version++;
          listo(true);
        });
      }
      if (r.status === 409 && deshacer) {
        cola.shift();
        avisar("No se pudo deshacer la parada " + accion.orden + ": pasaron los 2 minutos " +
          "o Administración ya la había cambiado. Te mostramos cómo quedó. Si está mal, " +
          "avisale a Administración.");
        return pedirRuta().then(function (datos) { servidor = datos; version++; listo(false); });
      }
      if (r.status === 409) {
        cola.shift();
        descartar(accion);
        avisar("La parada " + accion.orden + " ya había cambiado (por ejemplo, la cerró " +
          "Administración). Te mostramos cómo quedó." +
          (accion.cuerpo.cobrado === true
            ? " Avisale a Administración que cobraste el efectivo." : ""));
        return pedirRuta().then(function (datos) { servidor = datos; version++; listo(false); });
      }
      if (r.status === 404) return morir();
      if (r.status === 422) {
        cola.shift();
        descartar(accion);
        avisar("No se pudo registrar la parada " + accion.orden + ": quedó como estaba. " +
          "Avisale a Administración qué pasó con esa entrega.");
        listo(false);
        return;
      }
      throw new Error("servidor");
    }).catch(function () {
      // No se sabe si llegó: queda en la cola y se reenvía con la MISMA clave.
      enviando = false;
      sinSenal = true;
      dibujar(false);
    });
  }
  function listo(irALlegando) {
    enviando = false;
    dibujar(irALlegando);
    guardar().then(enviar);
  }
  window.addEventListener("beforeunload", function (e) {
    // Con el celular guardando datos no hace falta frenar al repartidor: no se pierde nada.
    if (sinAlmacen && cola.length) { e.preventDefault(); e.returnValue = ""; }
  });

  function pedirRuta() {
    return pedir(api + "/paradas", {}).then(function (r) {
      if (r.status === 404) { var m = new Error(SIN_LINK); m.muerto = true; throw m; }
      if (!r.ok) throw new Error("No pudimos cargar tu ruta. Tocá Reintentar en un rato.");
      return r.json();
    }, function () {
      var e = new Error("Sin señal."); e.red = true; throw e;
    });
  }
  function mostrar(irALlegando) {
    var fecha = servidor.ruta.fecha.split("-").reverse().join("/");
    document.getElementById("encabezado").textContent = servidor.ruta.repartidor + " · " + fecha;
    reintentar.hidden = true;
    if (!servidor.paradas.length) {
      mensaje.hidden = false;
      mensaje.textContent = "Tu ruta todavía no tiene paradas. Si te parece un error, " +
        "avisale a Administración.";
      lista.textContent = "";
      pintarProgreso([]);
      pintarEstado();
      return;
    }
    mensaje.hidden = true;
    dibujar(irALlegando);
  }
  // Vuelve a pedir la ruta (Administración pudo cambiar algo), pero solo si no hay nada por
  // enviar y nada cambió mientras tanto: lo pendiente va primero y su respuesta ya trae la ruta.
  function refrescar(irALlegando) {
    if (enviando || cola.length || linkMuerto || refrescando) return Promise.resolve();
    refrescando = true;
    var antes = version;
    return pedirRuta().then(function (datos) {
      refrescando = false;
      sinSenal = false;
      if (antes !== version || cola.length || enviando) return;
      // Si no cambió nada no se vuelve a dibujar: así no se pierde un toque a medias.
      var igual = servidor && JSON.stringify(datos) === JSON.stringify(servidor);
      servidor = datos;
      version++;
      guardar();
      if (!igual || mensaje.hidden === false) mostrar(irALlegando);
      else pintarEstado();
    }).catch(function (e) {
      refrescando = false;
      if (e.muerto) return morir();
      if (e.red) sinSenal = true;
      if (servidor) { pintarEstado(); return; }
      mensaje.hidden = false;
      mensaje.textContent = e.red
        ? "Sin señal. Abrí este link una vez con señal para guardar tu ruta en el celular."
        : e.message;
      reintentar.hidden = false;
    });
  }
  function sincronizar(irALlegando) {
    if (cola.length) enviar();
    else refrescar(irALlegando);
  }
  reintentar.addEventListener("click", function () {
    mensaje.textContent = "Cargando tu ruta…";
    reintentar.hidden = true;
    refrescar(true);
  });

  function arrancar() {
    if ("serviceWorker" in navigator) {  // abrir el link sin señal (RF-20): ver /r/sw.js
      window.addEventListener("load", function () {
        navigator.serviceWorker.register("/r/sw.js", {scope: "/r/"}).catch(function () {});
      });
    }
    leerGuardado().then(function (g) {
      if (g) {
        cola = Array.isArray(g.cola) ? g.cola : [];
        avisos = Array.isArray(g.avisos) ? g.avisos : [];
        servidor = g.servidor || null;
        if (g.ultima && g.ultima.hasta > Date.now()) {  // la barra "Deshacer" vuelve (HU-11)
          ultima = g.ultima;
          reloj = setInterval(mostrarDeshacer, 1000);
          mostrarDeshacer();
        }
      }
      pintarAvisos();
      if (servidor) mostrar(true);  // al instante, con lo último que se guardó
      else pintarEstado();
      limpiarViejos();
      sincronizar(true);
    });
    setInterval(function () { if (cola.length) enviar(); }, CADA);  // reintento (CU-17)
    window.addEventListener("online", function () { sincronizar(false); });
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") sincronizar(false);
    });
  }
  arrancar();
})();
</script></body></html>
"""

# El service worker guarda la pantalla (que es igual para todos los links) y la sirve cuando no hay
# señal. Nunca toca la API ni guarda datos: la ruta y la cola viven en IndexedDB, dentro de la
# página. Con señal, siempre manda la pantalla nueva del servidor; la guardada es solo el respaldo.
# VERSION cambia con cada cambio de la pantalla o de este archivo: el navegador instala el nuevo.
SERVICE_WORKER = """// Casa Gourmet - pantalla del repartidor sin señal (HU-12). Versión __VERSION__
var CACHE = "repartidor-__VERSION__";
var CASCARA = "/r/shell";
var ESPERA = 4000;  // con señal mala, a los 4 s se abre la pantalla guardada

self.addEventListener("install", function (evento) {
  evento.waitUntil(
    caches.open(CACHE)
      .then(function (c) { return c.add(new Request(CASCARA, {cache: "reload"})); })
      .then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener("activate", function (evento) {
  evento.waitUntil(
    caches.keys().then(function (nombres) {
      return Promise.all(nombres.filter(function (n) {
        return n.indexOf("repartidor-") === 0 && n !== CACHE;
      }).map(function (n) { return caches.delete(n); }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener("fetch", function (evento) {
  var pedido = evento.request;
  if (pedido.mode !== "navigate" || pedido.method !== "GET") return;
  var url = new URL(pedido.url);
  if (url.origin !== self.location.origin || url.pathname.indexOf("/r/") !== 0) return;
  if (url.pathname === "/r/sw.js") return;
  evento.respondWith(
    caches.open(CACHE).then(function (cache) {
      return cache.match(CASCARA).then(function (guardada) {
        var red = fetch(pedido).then(function (r) {
          if (!r || !r.ok) return guardada || r;
          cache.put(CASCARA, r.clone());
          return r;
        });
        if (!guardada) return red;
        var espera = new Promise(function (ok) {
          setTimeout(function () { ok(guardada); }, ESPERA);
        });
        return Promise.race([red.catch(function () { return guardada; }), espera]);
      });
    })
  );
});
"""
PAGINA = PAGINA.replace("__MAX_PARADAS_MAPS__", str(MAX_PARADAS_MAPS)).replace(
    "__MAX_LARGO_URL_MAPS__", str(MAX_LARGO_URL_MAPS)
)
VERSION_PAGINA = hashlib.sha256((PAGINA + SERVICE_WORKER).encode()).hexdigest()[:12]
SERVICE_WORKER = SERVICE_WORKER.replace("__VERSION__", VERSION_PAGINA)
