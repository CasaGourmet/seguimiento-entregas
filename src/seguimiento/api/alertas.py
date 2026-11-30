"""Bandeja de alertas del panel (HU-16 y HU-12b)."""

from datetime import date
from html import escape
from typing import Any, Literal, Self

from fastapi import APIRouter, HTTPException, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, model_validator

from seguimiento.api.acceso import RelojDep, SesionDep, TokenDep, _pagina, _sesion_de
from seguimiento.api.paradas import UsuarioDep
from seguimiento.dominio.entidades import ResolucionPedido
from seguimiento.infra.servicio_alertas import (
    AlertaNoPendiente,
    contar_alertas,
    listar_alertas,
    resolver_no_entrega,
    revisar_conflicto,
)

router = APIRouter(prefix="/api/panel/alertas", tags=["alertas"])
pagina = APIRouter(tags=["alertas"])


class Resolver(BaseModel):
    accion: Literal["REPROGRAMAR", "VUELVE"]
    fecha_prevista: date | None = None

    @model_validator(mode="after")
    def _revisar_fecha(self) -> Self:
        if self.fecha_prevista is not None and self.accion != "REPROGRAMAR":
            raise ValueError("La fecha prevista corresponde a Reprogramar")
        return self


@router.get("/contador")
def contador(sesion: SesionDep, response: Response) -> dict[str, int]:
    response.headers["Cache-Control"] = "no-store"
    return {"total": contar_alertas(sesion)}


@router.get("")
def get_alertas(sesion: SesionDep, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return listar_alertas(sesion)


@router.post("/no-entregados/{evento_id}/resolver", status_code=status.HTTP_204_NO_CONTENT)
def post_resolver(
    evento_id: int, cuerpo: Resolver, sesion: SesionDep, ahora: RelojDep, usuario: UsuarioDep
) -> None:
    resolucion = (
        ResolucionPedido.A_REPROGRAMAR
        if cuerpo.accion == "REPROGRAMAR"
        else ResolucionPedido.DEVUELTO
    )
    try:
        resolver_no_entrega(sesion, evento_id, resolucion, cuerpo.fecha_prevista, usuario.id, ahora)
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except AlertaNoPendiente as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


@router.post("/conflictos/{evento_id}/revisar", status_code=status.HTTP_204_NO_CONTENT)
def post_revisar(evento_id: int, sesion: SesionDep, ahora: RelojDep, usuario: UsuarioDep) -> None:
    try:
        revisar_conflicto(sesion, evento_id, usuario.id, ahora)
        sesion.commit()
    except LookupError as error:
        sesion.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


_PAGINA = """<h1>Alertas</h1>
<p><a href="/">Volver al panel</a> · <a href="/tablero">Tablero del día</a></p>
<p id="mensaje-alertas" role="status"></p>
<section>
  <h2>No entregados</h2>
  <div id="no-entregados"></div>
</section>
<section>
  <h2>Conflictos de sincronización</h2>
  <div id="conflictos"></div>
</section>
<style>
body{max-width:52rem}
article{border-block-start:1px solid #ccc;padding:.8rem 0}
article h3,article p{margin:.3rem 0}
.resolver{display:flex;gap:.7rem;align-items:end;flex-wrap:wrap}
.resolver label{margin:0}.resolver input{width:auto;display:block}
.resolver button{margin:0} [hidden]{display:none!important}
</style>
<script>
(() => {
  const $ = (id) => document.getElementById(id);
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const mensaje = $('mensaje-alertas');
  let ultimaCarga = 0;
  let guardando = false;
  let editando = false;
  function el(tag, texto) {
    const nodo = document.createElement(tag);
    if (texto) nodo.textContent = texto;
    return nodo;
  }
  function boton(texto, accion) {
    const b = el('button', texto);
    b.type = 'button';
    b.onclick = accion;
    return b;
  }
  async function guardar(path, cuerpo, texto, control) {
    if (guardando) return;
    guardando = true;
    control.disabled = true;
    ++ultimaCarga;
    try {
      const r = await fetch('/api/panel/alertas/' + path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
        body: cuerpo ? JSON.stringify(cuerpo) : undefined,
      });
      if (r.status === 401) { location.href = '/login'; return; }
      if (!r.ok && r.status !== 409) throw new Error();
      editando = false;
      mensaje.textContent = r.ok ? texto : 'La alerta ya cambió. Revisá la lista actualizada.';
      await cargar();
      window.dispatchEvent(new Event('alertas-actualizadas'));
    } catch {
      mensaje.textContent = 'No se pudo confirmar la operación. Volvé a intentar.';
    } finally {
      guardando = false;
      control.disabled = false;
    }
  }
  function mostrar(a, esConflicto) {
    const item = el('article');
    const titulo = el('h3');
    const link = el('a', [a.comprobante, a.cliente].filter(Boolean).join(' · '));
    link.href = '/buscar?parada=' + encodeURIComponent(a.parada_id);
    titulo.appendChild(link);
    item.append(titulo, el('p', `${a.ruta} · parada ${a.orden} · ${a.hora}`));
    if (esConflicto) {
      item.append(
        el('p', 'Acción descartada: ' + a.accion_texto),
        boton('Marcar como revisado', (ev) => guardar(
          `conflictos/${a.id}/revisar`, null, 'Conflicto revisado.', ev.currentTarget,
        )),
      );
      return item;
    }
    item.appendChild(el('p', [a.motivo, a.nota].filter(Boolean).join(' · ')));
    const controles = el('div');
    controles.className = 'resolver';
    const etiqueta = el('label', 'Fecha prevista (opcional)');
    const fecha = el('input');
    fecha.type = 'date';
    fecha.addEventListener('input', () => { editando = true; });
    etiqueta.appendChild(fecha);
    const path = `no-entregados/${a.id}/resolver`;
    controles.append(
      etiqueta,
      boton('Reprogramar', (ev) => guardar(path, {
        accion: 'REPROGRAMAR', fecha_prevista: fecha.value || null,
      }, 'Pedido a reprogramar.', ev.currentTarget)),
      boton('Vuelve', (ev) => {
        if (window.confirm('¿Confirmás que vuelve el pedido?')) {
          guardar(path, { accion: 'VUELVE' }, 'Pedido marcado como devuelto.', ev.currentTarget);
        }
      }),
    );
    item.appendChild(controles);
    return item;
  }
  async function cargar() {
    const carga = ++ultimaCarga;
    try {
      const r = await fetch('/api/panel/alertas', { cache: 'no-store' });
      if (r.status === 401) { location.href = '/login'; return; }
      if (!r.ok) throw new Error();
      const d = await r.json();
      if (carga !== ultimaCarga) return;
      const noEntregados = d.no_entregados.map((a) => mostrar(a, false));
      const conflictos = d.conflictos.map((a) => mostrar(a, true));
      $('no-entregados').replaceChildren(
        ...(noEntregados.length ? noEntregados : [el('p', 'Sin entregas fallidas pendientes.')]),
      );
      $('conflictos').replaceChildren(
        ...(conflictos.length ? conflictos : [el('p', 'Sin conflictos pendientes.')]),
      );
    } catch {
      if (carga === ultimaCarga) mensaje.textContent = 'No se pudieron cargar las alertas.';
    }
  }
  cargar();
  setInterval(() => { if (!guardando && !editando) cargar(); }, 25000);
})();
</script>"""


@pagina.get("/alertas")
def pantalla(sesion: SesionDep, ahora: RelojDep, token: TokenDep = None) -> Response:
    encontrada = _sesion_de(sesion, token, ahora)
    if encontrada is None:
        return RedirectResponse("/login", status.HTTP_303_SEE_OTHER)
    return _pagina(
        "Alertas - Casa Gourmet",
        _PAGINA,
        extra_head=f'<meta name="csrf-token" content="{escape(encontrada[1].csrf)}">',
        panel=True,
    )
