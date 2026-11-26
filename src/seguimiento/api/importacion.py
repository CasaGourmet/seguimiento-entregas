"""Importar la hoja de ruta (HU-02; SRS CU-02, RF-05..RF-07).

Dos pasos sin guardar el archivo (RNF-23): la vista previa lo lee y muestra lo que encontró;
al confirmar, el panel vuelve a mandar el mismo archivo y se lo lee de nuevo antes de guardar.
Todo cuelga de `/api/panel` detrás de la sesión (RF-01), y la subida exige el token CSRF.
"""

from datetime import time
from html import escape
from pathlib import PureWindowsPath
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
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
from seguimiento.infra.lector_excel import TAMANO_MAXIMO, ArchivoInvalido, leer_solapas
from seguimiento.infra.modelos import Usuario
from seguimiento.infra.servicio_importacion import importar, revisar_contra_la_base

router = APIRouter(prefix="/api/panel/importaciones", tags=["importacion"])
pagina = APIRouter(tags=["importacion"])

UsuarioDep = Annotated[Usuario, Depends(exigir_sesion_api)]
ArchivoDep = Annotated[UploadFile, File(description="La hoja de ruta, en formato .xlsx")]

_FORMA_PAGO = {
    FormaPago.EFECTIVO: "Efectivo",
    FormaPago.TRANSFERENCIA: "Transferencia",
    FormaPago.ABONADO: "Abonado",
    FormaPago.SIN_DATO: "Sin dato",
}


def _hora(valor: time | None) -> str | None:
    return None if valor is None else f"{valor:%H:%M}"


def _ruta_a_json(ruta: RutaLeida, extra: list[Advertencia]) -> dict[str, Any]:
    advertencias = [*ruta.advertencias, *extra]
    return {
        "solapa": ruta.solapa,
        "fecha": ruta.fecha.isoformat(),
        "fecha_texto": f"{ruta.fecha:%d/%m/%Y}",
        "repartidor": ruta.repartidor,
        "salida": _hora(ruta.hora_salida),
        "lugar_salida": ruta.lugar_salida,
        "entregas_declaradas": ruta.entregas_declaradas,
        "cantidad_paradas": len(ruta.paradas),
        "advertencias": [{"fila": a.fila, "motivo": a.motivo} for a in advertencias],
        "paradas": [
            {
                "fila": p.fila,
                "orden": p.orden,
                "hora": _hora(p.hora),
                "cliente": p.cliente,
                "localidad": p.localidad,
                "forma_pago": _FORMA_PAGO[p.forma_pago],
                "telefono": "válido" if p.telefono else "sin teléfono",
            }
            for p in ruta.paradas
        ],
    }


def _cuerpo(
    lectura: Lectura,
    errores_extra: list[ErrorImportacion],
    advertencias_extra: dict[str, list[Advertencia]],
) -> dict[str, Any]:
    errores = [*lectura.errores, *errores_extra]
    return {
        "puede_confirmar": not errores and bool(lectura.rutas),
        "ignoradas": list(lectura.ignoradas),
        "errores": [
            {"solapa": e.solapa, "fila": e.fila, "motivo": e.motivo, "texto": e.texto}
            for e in errores
        ],
        "rutas": [_ruta_a_json(r, advertencias_extra.get(r.solapa, [])) for r in lectura.rutas],
    }


async def _leer(archivo: UploadFile) -> Lectura:
    contenido = await archivo.read(TAMANO_MAXIMO + 1)
    try:
        return leer_hoja_de_ruta(leer_solapas(contenido))
    except ArchivoInvalido as error:
        return Lectura(errores=(ErrorImportacion(None, None, str(error)),))


@router.post("/vista-previa")
async def vista_previa(archivo: ArchivoDep, sesion: SesionDep) -> dict[str, Any]:
    """Lee el archivo y muestra lo que encontró, sin guardar nada (CU-02 paso 3)."""
    lectura = await _leer(archivo)
    errores, advertencias = revisar_contra_la_base(sesion, lectura)
    return _cuerpo(lectura, errores, advertencias)


@router.post("", status_code=status.HTTP_201_CREATED)
async def confirmar(
    archivo: ArchivoDep, sesion: SesionDep, usuario: UsuarioDep, ahora: RelojDep
) -> Response:
    """Importa todo o nada (RF-06). Con un solo error responde 422 y no se crea nada."""
    lectura = await _leer(archivo)
    errores, advertencias = revisar_contra_la_base(sesion, lectura)
    if errores or not lectura.importable:
        return JSONResponse(
            _cuerpo(lectura, errores, advertencias), status.HTTP_422_UNPROCESSABLE_ENTITY
        )
    nombre = PureWindowsPath(archivo.filename or "").name[:255] or None
    try:
        creadas = importar(sesion, lectura, usuario.id, nombre, ahora)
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
                    "id": r.id,
                    "fecha": r.fecha.isoformat(),
                    "repartidor": r.repartidor,
                    "paradas": len(r.paradas),
                }
                for r in creadas
            ]
        },
        status.HTTP_201_CREATED,
    )


_PAGINA = """<h1>Importar hoja de ruta</h1>
<p><a href="/">Volver al panel</a></p>
<p>Elegí el Excel (.xlsx) de la ruta. Primero se muestra una vista previa y recién después se
guarda; el archivo no se conserva.</p>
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
function dibujar(datos) {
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
    const t = el('table');
    const cab = el('tr');
    ['Orden', 'Hora', 'Cliente', 'Localidad', 'Pago', 'Teléfono']
      .forEach((h) => cab.appendChild(el('th', h)));
    t.appendChild(cab);
    r.paradas.forEach((p) => {
      const f = el('tr');
      [p.orden, p.hora || '—', p.cliente, p.localidad || '—', p.forma_pago, p.telefono]
        .forEach((v) => f.appendChild(el('td', String(v))));
      t.appendChild(f);
    });
    s.appendChild(t);
    caja.appendChild(s);
  });
  $('confirmar').hidden = !datos.puede_confirmar;
}
async function enviar(url) {
  const f = $('archivo').files[0];
  if (!f) {
    $('resultado').replaceChildren(el('p', 'Elegí un archivo primero.', 'error'));
    return null;
  }
  const cuerpo = new FormData();
  cuerpo.append('archivo', f);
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
  $('confirmar').disabled = true;
  const r = await enviar('/api/panel/importaciones');
  $('confirmar').disabled = false;
  if (!r) return;
  const datos = await r.json();
  if (r.status === 201) {
    $('confirmar').hidden = true;
    const caja = $('resultado');
    caja.replaceChildren(el('h2', 'Importación lista', 'ok'));
    const hechas = datos.rutas.map((x) => `${x.repartidor}, ${x.fecha}: ${x.paradas} paradas`);
    caja.appendChild(lista(hechas, 'ok'));
  } else if (datos.errores) {
    dibujar(datos);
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
    )
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta
