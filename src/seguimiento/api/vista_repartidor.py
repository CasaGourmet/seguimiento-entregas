"""Ver mi recorrido en el celular (HU-08; SRS RF-16, RF-21, RNF-01, RNF-04, RNF-06).

- `GET /api/repartidor/{token}/paradas`: los datos de la ruta a la que da acceso el link.
- `GET /r/{token}`: la pantalla que abre el repartidor. Es la misma para cualquier token y no
  lo lleva escrito: lo lee de la dirección y pide los datos a la API, que es quien decide si el
  link sirve. Así un link inexistente, vencido o revocado se ve igual que uno bueno hasta ahí
  (RNF-18) y la página no queda guardada con un token adentro.

La pantalla registra el resultado de cada parada con "Entregado" (y "¿Cobraste?" si es efectivo,
HU-09) o "No entregado" con su motivo (HU-10), por `acciones_repartidor`. Después de cada toque
muestra "Deshacer" durante 2 minutos (HU-11): solo para la última acción y una sola vez.
Trabajar sin señal (HU-12) viene después.
"""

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
    cobrar_efectivo,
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


@pantalla.get("/r/{token}", response_class=HTMLResponse)
def get_pantalla(token: str) -> HTMLResponse:
    """La pantalla del repartidor. No depende del token: ver el docstring del módulo."""
    return HTMLResponse(
        PAGINA,
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",  # el token viaja en la dirección: que no se filtre
            "X-Robots-Tag": "noindex, nofollow",
        },
    )


PAGINA = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>Mi recorrido - Casa Gourmet</title>
<style>
:root{--texto:#1a1a1a;--fondo:#f4f4f4;--borde:#767676;--rojo:#b00020;--ambar:#7a4a00;
--verde:#146c2e}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--texto);font:16px/1.4 system-ui,sans-serif}
header{padding:12px 16px;background:#1a1a1a;color:#fff}
header h1{margin:0;font-size:1.25rem}header p{margin:2px 0 0;font-size:1rem}
main{padding:12px 16px 160px;max-width:36rem;margin:0 auto}
#mensaje{padding:24px 16px;font-size:1.125rem;text-align:center}
#aviso{position:sticky;top:0;z-index:5;margin:0 0 12px;padding:12px;border-radius:8px;
background:#fff3d6;border:2px solid var(--ambar);font-weight:700}
#aviso button{margin-top:8px}
ol{list-style:none;margin:0;padding:0}
li{background:#fff;border:2px solid var(--borde);border-radius:10px;padding:12px;margin:0 0 12px;
overflow-wrap:anywhere}
li.llegando{border-color:var(--ambar);background:#fff3d6;border-width:4px}
li.cerrada{opacity:1;background:#e9e9e9}
.fila{display:flex;gap:8px;align-items:baseline;justify-content:space-between}
.cliente{font-size:1.125rem;font-weight:700}
.hora{font-weight:700;white-space:nowrap}
.estado{display:inline-block;margin:4px 0;padding:2px 8px;border-radius:6px;border:1px solid
var(--texto);font-weight:700}
li.llegando .estado{background:var(--ambar);border-color:var(--ambar);color:#fff}
.enviando{margin-left:8px;font-style:italic}
.cobrar{display:block;margin:8px 0;padding:8px 12px;background:var(--rojo);color:#fff;
font-size:1.125rem;font-weight:800;text-align:center;border-radius:6px}
.comentario{margin:8px 0;white-space:pre-wrap}
.botones{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
a.boton{display:flex;align-items:center;justify-content:center;min-height:48px;min-width:48px;
padding:0 16px;border-radius:8px;background:#0b57d0;color:#fff;font-size:1rem;font-weight:700;
text-decoration:none;flex:1 1 9rem}
a.boton.llamar{background:var(--verde)}
button{font:inherit;cursor:pointer}
button.grande{display:block;width:100%;min-height:56px;margin-top:12px;border:0;border-radius:10px;
background:var(--verde);color:#fff;font-size:1.25rem;font-weight:800}
button.secundario{background:#fff;color:var(--texto);border:2px solid var(--borde)}
button.no{background:var(--rojo)}
.acciones{display:flex;gap:8px;margin-top:12px}
.acciones button.grande{flex:1 1 0;margin-top:0;font-size:1.125rem}
button.grande:disabled{background:#c9c9c9;color:#4a4a4a;cursor:not-allowed}
#cobro{position:fixed;inset:0;z-index:10;display:flex;align-items:center;justify-content:center;
padding:16px;background:rgba(0,0,0,.6)}
#cobro[hidden]{display:none}
#cobro .caja{width:100%;max-width:24rem;padding:20px;border-radius:12px;background:#fff}
#cobro h2,#motivo h2{margin:0 0 4px;font-size:1.5rem}
#motivo{position:fixed;inset:0;z-index:10;display:flex;align-items:flex-start;
justify-content:center;padding:16px;background:rgba(0,0,0,.6);overflow-y:auto}
#motivo[hidden]{display:none}
#motivo .caja{width:100%;max-width:24rem;padding:20px;border-radius:12px;background:#fff}
#motivo label.opcion{display:flex;align-items:center;gap:12px;min-height:56px;margin:8px 0 0;
padding:8px 12px;border:2px solid var(--borde);border-radius:10px;font-size:1.125rem}
#motivo label.opcion input{width:24px;height:24px;flex:none}
#deshacer{position:fixed;left:0;right:0;bottom:0;z-index:8;padding:12px 16px;
background:#1a1a1a;color:#fff;box-shadow:0 -2px 8px rgba(0,0,0,.4)}
#deshacer[hidden]{display:none}
#deshacer p{margin:0 auto;max-width:36rem;font-size:1rem}
#deshacer button.grande{max-width:36rem;margin:8px auto 0;background:#fff;color:#1a1a1a}
#motivo textarea{display:block;width:100%;min-height:96px;margin-top:8px;padding:8px;
font:inherit;border:2px solid var(--borde);border-radius:10px}
</style></head><body>
<header><h1>Mi recorrido</h1><p id="encabezado"></p></header>
<main><p id="mensaje" role="status">Cargando tu ruta...</p>
<div id="aviso" role="alert" hidden></div><ol id="paradas"></ol></main>
<div id="deshacer" hidden><p id="deshacer-texto" aria-live="polite"></p>
<button type="button" class="grande" id="deshacer-boton">Deshacer</button></div>
<div id="cobro" role="dialog" aria-modal="true" aria-labelledby="cobro-titulo" hidden>
<div class="caja"><h2 id="cobro-titulo">¿Cobraste?</h2><p id="cobro-cliente"></p>
<button type="button" class="grande" id="cobro-si">Sí</button>
<button type="button" class="grande no" id="cobro-no">No</button>
<button type="button" class="grande secundario" id="cobro-volver">Volver</button></div></div>
<div id="motivo" role="dialog" aria-modal="true" aria-labelledby="motivo-titulo" hidden>
<div class="caja"><h2 id="motivo-titulo">No entregado</h2><p id="motivo-cliente"></p>
<fieldset style="border:0;margin:0;padding:0"><legend>¿Por qué no se pudo entregar?</legend>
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
<button type="button" class="grande no" id="motivo-confirmar" disabled>
Confirmar: no entregado</button>
<button type="button" class="grande secundario" id="motivo-volver">Volver</button></div></div>
<script>
(function () {
  var token = location.pathname.split("/").filter(Boolean).pop();
  var api = "/api/repartidor/" + encodeURIComponent(token);
  var mensaje = document.getElementById("mensaje");
  var aviso = document.getElementById("aviso");
  var lista = document.getElementById("paradas");
  var dialogo = document.getElementById("cobro");
  // servidor: la última ruta que mandó el servidor. cola: acciones tocadas que el servidor
  // todavía no confirmó, en orden; se muestran ya hechas (RNF-07) y se envían de a una.
  var servidor = null;
  var cola = [];
  var enviando = false;
  var linkMuerto = false;
  var paradaEnCobro = null;
  var paradaEnMotivo = null;
  // ultima: el último toque, que se puede deshacer durante 2 minutos (HU-11, CU-15).
  var ultima = null;
  var reloj = null;
  var PLAZO_DESHACER = 2 * 60 * 1000;
  var SIN_LINK = "Link no disponible. Pedile uno nuevo a Casa Gourmet.";

  function el(tag, clase, texto) {
    var nodo = document.createElement(tag);
    if (clase) nodo.className = clase;
    if (texto != null) nodo.textContent = texto;
    return nodo;
  }
  function boton(texto, url, clase) {
    var a = el("a", "boton " + (clase || ""), texto);
    a.href = url;
    return a;
  }
  function nuevaClave() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    var b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 15) | 64;
    b[8] = (b[8] & 63) | 128;
    var h = Array.prototype.map.call(b, function (x) { return (x + 256).toString(16).slice(1); });
    return [h.slice(0, 4), h.slice(4, 6), h.slice(6, 8), h.slice(8, 10), h.slice(10)]
      .map(function (g) { return g.join(""); }).join("-");
  }
  function avisar(texto, conReintento) {
    aviso.textContent = texto;
    if (conReintento) {
      var b = el("button", "grande", "Reintentar");
      b.type = "button";
      b.addEventListener("click", function () { avisar(null); enviar(); });
      aviso.appendChild(b);
    }
    aviso.hidden = !texto;
  }

  // Lo que se ve: lo del servidor con las acciones de la cola ya aplicadas.
  function vista() {
    var pendientes = {};
    cola.forEach(function (a) { pendientes[a.parada_id] = a; });
    return servidor.paradas.map(function (original) {
      var a = pendientes[original.id];
      if (!a) return original;
      if (a.tipo === "deshacer") {
        return Object.assign({}, original, {
          estado: "EN_CAMINO", estado_texto: "En camino", cobro: "SIN_DATO",
          cobrar_efectivo: original.efectivo, puede_entregar: false, pendiente: true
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
  }
  function tarjeta(p) {
    var cerrada = p.estado === "ENTREGADA" || p.estado === "NO_ENTREGADA";
    var li = el("li", p.estado === "LLEGANDO" ? "llegando" : cerrada ? "cerrada" : "");
    li.dataset.parada = p.id;
    var fila = el("div", "fila");
    fila.appendChild(el("span", "cliente", p.orden + ". " + (p.cliente || "Sin nombre")));
    if (p.hora) fila.appendChild(el("span", "hora", p.hora));
    li.appendChild(fila);
    li.appendChild(el("span", "estado", p.estado_texto));
    if (p.pendiente) li.appendChild(el("span", "enviando", "Enviando..."));
    if (p.cobrar_efectivo) li.appendChild(el("span", "cobrar", "COBRAR EFECTIVO"));
    if (p.estado === "ENTREGADA" && p.cobro === "SI") {
      li.appendChild(el("p", "", "Efectivo cobrado"));
    }
    if (p.estado === "ENTREGADA" && p.cobro === "NO") {
      li.appendChild(el("p", "", "Efectivo sin cobrar"));
    }
    var donde = [p.direccion, p.localidad].filter(Boolean).join(", ");
    li.appendChild(el("p", "", donde || "Sin dirección"));
    if (p.comentario) li.appendChild(el("p", "comentario", p.comentario));
    var botones = el("div", "botones");
    if (p.telefono_url) {
      botones.appendChild(boton("Llamar " + p.telefono, p.telefono_url, "llamar"));
    }
    if (p.maps_url) botones.appendChild(boton("Abrir en Maps", p.maps_url));
    if (botones.firstChild) li.appendChild(botones);
    if (!p.telefono_url && p.telefono) li.appendChild(el("p", "", "Teléfono: " + p.telefono));
    if (p.puede_entregar && !linkMuerto) {
      var acciones = el("div", "acciones");
      var entregado = el("button", "grande entregar", "Entregado");
      entregado.type = "button";
      entregado.addEventListener("click", function () { tocarEntregado(p); });
      var noEntregado = el("button", "grande no noentregar", "No entregado");
      noEntregado.type = "button";
      noEntregado.addEventListener("click", function () { tocarNoEntregado(p); });
      acciones.appendChild(entregado);
      acciones.appendChild(noEntregado);
      li.appendChild(acciones);
    }
    return li;
  }
  function dibujar(irALlegando) {
    var paradas = vista();
    lista.textContent = "";
    var llegando = null;
    paradas.forEach(function (p) {
      var li = tarjeta(p);
      if (p.estado === "LLEGANDO") llegando = li;
      lista.appendChild(li);
    });
    if (irALlegando && llegando) llegando.scrollIntoView({block: "center"});
  }

  // --- Entregado y "¿Cobraste?" (CU-13, RN-13) ---------------------------------------------
  function tocarEntregado(p) {
    if (!p.efectivo) return registrar(p, {estado: "ENTREGADA"});
    paradaEnCobro = p;
    document.getElementById("cobro-cliente").textContent = p.orden + ". " + (p.cliente || "");
    dialogo.hidden = false;
    document.getElementById("cobro-si").focus();
  }
  function responderCobro(cobrado) {
    var p = paradaEnCobro;
    paradaEnCobro = null;
    dialogo.hidden = true;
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
  function motivoElegido() {
    var elegido = document.querySelector("#motivo input[name=motivo]:checked");
    return elegido ? elegido.value : null;
  }
  function revisarMotivo() {
    var motivo = motivoElegido();
    cajaNota.hidden = motivo !== "OTRO";
    // Confirmar solo con motivo y, si es "Otro", con una nota escrita.
    confirmar.disabled = !motivo || (motivo === "OTRO" && !nota.value.trim());
  }
  function tocarNoEntregado(p) {
    paradaEnMotivo = p;
    opciones.forEach(function (o) { o.checked = false; });
    nota.value = "";
    revisarMotivo();
    document.getElementById("motivo-cliente").textContent = p.orden + ". " + (p.cliente || "");
    document.getElementById("motivo").hidden = false;
    opciones[0].focus();
  }
  opciones.forEach(function (o) { o.addEventListener("change", revisarMotivo); });
  nota.addEventListener("input", revisarMotivo);
  confirmar.addEventListener("click", function () {
    var p = paradaEnMotivo;
    var motivo = motivoElegido();
    if (!p || !motivo || confirmar.disabled) return;
    paradaEnMotivo = null;  // un solo toque: el botón no puede registrar dos veces
    document.getElementById("motivo").hidden = true;
    var cuerpo = {estado: "NO_ENTREGADA", motivo: motivo};
    if (motivo === "OTRO") cuerpo.nota = nota.value.trim();
    registrar(p, cuerpo);
  });
  document.getElementById("motivo-volver").addEventListener("click", function () {
    paradaEnMotivo = null;  // no marca nada
    document.getElementById("motivo").hidden = true;
  });

  function registrar(p, resultado) {
    // Un toque = una acción con su clave; si se reenvía, el servidor no la duplica (CU-17).
    var cuerpo = Object.assign({id_accion: nuevaClave(), ocurrido_en: new Date().toISOString()},
      resultado);
    cola.push({tipo: "estado", parada_id: p.id, orden: p.orden, cuerpo: cuerpo});
    ofrecerDeshacer(p, cuerpo);
    dibujar(false);  // se ve al instante, sin esperar al servidor (RNF-07)
    enviar();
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
      texto: p.orden + ". " + (p.cliente || "Sin nombre") + ": " + que,
      hasta: Date.now() + PLAZO_DESHACER};
    if (!reloj) reloj = setInterval(mostrarDeshacer, 1000);
    mostrarDeshacer();
  }
  function quitarDeshacer() {
    ultima = null;
    if (reloj) { clearInterval(reloj); reloj = null; }
    barra.hidden = true;
  }
  function mostrarDeshacer() {
    var falta = ultima ? ultima.hasta - Date.now() : 0;
    if (falta <= 0 || linkMuerto) return quitarDeshacer();
    var segundos = Math.ceil(falta / 1000);
    var mmss = Math.floor(segundos / 60) + ":" + ("0" + (segundos % 60)).slice(-2);
    barraTexto.textContent = ultima.texto;
    barraBoton.textContent = "Deshacer (" + mmss + ")";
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
    avisar(null);
    dibujar(false);
    enviar();
  });
  // Si una acción se descarta, también su deshacer pendiente y la barra que la ofrece.
  function descartar(accion) {
    cola = cola.filter(function (a) { return a.cuerpo.deshace !== accion.cuerpo.id_accion; });
    if (ultima && ultima.clave === accion.cuerpo.id_accion) quitarDeshacer();
  }

  // --- Envío, de a una y en orden ------------------------------------------------------------
  function enviar() {
    if (enviando || !cola.length || linkMuerto) return;
    enviando = true;
    var accion = cola[0];
    var deshacer = accion.tipo === "deshacer";
    accion.intentada = true;
    fetch(api + "/paradas/" + accion.parada_id + (deshacer ? "/deshacer" : "/estado"), {
      method: "POST", cache: "no-store",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(accion.cuerpo)
    }).then(function (r) {
      if (r.ok) {
        return r.json().then(function (datos) {
          cola.shift();
          servidor = datos;
          listo(true);
        });
      }
      if (r.status === 409 && deshacer) {
        cola.shift();
        return r.json().catch(function () { return {}; }).then(function (error) {
          avisar("No se pudo deshacer la parada " + accion.orden + ". " +
            (error.detail || "") + " Si hace falta, avisale a la oficina.");
          return pedirRuta();
        }).then(function () { listo(false); });
      }
      if (r.status === 409) {
        cola.shift();
        descartar(accion);
        avisar("La parada " + accion.orden + " ya había cambiado (por ejemplo, la cerró la " +
          "oficina). Te mostramos cómo quedó." +
          (accion.cuerpo.cobrado === true ? " Si cobraste, avisale a la oficina." : ""));
        return pedirRuta().then(function () { listo(false); });
      }
      if (r.status === 404) {
        linkMuerto = true;
        cola = [];
        quitarDeshacer();
        enviando = false;
        avisar(SIN_LINK);
        dibujar(false);
        return;
      }
      if (r.status === 422) {
        cola.shift();
        descartar(accion);
        avisar("No se pudo registrar la parada " + accion.orden + ". Avisale a la oficina.");
        listo(false);
        return;
      }
      throw new Error("servidor");
    }).catch(function () {
      // No se sabe si llegó: queda en la cola y se reenvía con la MISMA clave.
      enviando = false;
      avisar("No se pudo enviar. Revisá la señal y reintentá.", true);
    });
  }
  function listo(irALlegando) {
    enviando = false;
    if (!cola.length && aviso.querySelector("button")) avisar(null);
    dibujar(irALlegando);
    enviar();
  }
  window.addEventListener("beforeunload", function (e) {
    if (cola.length) { e.preventDefault(); e.returnValue = ""; }
  });

  function pedirRuta() {
    return fetch(api + "/paradas", {cache: "no-store"})
      .then(function (r) {
        if (r.status === 404) throw new Error(SIN_LINK);
        if (!r.ok) throw new Error("No pudimos cargar tu ruta. Probá de nuevo en un rato.");
        return r.json();
      })
      .then(function (datos) { servidor = datos; });
  }
  function mostrar() {
    var fecha = servidor.ruta.fecha.split("-").reverse().join("/");
    document.getElementById("encabezado").textContent = servidor.ruta.repartidor + " · " + fecha;
    if (!servidor.paradas.length) {
      mensaje.textContent = "Tu ruta no tiene paradas.";
      return;
    }
    mensaje.hidden = true;
    dibujar(true);
  }

  pedirRuta()
    .then(mostrar)
    .catch(function (e) {
      mensaje.textContent = e.message || "No pudimos cargar tu ruta.";
    });
})();
</script></body></html>
"""
