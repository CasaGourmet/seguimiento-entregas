"""Buscar un pedido y ver su historial (HU-15; SRS CU-08, RF-27, RF-28).

Todo vive detrás de la sesión del panel (RF-01):

- `POST /api/panel/busqueda`: busca por nombre, teléfono o comprobante. Va por POST (con CSRF)
  para que lo que se escribe, que puede ser un nombre o un teléfono, no quede en la URL ni en los
  logs del servidor.
- `GET /api/panel/busqueda/paradas/{id}`: el detalle de una parada con su historial completo.
- `GET /buscar`: la pantalla.
"""

from html import escape
from typing import Any

from fastapi import APIRouter, HTTPException, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from seguimiento.api.acceso import (
    RelojDep,
    SesionDep,
    TokenDep,
    _pagina,
    _sesion_de,
)
from seguimiento.dominio.busqueda import TEXTO_MOTIVO
from seguimiento.dominio.entidades import EstadoParada, OrigenEvento
from seguimiento.dominio.maquina_estados import TRANSICIONES
from seguimiento.dominio.tablero import TEXTO_ESTADO
from seguimiento.infra.servicio_busqueda import ConsultaCorta, Resultado, buscar, detalle

router = APIRouter(prefix="/api/panel/busqueda", tags=["busqueda"])
pagina = APIRouter(tags=["busqueda"])


class Consulta(BaseModel):
    q: str = Field(max_length=100)


def _resultado(r: Resultado) -> dict[str, Any]:
    return {
        "parada_id": r.parada_id,
        "comprobante": r.comprobante,
        "cliente": r.cliente,
        "localidad": r.localidad,
        "fecha": r.fecha,
        "ruta": r.ruta,
        "estado": r.estado.value,
        "estado_texto": r.estado_texto,
        "franja": r.franja,
        "ultimo_evento": r.ultimo_evento,
    }


@router.post("")
def post_buscar(
    consulta: Consulta, sesion: SesionDep, ahora: RelojDep, response: Response
) -> dict[str, Any]:
    """Hasta 20 paradas de los últimos 60 días, de la más nueva a la más vieja (RF-27)."""
    try:
        encontrado = buscar(sesion, consulta.q, ahora)
    except ConsultaCorta as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return {
        "total": len(encontrado.resultados),
        "hay_mas": encontrado.hay_mas,
        "resultados": [_resultado(r) for r in encontrado.resultados],
    }


@router.get("/paradas/{parada_id}")
def get_detalle(parada_id: int, sesion: SesionDep, response: Response) -> dict[str, Any]:
    """La parada con todos sus eventos, del más viejo al más nuevo (RF-28)."""
    try:
        d = detalle(sesion, parada_id)
    except LookupError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return {
        **_resultado(d.resultado),
        "correcciones": [
            {"valor": destino.value, "texto": TEXTO_ESTADO[destino]}
            for (desde, destino), origenes in TRANSICIONES.items()
            if desde is d.resultado.estado
            and desde is not EstadoParada.PROGRAMADA  # la salida se confirma en el tablero
            and OrigenEvento.PANEL in origenes
            and destino
            in (EstadoParada.EN_CAMINO, EstadoParada.ENTREGADA, EstadoParada.NO_ENTREGADA)
        ],
        "motivos_no_entrega": {motivo.value: texto for motivo, texto in TEXTO_MOTIVO.items()},
        "telefono": d.telefono,
        "direccion": d.direccion,
        "comentario": d.comentario,
        "nota_no_entrega": d.nota_no_entrega,
        "forma_pago": d.forma_pago,
        "cobro": d.cobro,
        "historial": [
            {
                "cuando": e.cuando,
                "anterior": e.anterior,
                "nuevo": e.nuevo,
                "estado_nuevo": e.estado_nuevo.value,
                "origen": e.origen,
                "quien": e.quien,
                "motivo": e.motivo,
                "detalle": e.detalle,
            }
            for e in d.historial
        ],
    }


_PAGINA = """<h1>Buscar un pedido</h1>
<p><a href="/">Volver al panel</a> · <a href="/tablero">Tablero del día</a></p>
<form id="form" role="search">
<label for="q">Nombre, teléfono o comprobante</label>
<div class="barra">
<input id="q" type="search" autocomplete="off" autofocus maxlength="100"
 placeholder="Por ejemplo: maria, 0000001 o FB0010-00009001">
<button type="submit">Buscar</button>
</div>
</form>
<div id="estado" role="status" aria-live="polite"></div>
<div id="error" class="error" role="alert" hidden></div>
<table id="resultados" hidden>
<thead><tr><th>Fecha</th><th>Ruta</th><th>Cliente</th><th>Comprobante</th><th>Estado</th>
<th>Franja</th><th>Último evento</th><th></th></tr></thead>
<tbody></tbody>
</table>
<section id="detalle" hidden>
<h2 id="d-titulo"></h2>
<dl id="d-datos"></dl>
<h3>Historial</h3>
<table id="historial">
<thead><tr><th>Fecha y hora</th><th>Antes</th><th>Después</th><th>Origen</th><th>Quién</th>
<th>Detalle</th></tr></thead>
<tbody></tbody>
</table>
</section>
<style>
body{max-width:62rem;margin:1rem auto;padding:0 1rem;font-size:15px}
.barra{display:flex;gap:.6rem;align-items:center}
.barra input{flex:1;padding:.45rem}.barra button{margin:0;padding:.45rem 1rem}
#estado{color:#555;margin:.5rem 0;min-height:1.3em}
table{border-collapse:collapse;width:100%;font-size:.9rem;margin:.4rem 0}
th,td{border-top:1px solid #ddd;padding:.3rem .5rem;text-align:left}
th{background:#fafafa}
tbody tr.sel{background:#eef4ff}
td button{margin:0;padding:.2rem .7rem;font-size:.85rem}
.e-ENTREGADA{color:#1b6e2f}.e-NO_ENTREGADA{color:#b00020;font-weight:600}
.e-LLEGANDO{color:#0b57d0;font-weight:600}.e-QUITADA{color:#888}
section{margin:1rem 0;padding:.5rem .8rem;border:1px solid #ccc;border-radius:4px}
section h2{margin:.2rem 0;font-size:1.1rem}section h3{margin:.8rem 0 .2rem;font-size:1rem}
dl{display:grid;grid-template-columns:max-content 1fr;gap:.2rem .8rem;margin:.4rem 0}
dt{color:#555}dd{margin:0}
.nada{color:#888}
</style>
<script>
const $ = (id) => document.getElementById(id);
const csrf = document.querySelector('meta[name="csrf-token"]').content;
function el(tag, texto, clase) {
  const e = document.createElement(tag);
  if (texto !== undefined && texto !== null) e.textContent = texto;
  if (clase) e.className = clase;
  return e;
}
function celda(texto, clase) {
  return el('td', texto === null || texto === '' ? '—' : texto, clase);
}
let ultima = 0;
let temporizador = null;
function error(texto) {
  $('error').textContent = texto || '';
  $('error').hidden = !texto;
}
async function buscar() {
  const q = $('q').value.trim();
  const numero = ++ultima;
  ++detalleEnCurso;
  error();
  if (q.length < 3) {
    $('resultados').hidden = true;
    $('detalle').hidden = true;
    $('estado').textContent = 'Escribí al menos 3 caracteres.';
    return;
  }
  $('estado').textContent = 'Buscando…';
  try {
    const r = await fetch('/api/panel/busqueda', {
      method: 'POST', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ q }),
    });
    if (r.status === 401) { location.href = '/login'; return; }
    if (!r.ok) throw new Error();
    const d = await r.json();
    if (numero !== ultima) return;
    dibujarResultados(d);
  } catch (e) {
    if (numero !== ultima) return;
    $('estado').textContent = '';
    error('No se pudo buscar. Probá de nuevo.');
  }
}
function dibujarResultados(d) {
  const cuerpo = $('resultados').querySelector('tbody');
  cuerpo.replaceChildren();
  $('detalle').hidden = true;
  if (!d.total) {
    $('resultados').hidden = true;
    $('estado').textContent = 'No se encontró ningún pedido en los últimos 60 días.';
    return;
  }
  $('estado').textContent = d.hay_mas
    ? 'Hay más de 20 pedidos: se muestran los 20 más nuevos. Escribí algo más para afinar.'
    : (d.total === 1 ? '1 pedido encontrado.' : `${d.total} pedidos encontrados.`);
  d.resultados.forEach((r) => {
    const f = el('tr');
    f.appendChild(celda(r.fecha));
    f.appendChild(celda(r.ruta));
    f.appendChild(celda(r.cliente));
    f.appendChild(celda(r.comprobante));
    f.appendChild(celda(r.estado_texto, 'e-' + r.estado));
    f.appendChild(celda(r.franja));
    f.appendChild(celda(r.ultimo_evento));
    const td = el('td');
    const b = el('button', 'Ver historial');
    b.type = 'button';
    b.addEventListener('click', () => { f.classList.add('sel'); verDetalle(r.parada_id, f); });
    td.appendChild(b);
    f.appendChild(td);
    cuerpo.appendChild(f);
  });
  $('resultados').hidden = false;
}
let detalleEnCurso = 0;
async function verDetalle(id, fila = null) {
  const solicitud = ++detalleEnCurso;
  error();
  try {
    const r = await fetch(`/api/panel/busqueda/paradas/${id}`,
      { headers: { Accept: 'application/json' }, cache: 'no-store' });
    if (r.status === 401) { location.href = '/login'; return; }
    if (!r.ok) throw new Error();
    const d = await r.json();
    if (solicitud !== detalleEnCurso) return;
    document.querySelectorAll('#resultados tr.sel').forEach((x) => x.classList.remove('sel'));
    if (fila) {
      fila.classList.add('sel');
      fila.cells[4].textContent = d.estado_texto;
      fila.cells[4].className = 'e-' + d.estado;
      fila.cells[6].textContent = d.ultimo_evento || '—';
    }
    dibujarDetalle(d);
  } catch (e) {
    error('No se pudo abrir el detalle. Probá de nuevo.');
  }
}
function dibujarCorreccion(d) {
  let caja = $('d-correccion');
  if (!caja) {
    caja = el('div');
    caja.id = 'd-correccion';
    $('d-datos').after(caja);
  }
  caja.replaceChildren();
  if (!d.correcciones.length) return;

  function opciones(etiqueta, pares) {
    const label = el('label', etiqueta);
    const select = el('select');
    const inicial = el('option', 'Elegí una opción');
    inicial.value = '';
    select.appendChild(inicial);
    for (const [valor, texto] of pares) {
      const opcion = el('option', texto);
      opcion.value = valor;
      select.appendChild(opcion);
    }
    label.appendChild(select);
    return [label, select];
  }
  const [etiquetaEstado, estado] = opciones(
    'Corregir estado', d.correcciones.map(({ valor, texto }) => [valor, texto]),
  );
  const [etiquetaMotivo, motivo] = opciones('Motivo', Object.entries(d.motivos_no_entrega));
  const etiquetaNota = el('label', 'Nota para el motivo Otro');
  const nota = el('textarea');
  nota.maxLength = 1000;
  etiquetaNota.appendChild(nota);
  const guardar = el('button', 'Confirmar corrección');
  guardar.type = 'button';
  const aviso = el('p');
  aviso.setAttribute('role', 'status');
  caja.append(etiquetaEstado, etiquetaMotivo, etiquetaNota, guardar, aviso);
  let enviando = false;

  function habilitar() {
    const noEntregada = estado.value === 'NO_ENTREGADA';
    etiquetaMotivo.hidden = !noEntregada;
    etiquetaNota.hidden = !noEntregada || motivo.value !== 'OTRO';
    guardar.disabled = enviando || !estado.value || (noEntregada && !motivo.value)
      || (!etiquetaNota.hidden && !nota.value.trim());
  }
  estado.addEventListener('change', habilitar);
  motivo.addEventListener('change', habilitar);
  nota.addEventListener('input', habilitar);
  habilitar();

  guardar.addEventListener('click', async () => {
    if (!window.confirm('¿Confirmás la corrección del estado de esta parada?')) return;
    const cuerpo = { estado: estado.value, origen: 'PANEL', estado_esperado: d.estado };
    if (estado.value === 'NO_ENTREGADA') {
      cuerpo.motivo = motivo.value;
      if (motivo.value === 'OTRO') cuerpo.nota = nota.value.trim();
    }
    enviando = true;
    habilitar();
    const solicitud = detalleEnCurso;
    try {
      const r = await fetch(`/api/panel/paradas/${d.parada_id}/estado`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
        body: JSON.stringify(cuerpo),
      });
      if (r.status === 401) { location.href = '/login'; return; }
      if (r.status === 409) {
        if (solicitud === detalleEnCurso) {
          await verDetalle(d.parada_id, document.querySelector('#resultados tr.sel'));
          error('El estado cambió. Revisá el detalle actualizado.');
        }
        return;
      }
      if (!r.ok) throw new Error();
      window.dispatchEvent(new Event('alertas-actualizadas'));
      if (solicitud === detalleEnCurso) {
        await verDetalle(d.parada_id, document.querySelector('#resultados tr.sel'));
      }
    } catch {
      aviso.textContent = 'No se pudo corregir el estado. Volvé a intentar.';
    } finally {
      enviando = false;
      habilitar();
    }
  });
}
function dibujarDetalle(d) {
  $('d-titulo').textContent = `${d.comprobante} · ${d.cliente || 'sin nombre'}`;
  const datos = $('d-datos');
  datos.replaceChildren();
  [
    ['Ruta', `${d.ruta} · ${d.fecha}`], ['Estado', d.estado_texto], ['Franja', d.franja],
    ['Teléfono', d.telefono], ['Dirección', d.direccion], ['Localidad', d.localidad],
    ['Comentario', d.comentario], ['Nota de no entrega', d.nota_no_entrega],
    ['Forma de pago', d.forma_pago], ['Cobro', d.cobro],
  ].forEach(([k, v]) => {
    if (v === null || v === undefined || v === '') {
      if (['Teléfono', 'Dirección'].includes(k)) {
        datos.appendChild(el('dt', k));
        datos.appendChild(el('dd', 'no está (nunca se cargó o se borró a los 60 días)', 'nada'));
      }
      return;
    }
    datos.appendChild(el('dt', k));
    datos.appendChild(el('dd', v));
  });
  const cuerpo = $('historial').querySelector('tbody');
  cuerpo.replaceChildren();
  d.historial.forEach((e) => {
    const f = el('tr');
    f.appendChild(celda(e.cuando));
    f.appendChild(celda(e.anterior));
    f.appendChild(celda(e.nuevo, 'e-' + e.estado_nuevo));
    f.appendChild(celda(e.origen));
    f.appendChild(celda(e.quien));
    f.appendChild(celda([e.motivo, e.detalle].filter(Boolean).join(' · ') || null));
    cuerpo.appendChild(f);
  });
  if (!d.historial.length) {
    const f = el('tr');
    const td = el('td', 'Esta parada todavía no tiene eventos.', 'nada');
    td.colSpan = 6;
    f.appendChild(td);
    cuerpo.appendChild(f);
  }
  dibujarCorreccion(d);
  $('detalle').hidden = false;
  $('detalle').scrollIntoView({ block: 'nearest' });
}
$('form').addEventListener('submit', (ev) => {
  ev.preventDefault();
  clearTimeout(temporizador);
  buscar();
});
$('q').addEventListener('input', () => {
  clearTimeout(temporizador);
  temporizador = setTimeout(buscar, 400);
});
const paradaInicial = new URLSearchParams(location.search).get('parada');
if (/^[1-9][0-9]*$/.test(paradaInicial || '')) verDetalle(paradaInicial);
</script>"""


@pagina.get("/buscar")
def pantalla(sesion: SesionDep, ahora: RelojDep, token: TokenDep = None) -> Response:
    encontrada = _sesion_de(sesion, token, ahora)
    if encontrada is None:
        return RedirectResponse("/login", status.HTTP_303_SEE_OTHER)
    return _pagina(
        "Buscar un pedido - Casa Gourmet",
        _PAGINA,
        extra_head=f'<meta name="csrf-token" content="{escape(encontrada[1].csrf)}">',
        panel=True,
    )
