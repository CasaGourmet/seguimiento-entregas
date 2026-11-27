"""Tablero del día, salida de ruta y cierre en tanda (HU-03, HU-04, HU-07).

La API vive en `/api/panel/tablero` detrás de la sesión (RF-01) y la pantalla en `/tablero`.
La pantalla vuelve a pedir los datos cada 30 segundos (RF-11). Marcar la salida y cerrar la
ruta exigen CSRF.
"""

from datetime import date, time
from html import escape
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import RedirectResponse

from seguimiento.api.acceso import (
    RelojDep,
    SesionDep,
    TokenDep,
    _pagina,
    _sesion_de,
    exigir_sesion_api,
)
from seguimiento.dominio.entidades import EstadoParada, OrigenEvento
from seguimiento.dominio.recorrido import NadaParaCerrar, RutaYaSalio
from seguimiento.dominio.tablero import (
    TEXTO_AVISO,
    TEXTO_ESTADO,
    ordenes_faltantes,
    resumen_estados,
    texto_ordenes_faltantes,
    texto_pago,
)
from seguimiento.dominio.tiempo import a_art
from seguimiento.infra.modelos import Usuario
from seguimiento.infra.servicio_recorrido import cerrar_ruta_en_tanda, salir_ruta
from seguimiento.infra.servicio_tablero import ParadaDelDia, RutaDelDia, tablero_del_dia

router = APIRouter(prefix="/api/panel/tablero", tags=["tablero"])
pagina = APIRouter(tags=["tablero"])

_TEXTO_RUTA = {"PROGRAMADA": "Sin salir", "EN_CAMINO": "En camino", "CERRADA": "Cerrada"}
UsuarioDep = Annotated[Usuario, Depends(exigir_sesion_api)]


def _hora(valor: time | None) -> str | None:
    return None if valor is None else f"{valor:%H:%M}"


def _parada(p: ParadaDelDia) -> dict[str, Any]:
    return {
        "id": p.id,
        "orden": p.orden,
        "hora": _hora(p.hora),
        "cliente": p.cliente,
        "localidad": p.localidad,
        "estado": p.estado.value,
        "estado_texto": TEXTO_ESTADO[p.estado],
        "pago": texto_pago(p.forma_pago, p.cobro),
        "aviso": p.aviso.value,
        "aviso_texto": TEXTO_AVISO[p.aviso],
        "reprogramado": p.reprogramado,
    }


def _ruta(r: RutaDelDia) -> dict[str, Any]:
    conteo = r.conteo
    faltantes = ordenes_faltantes(p.orden for p in r.paradas)
    return {
        "id": r.id,
        "repartidor": r.repartidor,
        "salida": _hora(r.salida),
        "lugar_salida": r.lugar_salida,
        "estado": r.estado.value,
        "estado_texto": _TEXTO_RUTA[r.estado.value],
        "salida_automatica": r.salida_automatica,
        "total": len(r.paradas),
        "abiertas": conteo[EstadoParada.EN_CAMINO] + conteo[EstadoParada.LLEGANDO],
        "conteo": {estado.value: n for estado, n in conteo.items()},
        "resumen": resumen_estados(conteo),
        "ordenes_faltantes": faltantes,
        "aviso_ordenes": texto_ordenes_faltantes(faltantes),
        "paradas": [_parada(p) for p in r.paradas],
    }


@router.get("")
def get_tablero(
    sesion: SesionDep,
    ahora: RelojDep,
    response: Response,
    fecha: Annotated[date | None, Query(description="AAAA-MM-DD; por defecto, hoy")] = None,
) -> dict[str, Any]:
    """Rutas de la fecha con el estado de cada parada (RF-10). Por defecto, hoy en Argentina."""
    hoy = a_art(ahora).date()
    elegida = fecha or hoy
    response.headers["Cache-Control"] = "no-store"
    return {
        "fecha": elegida.isoformat(),
        "fecha_texto": f"{elegida:%d/%m/%Y}",
        "es_hoy": elegida == hoy,
        "actualizado": f"{a_art(ahora):%H:%M:%S}",
        "rutas": [_ruta(r) for r in tablero_del_dia(sesion, elegida)],
    }


@router.post("/rutas/{ruta_id}/salida", status_code=status.HTTP_204_NO_CONTENT)
def post_salida(ruta_id: int, sesion: SesionDep, ahora: RelojDep, usuario: UsuarioDep) -> None:
    """Registra la salida manual y sus eventos en una sola transacción (CU-05)."""
    try:
        salir_ruta(sesion, ruta_id, OrigenEvento.PANEL, ahora, usuario_id=usuario.id)
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except RutaYaSalio as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


@router.post("/rutas/{ruta_id}/cerrar")
def post_cerrar(
    ruta_id: int, sesion: SesionDep, ahora: RelojDep, usuario: UsuarioDep
) -> dict[str, int]:
    """Marca como entregadas todas las paradas abiertas de la ruta (CU-12).

    Todo en una sola transacción: o pasan todas, o no cambia ninguna. Si no queda ninguna
    abierta (por ejemplo, un segundo clic o una ruta que no salió) responde 409.
    """
    try:
        eventos = cerrar_ruta_en_tanda(
            sesion, ruta_id, OrigenEvento.PANEL, ahora, usuario_id=usuario.id
        )
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except NadaParaCerrar as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    return {"cerradas": sum(1 for e in eventos if e.estado_nuevo is EstadoParada.ENTREGADA)}


_PAGINA = """<h1>Tablero del día</h1>
<p><a href="/">Volver al panel</a></p>
<div class="barra">
<label for="fecha">Fecha</label>
<input id="fecha" type="date" aria-label="Fecha del tablero">
<button id="hoy" type="button">Hoy</button>
<span id="estado" role="status" aria-live="polite"></span>
</div>
<div id="aviso-error" class="error" hidden></div>
<div id="aviso-salida" class="error" role="alert" hidden></div>
<div id="aviso-cierre" class="error" role="alert" hidden></div>
<div id="resultado-cierre" class="ok" role="status" hidden></div>
<div id="rutas"></div>
<style>
body{max-width:none;margin:1rem auto;padding:0 1rem;font-size:15px}
.barra{display:flex;gap:.6rem;align-items:center;margin:.5rem 0}
.barra label{margin:0}.barra input{width:auto;padding:.3rem}
.barra button{margin:0;padding:.35rem .8rem}
#estado{color:#555;font-size:.85rem}
section{margin:.8rem 0;border:1px solid #ccc;border-radius:4px}
section h2{margin:0;padding:.4rem .6rem;background:#f1f1f1;font-size:1.05rem}
section p{margin:.3rem .6rem}
section button{margin:.3rem .6rem;padding:.35rem .8rem}
table{border-collapse:collapse;width:100%;font-size:.88rem}
th,td{border-top:1px solid #ddd;padding:.2rem .45rem;text-align:left;white-space:nowrap}
th{background:#fafafa}
.e-ENTREGADA{color:#1b6e2f}.e-NO_ENTREGADA{color:#b00020;font-weight:600}
.e-LLEGANDO{color:#0b57d0;font-weight:600}.e-QUITADA{color:#888;text-decoration:line-through}
.a-SIN_TELEFONO{color:#8a5a00}.a-DESACTIVADO{color:#888}.a-ENVIADO{color:#1b6e2f}
.ok{color:#1b6e2f;margin:.4rem 0}
.vacio{color:#555}.aviso-orden{color:#8a5a00;font-size:.88rem}
</style>
<script>
const $ = (id) => document.getElementById(id);
const hoy = document.body.dataset.hoy;
const csrf = document.querySelector('meta[name="csrf-token"]').content;
const salidasPendientes = new Set();
const cierresPendientes = new Set();
function el(tag, texto, clase) {
  const e = document.createElement(tag);
  if (texto !== undefined && texto !== null) e.textContent = texto;
  if (clase) e.className = clase;
  return e;
}
function fila(celdas) {
  const f = el('tr');
  celdas.forEach(([texto, clase]) => f.appendChild(el('td', texto, clase)));
  return f;
}
async function marcarSalida(ruta, boton) {
  if (!window.confirm(`¿Confirmás que salió la ruta de ${ruta.repartidor}?`)) return;
  const aviso = $('aviso-salida');
  aviso.hidden = true;
  salidasPendientes.add(ruta.id);
  boton.disabled = true;
  try {
    const respuesta = await fetch(`/api/panel/tablero/rutas/${ruta.id}/salida`, {
      method: 'POST', headers: { 'X-CSRF-Token': csrf },
    });
    if (respuesta.status === 401) { location.href = '/login'; return; }
    if (!respuesta.ok && respuesta.status !== 409) throw new Error();
    await cargar();
    if (respuesta.status === 409) {
      aviso.textContent = 'La salida de esta ruta ya estaba registrada.';
      aviso.hidden = false;
    }
  } catch (e) {
    aviso.textContent = 'No se pudo confirmar la salida. Revisá el estado antes de reintentar.';
    aviso.hidden = false;
  } finally {
    salidasPendientes.delete(ruta.id);
    const actual = document.querySelector(`button[data-salida-ruta="${ruta.id}"]`);
    if (actual) actual.disabled = false;
  }
}
async function cerrarRuta(ruta, boton) {
  const n = ruta.abiertas;
  const que = n === 1 ? 'Queda 1 parada abierta' : `Quedan ${n} paradas abiertas`;
  if (!window.confirm(`${que} (en camino o llegando) en la ruta de ${ruta.repartidor}. ` +
    '¿Marcar todas como entregadas y cerrar la ruta?')) return;
  const error = $('aviso-cierre');
  const resultado = $('resultado-cierre');
  error.hidden = true;
  resultado.hidden = true;
  cierresPendientes.add(ruta.id);
  boton.disabled = true;
  try {
    const respuesta = await fetch(`/api/panel/tablero/rutas/${ruta.id}/cerrar`, {
      method: 'POST', headers: { 'X-CSRF-Token': csrf },
    });
    if (respuesta.status === 401) { location.href = '/login'; return; }
    if (!respuesta.ok && respuesta.status !== 409) throw new Error();
    await cargar();
    if (respuesta.status === 409) {
      error.textContent = 'Ya no quedaba ninguna parada abierta en esa ruta.';
      error.hidden = false;
    } else {
      const { cerradas } = await respuesta.json();
      resultado.textContent = cerradas === 1
        ? `Se marcó 1 parada como entregada de la ruta de ${ruta.repartidor}.`
        : `Se marcaron ${cerradas} paradas como entregadas de la ruta de ${ruta.repartidor}.`;
      resultado.hidden = false;
    }
  } catch (e) {
    error.textContent = 'No se pudo cerrar la ruta. Revisá el estado antes de reintentar.';
    error.hidden = false;
  } finally {
    cierresPendientes.delete(ruta.id);
    const actual = document.querySelector(`button[data-cierre-ruta="${ruta.id}"]`);
    if (actual) actual.disabled = false;
  }
}
function dibujarRuta(r) {
  const s = el('section');
  const salida = r.salida ? `salida ${r.salida}` : 'sin hora de salida';
  const lugar = r.lugar_salida ? ` (${r.lugar_salida})` : '';
  s.appendChild(el('h2', `${r.repartidor} · ${salida}${lugar} · ${r.estado_texto}`));
  s.appendChild(el('p', `${r.total} paradas: ${r.resumen}`));
  if (r.salida_automatica) s.appendChild(el('p', 'Salida registrada automáticamente'));
  if (r.aviso_ordenes) s.appendChild(el('p', r.aviso_ordenes, 'aviso-orden'));
  if (r.estado === 'PROGRAMADA') {
    const boton = el('button', 'Salió');
    boton.type = 'button';
    boton.dataset.salidaRuta = r.id;
    boton.disabled = salidasPendientes.has(r.id);
    boton.addEventListener('click', () => marcarSalida(r, boton));
    s.appendChild(boton);
  }
  if (r.abiertas > 0 && r.estado === 'EN_CAMINO') {
    const boton = el('button', 'Marcar el resto como entregado');
    boton.type = 'button';
    boton.dataset.cierreRuta = r.id;
    boton.disabled = cierresPendientes.has(r.id);
    boton.addEventListener('click', () => cerrarRuta(r, boton));
    s.appendChild(boton);
  }
  const t = el('table');
  const cab = el('tr');
  ['Orden', 'Hora', 'Cliente', 'Localidad', 'Estado', 'Pago / cobro', 'Aviso']
    .forEach((h) => cab.appendChild(el('th', h)));
  t.appendChild(cab);
  r.paradas.forEach((p) => {
    t.appendChild(fila([
      [p.orden], [p.hora || '—'], [p.cliente || '—'],
      [p.localidad || '—'],
      [p.estado_texto + (p.reprogramado ? ' (reprogramada)' : ''), 'e-' + p.estado],
      [p.pago], [p.aviso_texto, 'a-' + p.aviso],
    ]));
  });
  s.appendChild(t);
  return s;
}
function dibujar(d) {
  const caja = $('rutas');
  caja.replaceChildren();
  if (!d.rutas.length) {
    caja.appendChild(el('p', `No hay rutas para el ${d.fecha_texto}.`, 'vacio'));
  }
  d.rutas.forEach((r) => caja.appendChild(dibujarRuta(r)));
  $('estado').textContent = `${d.fecha_texto} · actualizado ${d.actualizado}`;
}
let ultimaCarga = 0;
async function cargar() {
  const carga = ++ultimaCarga;
  try {
    const r = await fetch('/api/panel/tablero?fecha=' + encodeURIComponent($('fecha').value),
      { headers: { Accept: 'application/json' }, cache: 'no-store' });
    if (r.status === 401) { location.href = '/login'; return; }
    if (!r.ok) throw new Error(String(r.status));
    const datos = await r.json();
    if (carga !== ultimaCarga) return;
    dibujar(datos);
    $('aviso-error').hidden = true;
  } catch (e) {
    if (carga !== ultimaCarga) return;
    $('aviso-error').textContent = 'No se pudo actualizar: se muestra lo último que se recibió.';
    $('aviso-error').hidden = false;
  }
}
const inicial = new URLSearchParams(location.search).get('fecha');
$('fecha').value = /^\\d{4}-\\d{2}-\\d{2}$/.test(inicial || '') ? inicial : hoy;
$('fecha').addEventListener('change', () => { if ($('fecha').value) cargar(); });
$('hoy').addEventListener('click', () => { $('fecha').value = hoy; cargar(); });
cargar();
setInterval(cargar, 30000);
</script>"""


@pagina.get("/tablero")
def pantalla(sesion: SesionDep, ahora: RelojDep, token: TokenDep = None) -> Response:
    encontrada = _sesion_de(sesion, token, ahora)
    if encontrada is None:
        return RedirectResponse("/login", status.HTTP_303_SEE_OTHER)
    respuesta = _pagina(
        "Tablero del día - Casa Gourmet",
        _PAGINA,
        extra_head=f'<meta name="csrf-token" content="{escape(encontrada[1].csrf)}">',
    )
    # La fecha de hoy (Argentina) la fija el servidor: no depende del reloj de la PC.
    respuesta.body = respuesta.body.replace(
        b"<body>", f'<body data-hoy="{escape(a_art(ahora).date().isoformat())}">'.encode(), 1
    )
    respuesta.headers["content-length"] = str(len(respuesta.body))
    return respuesta
