"""HU-02: guardar la hoja de ruta, contra Postgres real."""

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import (
    Cobro,
    EstadoParada,
    EstadoRuta,
    FormaPago,
    OrigenEvento,
)
from seguimiento.dominio.hoja_ruta import Lectura, leer_hoja_de_ruta
from seguimiento.infra import servicio_importacion
from seguimiento.infra.lector_excel import leer_solapas
from seguimiento.infra.modelos import Evento, Importacion, Parada, Pedido, Ruta
from seguimiento.infra.servicio_acceso import crear_usuario
from seguimiento.infra.servicio_importacion import importar, revisar_contra_la_base

pytestmark = pytest.mark.integracion

FIXTURES = Path(__file__).parent.parent / "fixtures"
AHORA = datetime(2026, 11, 19, 11, 0, tzinfo=UTC)


def leer(nombre: str) -> Lectura:
    return leer_hoja_de_ruta(leer_solapas((FIXTURES / nombre).read_bytes()))


@pytest.fixture
def usuario_id(engine: Engine) -> int:
    with Session(engine) as s:
        id_ = crear_usuario(s, "operadora", "clave-ficticia-1").id
        s.commit()
    return id_


def cuentas(sesion: Session) -> dict[str, int]:
    return {
        tabla.__tablename__: sesion.scalar(select(func.count()).select_from(tabla)) or 0
        for tabla in (Importacion, Ruta, Pedido, Parada, Evento)
    }


def test_importa_el_fixture_del_19_11(engine: Engine, usuario_id: int) -> None:
    lectura = leer("valido_1_solapa_19-11.xlsx")
    with Session(engine) as s:
        assert revisar_contra_la_base(s, lectura) == ([], {})
        importar(s, lectura, usuario_id, "ruta.xlsx", AHORA)
        s.commit()
    with Session(engine) as s:
        assert cuentas(s) == {"importacion": 1, "ruta": 1, "pedido": 26, "parada": 26, "evento": 26}
        ruta = s.scalars(select(Ruta)).one()
        assert (ruta.fecha, ruta.repartidor, ruta.estado) == (
            date(2026, 11, 19),
            "Sergio",
            EstadoRuta.PROGRAMADA,
        )
        assert (ruta.hora_salida.isoformat(), ruta.entregas_declaradas) == ("09:30:00", 26)
        assert ruta.importacion_id is not None
        importacion = s.scalars(select(Importacion)).one()
        assert (importacion.usuario_id, importacion.nombre_archivo) == (usuario_id, "ruta.xlsx")
        paradas = s.scalars(select(Parada).order_by(Parada.orden)).all()
        assert [p.orden for p in paradas] == list(range(1, 27))
        assert {p.estado for p in paradas} == {EstadoParada.PROGRAMADA}
        primera = paradas[0]
        assert primera.pedido.comprobante == "NOP0999-00090001"
        assert primera.pedido.telefono == "1100000001"
        assert (primera.forma_pago, primera.cobro) == (FormaPago.EFECTIVO, Cobro.SIN_DATO)
        assert primera.localidad == "Martínez"
        assert primera.aviso_activo is True
        sin_telefono = paradas[7]  # parada 8
        assert sin_telefono.pedido.telefono is None
        assert sin_telefono.aviso_activo is False
        # Un evento por parada, con origen IMPORTACION (CU-02 paso 5).
        eventos = s.scalars(select(Evento)).all()
        assert {e.origen for e in eventos} == {OrigenEvento.IMPORTACION}
        assert {e.estado_nuevo for e in eventos} == {EstadoParada.PROGRAMADA}
        # Las que no son efectivo no tienen cobro (RN-13).
        assert {p.cobro for p in paradas if p.forma_pago is not FormaPago.EFECTIVO} == {
            Cobro.NO_APLICA
        }


def test_dos_solapas_crean_dos_rutas(engine: Engine, usuario_id: int) -> None:
    lectura = leer("valido_2_solapas_20-11.xlsx")
    with Session(engine) as s:
        importar(s, lectura, usuario_id, None, AHORA)
        s.commit()
        assert cuentas(s) == {"importacion": 1, "ruta": 2, "pedido": 10, "parada": 10, "evento": 10}


def test_no_importa_una_lectura_con_errores(engine: Engine, usuario_id: int) -> None:
    lectura = leer("invalido_fecha_distinta.xlsx")
    with Session(engine) as s, pytest.raises(ValueError, match="errores"):
        importar(s, lectura, usuario_id, None, AHORA)


def test_es_atomica_si_algo_falla_a_mitad_de_camino(
    engine: Engine, usuario_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = servicio_importacion.alta_parada
    llamadas = []

    def falla_en_la_tercera(*args, **kwargs):
        llamadas.append(1)
        if len(llamadas) == 3:
            raise RuntimeError("falló a propósito")
        return original(*args, **kwargs)

    monkeypatch.setattr(servicio_importacion, "alta_parada", falla_en_la_tercera)
    lectura = leer("valido_2_solapas_20-11.xlsx")
    with Session(engine) as s:
        with pytest.raises(RuntimeError):
            importar(s, lectura, usuario_id, None, AHORA)
        s.rollback()
    with Session(engine) as s:
        assert set(cuentas(s).values()) == {0}


def test_una_ruta_con_la_misma_fecha_y_repartidor_es_un_error(
    engine: Engine, usuario_id: int
) -> None:
    lectura = leer("valido_1_solapa_19-11.xlsx")
    with Session(engine) as s:
        importar(s, lectura, usuario_id, None, AHORA)
        s.commit()
        errores, _ = revisar_contra_la_base(s, lectura)
    assert [e.texto for e in errores] == [
        "Solapa 'Hoja 1': ya existe la ruta del 19/11 de Sergio: reimportarla todavía no está "
        "disponible (CU-03)"
    ]


def test_comprobante_en_otra_ruta_abierta_avisa_pero_no_bloquea(
    engine: Engine, usuario_id: int
) -> None:
    primera = leer("valido_1_solapa_19-11.xlsx")
    with Session(engine) as s:
        importar(s, primera, usuario_id, None, AHORA)
        s.commit()
    # Mismo contenido, otro día: la ruta del 20/11 repite los comprobantes de la del 19/11.
    otra_fecha = leer_hoja_de_ruta(leer_solapas(_con_otra_fecha()))
    with Session(engine) as s:
        errores, advertencias = revisar_contra_la_base(s, otra_fecha)
        assert errores == []
        avisos = advertencias["Hoja 1"]
        assert len(avisos) == 26
        assert avisos[0].motivo.endswith("ya está en otra ruta abierta (19/11 de Sergio)")
        importar(s, otra_fecha, usuario_id, None, AHORA)  # no bloquea
        s.commit()
        assert cuentas(s)["pedido"] == 26  # se reutilizan los pedidos (identidad = comprobante)
        assert cuentas(s)["parada"] == 52


def test_una_ruta_cerrada_no_genera_advertencia(engine: Engine, usuario_id: int) -> None:
    primera = leer("valido_1_solapa_19-11.xlsx")
    with Session(engine) as s:
        importar(s, primera, usuario_id, None, AHORA)
        s.scalars(select(Ruta)).one().estado = EstadoRuta.CERRADA
        s.commit()
    otra_fecha = leer_hoja_de_ruta(leer_solapas(_con_otra_fecha()))
    with Session(engine) as s:
        assert revisar_contra_la_base(s, otra_fecha) == ([], {})


def _con_otra_fecha() -> bytes:
    """El fixture del 19/11 pasado al 20/11 (título y fechas de las filas)."""
    from io import BytesIO

    from openpyxl import load_workbook

    libro = load_workbook(FIXTURES / "valido_1_solapa_19-11.xlsx")
    hoja = libro.active
    for fila in hoja.iter_rows():
        for celda in fila:
            if isinstance(celda.value, str):
                celda.value = celda.value.replace("19/11", "20/11")
    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()
