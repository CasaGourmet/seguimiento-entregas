"""Tablero del día, salida, cierre en tanda, avisos al cliente y link del repartidor.

(HU-03, HU-04, HU-07, HU-13 y el link del repartidor desde el panel, RF-15 / CU-06.)

La API vive en `/api/panel/tablero` detrás de la sesión (RF-01) y la pantalla en `/tablero`.
La pantalla vuelve a pedir los datos cada 30 segundos (RF-11). Marcar la salida y cerrar la
ruta exigen CSRF. Los avisos usan la API de `avisos.py` y el link del repartidor la de
`links.py`; acá solo se dibujan. El tablero dice si una ruta tiene link activo, pero nunca
trae el token: el link se pide aparte, solo cuando se lo quiere copiar o mandar.
"""

from collections import Counter
from datetime import date, datetime, time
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
from seguimiento.dominio.aviso import (
    ESTADOS_AVISABLES,
    TipoAviso,
    tipo_de_aviso,
    tipo_de_mensaje,
)
from seguimiento.dominio.cobros import totales
from seguimiento.dominio.entidades import EstadoParada, FormaPago, OrigenEvento
from seguimiento.dominio.franja import calcular_franja
from seguimiento.dominio.links import vencimiento_repartidor
from seguimiento.dominio.recorrido import NadaParaCerrar, RutaYaSalio
from seguimiento.dominio.tablero import (
    TEXTO_AVISO,
    TEXTO_ESTADO,
    EstadoAviso,
    grupo_tablero,
    insignia_tipo,
    ordenes_faltantes,
    resumen_estados,
    sin_clasificar,
    texto_ordenes_faltantes,
    texto_pago,
    texto_sin_clasificar,
    texto_tipo,
)
from seguimiento.dominio.tiempo import a_art
from seguimiento.dominio.tipo_cliente import GrupoAviso, grupo_de
from seguimiento.infra.modelos import Usuario
from seguimiento.infra.servicio_links import links_vigentes_por_ruta
from seguimiento.infra.servicio_recorrido import cerrar_ruta_en_tanda, salir_ruta
from seguimiento.infra.servicio_tablero import ParadaDelDia, RutaDelDia, tablero_del_dia

router = APIRouter(prefix="/api/panel/tablero", tags=["tablero"])
pagina = APIRouter(tags=["tablero"])

_TEXTO_RUTA = {"PROGRAMADA": "Sin salir", "EN_CAMINO": "En camino", "CERRADA": "Cerrada"}
UsuarioDep = Annotated[Usuario, Depends(exigir_sesion_api)]


def _hora(valor: time | None) -> str | None:
    return None if valor is None else f"{valor:%H:%M}"


def _aviso_pendiente(ruta: RutaDelDia, p: ParadaDelDia, fecha: date, hoy: date) -> bool:
    """Va en "Avisos pendientes" (RF-23). Misma regla que `dominio.aviso.es_pendiente`."""
    if p.aviso is not EstadoAviso.PENDIENTE:
        return False
    tipo = tipo_de_aviso(ruta.estado)
    if tipo is TipoAviso.PREPARACION:
        return fecha >= hoy and p.estado is EstadoParada.PROGRAMADA
    return tipo is TipoAviso.SALIO and p.estado in ESTADOS_AVISABLES


def _cuando_enviado(momento: datetime | None, hoy: date) -> str | None:
    """'HH:MM' si se mandó hoy; 'dd/mm HH:MM' si fue otro día (el de preparación, el día antes)."""
    if momento is None:
        return None
    local = a_art(momento)
    return f"{local:%H:%M}" if local.date() == hoy else f"{local:%d/%m %H:%M}"


def _parada(r: RutaDelDia, p: ParadaDelDia, fecha: date, hoy: date) -> dict[str, Any]:
    enviado = _cuando_enviado(p.aviso_enviado_en, hoy)
    verificado = a_art(p.kommo.verificado_en) if p.kommo.verificado_en else None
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
        "aviso_texto": TEXTO_AVISO[p.aviso] + (f" {enviado}" if enviado else ""),
        "aviso_enviado": enviado,
        "aviso_pendiente": _aviso_pendiente(r, p, fecha, hoy),
        # Para los botones "Copiar link" y "Copiar mensaje": solo banderas, el link (con su
        # token) se pide aparte, al apretar el botón.
        "link_disponible": p.estado is not EstadoParada.QUITADA,
        "kommo": {
            "estado": p.kommo.estado,
            "verificado_en": verificado.isoformat() if verificado else None,
            "verificado_texto": f"{verificado:%d/%m/%Y %H:%M}" if verificado else None,
            "url_lead": p.kommo.url_lead,
        },
        "mensaje_disponible": tipo_de_mensaje(r.estado, p.estado, fecha, hoy) is not None,
        "franja": calcular_franja(p.hora).texto,
        "reprogramado": p.reprogramado,
        "tipo": insignia_tipo(p.tipo_cliente),
        "tipo_texto": texto_tipo(p.tipo_cliente),
        "grupo": grupo_tablero(p.tipo_cliente),
    }


def _sin_clasificar(r: RutaDelDia) -> int:
    """Paradas sin tipo de la ruta. Las quitadas ya no se avisan: no cuentan."""
    return sin_clasificar(p.tipo_cliente for p in r.paradas if p.estado is not EstadoParada.QUITADA)


def _resumen_dia(rutas: list[RutaDelDia], fecha: date, hoy: date) -> dict[str, int]:
    # El resumen es del día completo, no del filtro visual por tipo.
    activas = [(r, p) for r in rutas for p in r.paradas if p.estado is not EstadoParada.QUITADA]
    estados = Counter(p.estado for _, p in activas)
    pc = [p for _, p in activas if grupo_de(p.tipo_cliente) is GrupoAviso.AUTOMATICO]
    cobros = totales((p.estado, p.cobro) for _, p in activas if p.forma_pago is FormaPago.EFECTIVO)
    return {
        "total": len(activas),
        "entregados": estados[EstadoParada.ENTREGADA],
        "en_camino": estados[EstadoParada.EN_CAMINO],
        "llegando": estados[EstadoParada.LLEGANDO],
        "no_entregados": estados[EstadoParada.NO_ENTREGADA],
        "programados": estados[EstadoParada.PROGRAMADA],
        "avisos_pendientes": sum(_aviso_pendiente(r, p, fecha, hoy) for r, p in activas),
        "kommo_sincronizados": sum(p.kommo.estado == "VERIFICADO" for p in pc),
        "kommo_total": len(pc),
        "cobros_pendientes": cobros.no + cobros.sin_dato,
    }


def _link(creado: datetime | None, se_puede: bool) -> dict[str, Any]:
    """Si la ruta tiene link activo y desde qué hora. Sin token: el link se pide aparte."""
    return {
        "activo": creado is not None,
        "creado": None if creado is None else f"{a_art(creado):%H:%M}",
        "se_puede_crear": se_puede,
    }


def _ruta(r: RutaDelDia, link: dict[str, Any], fecha: date, hoy: date) -> dict[str, Any]:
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
        "sin_clasificar": _sin_clasificar(r),
        "avisos_pendientes": sum(1 for p in r.paradas if _aviso_pendiente(r, p, fecha, hoy)),
        "paradas": [_parada(r, p, fecha, hoy) for p in r.paradas],
        "link": link,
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
    rutas = tablero_del_dia(sesion, elegida, ahora)
    creados = links_vigentes_por_ruta(sesion, [r.id for r in rutas], ahora)
    # El link vence a las 23:59 del día de la ruta: después ya no tiene sentido crearlo (RN-15).
    se_puede = ahora <= vencimiento_repartidor(elegida)
    sin_tipo = sum(_sin_clasificar(r) for r in rutas)
    return {
        "resumen_dia": _resumen_dia(rutas, elegida, hoy),
        "sin_clasificar": sin_tipo,
        "aviso_sin_clasificar": texto_sin_clasificar(sin_tipo),
        "fecha": elegida.isoformat(),
        "fecha_texto": f"{elegida:%d/%m/%Y}",
        "es_hoy": elegida == hoy,
        "actualizado": f"{a_art(ahora):%H:%M:%S}",
        "rutas": [_ruta(r, _link(creados.get(r.id), se_puede), elegida, hoy) for r in rutas],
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
<div class="barra">
<label for="fecha">Fecha</label>
<input id="fecha" type="date">
<button id="hoy" type="button">Hoy</button>
<button id="actualizar" type="button">Actualizar ahora</button>
<button id="avisos" type="button" aria-pressed="false">Activar sonido de avisos</button>
<span id="estado" role="status" aria-live="polite"></span>
</div>
<div id="resumen-dia" class="resumen-dia" role="group"
  aria-label="Resumen general del día" hidden></div>
<div class="barra">
<label for="grupo">Mostrar</label>
<select id="grupo">
<option value="TODOS">Todas las paradas</option>
<option value="AUTOMATICO">Aviso automático (P y C)</option>
<option value="MANUAL">Aviso a mano (M y R)</option>
<option value="SIN_CLASIFICAR">Sin clasificar</option>
</select>
</div>
<div class="fijo">
<div id="aviso-tipo" class="caja info" hidden>
<span id="aviso-tipo-texto"></span>
<button id="ver-sin-clasificar" type="button">Ver cuáles</button>
</div>
<div id="aviso-error" class="caja error" role="alert" hidden>
<span id="aviso-error-texto"></span>
<button id="reintentar" type="button">Reintentar</button>
</div>
<div id="aviso-fecha" class="caja info" hidden></div>
<div id="mensaje" class="caja" aria-live="polite" hidden>
<span id="mensaje-texto"></span><span id="mensaje-extra"></span>
<button id="mensaje-cerrar" type="button">Cerrar aviso</button>
</div>
</div>
<div id="rutas"><p class="vacio">Cargando tablero…</p></div>
<dialog id="kommo-dialogo" aria-labelledby="kommo-titulo">
<h2 id="kommo-titulo">Sincronizar con Kommo</h2>
<p id="kommo-ruta"></p>
<p>Revisá el lead, el link y la franja horaria de cada pedido antes de actualizar.</p>
<p id="kommo-estado" role="status"></p>
<div id="kommo-tabla" hidden>
<table>
<thead>
<tr><th>Pedido</th><th>Lead de Kommo</th><th>Link y franja</th><th>Resultado</th></tr>
</thead>
<tbody id="kommo-filas"></tbody>
</table>
</div>
<form method="dialog" class="acciones">
<button id="kommo-cerrar">Cerrar</button>
<button id="kommo-confirmar" type="button" class="primario" hidden></button>
</form>
</dialog>
<style>
#kommo-dialogo{width:min(56rem,88vw);max-height:86vh;border:1px solid #ccc;border-radius:8px}
#kommo-dialogo::backdrop{background:#0008}
#kommo-tabla{overflow:auto;max-height:53vh}
#kommo-tabla td{overflow-wrap:anywhere;vertical-align:top;white-space:normal}
body{max-width:none;margin:1rem auto;padding:0 1rem;font-size:15px}
.barra{display:flex;gap:.6rem;align-items:center;flex-wrap:wrap;margin:.5rem 0}
.barra label{margin:0}.barra input{width:auto;padding:.3rem}
.barra button{margin:0;padding:.35rem .8rem}
.resumen-dia{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,9rem),1fr));
  gap:.4rem;margin:.7rem 0}
.resumen-dia[hidden]{display:none}
.indicador-dia{min-width:0;border:1px solid #ddd;border-radius:6px;padding:.4rem .6rem;
  background:#f8f9fa;display:flex;flex-direction:column;gap:.1rem}
.indicador-dia strong{font-size:1.25rem;line-height:1.2;font-variant-numeric:tabular-nums}
.indicador-dia span{font-size:.85rem;line-height:1.25}
.indicador-dia small{font-size:.72rem;color:#555}
@media(max-width:480px){.resumen-dia{grid-template-columns:repeat(2,minmax(0,1fr))}}
#estado{color:#555;font-size:.85rem}
.fijo{position:sticky;top:0;z-index:10;background:#fff;padding-top:.2rem}
.caja{margin:.3rem 0;padding:.5rem .7rem;border:1px solid #ccc;border-radius:4px;
  display:flex;gap:.6rem;align-items:center;flex-wrap:wrap}
.caja button{margin:0 0 0 auto;padding:.3rem .8rem}
.caja.error{border-color:#b00020;background:#fdf1f2;color:#7a0016}
.caja.ok{border-color:#1b6e2f;background:#f3faf5;color:#14532b}
.caja.info{border-color:#8a5a00;background:#fff8e6;color:#5c3c00}
.caja[hidden]{display:none}
section{margin:.8rem 0;border:1px solid #ccc;border-radius:4px}
.ruta-cab{display:flex;gap:.8rem;align-items:center;padding:.4rem .6rem;background:#f1f1f1}
.ruta-cab h2{margin:0;font-size:1.1rem}
.estado-ruta{padding:.1rem .6rem;border-radius:1rem;font-size:.85rem;font-weight:600;
  border:1px solid currentColor}
.r-PROGRAMADA{color:#5c3c00}.r-EN_CAMINO{color:#0b57d0}.r-CERRADA{color:#14532b}
section p{margin:.3rem .6rem}
.acciones{display:flex;gap:.6rem;align-items:center;flex-wrap:wrap;margin:.4rem .6rem}
.ayuda{color:#555;font-size:.85rem}
section button{margin:0;padding:.4rem .9rem;font-size:.9rem;min-height:2.25rem}
button.primario{background:#0b57d0;color:#fff;border:1px solid #0b57d0;border-radius:4px}
button.cuidado{background:#fff;color:#8a2f00;border:2px solid #8a2f00;border-radius:4px}
.tabla{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:.88rem}
th,td{border-top:1px solid #ddd;padding:.2rem .45rem;text-align:left;white-space:nowrap}
th{background:#fafafa}
.etiqueta{display:inline-block;padding:0 .5rem;border:1px solid currentColor;border-radius:1rem;
  font-size:.82rem;font-weight:600;white-space:nowrap}
.e-PROGRAMADA{color:#4a4a4a}.e-EN_CAMINO{color:#3b3b8f}
.e-ENTREGADA{color:#1b6e2f}.e-NO_ENTREGADA{color:#b00020}
.e-LLEGANDO{color:#0b57d0}.e-QUITADA{color:#595959;text-decoration:line-through}
@media (max-width:640px){
  .tabla table,.tabla tbody,.tabla tr,.tabla td{display:block}
  .tabla tr.cabecera{display:none}
  .tabla tr{border-top:1px solid #ccc;padding:.3rem 0}
  .tabla td{border:0;white-space:normal;display:flex;gap:.6rem;padding:.15rem .45rem}
  .tabla td::before{content:attr(data-label);flex:0 0 6.5rem;color:#555}
}
.a-SIN_TELEFONO{color:#8a5a00}.a-DESACTIVADO{color:#595959}.a-ENVIADO{color:#1b6e2f}
.barra select{width:auto;padding:.3rem;margin:0}
.tipo{display:inline-block;min-width:1.6rem;text-align:center;padding:0 .35rem;
  border:1px solid currentColor;border-radius:.3rem;font-weight:700;font-size:.82rem}
.t-P,.t-C{color:#1b6e2f}.t-M,.t-R{color:#3b3b8f}
.t-\\?{color:#8a5a00;border-style:dashed}
.vacio{color:#555}.aviso-orden{color:#8a5a00;font-size:.88rem}
.avisos{margin:.3rem .6rem .6rem;padding:.4rem .6rem;border:1px solid #b7d7c0;border-radius:4px;
  background:#f3faf5}
.avisos h3{margin:0 0 .3rem;font-size:.95rem}
.avisos ol{margin:0;padding-left:0;list-style:none}
.avisos li{display:flex;gap:.5rem;align-items:center;flex-wrap:wrap;padding:.3rem 0;
  border-top:1px solid #dcebe0}
.avisos li:first-child{border-top:0}
.avisos button,td button{margin:0;padding:.3rem .8rem;font-size:.88rem;min-height:2.25rem}
.avisos .enviar{background:#1b6e2f;color:#fff;border:1px solid #1b6e2f;border-radius:3px}
.avisos .franja{color:#555}
td .a-txt{margin-right:.5rem}
td .a-botones{display:inline-flex;gap:.5rem}
.estado-kommo{white-space:normal}
.estado-kommo time,.estado-kommo a{display:block;font-size:.85rem}
.link{margin:.3rem .6rem .6rem;padding:.5rem .7rem;border:1px solid #b9cdf0;border-radius:4px;
  background:#f4f8ff}
.link h3{margin:0 0 .3rem;font-size:.95rem}
.link p{margin:.25rem 0}
.link .fila-botones{display:flex;gap:.5rem;flex-wrap:wrap;align-items:center;margin:.35rem 0}
.link button,.link a.boton{margin:0;padding:.4rem .9rem;font-size:.9rem;border-radius:3px;
  border:1px solid #999;background:#fff;color:#222;cursor:pointer;text-decoration:none}
.link .primario{background:#0b57d0;color:#fff;border-color:#0b57d0;font-weight:600}
.link a.wa{background:#1b6e2f;color:#fff;border-color:#1b6e2f;font-weight:600}
.link .chico{font-size:.82rem;padding:.2rem .6rem}
.link input{width:100%;max-width:38rem;font-family:monospace;font-size:.85rem;padding:.3rem}
.link .nota{color:#555;font-size:.85rem}
.link .listo{color:#1b6e2f;font-weight:600}
.link .msj-ok{color:#1b6e2f}.link .msj-error{color:#b00020;font-weight:600}
</style>
<script>
const $ = (id) => document.getElementById(id);
const hoy = document.body.dataset.hoy;
const csrf = document.querySelector('meta[name="csrf-token"]').content;
// Acciones en curso (salida-ID, cierre-ID, aviso-ID): los botones se ven ocupados y no se repiten.
const enCurso = new Set();
let ultimosDatos = null;
let ultimaFirma = '';
let ultimaBuena = null;
let ultimaCarga = 0;
// Filtro por grupo de aviso (TODOS, AUTOMATICO, MANUAL o SIN_CLASIFICAR): solo cambia lo que se ve.
let grupoElegido = 'TODOS';
// Link del repartidor. El tablero solo dice si hay link activo; el link (con su token) se pide
// aparte y queda en memoria de esta pestaña mientras se lo copia o se lo manda.
const linksVisibles = new Map();
const linksEnCurso = new Set();
const mensajesLink = new Map();
async function accionLink(r, metodo, url, cuerpo) {
  linksEnCurso.add(r.id);
  mensajesLink.delete(r.id);
  dibujar(ultimosDatos);
  const headers = { Accept: 'application/json' };
  if (metodo !== 'GET') headers['X-CSRF-Token'] = csrf;
  if (cuerpo) headers['Content-Type'] = 'application/json';
  try {
    const resp = await fetch(url, {
      method: metodo, headers, cache: 'no-store',
      body: cuerpo ? JSON.stringify(cuerpo) : undefined,
    });
    if (resp.status === 401) { location.href = '/login'; return { login: true }; }
    let datos = null;
    try { datos = await resp.json(); } catch (e) { datos = null; }
    return { estado: resp.status, ok: resp.ok, datos };
  } catch (e) {
    return null;
  } finally {
    linksEnCurso.delete(r.id);
  }
}
function codigoDe(res) {
  const d = res && res.datos && res.datos.detail;
  return d && typeof d === 'object' ? d.codigo : null;
}
async function crearLink(r, reemplazar) {
  if (reemplazar && !window.confirm(`¿Hacer un link nuevo para ${r.repartidor}? ` +
    'El que ya le mandaste deja de funcionar y vas a tener que mandarle el nuevo.')) return;
  const res = await accionLink(r, 'POST', `/api/rutas/${r.id}/link-repartidor`,
    { reemplazar: !!reemplazar });
  if (res && res.login) return;
  if (res && res.ok) {
    linksVisibles.set(r.id, res.datos);
    mensajesLink.set(r.id, ['ok', reemplazar
      ? 'Listo: hay un link nuevo. El anterior ya no funciona: mandale este.'
      : 'Listo: link creado. Ahora mandáselo por WhatsApp.']);
  } else if (codigoDe(res) === 'LINK_YA_EXISTE') {
    mensajesLink.set(r.id, ['error',
      'Esta ruta ya tenía un link (quizás desde otra pestaña). Tocá "Ver el link".']);
  } else if (codigoDe(res) === 'RUTA_YA_PASO') {
    mensajesLink.set(r.id, ['error',
      'Esta ruta es de un día que ya pasó: no se puede hacer link.']);
  } else {
    mensajesLink.set(r.id, ['error',
      'No se pudo crear el link. Revisá la conexión y probá de nuevo.']);
  }
  await cargar();
}
async function verLink(r) {
  const res = await accionLink(r, 'GET', `/api/rutas/${r.id}/link-repartidor`);
  if (res && res.login) return;
  if (res && res.ok) {
    linksVisibles.set(r.id, res.datos);
  } else if (codigoDe(res) === 'SIN_LINK') {
    mensajesLink.set(r.id, ['error', 'Esta ruta ya no tiene un link activo. Creá uno nuevo.']);
  } else {
    mensajesLink.set(r.id, ['error', 'No se pudo traer el link. Probá de nuevo.']);
  }
  await cargar();
}
async function anularLink(r) {
  if (!window.confirm(`¿Anular el link de ${r.repartidor}? Deja de funcionar ya mismo. ` +
    'Usalo si lo mandaste a otra persona o si el repartidor perdió el celular.')) return;
  const res = await accionLink(r, 'POST', `/api/rutas/${r.id}/link-repartidor/anular`);
  if (res && res.login) return;
  if (res && res.ok) {
    linksVisibles.delete(r.id);
    mensajesLink.set(r.id, ['ok', 'Link anulado: ya no funciona. Si hace falta, creá uno nuevo.']);
  } else if (codigoDe(res) === 'SIN_LINK') {
    linksVisibles.delete(r.id);
    mensajesLink.set(r.id, ['ok', 'Esta ruta ya no tenía un link activo.']);
  } else {
    mensajesLink.set(r.id, ['error', 'No se pudo anular el link. Probá de nuevo.']);
  }
  await cargar();
}
async function copiarLink(r, url, campo) {
  let copiado = false;
  try {
    await navigator.clipboard.writeText(url);
    copiado = true;
  } catch (e) {
    try { campo.focus(); campo.select(); copiado = document.execCommand('copy'); }
    catch (e2) { copiado = false; }
  }
  mensajesLink.set(r.id, copiado
    ? ['ok', `Link copiado. Pegalo en el chat de ${r.repartidor}.`]
    : ['error', 'No se pudo copiar solo: tocá el link, seleccionalo y copialo a mano.']);
  dibujar(ultimosDatos);
}
function dibujarLink(r) {
  const caja = el('div', null, 'link');
  caja.setAttribute('aria-label', `Link del repartidor ${r.repartidor}`);
  caja.appendChild(el('h3', `Link del repartidor: ${r.repartidor}`));
  const L = r.link;
  const visible = linksVisibles.get(r.id);
  const ocupado = linksEnCurso.has(r.id);
  const botones = el('div', null, 'fila-botones');
  if (visible) {
    caja.appendChild(el('p',
      `Es solo para ${r.repartidor} y solo para esta ruta. Sirve hasta las ${visible.vence}.`));
    const campo = el('input');
    campo.type = 'text';
    campo.readOnly = true;
    campo.value = visible.url;
    campo.setAttribute('aria-label', `Link de ${r.repartidor}`);
    campo.addEventListener('focus', () => campo.select());
    caja.appendChild(campo);
    const wa = el('a', 'Mandar por WhatsApp', 'boton wa');
    wa.href = visible.whatsapp_url;
    wa.target = '_blank';
    wa.rel = 'noopener noreferrer';
    botones.appendChild(wa);
    botones.appendChild(boton('Copiar link', '', () => copiarLink(r, visible.url, campo), ocupado));
    botones.appendChild(boton('Ocultar', 'chico', () => {
      linksVisibles.delete(r.id); mensajesLink.delete(r.id); dibujar(ultimosDatos);
    }, ocupado));
    caja.appendChild(botones);
    caja.appendChild(el('p',
      `En WhatsApp elegí el chat de ${r.repartidor} y apretá Enviar.`, 'nota'));
  } else if (L.activo) {
    caja.appendChild(el('p', `✔ Ya tiene link (creado a las ${L.creado}).`, 'listo'));
    botones.appendChild(boton('Ver el link para copiar o mandar', 'primario',
      () => verLink(r), ocupado));
    caja.appendChild(botones);
  } else if (L.se_puede_crear) {
    caja.appendChild(el('p', 'Todavía no tiene link.'));
    botones.appendChild(boton(`Crear link para ${r.repartidor}`, 'primario',
      () => crearLink(r, false), ocupado));
    caja.appendChild(botones);
  } else {
    caja.appendChild(el('p', 'Esta ruta es de un día que ya pasó: su link ya no sirve.', 'nota'));
  }
  if (L.activo) {
    const extra = el('div', null, 'fila-botones');
    extra.appendChild(el('span', '¿Problemas?', 'nota'));
    extra.appendChild(boton('Hacer uno nuevo', 'chico', () => crearLink(r, true), ocupado));
    extra.appendChild(boton('Anular link', 'chico', () => anularLink(r), ocupado));
    caja.appendChild(extra);
  }
  const msj = mensajesLink.get(r.id);
  if (msj) {
    const p = el('p', msj[1], 'msj-' + msj[0]);
    p.setAttribute('role', msj[0] === 'error' ? 'alert' : 'status');
    caja.appendChild(p);
  }
  if (ocupado) caja.appendChild(el('p', 'Un momento…', 'nota'));
  return caja;
}
function el(tag, texto, clase) {
  const e = document.createElement(tag);
  if (texto !== undefined && texto !== null) e.textContent = texto;
  if (clase) e.className = clase;
  return e;
}
function mostrarMensaje(tipo, texto, extra) {
  const m = $('mensaje');
  m.className = 'caja ' + tipo;
  m.setAttribute('role', tipo === 'error' ? 'alert' : 'status');
  $('mensaje-texto').textContent = texto;
  $('mensaje-extra').replaceChildren();
  if (extra) $('mensaje-extra').appendChild(extra);
  m.hidden = false;
}
function limpiarMensaje() { $('mensaje').hidden = true; }
function confirmar(texto) {
  // Si se está mirando otro día, la confirmación lo dice: es el error más fácil de cometer.
  const otro = ultimosDatos && !ultimosDatos.es_hoy
    ? `ATENCIÓN: estás viendo el ${ultimosDatos.fecha_texto}, que no es hoy.\\n\\n` : '';
  return window.confirm(otro + texto);
}
async function detalle(respuesta, porDefecto) {
  try { const d = await respuesta.json(); return d.detail || porDefecto; }
  catch (e) { return porDefecto; }
}
function solicitarWhatsApp(accion, url) {
  const id = crypto.randomUUID();
  return new Promise((resolver) => {
    function terminar(estado) {
      clearTimeout(limite);
      window.removeEventListener('cg-whatsapp-respuesta', recibir);
      resolver(estado);
    }
    function recibir(evento) {
      if (typeof evento.detail !== 'string') return;
      try {
        const respuesta = JSON.parse(evento.detail);
        if (respuesta?.id === id) terminar(respuesta.estado);
      } catch { /* No es una respuesta de la extensión. */ }
    }
    const limite = setTimeout(() => terminar('error'), 8000);
    window.addEventListener('cg-whatsapp-respuesta', recibir);
    window.dispatchEvent(new CustomEvent('cg-whatsapp-solicitud', {
      detail: JSON.stringify({id, accion, url}),
    }));
  });
}
function problemaWhatsApp(estado) {
  if (estado === 'seleccionar') {
    return 'Abrí WhatsApp Web con el número de Logística y pulsá el ícono de la extensión ahí.';
  }
  if (estado === 'ocupada') {
    return 'Revisá la pestaña de Logística. Esperá que cargue y resolvé el borrador abierto.';
  }
  return 'No se pudo usar la pestaña de Logística. Revisá que la extensión esté activa.';
}
async function abrirEnLogistica(url, cliente) {
  const estado = await solicitarWhatsApp('abrir', url);
  if (estado === 'abierta') {
    mostrarMensaje('ok', `Aviso de ${cliente} preparado: falta apretar Enviar en WhatsApp.`);
    return;
  }
  const reintentar = boton('Reintentar en WhatsApp', '', async () => {
    reintentar.disabled = true;
    await abrirEnLogistica(url, cliente);
  });
  mostrarMensaje('error', `El aviso ya está preparado. ${problemaWhatsApp(estado)}`, reintentar);
}
async function enviarAviso(p) {
  const clave = `aviso-${p.id}`;
  if (enCurso.has(clave)) return;
  // La extensión cancela este evento local para indicar que está disponible.
  const evento = new Event('cg-whatsapp-disponible', {cancelable: true});
  const usarExtension = !window.dispatchEvent(evento);
  // La pestaña se abre ya, dentro del clic: si se abre después de esperar al servidor, el
  // navegador la bloquea. Cuando llega el link de WhatsApp, se la manda ahí.
  const ventana = usarExtension ? null : window.open('', '_blank');
  const cliente = p.cliente || 'el cliente';
  enCurso.add(clave);
  limpiarMensaje();
  dibujar(ultimosDatos);
  try {
    if (usarExtension) {
      const estado = await solicitarWhatsApp('consultar');
      if (estado !== 'lista') {
        mostrarMensaje('error', problemaWhatsApp(estado));
        return;
      }
    }
    const r = await fetch(`/api/panel/avisos/paradas/${p.id}/enviar`, {
      method: 'POST', headers: { 'X-CSRF-Token': csrf },
    });
    if (r.status === 401) { if (ventana) ventana.close(); location.href = '/login'; return; }
    if (!r.ok) {
      if (ventana) ventana.close();
      mostrarMensaje('error', r.status === 409
        ? await detalle(r, 'Este aviso ya no se puede enviar. La pantalla se actualizó.')
        : `No se pudo preparar el aviso para ${cliente}. Mirá la columna Aviso: si figura ` +
          'como enviado, no hace falta repetirlo; si sigue pendiente, probá de nuevo.');
      return;
    }
    const d = await r.json();
    if (usarExtension) {
      await abrirEnLogistica(d.url_whatsapp, cliente);
    } else if (ventana) {
      ventana.opener = null;
      ventana.location.href = d.url_whatsapp;
      mostrarMensaje('ok',
        `Se abrió WhatsApp para ${cliente}: falta apretar Enviar en WhatsApp.`);
    } else {
      // El navegador bloqueó la pestaña: se ofrece el link para abrirlo a mano.
      const a = el('a', 'Abrir WhatsApp');
      a.href = d.url_whatsapp; a.target = '_blank'; a.rel = 'noopener noreferrer';
      mostrarMensaje('info', 'El navegador no dejó abrir WhatsApp solo.', a);
    }
  } catch (e) {
    if (ventana) ventana.close();
    mostrarMensaje('error', `No se pudo preparar el aviso para ${cliente}. Mirá la columna ` +
      'Aviso: si figura como enviado, no hace falta repetirlo; si sigue pendiente, ' +
      'probá de nuevo.');
  } finally {
    enCurso.delete(clave);
    dibujar(ultimosDatos);
    await cargar();
  }
}
async function cambiarAviso(p, accion) {
  const pedidos = {
    desmarcar: ['POST', `/api/panel/avisos/paradas/${p.id}/desmarcar`, null],
    desactivar: ['PUT', `/api/panel/avisos/paradas/${p.id}/activo`, { activo: false }],
    activar: ['PUT', `/api/panel/avisos/paradas/${p.id}/activo`, { activo: true }],
  };
  if (accion === 'desmarcar' && !window.confirm(
    `¿Volver a poner como pendiente el aviso de ${p.cliente || 'esta parada'}? ` +
    'Usalo si el mensaje no llegó a salir.')) return;
  const [metodo, url, cuerpo] = pedidos[accion];
  const clave = `aviso-${p.id}`;
  enCurso.add(clave);
  limpiarMensaje();
  dibujar(ultimosDatos);
  try {
    const headers = { 'X-CSRF-Token': csrf };
    if (cuerpo) headers['Content-Type'] = 'application/json';
    const body = cuerpo ? JSON.stringify(cuerpo) : undefined;
    const r = await fetch(url, { method: metodo, headers, body });
    if (r.status === 401) { location.href = '/login'; return; }
    if (!r.ok) {
      mostrarMensaje('error', await detalle(r, 'No se pudo cambiar el aviso. Probá de nuevo.'));
    }
  } catch (e) {
    mostrarMensaje('error', 'No se pudo cambiar el aviso. Mirá su estado en la columna Aviso ' +
      'antes de volver a intentar.');
  } finally {
    enCurso.delete(clave);
    dibujar(ultimosDatos);
    await cargar();
  }
}
function boton(texto, clase, alTocar, ocupado, clave, etiqueta) {
  const b = el('button', texto, clase);
  b.type = 'button';
  b.disabled = ocupado;
  if (clave) b.dataset.clave = clave;
  if (etiqueta) b.setAttribute('aria-label', etiqueta);
  b.addEventListener('click', alTocar);
  return b;
}
function dibujarAvisos(r) {
  const caja = el('div', null, 'avisos');
  // Ruta sin salir: aviso de "en preparación" (con el link que después se actualiza solo).
  // Ruta en camino: aviso de "salió", solo para quien no recibió el de preparación (RN-22).
  const preparacion = r.estado === 'PROGRAMADA';
  const titulo = preparacion ? 'Avisos de preparación' : 'Avisos pendientes';
  caja.setAttribute('aria-label', `${titulo} de ${r.repartidor}`);
  const pendientes = r.paradas.filter((p) => p.aviso_pendiente);
  caja.appendChild(el('h3', `${titulo} (${pendientes.length})`));
  if (preparacion) {
    caja.appendChild(el('p', 'Avisa que el pedido está en preparación y manda su link de ' +
      'seguimiento. Es el único mensaje: el link se actualiza solo cuando sale y cuando llega.',
      'ayuda'));
  }
  if (!pendientes.length) {
    caja.appendChild(el('p', 'No quedan avisos por mandar en esta ruta.', 'vacio'));
    return caja;
  }
  const lista = el('ol');
  pendientes.forEach((p) => {
    const li = el('li');
    const quien = p.cliente || 'esta parada';
    li.appendChild(el('strong', `${p.orden}.`));
    li.appendChild(el('span', `${p.cliente || '—'} · ${p.localidad || '—'}`));
    if (!preparacion) li.appendChild(el('span', p.franja, 'franja'));
    const ocupado = enCurso.has(`aviso-${p.id}`);
    li.appendChild(boton('Enviar', 'enviar', () => enviarAviso(p), ocupado,
      `enviar-${p.id}`, `Enviar aviso a ${quien}`));
    li.appendChild(boton('No avisar', '', () => cambiarAviso(p, 'desactivar'), ocupado,
      `noavisar-${p.id}`, `No avisar a ${quien}`));
    lista.appendChild(li);
  });
  caja.appendChild(lista);
  return caja;
}
async function copiarDeParada(p, que) {
  // Pide el link de seguimiento de la parada (lo crea si no tenía) y copia solo el link o el
  // texto completo del aviso. No marca el aviso como enviado. El link no se guarda en la
  // pantalla: se muestra en el cartel y queda en el portapapeles.
  const clave = `copiar-${p.id}`;
  const cliente = p.cliente || 'esta parada';
  enCurso.add(clave);
  limpiarMensaje();
  dibujar(ultimosDatos);
  try {
    const r = await fetch(`/api/panel/avisos/paradas/${p.id}/mensaje`, {
      method: 'POST', headers: { 'X-CSRF-Token': csrf }, cache: 'no-store',
    });
    if (r.status === 401) { location.href = '/login'; return; }
    if (!r.ok) {
      mostrarMensaje('error', r.status === 409
        ? await detalle(r, 'Esta parada ya no tiene link.')
        : `No se pudo traer el link de ${cliente}. Probá de nuevo.`);
      return;
    }
    const d = await r.json();
    const queCopiar = que === 'mensaje' && d.texto ? d.texto : d.url_seguimiento;
    const etiqueta = que === 'mensaje' && d.texto ? 'Mensaje' : 'Link';
    const campo = el('input');
    campo.type = 'text'; campo.readOnly = true; campo.value = queCopiar;
    campo.setAttribute('aria-label', `${etiqueta} para ${cliente}`);
    campo.style.cssText = 'width:100%;max-width:42rem;font-family:monospace;font-size:.85rem';
    let copiado = false;
    try { await navigator.clipboard.writeText(queCopiar); copiado = true; }
    catch (e) { copiado = false; }
    if (copiado) {
      const aviso = que === 'mensaje' && !d.texto
        ? ' (este pedido ya no tiene un aviso para mandar: se copió solo el link)' : '';
      mostrarMensaje('ok', `${etiqueta} de ${cliente} copiado${aviso}. Pegalo en el chat.`, campo);
    } else {
      mostrarMensaje('info', 'No se pudo copiar solo: seleccioná y copiá lo de abajo ' +
        `(${etiqueta.toLowerCase()} de ${cliente}).`, campo);
      campo.focus(); campo.select();
    }
  } catch (e) {
    mostrarMensaje('error', `No se pudo traer el link de ${cliente}. Revisá la conexión.`);
  } finally {
    enCurso.delete(clave);
    dibujar(ultimosDatos);
  }
}
function celdaLink(p) {
  const td = el('td');
  if (!p.link_disponible) { td.appendChild(document.createTextNode('—')); return td; }
  const ocupado = enCurso.has(`copiar-${p.id}`);
  const quien = p.cliente || 'esta parada';
  const botones = el('span', null, 'a-botones');
  botones.appendChild(boton('Copiar link', '', () => copiarDeParada(p, 'link'), ocupado,
    `link-${p.id}`, `Copiar el link de ${quien}`));
  if (p.mensaje_disponible) {
    botones.appendChild(boton('Copiar mensaje', '', () => copiarDeParada(p, 'mensaje'), ocupado,
      `mensaje-${p.id}`, `Copiar el mensaje de aviso para ${quien}`));
  }
  td.appendChild(botones);
  return td;
}
const estadoFilaKommo = {
  NO_APLICA: 'No aplica',
  SIN_CLASIFICAR: 'Sin clasificar',
  VERIFICADO: '🟢 Link verificado en Kommo',
  PENDIENTE: '🟡 Pendiente de sincronizar',
  RESINCRONIZAR: '🟠 Requiere resincronización',
  NO_SINCRONIZADO: '🔴 No sincronizado',
};
function celdaKommo(p) {
  const td = el('td', null, 'estado-kommo');
  const estado = p.kommo;
  td.appendChild(el('span', estadoFilaKommo[estado.estado]));
  if (estado.verificado_en) {
    const fecha = el('time', `Última verificación: ${estado.verificado_texto}`);
    fecha.dateTime = estado.verificado_en;
    td.appendChild(fecha);
  }
  if (estado.url_lead) {
    const acceso = el('a', 'Abrir en Kommo');
    acceso.href = estado.url_lead;
    acceso.target = '_blank';
    acceso.rel = 'noopener noreferrer';
    td.appendChild(acceso);
  }
  return td;
}
function celdaAviso(p) {
  const td = el('td', null, 'a-' + p.aviso);
  td.appendChild(el('span', p.aviso_texto, 'a-txt'));
  const abierta = ['PROGRAMADA', 'EN_CAMINO', 'LLEGANDO'].includes(p.estado);
  const ocupado = enCurso.has(`aviso-${p.id}`);
  const quien = p.cliente || 'esta parada';
  const botones = el('span', null, 'a-botones');
  if (p.aviso === 'ENVIADO') {
    botones.appendChild(boton('Desmarcar', '', () => cambiarAviso(p, 'desmarcar'), ocupado,
      `desmarcar-${p.id}`, `Desmarcar el aviso de ${quien}`));
  } else if (p.aviso === 'DESACTIVADO' && abierta) {
    botones.appendChild(boton('Activar', '', () => cambiarAviso(p, 'activar'), ocupado,
      `activar-${p.id}`, `Activar el aviso de ${quien}`));
  }
  // Los pendientes se mandan o se descartan desde "Avisos pendientes": acá no se repite.
  if (botones.firstChild) td.appendChild(botones);
  return td;
}
const COLUMNAS = [
  'Orden', 'Hora', 'Cliente', 'Tipo', 'Localidad', 'Estado', 'Pago y cobro', 'Aviso', 'Link',
  'Kommo',
];
const SIMBOLO = {
  PROGRAMADA: '○', EN_CAMINO: '→', LLEGANDO: '●', ENTREGADA: '✓', NO_ENTREGADA: '✕',
  QUITADA: '⊘',
};
function celdaTipo(p) {
  const td = el('td');
  const marca = el('span', p.tipo, 'tipo t-' + p.tipo);
  marca.title = p.tipo_texto;
  marca.setAttribute('aria-label', `Tipo: ${p.tipo_texto}`);
  td.appendChild(marca);
  return td;
}
function celdaEstado(p) {
  const td = el('td');
  const etiqueta = el('span', null, 'etiqueta e-' + p.estado);
  const simbolo = el('span', (SIMBOLO[p.estado] || '') + ' ');
  simbolo.setAttribute('aria-hidden', 'true');
  etiqueta.appendChild(simbolo);
  etiqueta.appendChild(document.createTextNode(p.estado_texto));
  td.appendChild(etiqueta);
  if (p.reprogramado) td.appendChild(document.createTextNode(' (reprogramada)'));
  return td;
}
function fila(celdas) {
  const f = el('tr');
  celdas.forEach((c) => f.appendChild(Array.isArray(c) ? el('td', c[0], c[1]) : c));
  [...f.children].forEach((td, i) => { td.dataset.label = COLUMNAS[i]; });
  return f;
}
async function marcarSalida(ruta) {
  if (!confirmar(`¿Confirmás que salió la ruta de ${ruta.repartidor}?`)) return;
  const clave = `salida-${ruta.id}`;
  limpiarMensaje();
  enCurso.add(clave);
  dibujar(ultimosDatos);
  try {
    const respuesta = await fetch(`/api/panel/tablero/rutas/${ruta.id}/salida`, {
      method: 'POST', headers: { 'X-CSRF-Token': csrf },
    });
    if (respuesta.status === 401) { location.href = '/login'; return; }
    if (!respuesta.ok && respuesta.status !== 409) throw new Error();
    await cargar();
    if (respuesta.status === 409) {
      mostrarMensaje('error', `La salida de la ruta de ${ruta.repartidor} ya estaba ` +
        'registrada. Ya se actualizó la pantalla.');
    } else {
      mostrarMensaje('ok', `Quedó registrada la salida de la ruta de ${ruta.repartidor}.`);
    }
  } catch (e) {
    mostrarMensaje('error', `No se pudo confirmar la salida de la ruta de ${ruta.repartidor}. ` +
      'Puede que sí haya quedado registrada: tocá «Actualizar ahora» y mirá el estado de la ' +
      'ruta antes de volver a intentar.');
  } finally {
    enCurso.delete(clave);
    dibujar(ultimosDatos);
  }
}
async function cerrarRuta(ruta) {
  const n = ruta.abiertas;
  const que = n === 1 ? 'Queda 1 parada abierta' : `Quedan ${n} paradas abiertas`;
  if (!confirmar(`${que} (en camino o llegando) en la ruta de ${ruta.repartidor}. ` +
    '¿Marcar todas como entregadas y cerrar la ruta?')) return;
  const clave = `cierre-${ruta.id}`;
  limpiarMensaje();
  enCurso.add(clave);
  dibujar(ultimosDatos);
  try {
    const respuesta = await fetch(`/api/panel/tablero/rutas/${ruta.id}/cerrar`, {
      method: 'POST', headers: { 'X-CSRF-Token': csrf },
    });
    if (respuesta.status === 401) { location.href = '/login'; return; }
    if (!respuesta.ok && respuesta.status !== 409) throw new Error();
    await cargar();
    if (respuesta.status === 409) {
      mostrarMensaje('error', 'Ya no quedaba ninguna parada abierta en la ruta de ' +
        `${ruta.repartidor}. Ya se actualizó la pantalla.`);
    } else {
      const { cerradas } = await respuesta.json();
      mostrarMensaje('ok', cerradas === 1
        ? `Se marcó 1 parada como entregada de la ruta de ${ruta.repartidor}.`
        : `Se marcaron ${cerradas} paradas como entregadas de la ruta de ${ruta.repartidor}.`);
    }
  } catch (e) {
    mostrarMensaje('error', `No se pudo cerrar la ruta de ${ruta.repartidor}. Puede que haya ` +
      'quedado cerrada en parte o del todo: tocá «Actualizar ahora» y mirá el estado de las ' +
      'paradas antes de volver a intentar.');
  } finally {
    enCurso.delete(clave);
    dibujar(ultimosDatos);
  }
}
const estadosKommo = {
  no_aplica: 'No aplica', sin_clasificar: 'Sin clasificar',
  listo: 'Listo para sincronizar', omitido: 'Omitido', sin_cambios: 'Sin cambios',
  actualizado: 'Actualizado', sin_confirmar: 'Sin confirmar', pendiente: 'Pendiente',
};
function mostrarFilasKommo(filas) {
  const conteo = {};
  const tabla = $('kommo-filas');
  tabla.replaceChildren();
  for (const f of filas) {
    conteo[f.estado] = (conteo[f.estado] || 0) + 1;
    const fila = el('tr');
    const pedido = el('td', f.comprobante);
    if (f.cliente) pedido.appendChild(el('div', f.cliente));
    const lead = el('td', f.lead_id ? `#${f.lead_id} · ${f.lead_nombre || 'Lead'}` : '—');
    const link = el('td', f.valor || '—');
    const estado = el('td', estadosKommo[f.estado]);
    if (f.detalle) estado.appendChild(el('div', f.detalle));
    fila.append(pedido, lead, link, estado);
    tabla.appendChild(fila);
  }
  $('kommo-tabla').hidden = !filas.length;
  $('kommo-estado').textContent = filas.length
    ? Object.entries(estadosKommo).filter(([id]) => conteo[id])
      .map(([id, texto]) => `${texto} (${conteo[id]})`).join(' · ')
    : 'Esta ruta no tiene paradas para sincronizar.';
}
async function operarKommo(ruta, confirmacion) {
  const aceptar = $('kommo-confirmar');
  const cerrar = $('kommo-cerrar');
  aceptar.hidden = true;
  aceptar.onclick = null;
  cerrar.disabled = true;
  $('kommo-tabla').hidden = true;
  $('kommo-filas').replaceChildren();
  $('kommo-estado').textContent = confirmacion
    ? 'Verificando coincidencias y sincronizando…'
    : 'Preparando links y buscando coincidencias en Kommo…';
  let error = confirmacion
    ? 'No se recibió el resultado. Abrí otra vista previa para comprobar qué se guardó.'
    : 'No se pudo consultar Kommo. Volvé a intentar.';
  try {
    const resp = await fetch(
      `/api/panel/tablero/rutas/${ruta.id}/kommo/${confirmacion ? 'confirmar' : 'vista-previa'}`,
      {
        method: 'POST', cache: 'no-store',
        headers: {'X-CSRF-Token': csrf, 'Content-Type': 'application/json'},
        body: confirmacion ? JSON.stringify(confirmacion) : undefined,
      }
    );
    if (resp.status === 401) { location.href = '/login'; return; }
    const datos = await resp.json();
    if (!resp.ok) {
      if (typeof datos.detail === 'string') error = datos.detail;
      throw new Error();
    }
    mostrarFilasKommo(datos.filas);
    cargar();
    if (datos.confirmacion) {
      const cantidad = datos.filas.filter((f) => f.estado === 'listo').length;
      aceptar.textContent = cantidad === 1 ? 'Actualizar 1 lead' : `Actualizar ${cantidad} leads`;
      aceptar.onclick = () => operarKommo(ruta, datos.confirmacion);
      aceptar.hidden = false;
    }
  } catch {
    $('kommo-estado').textContent = error;
  } finally {
    cerrar.disabled = false;
  }
}
function abrirKommo(ruta) {
  $('kommo-ruta').textContent = `${ruta.repartidor} · ${ultimosDatos.fecha_texto}`;
  $('kommo-dialogo').showModal();
  operarKommo(ruta);
}
$('kommo-dialogo').addEventListener('cancel', (evento) => {
  if ($('kommo-cerrar').disabled) evento.preventDefault();
});
$('kommo-dialogo').addEventListener('close', () => {
  $('kommo-confirmar').onclick = null;
  $('kommo-filas').replaceChildren();
});
function dibujarRuta(r) {
  const s = el('section');
  const cab = el('div', null, 'ruta-cab');
  cab.appendChild(el('h2', r.repartidor));
  cab.appendChild(el('span', r.estado_texto, 'estado-ruta r-' + r.estado));
  s.appendChild(cab);
  const salida = r.salida ? `Salida ${r.salida}` : 'Sin hora de salida';
  s.appendChild(el('p', salida + (r.lugar_salida ? ` · ${r.lugar_salida}` : '')));
  s.appendChild(el('p', `${r.total} paradas: ${r.resumen}`));
  if (r.salida_automatica) s.appendChild(el('p', 'Salida registrada automáticamente'));
  if (r.aviso_ordenes) s.appendChild(el('p', r.aviso_ordenes, 'aviso-orden'));
  s.appendChild(dibujarLink(r));
  const acciones = el('div', null, 'acciones');
  acciones.appendChild(boton('Sincronizar con Kommo', '', () => abrirKommo(r)));
  if (r.estado === 'PROGRAMADA') {
    const saliendo = enCurso.has(`salida-${r.id}`);
    acciones.appendChild(boton(saliendo ? 'Registrando salida…' : 'Marcar que salió la ruta',
      'primario', () => marcarSalida(r), saliendo, `salida-${r.id}`));
  }
  if (r.abiertas > 0 && r.estado === 'EN_CAMINO') {
    const cerrando = enCurso.has(`cierre-${r.id}`);
    acciones.appendChild(boton(cerrando ? 'Cerrando ruta…' : 'Marcar el resto como entregado',
      'cuidado', () => cerrarRuta(r), cerrando, `cierre-${r.id}`));
    acciones.appendChild(el('span',
      `Pasa las ${r.abiertas} paradas abiertas a Entregada y cierra la ruta.`, 'ayuda'));
  }
  if (acciones.firstChild) s.appendChild(acciones);
  if (r.estado === 'EN_CAMINO' || (r.estado === 'PROGRAMADA' && r.paradas.some(
    (p) => p.aviso_pendiente || p.aviso === 'ENVIADO'))) s.appendChild(dibujarAvisos(r));
  const t = el('table');
  const encabezado = el('tr', null, 'cabecera');
  COLUMNAS.forEach((h) => encabezado.appendChild(el('th', h)));
  t.appendChild(encabezado);
  const visibles = r.paradas.filter((p) => grupoElegido === 'TODOS' || p.grupo === grupoElegido);
  visibles.forEach((p) => {
    t.appendChild(fila([
      [p.orden], [p.hora || '—'], [p.cliente || '—'], celdaTipo(p), [p.localidad || '—'],
      celdaEstado(p), [p.pago], celdaAviso(p), celdaLink(p), celdaKommo(p),
    ]));
  });
  const envoltura = el('div', null, 'tabla');
  envoltura.appendChild(t);
  s.appendChild(envoltura);
  if (!visibles.length) {
    s.appendChild(el('p', 'Ninguna parada de esta ruta está en el grupo elegido.', 'vacio'));
  }
  return s;
}
function dibujarResumen(d) {
  const caja = $('resumen-dia');
  const r = d.resumen_dia;
  const indicadores = [
    ['Pedidos', r.total],
    ['Entregados', r.entregados],
    ['En camino', r.en_camino],
    ['Llegando', r.llegando],
    ['No entregados', r.no_entregados],
    ['Programados', r.programados],
    ['Avisos pendientes', r.avisos_pendientes],
    ['P/C sincronizados', r.kommo_sincronizados + '/' + r.kommo_total, 'Pedidos verificados'],
    ['Cobros pendientes', r.cobros_pendientes, 'Entregados en efectivo sin confirmar'],
  ];
  caja.replaceChildren(...indicadores.map(([etiqueta, valor, detalle]) => {
    const item = el('div', null, 'indicador-dia');
    item.append(el('span', etiqueta), el('strong', String(valor)));
    if (detalle) item.appendChild(el('small', detalle));
    return item;
  }));
  caja.hidden = false;
}
function dibujar(d) {
  if (!d) return;
  ultimosDatos = d;
  $('estado').textContent = `${d.fecha_texto} · actualizado ${d.actualizado}`;
  const cartel = $('aviso-fecha');
  cartel.hidden = d.es_hoy;
  if (!d.es_hoy) {
    cartel.textContent = `Estás viendo el ${d.fecha_texto}, que no es hoy. Antes de marcar una ` +
      'salida o cerrar una ruta, revisá que sea el día correcto.';
  }
  const tipo = $('aviso-tipo');
  tipo.hidden = !d.sin_clasificar;
  $('aviso-tipo-texto').textContent = d.aviso_sin_clasificar || '';
  d.rutas.forEach((r) => {
    // Si el link se anuló o se cambió desde otra pestaña, no se sigue mostrando el viejo.
    const visible = linksVisibles.get(r.id);
    if (visible && (!r.link.activo || visible.creado !== r.link.creado)) linksVisibles.delete(r.id);
  });
  // Si nada cambió, no se redibuja: así la recarga automática no hace perder un clic ni el foco.
  const firma = JSON.stringify([
    d.fecha, d.rutas, d.resumen_dia, grupoElegido, [...enCurso].sort(), [...linksEnCurso].sort(),
    [...linksVisibles], [...mensajesLink],
  ]);
  if (d.fecha === $('fecha').value && (firma !== ultimaFirma || $('resumen-dia').hidden)) {
    dibujarResumen(d);
  }
  if (firma === ultimaFirma) return;
  ultimaFirma = firma;
  const activo = document.activeElement;
  const foco = activo && activo.dataset ? activo.dataset.clave : null;
  const caja = $('rutas');
  caja.replaceChildren();
  if (!d.rutas.length) {
    caja.appendChild(el('p', `No hay rutas para el ${d.fecha_texto}.`, 'vacio'));
  }
  d.rutas.forEach((r) => caja.appendChild(dibujarRuta(r)));
  if (foco) {
    const nuevo = [...document.querySelectorAll('button[data-clave]')]
      .find((b) => b.dataset.clave === foco);
    if (nuevo && !nuevo.disabled) nuevo.focus();
  }
}
async function cargar() {
  const carga = ++ultimaCarga;
  const fecha = $('fecha').value;
  if (ultimosDatos?.fecha !== fecha) $('resumen-dia').hidden = true;
  if (!fecha) return;
  try {
    const r = await fetch('/api/panel/tablero?fecha=' + encodeURIComponent(fecha),
      { headers: { Accept: 'application/json' }, cache: 'no-store' });
    if (r.status === 401) { location.href = '/login'; return; }
    if (!r.ok) throw new Error(String(r.status));
    const datos = await r.json();
    if (carga !== ultimaCarga) return;
    avisarCambios(cambiosDelTablero(fotoAnterior, datos));
    fotoAnterior = datos;
    ultimaBuena = datos.actualizado;
    dibujar(datos);
    $('aviso-error').hidden = true;
  } catch (e) {
    if (carga !== ultimaCarga) return;
    $('aviso-error-texto').textContent = ultimaBuena
      ? `No se pudo actualizar el tablero. Lo que ves es de las ${ultimaBuena} y puede estar ` +
        'desactualizado: no te guíes por esto para marcar nada.'
      : 'No se pudo cargar el tablero. Revisá la conexión y tocá Reintentar.';
    $('aviso-error').hidden = false;
    if (!ultimosDatos) {
      $('rutas').replaceChildren(el('p', 'Todavía no hay datos para mostrar.', 'vacio'));
    }
  }
}
// Avisos de cambios con la pestaña abierta: cada recarga se compara con la anterior de la misma
// fecha. Varios cambios juntos dan UN solo sonido y UNA sola notificación. Si se está mirando
// el tablero no se avisa (lo que uno mismo marca también aparece en la recarga siguiente).
const AVISOS_CLAVE = 'tablero-avisos';
const TITULO_BASE = document.title;
let fotoAnterior = null;
let cambiosSinVer = 0;
function cambiosDelTablero(antes, ahora) {
  if (!antes || !ahora || antes.fecha !== ahora.fecha) return [];
  const rutasAntes = new Map(antes.rutas.map((r) => [r.id, r]));
  const paradasAntes = new Map();
  antes.rutas.forEach((r) => r.paradas.forEach((p) => paradasAntes.set(p.id, p)));
  const cambios = [];
  ahora.rutas.forEach((r) => {
    const ra = rutasAntes.get(r.id);
    if (!ra) { cambios.push(`Ruta nueva: ${r.repartidor}`); return; }
    if (ra.estado !== r.estado) cambios.push(`Ruta ${r.repartidor}: ${r.estado_texto}`);
    r.paradas.forEach((p) => {
      const pa = paradasAntes.get(p.id);
      if (!pa) cambios.push(`${p.cliente}: parada nueva`);
      else if (pa.estado !== p.estado) cambios.push(`${p.cliente}: ${p.estado_texto}`);
    });
  });
  return cambios;
}
function textoNotificacion(cambios) {
  const titulo = cambios.length === 1 ? 'Tablero: 1 cambio' : `Tablero: ${cambios.length} cambios`;
  const resto = cambios.length > 4 ? [`y ${cambios.length - 4} más`] : [];
  return { titulo, cuerpo: cambios.slice(0, 4).concat(resto).join('\\n') };
}
// Sonido tipo WhatsApp Web: dos tonos cortos armados en el navegador (sin archivo de audio).
// El navegador solo deja sonar después de un toque en la página: por eso el botón, y al recargar
// el primer toque en cualquier parte lo vuelve a habilitar.
let audio = null;
function avisosActivos() { return localStorage.getItem(AVISOS_CLAVE) === 'si'; }
function prepararAudio() {
  const Contexto = window.AudioContext || window.webkitAudioContext;
  if (!Contexto) return null;
  if (!audio) audio = new Contexto();
  if (audio.state === 'suspended') audio.resume().catch(() => {});
  return audio;
}
function sonar() {
  const ctx = prepararAudio();
  if (!ctx || ctx.state !== 'running') return;
  [[880, 0], [1320, 0.16]].forEach(([frecuencia, desde]) => {
    const tono = ctx.createOscillator();
    const volumen = ctx.createGain();
    const t = ctx.currentTime + desde;
    tono.type = 'sine';
    tono.frequency.value = frecuencia;
    volumen.gain.setValueAtTime(0.0001, t);
    volumen.gain.exponentialRampToValueAtTime(0.25, t + 0.02);
    volumen.gain.exponentialRampToValueAtTime(0.0001, t + 0.14);
    tono.connect(volumen).connect(ctx.destination);
    tono.start(t);
    tono.stop(t + 0.15);
  });
}
function pintarBotonAvisos() {
  const activos = avisosActivos();
  $('avisos').textContent = activos
    ? 'Sonido activado (tocá para apagar)' : 'Activar sonido de avisos';
  $('avisos').setAttribute('aria-pressed', String(activos));
}
async function alternarAvisos() {
  if (avisosActivos()) {
    localStorage.removeItem(AVISOS_CLAVE);
    pintarBotonAvisos();
    return;
  }
  if (!prepararAudio()) {
    mostrarMensaje('error', 'Este navegador no puede reproducir el sonido de avisos.');
    return;
  }
  localStorage.setItem(AVISOS_CLAVE, 'si');
  pintarBotonAvisos();
  sonar();  // de prueba: así se sabe que el volumen está bien
  mostrarMensaje('ok', 'Listo: con esta pestaña abierta (aunque estés en otra pestaña o ' +
    'minimizada) suena cuando cambia una parada o una ruta.');
  // Además, si el navegador lo permite, un cartelito de Windows con el detalle. Es opcional:
  // si se lo bloquea, el sonido y el contador en la pestaña siguen andando.
  if ('Notification' in window && Notification.permission === 'default') {
    try { await Notification.requestPermission(); } catch (e) { /* sin cartelito */ }
  }
}
function avisarCambios(cambios) {
  if (!cambios.length || (!document.hidden && document.hasFocus())) return;
  cambiosSinVer += cambios.length;
  document.title = `(${cambiosSinVer}) ${TITULO_BASE}`;
  if (!avisosActivos()) return;
  sonar();
  if (!('Notification' in window) || Notification.permission !== 'granted') return;
  const { titulo, cuerpo } = textoNotificacion(cambios);
  const n = new Notification(titulo, {
    body: cuerpo, tag: 'tablero-cambios', renotify: true, silent: true,
  });
  n.onclick = () => { window.focus(); n.close(); };
}
function cambiosVistos() {
  if (document.hidden) return;
  cambiosSinVer = 0;
  document.title = TITULO_BASE;
}
document.addEventListener('visibilitychange', cambiosVistos);
window.addEventListener('focus', cambiosVistos);
$('avisos').addEventListener('click', alternarAvisos);
// Al recargar la página, el primer toque o tecla vuelve a habilitar el sonido.
['pointerdown', 'keydown'].forEach((tipo) => document.addEventListener(tipo, () => {
  if (avisosActivos()) prepararAudio();
}));
pintarBotonAvisos();
const inicial = new URLSearchParams(location.search).get('fecha');
$('fecha').value = /^\\d{4}-\\d{2}-\\d{2}$/.test(inicial || '') ? inicial : hoy;
$('fecha').addEventListener('change', cargar);
$('hoy').addEventListener('click', () => { $('fecha').value = hoy; cargar(); });
$('actualizar').addEventListener('click', cargar);
$('reintentar').addEventListener('click', cargar);
$('grupo').addEventListener('change', () => {
  grupoElegido = $('grupo').value;
  dibujar(ultimosDatos);
});
$('ver-sin-clasificar').addEventListener('click', () => {
  grupoElegido = 'SIN_CLASIFICAR';
  $('grupo').value = grupoElegido;
  dibujar(ultimosDatos);
});
$('mensaje-cerrar').addEventListener('click', limpiarMensaje);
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
        panel=True,
    )
    # La fecha de hoy (Argentina) la fija el servidor: no depende del reloj de la PC.
    respuesta.body = respuesta.body.replace(
        b"<body>", f'<body data-hoy="{escape(a_art(ahora).date().isoformat())}">'.encode(), 1
    )
    respuesta.headers["content-length"] = str(len(respuesta.body))
    return respuesta
