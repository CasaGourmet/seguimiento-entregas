"""Importar la hoja de ruta (HU-02; SRS CU-02, RF-05..RF-07).

Dos pasos sin guardar el archivo (RNF-23): la vista previa lo lee y muestra lo que encontró;
al confirmar, el panel vuelve a mandar el mismo archivo y se lo lee de nuevo antes de guardar.
Todo cuelga de `/api/panel` detrás de la sesión (RF-01), y la subida exige el token CSRF.
"""

from datetime import datetime, time
from html import escape
from pathlib import PureWindowsPath
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy.exc import IntegrityError

from seguimiento.api.acceso import (
    RelojDep,
    SesionDep,
    TokenDep,
    _pagina,
    _sesion_de,
    exigir_sesion_api,
)
from seguimiento.dominio.entidades import FormaPago
from seguimiento.dominio.hoja_ruta import (
    Advertencia,
    ErrorImportacion,
    Lectura,
    RutaLeida,
    leer_hoja_de_ruta,
)
from seguimiento.dominio.reimportacion import PlanReimportacion
from seguimiento.dominio.tiempo import a_art
from seguimiento.dominio.tipo_cliente import GrupoAviso, grupo_de
from seguimiento.infra.lector_excel import TAMANO_MAXIMO, ArchivoInvalido, leer_solapas
from seguimiento.infra.modelos import Usuario
from seguimiento.infra.servicio_importacion import (
    importar_con_resumen,
    planes_de_reimportacion,
    revisar_contra_la_base,
)

router = APIRouter(prefix="/api/panel/importaciones", tags=["importacion"])
pagina = APIRouter(tags=["importacion"])

UsuarioDep = Annotated[Usuario, Depends(exigir_sesion_api)]
ArchivoDep = Annotated[UploadFile, File(description="La hoja de ruta, en formato .xlsx")]
ReemplazarDep = Annotated[
    bool, Form(description="Confirma reemplazar una ruta que ya salió (CU-03 paso 3)")
]
MENSAJE_RUTA_SALIDA = "Esta ruta ya salió. ¿Reemplazarla?"

_CAMPOS = {
    "orden": "orden",
    "hora": "hora",
    "direccion": "dirección",
    "telefono": "teléfono",
    "comentario": "comentario",
    "cliente": "cliente",
    "localidad": "localidad",
    "forma_pago": "forma de pago",
    "tipo_cliente": "tipo de cliente",
}

_FORMA_PAGO = {
    FormaPago.EFECTIVO: "Efectivo",
    FormaPago.TRANSFERENCIA: "Transferencia",
    FormaPago.ABONADO: "Abonado",
    FormaPago.SIN_DATO: "Sin dato",
}


def _hora(valor: time | None) -> str | None:
    return None if valor is None else f"{valor:%H:%M}"


def _reimportacion_a_json(plan: PlanReimportacion | None) -> dict[str, Any] | None:
    """El resumen de CU-03: qué cambia en una ruta que ya existe (None si la ruta es nueva)."""
    if plan is None:
        return None

    def corto(orden: int, cliente: str | None) -> dict[str, Any]:
        return {"orden": orden, "cliente": cliente}

    return {
        "ya_salio": plan.ya_salio,
        "mensaje_ya_salio": MENSAJE_RUTA_SALIDA if plan.ya_salio else None,
        "hay_cambios": plan.hay_cambios,
        "nuevas": [corto(p.orden, p.cliente) for p in plan.nuevas],
        "reaparecen": [corto(h.orden, h.cliente) for _, h in plan.reaparecen],
        "quitadas": [corto(g.orden, g.cliente) for g in plan.quitadas],
        "cerradas_ausentes": [
            {**corto(g.orden, g.cliente), "estado": g.estado.value} for g in plan.cerradas_ausentes
        ],
        "con_cambios": [
            {**corto(c.hoja.orden, c.hoja.cliente), "campos": [_CAMPOS[x] for x in c.campos]}
            for c in plan.con_cambios
        ],
        "sin_cambios": len(plan.sin_cambios),
    }


def _avisos_a_json(ruta: RutaLeida) -> dict[str, Any]:
    """Cuántas paradas se avisan solas (P, C) y cuántas a mano (M, R, sin clasificar)."""
    grupos = [grupo_de(p.tipo_cliente) for p in ruta.paradas]
    return {
        "automaticos": grupos.count(GrupoAviso.AUTOMATICO),
        "manuales": grupos.count(GrupoAviso.MANUAL),
        "sin_clasificar": sum(1 for p in ruta.paradas if p.tipo_cliente is None),
        "sin_columna_tipo": ruta.sin_columna_tipo,
    }


def _ruta_a_json(
    ruta: RutaLeida, extra: list[Advertencia], plan: PlanReimportacion | None = None
) -> dict[str, Any]:
    advertencias = [*ruta.advertencias, *extra]
    return {
        "reimportacion": _reimportacion_a_json(plan),
        "solapa": ruta.solapa,
        "fecha": ruta.fecha.isoformat(),
        "fecha_texto": f"{ruta.fecha:%d/%m/%Y}",
        "repartidor": ruta.repartidor,
        "salida": _hora(ruta.hora_salida),
        "lugar_salida": ruta.lugar_salida,
        "entregas_declaradas": ruta.entregas_declaradas,
        "cantidad_paradas": len(ruta.paradas),
        "advertencias": [{"fila": a.fila, "motivo": a.motivo} for a in advertencias],
        "avisos": _avisos_a_json(ruta),
        "paradas": [
            {
                "fila": p.fila,
                "orden": p.orden,
                "hora": _hora(p.hora),
                "cliente": p.cliente,
                "localidad": p.localidad,
                "forma_pago": _FORMA_PAGO[p.forma_pago],
                "tipo": p.tipo_cliente.value if p.tipo_cliente else "?",
                "telefono": "válido" if p.telefono else "sin teléfono",
            }
            for p in ruta.paradas
        ],
    }


def _cuerpo(
    lectura: Lectura,
    errores_extra: list[ErrorImportacion],
    advertencias_extra: dict[str, list[Advertencia]],
    planes: dict[str, PlanReimportacion] | None = None,
) -> dict[str, Any]:
    planes = planes or {}
    errores = [*lectura.errores, *errores_extra]
    return {
        "puede_confirmar": not errores and bool(lectura.rutas),
        "ignoradas": list(lectura.ignoradas),
        "errores": [
            {"solapa": e.solapa, "fila": e.fila, "motivo": e.motivo, "texto": e.texto}
            for e in errores
        ],
        "rutas": [
            _ruta_a_json(r, advertencias_extra.get(r.solapa, []), planes.get(r.solapa))
            for r in lectura.rutas
        ],
    }


async def _leer(archivo: UploadFile, ahora: datetime) -> Lectura:
    contenido = await archivo.read(TAMANO_MAXIMO + 1)
    try:
        # El día de Argentina sirve para deducir el año de una fecha "dd/mm" (RN-04).
        return leer_hoja_de_ruta(leer_solapas(contenido), hoy=a_art(ahora).date())
    except ArchivoInvalido as error:
        return Lectura(errores=(ErrorImportacion(None, None, str(error)),))


@router.post("/vista-previa")
async def vista_previa(archivo: ArchivoDep, sesion: SesionDep, ahora: RelojDep) -> dict[str, Any]:
    """Lee el archivo y muestra lo que encontró, sin guardar nada (CU-02 paso 3)."""
    lectura = await _leer(archivo, ahora)
    errores, advertencias = revisar_contra_la_base(sesion, lectura)
    return _cuerpo(lectura, errores, advertencias, planes_de_reimportacion(sesion, lectura))


@router.post("", status_code=status.HTTP_201_CREATED)
async def confirmar(
    archivo: ArchivoDep,
    sesion: SesionDep,
    usuario: UsuarioDep,
    ahora: RelojDep,
    reemplazar_ruta_que_salio: ReemplazarDep = False,
) -> Response:
    """Importa todo o nada (RF-06). Con un solo error responde 422 y no se crea nada.

    Si la ruta ya existe se reimporta conservando estados e historial (CU-03). Si esa ruta ya
    salió y hay cambios, hace falta una confirmación adicional (409 hasta que llegue).
    """
    lectura = await _leer(archivo, ahora)
    errores, advertencias = revisar_contra_la_base(sesion, lectura)
    if errores or not lectura.importable:
        return JSONResponse(
            _cuerpo(lectura, errores, advertencias), status.HTTP_422_UNPROCESSABLE_ENTITY
        )
    planes = planes_de_reimportacion(sesion, lectura)
    if not reemplazar_ruta_que_salio and any(p.ya_salio and p.hay_cambios for p in planes.values()):
        cuerpo = _cuerpo(lectura, errores, advertencias, planes)
        cuerpo["requiere_confirmacion"] = True
        cuerpo["detail"] = MENSAJE_RUTA_SALIDA
        return JSONResponse(cuerpo, status.HTTP_409_CONFLICT)
    nombre = PureWindowsPath(archivo.filename or "").name[:255] or None
    try:
        resultados = importar_con_resumen(sesion, lectura, usuario.id, nombre, ahora)
        sesion.commit()
    except IntegrityError:
        # Otra persona importó la misma ruta justo antes (lo cubre la restricción de la base).
        sesion.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Otra importación creó esa ruta primero: probá de nuevo"
        ) from None
    except Exception:
        sesion.rollback()
        raise
    return JSONResponse(
        {
            "rutas": [
                {
                    "id": r.ruta.id,
                    "fecha": r.ruta.fecha.isoformat(),
                    "repartidor": r.ruta.repartidor,
                    "paradas": len(r.ruta.paradas),
                    "reimportada": r.reimportacion is not None,
                    **_conteos(r.reimportacion),
                }
                for r in resultados
            ]
        },
        status.HTTP_201_CREATED,
    )


def _conteos(plan: PlanReimportacion | None) -> dict[str, int]:
    if plan is None:
        return {}
    return {
        "nuevas": len(plan.nuevas),
        "reaparecen": len(plan.reaparecen),
        "quitadas": len(plan.quitadas),
        "con_cambios": len(plan.con_cambios),
        "sin_cambios": len(plan.sin_cambios),
        "cerradas_ausentes": len(plan.cerradas_ausentes),
    }


_PAGINA = """<h1>Importar hoja de ruta</h1>
<p>Elegí el Excel (.xlsx) de la ruta. Primero se muestra una vista previa y recién después se
guarda; el archivo no se conserva. Si la ruta ya estaba cargada, se vuelve a importar sin perder
los estados ya registrados.</p>
<input id="archivo" type="file" accept=".xlsx" aria-label="Archivo .xlsx">
<button id="ver" type="button">Ver vista previa</button>
<div id="resultado" aria-live="polite"></div>
<button id="confirmar" type="button" hidden>Confirmar importación</button>
<style>
body{max-width:64rem}
table{border-collapse:collapse;width:100%;font-size:.9rem;margin:.5rem 0}
th,td{border:1px solid #ccc;padding:.25rem .4rem;text-align:left}
.error{color:#b00020}.aviso{color:#8a5a00}.ok{color:#1b6e2f}
section{margin:1rem 0;padding:.5rem;border:1px solid #ddd}
</style>
<script>
const csrf = document.querySelector('meta[name="csrf-token"]').content;
const $ = (id) => document.getElementById(id);
function el(tag, texto, clase) {
  const e = document.createElement(tag);
  if (texto !== undefined) e.textContent = texto;
  if (clase) e.className = clase;
  return e;
}
function lista(items, clase) {
  const ul = el('ul');
  items.forEach((t) => ul.appendChild(el('li', t, clase)));
  return ul;
}
function titulo(g) { return `Parada ${g.orden}` + (g.cliente ? ` · ${g.cliente}` : ''); }
function resumenReimportacion(x) {
  const caja = el('div');
  caja.appendChild(el('h3', 'Esta ruta ya estaba cargada: se reimporta sin perder los estados'));
  if (x.ya_salio) caja.appendChild(el('p', 'Esta ruta ya salió.', 'error'));
  if (!x.hay_cambios) {
    caja.appendChild(el('p', `Sin cambios: las ${x.sin_cambios} paradas siguen igual.`, 'ok'));
    return caja;
  }
  const bloque = (texto, items, clase) => {
    if (!items.length) return;
    caja.appendChild(el('p', `${texto} (${items.length}):`, clase));
    caja.appendChild(lista(items, clase));
  };
  bloque('Paradas nuevas', x.nuevas.map(titulo), 'ok');
  bloque('Vuelven a aparecer', x.reaparecen.map(titulo), 'ok');
  bloque('Se quitan de la ruta', x.quitadas.map(titulo), 'aviso');
  bloque('Con cambios',
    x.con_cambios.map((c) => `${titulo(c)}: cambió ${c.campos.join(', ')}`), 'aviso');
  bloque('Ya no están en la hoja pero se mantienen, porque ya se entregaron o fallaron',
    x.cerradas_ausentes.map((c) => `${titulo(c)} (${c.estado})`), 'aviso');
  caja.appendChild(el('p', `Sin cambios: ${x.sin_cambios} paradas.`));
  return caja;
}
let preguntarSalida = false;
function dibujar(datos) {
  preguntarSalida = datos.rutas.some((r) => r.reimportacion && r.reimportacion.ya_salio
    && r.reimportacion.hay_cambios);
  $('confirmar').textContent = preguntarSalida
    ? 'Reemplazar la ruta que ya salió' : 'Confirmar importación';
  const caja = $('resultado');
  caja.replaceChildren();
  if (datos.errores.length) {
    caja.appendChild(el('h2', 'No se puede importar: nada se guardó', 'error'));
    caja.appendChild(lista(datos.errores.map((e) => e.texto), 'error'));
  }
  if (datos.ignoradas && datos.ignoradas.length) {
    const nombres = datos.ignoradas.map((n) => `'${n}'`).join(', ');
    caja.appendChild(el('p', `Solapas ignoradas porque no son una ruta: ${nombres}`, 'aviso'));
  }
  datos.rutas.forEach((r) => {
    const s = el('section');
    s.appendChild(el('h2', `${r.solapa}: ${r.repartidor}, ${r.fecha_texto}`));
    const salida = (r.salida ? `Salida ${r.salida}` : 'Sin hora de salida')
      + (r.lugar_salida ? ` (${r.lugar_salida})` : '') + ` · ${r.cantidad_paradas} paradas`;
    s.appendChild(el('p', salida));
    if (r.advertencias.length) {
      s.appendChild(el('p', 'Advertencias (no impiden importar):', 'aviso'));
      const textos = r.advertencias.map((a) => (a.fila ? `Fila ${a.fila}: ` : '') + a.motivo);
      s.appendChild(lista(textos, 'aviso'));
    }
    const av = r.avisos;
    let resumenAvisos = `Avisos: ${av.automaticos} automáticos, ${av.manuales} a mano`
      + (av.sin_clasificar ? ` (${av.sin_clasificar} sin clasificar)` : '');
    if (av.sin_columna_tipo) resumenAvisos += '. La hoja no trae la columna Tipo.';
    s.appendChild(el('p', resumenAvisos, av.sin_clasificar ? 'aviso' : undefined));
    if (r.reimportacion) s.appendChild(resumenReimportacion(r.reimportacion));
    const t = el('table');
    const cab = el('tr');
    ['Orden', 'Hora', 'Tipo', 'Cliente', 'Localidad', 'Pago', 'Teléfono']
      .forEach((h) => cab.appendChild(el('th', h)));
    t.appendChild(cab);
    r.paradas.forEach((p) => {
      const f = el('tr');
      [p.orden, p.hora || '—', p.tipo, p.cliente, p.localidad || '—', p.forma_pago, p.telefono]
        .forEach((v) => f.appendChild(el('td', String(v))));
      t.appendChild(f);
    });
    s.appendChild(t);
    caja.appendChild(s);
  });
  $('confirmar').hidden = !datos.puede_confirmar;
}
async function enviar(url, extra) {
  const f = $('archivo').files[0];
  if (!f) {
    $('resultado').replaceChildren(el('p', 'Elegí un archivo primero.', 'error'));
    return null;
  }
  const cuerpo = new FormData();
  cuerpo.append('archivo', f);
  if (extra) Object.entries(extra).forEach(([k, v]) => cuerpo.append(k, v));
  return fetch(url, { method: 'POST', headers: { 'X-CSRF-Token': csrf }, body: cuerpo });
}
$('archivo').addEventListener('change', () => {
  $('confirmar').hidden = true;
  $('resultado').replaceChildren();
});
$('ver').addEventListener('click', async () => {
  const r = await enviar('/api/panel/importaciones/vista-previa');
  if (r) dibujar(await r.json());
});
$('confirmar').addEventListener('click', async () => {
  if (preguntarSalida && !window.confirm('Esta ruta ya salió. ¿Reemplazarla?')) return;
  $('confirmar').disabled = true;
  const r = await enviar('/api/panel/importaciones',
    preguntarSalida ? { reemplazar_ruta_que_salio: 'true' } : null);
  $('confirmar').disabled = false;
  if (!r) return;
  const datos = await r.json();
  if (r.status === 201) {
    $('confirmar').hidden = true;
    const caja = $('resultado');
    caja.replaceChildren(el('h2', 'Importación lista', 'ok'));
    const hechas = datos.rutas.map((x) => `${x.repartidor}, ${x.fecha}: ${x.paradas} paradas`
      + (x.reimportada ? ` (reimportada: ${x.nuevas} nuevas, ${x.quitadas} quitadas, `
        + `${x.con_cambios} con cambios)` : ''));
    caja.appendChild(lista(hechas, 'ok'));
  } else if (datos.errores) {
    dibujar(datos);
    if (datos.requiere_confirmacion) $('resultado').prepend(el('p', datos.detail, 'error'));
  } else {
    $('resultado').replaceChildren(el('p', datos.detail || 'No se pudo importar.', 'error'));
  }
});
</script>"""


@pagina.get("/importar")
def pantalla(sesion: SesionDep, ahora: RelojDep, token: TokenDep = None) -> Response:
    encontrada = _sesion_de(sesion, token, ahora)
    if encontrada is None:
        return RedirectResponse("/login", status.HTTP_303_SEE_OTHER)
    respuesta = _pagina(
        "Importar hoja de ruta - Casa Gourmet",
        _PAGINA,
        extra_head=f'<meta name="csrf-token" content="{escape(encontrada[1].csrf)}">',
        panel=True,
    )
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta
