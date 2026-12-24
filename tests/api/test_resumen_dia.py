import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from seguimiento.api.tablero import _PAGINA, _resumen_dia
from seguimiento.dominio.entidades import Cobro, EstadoParada, EstadoRuta, FormaPago
from seguimiento.dominio.tablero import EstadoAviso
from seguimiento.dominio.tipo_cliente import TipoCliente
from seguimiento.infra.modelos import Parada
from seguimiento.infra.servicio_estado_kommo import EstadoKommo, estado_kommo
from seguimiento.infra.servicio_tablero import ParadaDelDia, RutaDelDia

DIA = date(2026, 12, 23)


def parada(n, estado, tipo, kommo="PENDIENTE", pago=FormaPago.ABONADO, cobro=Cobro.NO_APLICA):
    return ParadaDelDia(
        n,
        n,
        None,
        "Cliente ficticio",
        None,
        estado,
        pago,
        cobro,
        EstadoAviso.PENDIENTE,
        False,
        EstadoKommo(kommo),
        tipo_cliente=tipo,
    )


def test_resumen_excluye_quitadas_y_respeta_reglas_de_avisos_y_cobro():
    e, t = EstadoParada, TipoCliente
    ruta = RutaDelDia(
        1,
        "Prueba",
        None,
        None,
        EstadoRuta.EN_CAMINO,
        False,
        [
            parada(1, e.ENTREGADA, t.PARTICULAR, "VERIFICADO", FormaPago.EFECTIVO, Cobro.NO),
            parada(
                2,
                e.ENTREGADA,
                t.CONSUMIDOR_FINAL,
                "RESINCRONIZAR",
                FormaPago.EFECTIVO,
                Cobro.SIN_DATO,
            ),
            parada(3, e.ENTREGADA, t.MAYORISTA, "VERIFICADO", FormaPago.EFECTIVO, Cobro.SI),
            parada(4, e.EN_CAMINO, t.REVENDEDOR, pago=FormaPago.EFECTIVO, cobro=Cobro.SIN_DATO),
            parada(5, e.LLEGANDO, None),
            parada(6, e.NO_ENTREGADA, t.PARTICULAR),
            parada(7, e.QUITADA, t.PARTICULAR, "VERIFICADO"),
        ],
    )
    otra = RutaDelDia(
        2,
        "Otra",
        None,
        None,
        EstadoRuta.PROGRAMADA,
        False,
        [
            parada(8, e.PROGRAMADA, t.CONSUMIDOR_FINAL),
        ],
    )
    assert _resumen_dia([ruta, otra], DIA, DIA) == {
        "total": 7,
        "entregados": 3,
        "en_camino": 1,
        "llegando": 1,
        "no_entregados": 1,
        "programados": 1,
        "avisos_pendientes": 3,
        "kommo_sincronizados": 1,
        "kommo_total": 4,
        "cobros_pendientes": 2,
    }
    assert _resumen_dia([ruta, otra], DIA, date(2026, 12, 24))["avisos_pendientes"] == 2
    assert all(v == 0 for v in _resumen_dia([], DIA, DIA).values())


def test_kommo_clasificacion_tiene_prioridad_sobre_historial():
    p = Parada(tipo_cliente=TipoCliente.MAYORISTA)
    assert estado_kommo(p, None, None, None).estado == "NO_APLICA"
    p.tipo_cliente = TipoCliente.REVENDEDOR
    assert estado_kommo(p, None, None, None).estado == "NO_APLICA"
    p.tipo_cliente = None
    assert estado_kommo(p, None, None, None).estado == "SIN_CLASIFICAR"


@pytest.mark.skipif(shutil.which("node") is None, reason="falta Node")
def test_resumen_sigue_la_fecha_y_las_recargas_del_tablero(tmp_path: Path):
    inicio = _PAGINA.index("function dibujarResumen(")
    fin = _PAGINA.index("// Avisos de cambios con la pestaña abierta", inicio)
    script = (
        """
const assert = require('node:assert/strict');
function el(tag, texto) {
  return {tag, texto, children: [], append(...nodos) { this.children.push(...nodos); },
    appendChild(nodo) { this.children.push(nodo); },
    replaceChildren(...nodos) { this.children = nodos; }};
}
const controles = Object.fromEntries(
  ['resumen-dia', 'fecha', 'rutas', 'aviso-error', 'aviso-error-texto',
   'estado', 'sin-clasificar', 'aviso-sin-clasificar'].map(id => [id, el('div')])
);
const $ = id => controles[id] ?? el('div');
const document = {activeElement: null};
let ultimosDatos, ultimaFirma, ultimaBuena, fotoAnterior;
let ultimaCarga = 0;
const grupoElegido = 'TODOS';
const enCurso = new Set(), linksEnCurso = new Set();
const linksVisibles = new Map(), mensajesLink = new Map();
const avisarCambios = () => {};
const cambiosDelTablero = () => [];
const peticiones = [];
const fetch = url => new Promise(resolve => peticiones.push({url, resolve}));
"""
        + _PAGINA[inicio:fin]
        + """
const r = {total: 4, entregados: 1, en_camino: 1, llegando: 1, no_entregados: 0,
  programados: 1, avisos_pendientes: 3, kommo_sincronizados: 1,
  kommo_total: 2, cobros_pendientes: 1};
const fecha = $('fecha');
const caja = $('resumen-dia');
const dia = '2026-12-23', otroDia = '2026-12-24';
const ceros = Object.fromEntries(Object.keys(r).map(k => [k, 0]));
function valores() { return caja.children.map(c => c.children[1].texto); }
function responder(fecha, resumen_dia) {
  const {url, resolve} = peticiones.shift();
  assert.equal(url, '/api/panel/tablero?fecha=' + fecha);
  resolve({ok: true, json: async () => ({fecha, resumen_dia, rutas: [], actualizado: '10:30'})});
}
async function probar() {
  fecha.value = dia;
  const inicial = cargar();
  responder(dia, r);
  await inicial;
  assert.equal(caja.hidden, false);
  assert.deepEqual(valores(), ['4','1','1','1','0','1','3','1/2','1']);

  const recarga = cargar();
  responder(dia, {...r, entregados: 2, en_camino: 0, cobros_pendientes: 0});
  await recarga;
  assert.deepEqual(valores(), ['4','2','0','1','0','1','3','1/2','0']);

  const vieja = cargar();
  fecha.value = otroDia;
  const cambio = cargar();
  assert.equal(caja.hidden, true);
  responder(dia, r);
  await vieja;
  assert.equal(caja.hidden, true);
  responder(otroDia, ceros);
  await cambio;
  assert.equal(caja.hidden, false);
  assert.deepEqual(valores(), ['0','0','0','0','0','0','0','0/0','0']);
}
probar().catch(error => { console.error(error); process.exitCode = 1; });
"""
    )
    archivo = tmp_path / "resumen.js"
    archivo.write_text(script, encoding="utf8")
    subprocess.run(["node", str(archivo)], check=True, timeout=10)
