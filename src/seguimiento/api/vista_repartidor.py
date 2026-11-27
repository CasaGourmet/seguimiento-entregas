"""Ver mi recorrido en el celular (HU-08; SRS RF-16, RF-21, RNF-01, RNF-04, RNF-06).

- `GET /api/repartidor/{token}/paradas`: los datos de la ruta a la que da acceso el link.
- `GET /r/{token}`: la pantalla que abre el repartidor. Es la misma para cualquier token y no
  lo lleva escrito: lo lee de la dirección y pide los datos a la API, que es quien decide si el
  link sirve. Así un link inexistente, vencido o revocado se ve igual que uno bueno hasta ahí
  (RNF-18) y la página no queda guardada con un token adentro.

Registrar entregas (HU-09, HU-10), deshacer (HU-11) y trabajar sin señal (HU-12) vienen después.
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import HTMLResponse

from seguimiento.api.limite import limitar_peticiones
from seguimiento.api.links import LINK_NO_DISPONIBLE
from seguimiento.api.paradas import AhoraDep, SesionDep
from seguimiento.dominio.entidades import EstadoParada
from seguimiento.dominio.tablero import TEXTO_ESTADO
from seguimiento.dominio.vista_repartidor import cobrar_efectivo, url_maps, url_telefono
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
    paradas = paradas_de_la_ruta(sesion, ruta.id)
    llegando = next((p.id for p in paradas if p.estado is EstadoParada.LLEGANDO), None)
    return {
        "ruta": {"fecha": ruta.fecha.isoformat(), "repartidor": ruta.repartidor},
        "llegando_id": llegando,
        "paradas": [_parada(p) for p in paradas],
    }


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
:root{--texto:#1a1a1a;--fondo:#f4f4f4;--borde:#767676;--rojo:#b00020;--ambar:#7a4a00}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--texto);font:16px/1.4 system-ui,sans-serif}
header{padding:12px 16px;background:#1a1a1a;color:#fff}
header h1{margin:0;font-size:1.25rem}header p{margin:2px 0 0;font-size:1rem}
main{padding:12px 16px 40px;max-width:36rem;margin:0 auto}
#mensaje{padding:24px 16px;font-size:1.125rem;text-align:center}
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
.cobrar{display:block;margin:8px 0;padding:8px 12px;background:var(--rojo);color:#fff;
font-size:1.125rem;font-weight:800;text-align:center;border-radius:6px}
.comentario{margin:8px 0;white-space:pre-wrap}
.botones{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
a.boton{display:flex;align-items:center;justify-content:center;min-height:48px;min-width:48px;
padding:0 16px;border-radius:8px;background:#0b57d0;color:#fff;font-size:1rem;font-weight:700;
text-decoration:none;flex:1 1 9rem}
a.boton.llamar{background:#146c2e}
</style></head><body>
<header><h1>Mi recorrido</h1><p id="encabezado"></p></header>
<main><p id="mensaje" role="status">Cargando tu ruta...</p><ol id="paradas"></ol></main>
<script>
(function () {
  var token = location.pathname.split("/").filter(Boolean).pop();
  var mensaje = document.getElementById("mensaje");
  var lista = document.getElementById("paradas");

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
  function tarjeta(p) {
    var cerrada = p.estado === "ENTREGADA" || p.estado === "NO_ENTREGADA";
    var li = el("li", p.estado === "LLEGANDO" ? "llegando" : cerrada ? "cerrada" : "");
    var fila = el("div", "fila");
    fila.appendChild(el("span", "cliente", p.orden + ". " + (p.cliente || "Sin nombre")));
    if (p.hora) fila.appendChild(el("span", "hora", p.hora));
    li.appendChild(fila);
    li.appendChild(el("span", "estado", p.estado_texto));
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
    return li;
  }
  function mostrar(datos) {
    var fecha = datos.ruta.fecha.split("-").reverse().join("/");
    document.getElementById("encabezado").textContent = datos.ruta.repartidor + " · " + fecha;
    if (!datos.paradas.length) {
      mensaje.textContent = "Tu ruta no tiene paradas.";
      return;
    }
    mensaje.hidden = true;
    var llegando = null;
    datos.paradas.forEach(function (p) {
      var li = tarjeta(p);
      if (p.id === datos.llegando_id) llegando = li;
      lista.appendChild(li);
    });
    if (llegando) llegando.scrollIntoView({block: "center"});
  }

  fetch("/api/repartidor/" + encodeURIComponent(token) + "/paradas", {cache: "no-store"})
    .then(function (r) {
      if (r.status === 404) throw new Error("Link no disponible. Pedile uno nuevo a Casa Gourmet.");
      if (!r.ok) throw new Error("No pudimos cargar tu ruta. Probá de nuevo en un rato.");
      return r.json();
    })
    .then(mostrar)
    .catch(function (e) {
      mensaje.textContent = e.message || "No pudimos cargar tu ruta.";
    });
})();
</script></body></html>
"""
