"""HU-05 / CU-03: reimportar una ruta que ya existe, contra Postgres real. Datos ficticios."""

from dataclasses import replace
from datetime import UTC, date, datetime, time
from pathlib import Path

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import (
    EstadoParada,
    EstadoRuta,
    OrigenEvento,
    ResolucionPedido,
)
from seguimiento.dominio.hoja_ruta import Lectura, ParadaLeida, leer_hoja_de_ruta
from seguimiento.infra.lector_excel import leer_solapas
from seguimiento.infra.modelos import Evento, Parada, Pedido, Ruta
from seguimiento.infra.servicio_acceso import crear_usuario
from seguimiento.infra.servicio_importacion import (
    importar,
    importar_con_resumen,
    planes_de_reimportacion,
)
from seguimiento.infra.servicio_recorrido import cambiar_estado, salir_ruta

pytestmark = pytest.mark.integracion

E = EstadoParada
FIXTURES = Path(__file__).parent.parent / "fixtures"
AHORA = datetime(2026, 11, 19, 11, 0, tzinfo=UTC)
MAS_TARDE = datetime(2026, 11, 19, 13, 0, tzinfo=UTC)


def leer() -> Lectura:
    return leer_hoja_de_ruta(leer_solapas((FIXTURES / "valido_1_solapa_19-11.xlsx").read_bytes()))


def con_paradas(lectura: Lectura, paradas: list[ParadaLeida]) -> Lectura:
    return replace(lectura, rutas=(replace(lectura.rutas[0], paradas=tuple(paradas)),))


def comprobantes(lectura: Lectura) -> list[str]:
    return [p.comprobante for p in lectura.rutas[0].paradas]


@pytest.fixture
def usuario_id(engine: Engine) -> int:
    with Session(engine) as s:
        id_ = crear_usuario(s, "operadora", "clave-ficticia-1").id
        s.commit()
    return id_


@pytest.fixture
def importada(engine: Engine, usuario_id: int) -> Lectura:
    lectura = leer()
    with Session(engine) as s:
        importar(s, lectura, usuario_id, None, AHORA)
        s.commit()
    return lectura


def reimportar(engine: Engine, usuario_id: int, lectura: Lectura, cuando: datetime = MAS_TARDE):
    with Session(engine) as s:
        resultados = importar_con_resumen(s, lectura, usuario_id, None, cuando)
        s.commit()
    return resultados


def parada_de(s: Session, comprobante: str) -> Parada:
    return s.scalars(select(Parada).join(Pedido).where(Pedido.comprobante == comprobante)).one()


def eventos_de(s: Session, parada: Parada) -> list[Evento]:
    return list(s.scalars(select(Evento).where(Evento.parada_id == parada.id).order_by(Evento.id)))


def total(s: Session, tabla: type) -> int:
    return s.scalar(select(func.count()).select_from(tabla)) or 0


def test_importar_dos_veces_el_mismo_archivo_no_cambia_nada(
    engine: Engine, usuario_id: int, importada: Lectura
) -> None:
    with Session(engine) as s:
        antes = [(p.id, p.orden, p.estado) for p in s.scalars(select(Parada).order_by(Parada.id))]
        eventos = total(s, Evento)
    (resultado,) = reimportar(engine, usuario_id, importada)
    assert resultado.reimportacion is not None and not resultado.reimportacion.hay_cambios
    with Session(engine) as s:
        despues = [(p.id, p.orden, p.estado) for p in s.scalars(select(Parada).order_by(Parada.id))]
        assert despues == antes
        assert total(s, Evento) == eventos
        assert total(s, Ruta) == 1 and total(s, Pedido) == 26


def test_parada_agregada_crea_una_sola_parada_nueva_programada(
    engine: Engine, usuario_id: int, importada: Lectura
) -> None:
    base = importada.rutas[0].paradas
    nueva = replace(
        base[0], fila=99, orden=27, comprobante="FA0001-00099999", cliente="Nueva Ficticia"
    )
    reimportar(engine, usuario_id, con_paradas(importada, [*base, nueva]))
    with Session(engine) as s:
        assert total(s, Parada) == 27
        parada = parada_de(s, "FA0001-00099999")
        assert (parada.estado, parada.orden) == (E.PROGRAMADA, 27)
        (alta,) = eventos_de(s, parada)
        assert (alta.estado_anterior, alta.estado_nuevo) == (None, E.PROGRAMADA)
        assert alta.origen is OrigenEvento.IMPORTACION


def test_parada_quitada_queda_quitada_y_no_se_borra(
    engine: Engine, usuario_id: int, importada: Lectura
) -> None:
    base = list(importada.rutas[0].paradas)
    quitada = base.pop(4)
    reimportar(engine, usuario_id, con_paradas(importada, base))
    with Session(engine) as s:
        assert total(s, Parada) == 26
        parada = parada_de(s, quitada.comprobante)
        assert parada.estado is E.QUITADA
        ultimo = eventos_de(s, parada)[-1]
        assert (ultimo.estado_anterior, ultimo.estado_nuevo) == (E.PROGRAMADA, E.QUITADA)
        assert ultimo.origen is OrigenEvento.IMPORTACION
        assert s.scalars(select(Ruta)).one().estado is EstadoRuta.PROGRAMADA


def test_conserva_estados_e_historial_y_no_quita_lo_ya_entregado(
    engine: Engine, usuario_id: int, importada: Lectura
) -> None:
    base = importada.rutas[0].paradas
    with Session(engine) as s:
        ruta = s.scalars(select(Ruta)).one()
        salir_ruta(s, ruta.id, OrigenEvento.PANEL, AHORA)
        primera = parada_de(s, base[0].comprobante)
        segunda = parada_de(s, base[1].comprobante)
        cambiar_estado(s, primera.id, E.ENTREGADA, OrigenEvento.PANEL, AHORA)
        cambiar_estado(s, segunda.id, E.ENTREGADA, OrigenEvento.PANEL, AHORA)
        s.commit()
        historial_antes = [e.id for e in eventos_de(s, primera)]
    # La hoja nueva ya no trae a la primera (entregada) y cambia la hora de la tercera.
    resto = list(base[1:])
    resto[1] = replace(resto[1], hora=time(18, 0))
    (resultado,) = reimportar(engine, usuario_id, con_paradas(importada, resto))
    plan = resultado.reimportacion
    assert plan is not None
    assert [g.comprobante for g in plan.cerradas_ausentes] == [base[0].comprobante]
    with Session(engine) as s:
        primera = parada_de(s, base[0].comprobante)
        assert primera.estado is E.ENTREGADA
        assert [e.id for e in eventos_de(s, primera)][: len(historial_antes)] == historial_antes
        tercera = parada_de(s, base[2].comprobante)
        assert tercera.hora_aprox == time(18, 0)
        assert tercera.estado in (E.EN_CAMINO, E.LLEGANDO)
        cambio = eventos_de(s, tercera)[-1]
        assert cambio.estado_anterior is cambio.estado_nuevo is tercera.estado
        assert cambio.origen is OrigenEvento.IMPORTACION
        assert cambio.datos == {"cambios": ["hora"]}


def test_en_una_ruta_que_salio_la_parada_nueva_queda_en_camino(
    engine: Engine, usuario_id: int, importada: Lectura
) -> None:
    with Session(engine) as s:
        salir_ruta(s, s.scalars(select(Ruta)).one().id, OrigenEvento.PANEL, AHORA)
        s.commit()
    base = importada.rutas[0].paradas
    nueva = replace(
        base[0], fila=99, orden=27, comprobante="FA0001-00099999", cliente="Nueva Ficticia"
    )
    (resultado,) = reimportar(engine, usuario_id, con_paradas(importada, [*base, nueva]))
    assert resultado.reimportacion is not None and resultado.reimportacion.ya_salio
    with Session(engine) as s:
        parada = parada_de(s, "FA0001-00099999")
        assert parada.estado is E.EN_CAMINO
        assert [e.estado_nuevo for e in eventos_de(s, parada)] == [E.PROGRAMADA, E.EN_CAMINO]


def test_quitar_la_que_esta_llegando_pasa_la_llegada_a_la_siguiente(
    engine: Engine, usuario_id: int, importada: Lectura
) -> None:
    base = list(importada.rutas[0].paradas)
    with Session(engine) as s:
        salir_ruta(s, s.scalars(select(Ruta)).one().id, OrigenEvento.PANEL, AHORA)
        s.commit()
        assert parada_de(s, base[0].comprobante).estado is E.LLEGANDO
    reimportar(engine, usuario_id, con_paradas(importada, base[1:]))
    with Session(engine) as s:
        assert parada_de(s, base[0].comprobante).estado is E.QUITADA
        assert parada_de(s, base[1].comprobante).estado is E.LLEGANDO
        llegando = s.scalars(select(Parada).where(Parada.estado == E.LLEGANDO)).all()
        assert len(llegando) == 1


def test_reordenar_intercambia_paradas_sin_chocar_y_mantiene_el_estado(
    engine: Engine, usuario_id: int, importada: Lectura
) -> None:
    base = list(importada.rutas[0].paradas)
    a, b = base[2], base[3]
    base[2] = replace(b, orden=a.orden)
    base[3] = replace(a, orden=b.orden)
    reimportar(engine, usuario_id, con_paradas(importada, base))
    with Session(engine) as s:
        assert parada_de(s, a.comprobante).orden == b.orden
        assert parada_de(s, b.comprobante).orden == a.orden
        cambio = eventos_de(s, parada_de(s, a.comprobante))[-1]
        assert cambio.datos == {"cambios": ["orden"]}
        assert parada_de(s, a.comprobante).estado is E.PROGRAMADA


def test_fila_nueva_puede_usar_el_orden_de_una_quitada(
    engine: Engine, usuario_id: int, importada: Lectura
) -> None:
    base = list(importada.rutas[0].paradas)
    quitada = base.pop(0)
    nueva = replace(quitada, comprobante="FA0001-00099999", cliente="Nueva Ficticia")
    reimportar(engine, usuario_id, con_paradas(importada, [nueva, *base]))
    with Session(engine) as s:
        assert parada_de(s, "FA0001-00099999").orden == quitada.orden
        vieja = parada_de(s, quitada.comprobante)
        assert vieja.estado is E.QUITADA and vieja.orden != quitada.orden


def test_la_quitada_que_vuelve_reaparece_con_su_historial(
    engine: Engine, usuario_id: int, importada: Lectura
) -> None:
    base = list(importada.rutas[0].paradas)
    quitada = base.pop(4)
    reimportar(engine, usuario_id, con_paradas(importada, base))
    with Session(engine) as s:
        id_antes = parada_de(s, quitada.comprobante).id
    reimportar(engine, usuario_id, importada)
    with Session(engine) as s:
        parada = parada_de(s, quitada.comprobante)
        assert parada.id == id_antes and total(s, Parada) == 26
        assert parada.estado is E.PROGRAMADA and parada.orden == quitada.orden
        assert [e.estado_nuevo for e in eventos_de(s, parada)] == [
            E.PROGRAMADA,
            E.QUITADA,
            E.PROGRAMADA,
        ]


def test_pedido_a_reprogramar_que_reaparece_cierra_la_resolucion_con_una_parada_nueva(
    engine: Engine, usuario_id: int, importada: Lectura
) -> None:
    comprobante = importada.rutas[0].paradas[0].comprobante
    with Session(engine) as s:
        pedido = s.scalars(select(Pedido).where(Pedido.comprobante == comprobante)).one()
        pedido.resolucion = ResolucionPedido.A_REPROGRAMAR
        s.commit()
        pedido_id = pedido.id
    otra_ruta = replace(importada.rutas[0], repartidor="Otro Ficticio", fecha=date(2026, 11, 20))
    reimportar(engine, usuario_id, replace(importada, rutas=(otra_ruta,)))
    with Session(engine) as s:
        pedido = s.get(Pedido, pedido_id)
        assert pedido is not None and pedido.resolucion is ResolucionPedido.NINGUNA
        assert len(pedido.paradas) == 2  # la anterior y la nueva, mismo pedido


def test_actualiza_los_datos_de_la_ruta_y_el_telefono_del_pedido(
    engine: Engine, usuario_id: int, importada: Lectura
) -> None:
    base = list(importada.rutas[0].paradas)
    base[0] = replace(base[0], telefono=None)
    ruta = replace(importada.rutas[0], paradas=tuple(base), hora_salida=time(10, 15))
    reimportar(engine, usuario_id, replace(importada, rutas=(ruta,)))
    with Session(engine) as s:
        assert s.scalars(select(Ruta)).one().hora_salida == time(10, 15)
        parada = parada_de(s, base[0].comprobante)
        assert parada.pedido.telefono is None and parada.aviso_activo is False


def test_el_plan_de_la_vista_previa_no_escribe(engine: Engine, importada: Lectura) -> None:
    base = list(importada.rutas[0].paradas)[1:]
    with Session(engine) as s:
        eventos = total(s, Evento)
        planes = planes_de_reimportacion(s, con_paradas(importada, base))
        assert len(planes["Hoja 1"].quitadas) == 1
        s.rollback()
        assert total(s, Evento) == eventos
