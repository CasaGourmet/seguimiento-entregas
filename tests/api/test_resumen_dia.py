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
def test_resumen_renderiza_nuevos_datos_y_ceros(tmp_path: Path):
    inicio = _PAGINA.index("function dibujarResumen(")
    fin = _PAGINA.index("function dibujar(d)", inicio)
    script = (
        """
const assert = require('node:assert/strict');
function el(tag, texto) {
  return {tag, texto, children: [], append(...nodos) { this.children.push(...nodos); },
    appendChild(nodo) { this.children.push(nodo); },
    replaceChildren(...nodos) { this.children = nodos; }};
}
const caja = el('div');
const $ = () => caja;
"""
        + _PAGINA[inicio:fin]
        + """
const r = {total: 4, entregados: 1, en_camino: 1, llegando: 1, no_entregados: 0,
  programados: 1, avisos_pendientes: 3, kommo_sincronizados: 1,
  kommo_total: 2, cobros_pendientes: 1};
function valores() { return caja.children.map(c => c.children[1].texto); }
dibujarResumen({resumen_dia: r});
assert.equal(caja.hidden, false);
assert.deepEqual(valores(), ['4','1','1','1','0','1','3','1/2','1']);
dibujarResumen({resumen_dia: Object.fromEntries(Object.keys(r).map(k => [k, 0]))});
assert.deepEqual(valores(), ['0','0','0','0','0','0','0','0/0','0']);
"""
    )
    archivo = tmp_path / "resumen.js"
    archivo.write_text(script, encoding="utf8")
    subprocess.run(["node", str(archivo)], check=True, capture_output=True)
