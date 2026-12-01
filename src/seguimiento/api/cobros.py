"""Resumen de cobros en efectivo por ruta y edición del cobro (HU-17; RF-32, RF-33, CU-11).

La API vive en `/api/panel/cobros` detrás de la sesión (RF-01) y la pantalla en `/cobros`. Leer
no cambia nada. Editar exige CSRF y deja un evento en el historial de la parada con el usuario
que lo hizo (RF-33). La pantalla vuelve a pedir los datos cada 30 segundos, salvo mientras se
está eligiendo un cobro.
"""

from datetime import date
from html import escape
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from seguimiento.api.acceso import RelojDep, SesionDep, TokenDep, _pagina, _sesion_de
from seguimiento.api.paradas import UsuarioDep
from seguimiento.dominio.cobros import TEXTO_COBRO, CobroNoEditable
from seguimiento.dominio.entidades import Cobro
from seguimiento.dominio.tablero import TEXTO_ESTADO
from seguimiento.dominio.tiempo import a_art
from seguimiento.infra.servicio_cobros import (
    CobroCambio,
    ParadaConCobro,
    RutaConCobros,
    editar_cobro,
    resumen_del_dia,
)

router = APIRouter(prefix="/api/panel/cobros", tags=["cobros"])
pagina = APIRouter(tags=["cobros"])


class EdicionDeCobro(BaseModel):
    cobro: Literal["SI", "NO", "SIN_DATO"]
    # El cobro que se veía al abrir la pantalla: si ya cambió, se avisa en vez de pisarlo.
    esperado: Literal["SI", "NO", "SIN_DATO"] | None = None


def _parada(p: ParadaConCobro) -> dict[str, Any]:
    return {
        "id": p.id,
        "orden": p.orden,
        "cliente": p.cliente,
        "comprobante": p.comprobante,
        "estado": p.estado.value,
        "estado_texto": TEXTO_ESTADO[p.estado],
        "cobro": p.cobro.value,
        "cobro_texto": TEXTO_COBRO[p.cobro],
        "editable": p.editable,
    }


def _ruta(r: RutaConCobros) -> dict[str, Any]:
    t = r.totales
    return {
        "id": r.id,
        "repartidor": r.repartidor,
        "totales": {
            "si": t.si,
            "no": t.no,
            "sin_dato": t.sin_dato,
            "sin_entregar": t.sin_entregar,
            "entregadas": t.entregadas,
        },
        "paradas": [_parada(p) for p in r.paradas],
    }


@router.get("")
def get_cobros(
    sesion: SesionDep,
    ahora: RelojDep,
    response: Response,
    fecha: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    dia = fecha or a_art(ahora).date()
    return {"fecha": dia.isoformat(), "rutas": [_ruta(r) for r in resumen_del_dia(sesion, dia)]}


@router.post("/paradas/{parada_id}", status_code=status.HTTP_204_NO_CONTENT)
def post_cobro(
    parada_id: int,
    cuerpo: EdicionDeCobro,
    sesion: SesionDep,
    ahora: RelojDep,
    usuario: UsuarioDep,
) -> None:
    try:
        editar_cobro(
            sesion,
            parada_id,
            Cobro(cuerpo.cobro),
            usuario.id,
            ahora,
            esperado=None if cuerpo.esperado is None else Cobro(cuerpo.esperado),
        )
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except (CobroNoEditable, CobroCambio) as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


_PAGINA = """<h1>Resumen de cobros en efectivo</h1>
<p><a href="/">Volver al panel</a> · <a href="/tablero">Tablero del día</a> ·
<a href="/buscar">Buscar un pedido</a></p>
<p><label>Fecha <input type="date" id="fecha"></label></p>
<p id="mensaje-cobros" role="status"></p>
<div id="rutas"></div>
<style>
body{max-width:52rem}
section{border-block-start:1px solid #ccc;padding:.8rem 0}
table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:.3rem .5rem;border-block-end:1px solid #eee}
.totales{font-weight:600}
td select,td button{width:auto;margin:0 .3rem 0 0}
[hidden]{display:none!important}
</style>
<script>
(() => {
  const $ = (id) => document.getElementById(id);
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const mensaje = $('mensaje-cobros');
  const campoFecha = $('fecha');
  const OPCIONES = [['SI', 'Sí'], ['NO', 'No'], ['SIN_DATO', 'Sin dato']];
  let carga = 0;
  let guardando = false;
  let editando = false;
  function el(tag, texto) {
    const nodo = document.createElement(tag);
    if (texto !== undefined) nodo.textContent = texto;
    return nodo;
  }
  function celda(contenido) {
    const td = el('td');
    td.append(contenido);
    return td;
  }
  async function guardar(parada, cobro, boton) {
    if (guardando) return;
    guardando = true;
    boton.disabled = true;
    ++carga;
    try {
      const r = await fetch('/api/panel/cobros/paradas/' + parada.id, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
        body: JSON.stringify({ cobro, esperado: parada.cobro }),
      });
      if (r.status === 401) { location.href = '/login'; return; }
      if (!r.ok && r.status !== 409) throw new Error();
      mensaje.textContent = r.ok
        ? 'Cobro guardado. Quedó en el historial del pedido.'
        : 'El cobro ya había cambiado. Revisá la lista actualizada.';
      editando = false;
      await cargar();
    } catch {
      mensaje.textContent = 'No se pudo guardar. Volvé a intentar.';
    } finally {
      guardando = false;
      boton.disabled = false;
    }
  }
  function fila(p) {
    const tr = el('tr');
    const link = el('a', [p.comprobante, p.cliente].filter(Boolean).join(' · '));
    link.href = '/buscar?parada=' + encodeURIComponent(p.id);
    tr.append(celda(String(p.orden)), celda(link), celda(p.estado_texto), celda(p.cobro_texto));
    const accion = el('td');
    if (p.editable) {
      const lista = el('select');
      lista.setAttribute('aria-label', 'Cobro de la parada ' + p.orden);
      for (const [valor, texto] of OPCIONES) {
        const o = el('option', texto);
        o.value = valor;
        o.selected = valor === p.cobro;
        lista.append(o);
      }
      lista.addEventListener('focus', () => { editando = true; });
      lista.addEventListener('blur', () => { editando = false; });
      const b = el('button', 'Guardar');
      b.type = 'button';
      b.onclick = () => guardar(p, lista.value, b);
      accion.append(lista, b);
    } else {
      accion.textContent = 'Sin entregar';
    }
    tr.append(accion);
    return tr;
  }
  function ruta(r) {
    const s = el('section');
    s.append(el('h2', r.repartidor));
    const t = r.totales;
    const resumen = el('p', `Sí: ${t.si} · No: ${t.no} · Sin dato: ${t.sin_dato}`);
    resumen.className = 'totales';
    s.append(resumen);
    if (t.sin_entregar) s.append(el('p', `Sin entregar todavía: ${t.sin_entregar}`));
    const tabla = el('table');
    const cabecera = el('tr');
    for (const h of ['Orden', 'Pedido', 'Estado', 'Cobro', 'Editar']) cabecera.append(el('th', h));
    tabla.append(cabecera, ...r.paradas.map(fila));
    s.append(tabla);
    return s;
  }
  async function cargar() {
    const mia = ++carga;
    try {
      const r = await fetch('/api/panel/cobros?fecha=' + encodeURIComponent(campoFecha.value), {
        cache: 'no-store',
      });
      if (r.status === 401) { location.href = '/login'; return; }
      if (!r.ok) throw new Error();
      const d = await r.json();
      if (mia !== carga) return;
      $('rutas').replaceChildren(
        ...(d.rutas.length ? d.rutas.map(ruta) : [el('p', 'No hay entregas en efectivo ese día.')]),
      );
    } catch {
      if (mia === carga) mensaje.textContent = 'No se pudo cargar el resumen.';
    }
  }
  campoFecha.value = new URLSearchParams(location.search).get('fecha')
    || new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Argentina/Buenos_Aires' });
  campoFecha.addEventListener('change', () => { mensaje.textContent = ''; cargar(); });
  cargar();
  setInterval(() => { if (!guardando && !editando) cargar(); }, 30000);
})();
</script>"""


@pagina.get("/cobros")
def pantalla(sesion: SesionDep, ahora: RelojDep, token: TokenDep = None) -> Response:
    encontrada = _sesion_de(sesion, token, ahora)
    if encontrada is None:
        return RedirectResponse("/login", status.HTTP_303_SEE_OTHER)
    return _pagina(
        "Cobros en efectivo - Casa Gourmet",
        _PAGINA,
        extra_head=f'<meta name="csrf-token" content="{escape(encontrada[1].csrf)}">',
        panel=True,
    )
