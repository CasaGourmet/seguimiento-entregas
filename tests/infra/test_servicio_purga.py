"""TT-07: purga de datos personales contra Postgres real, con fechas simuladas.

Todo es ficticio y corre en una base de prueba que se crea y se borra sola.
"""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import (
    Cobro,
    EstadoParada,
    FormaPago,
    OrigenEvento,
    ResolucionPedido,
)
from seguimiento.infra.modelos import Evento, Parada, Pedido, Ruta
from seguimiento.infra.servicio_purga import purgar

pytestmark = pytest.mark.integracion

# 02:45 ART del 01/12/2026: el corte es el 02/10/2026 (60 días atrás se conserva).
AHORA = datetime(2026, 12, 1, 5, 45, tzinfo=UTC)
HOY = date(2026, 12, 1)
DATOS_EVENTO = {"cambios": ["direccion"]}  # nombres de campos, nunca valores (RN-18)


@pytest.fixture
def sesion(engine: Engine) -> Iterator[Session]:
    with Session(engine) as s:
        yield s


def _pedido(sesion: Session, n: int, **campos: object) -> Pedido:
    pedido = Pedido(
        comprobante=f"9{n:05d}",
        nombre=f"Cliente Ficticio {n}",
        telefono=f"11000000{n:02d}",
        **campos,
    )
    sesion.add(pedido)
    sesion.flush()
    return pedido


def _parada(
    sesion: Session, pedido: Pedido, dias: int, *, repartidor: str = "Reparto Uno"
) -> Parada:
    ruta = Ruta(fecha=HOY - timedelta(days=dias), repartidor=f"{repartidor} {dias}")
    sesion.add(ruta)
    sesion.flush()
    parada = Parada(
        ruta_id=ruta.id,
        pedido_id=pedido.id,
        orden=1,
        direccion="Calle Falsa 123",
        comentario="Timbre roto",
        nota_no_entrega="No atendió",
        localidad="Localidad Ficticia",
        forma_pago=FormaPago.EFECTIVO,
        cobro=Cobro.SI,
        estado=EstadoParada.ENTREGADA,
    )
    sesion.add(parada)
    sesion.flush()
    sesion.add(
        Evento(
            parada_id=parada.id,
            estado_anterior=EstadoParada.EN_CAMINO,
            estado_nuevo=EstadoParada.ENTREGADA,
            origen=OrigenEvento.PANEL,
            datos=DATOS_EVENTO,
        )
    )
    sesion.flush()
    return parada


def _con_datos(parada: Parada) -> bool:
    return None not in (parada.direccion, parada.comentario, parada.nota_no_entrega)


def _sin_datos(parada: Parada) -> bool:
    return (parada.direccion, parada.comentario, parada.nota_no_entrega) == (None, None, None)


@pytest.mark.parametrize(("dias", "se_purga"), [(59, False), (60, False), (61, True)])
def test_borde_59_60_61_dias_en_la_parada(sesion: Session, dias: int, se_purga: bool) -> None:
    parada = _parada(sesion, _pedido(sesion, 1), dias)
    sesion.commit()

    resultado = purgar(sesion, AHORA)
    sesion.commit()
    sesion.refresh(parada)

    assert resultado.paradas == (1 if se_purga else 0)
    assert _sin_datos(parada) if se_purga else _con_datos(parada)


def test_purga_los_datos_de_kommo_aunque_no_haya_direccion_o_notas(sesion: Session) -> None:
    parada = _parada(sesion, _pedido(sesion, 1), 61)
    parada.direccion = parada.comentario = parada.nota_no_entrega = None
    parada.kommo_lead_id = 123
    parada.kommo_identidad = "a" * 64
    parada.kommo_huella_verificada = "b" * 64
    parada.kommo_verificado_en = AHORA - timedelta(days=61)
    parada.kommo_no_sincronizado = True
    sesion.commit()

    assert purgar(sesion, AHORA).paradas == 1
    sesion.commit()
    sesion.refresh(parada)
    assert parada.kommo_lead_id is None
    assert parada.kommo_identidad is None
    assert parada.kommo_huella_verificada is None
    assert parada.kommo_verificado_en is None
    assert not parada.kommo_no_sincronizado


@pytest.mark.parametrize(("dias", "se_purga"), [(59, False), (60, False), (61, True)])
def test_borde_59_60_61_dias_en_nombre_y_telefono(
    sesion: Session, dias: int, se_purga: bool
) -> None:
    pedido = _pedido(sesion, 1)
    _parada(sesion, pedido, dias)
    sesion.commit()

    resultado = purgar(sesion, AHORA)
    sesion.commit()
    sesion.refresh(pedido)

    assert resultado.pedidos == (1 if se_purga else 0)
    assert (pedido.nombre is None, pedido.telefono is None) == (se_purga, se_purga)


def test_pedido_con_una_parada_nueva_conserva_nombre_y_telefono(sesion: Session) -> None:
    pedido = _pedido(sesion, 1)
    vieja = _parada(sesion, pedido, 70)
    nueva = _parada(sesion, pedido, 20)
    sesion.commit()

    resultado = purgar(sesion, AHORA)
    sesion.commit()
    for fila in (pedido, vieja, nueva):
        sesion.refresh(fila)

    assert _sin_datos(vieja)  # a la parada vieja se le borra lo suyo igual
    assert _con_datos(nueva)
    assert (pedido.nombre, pedido.telefono) == ("Cliente Ficticio 1", "1100000001")
    assert (resultado.paradas, resultado.pedidos) == (1, 0)


def test_cuando_la_parada_nueva_tambien_vence_se_borra_el_nombre(sesion: Session) -> None:
    pedido = _pedido(sesion, 1)
    _parada(sesion, pedido, 70)
    _parada(sesion, pedido, 20)
    sesion.commit()

    purgar(sesion, AHORA)
    sesion.commit()
    # 41 días después la parada de hace 20 días ya tiene 61.
    resultado = purgar(sesion, AHORA + timedelta(days=41))
    sesion.commit()
    sesion.refresh(pedido)

    assert resultado.pedidos == 1
    assert (pedido.nombre, pedido.telefono) == (None, None)


def test_se_conserva_todo_lo_que_no_es_personal(sesion: Session) -> None:
    pedido = _pedido(sesion, 1, resolucion=ResolucionPedido.DEVUELTO)
    parada = _parada(sesion, pedido, 90)
    ruta = sesion.get_one(Ruta, parada.ruta_id)
    antes = (
        pedido.comprobante,
        pedido.resolucion,
        parada.localidad,
        parada.forma_pago,
        parada.cobro,
        parada.estado,
        parada.orden,
        ruta.fecha,
        ruta.repartidor,
    )
    sesion.commit()

    purgar(sesion, AHORA)
    sesion.commit()
    for fila in (pedido, parada, ruta):
        sesion.refresh(fila)

    despues = (
        pedido.comprobante,
        pedido.resolucion,
        parada.localidad,
        parada.forma_pago,
        parada.cobro,
        parada.estado,
        parada.orden,
        ruta.fecha,
        ruta.repartidor,
    )
    assert despues == antes


def test_los_eventos_quedan_intactos(sesion: Session) -> None:
    parada = _parada(sesion, _pedido(sesion, 1), 90)
    sesion.commit()

    purgar(sesion, AHORA)
    sesion.commit()

    eventos = sesion.scalars(select(Evento).where(Evento.parada_id == parada.id)).all()
    assert len(eventos) == 1
    assert eventos[0].datos == DATOS_EVENTO
    assert eventos[0].estado_nuevo is EstadoParada.ENTREGADA


def test_correr_dos_veces_no_hace_nada_de_mas(sesion: Session) -> None:
    _parada(sesion, _pedido(sesion, 1), 90)
    sesion.commit()

    primera = purgar(sesion, AHORA)
    sesion.commit()
    segunda = purgar(sesion, AHORA)
    sesion.commit()

    assert (primera.paradas, primera.pedidos) == (1, 1)
    assert (segunda.paradas, segunda.pedidos) == (0, 0)


def test_si_un_dia_no_corrio_la_siguiente_se_pone_al_dia(sesion: Session) -> None:
    pedido = _pedido(sesion, 1)
    parada = _parada(sesion, pedido, 61)
    sesion.commit()

    purgar(sesion, AHORA + timedelta(days=5))  # corrida varios días después
    sesion.commit()
    sesion.refresh(parada)
    sesion.refresh(pedido)

    assert _sin_datos(parada)
    assert pedido.nombre is None


def test_simular_cuenta_pero_no_borra(sesion: Session) -> None:
    pedido = _pedido(sesion, 1)
    parada = _parada(sesion, pedido, 90)
    sesion.commit()

    resultado = purgar(sesion, AHORA, simular=True)
    sesion.rollback()
    sesion.refresh(parada)
    sesion.refresh(pedido)

    assert (resultado.paradas, resultado.pedidos, resultado.simulada) == (1, 1, True)
    assert _con_datos(parada)
    assert pedido.nombre == "Cliente Ficticio 1"


def test_el_dia_se_cuenta_en_hora_argentina(sesion: Session) -> None:
    parada = _parada(sesion, _pedido(sesion, 1), 61)
    sesion.commit()

    # La ruta es del 01/10 (61 días antes del 01/12). A las 01:00 UTC del 01/12 en Argentina
    # son las 22:00 del 30/11: el corte es el 01/10 y la ruta tiene 60 días, así que se conserva.
    purgar(sesion, datetime(2026, 12, 1, 1, 0, tzinfo=UTC))
    sesion.commit()
    sesion.refresh(parada)
    assert _con_datos(parada)


def test_pedido_sin_paradas_se_purga_por_su_fecha_de_alta(sesion: Session) -> None:
    viejo = _pedido(sesion, 1)
    nuevo = _pedido(sesion, 2)
    sesion.execute(
        text("UPDATE pedido SET creado_en = :f WHERE id = :i"),
        {"f": AHORA - timedelta(days=70), "i": viejo.id},
    )
    sesion.commit()

    resultado = purgar(sesion, AHORA)
    sesion.commit()
    sesion.refresh(viejo)
    sesion.refresh(nuevo)

    assert resultado.pedidos == 1
    assert viejo.nombre is None
    assert nuevo.nombre == "Cliente Ficticio 2"


def test_no_borra_filas_solo_datos(sesion: Session) -> None:
    _parada(sesion, _pedido(sesion, 1), 90)
    sesion.commit()
    antes = [
        sesion.scalar(select(func.count()).select_from(t)) for t in (Pedido, Parada, Ruta, Evento)
    ]

    purgar(sesion, AHORA)
    sesion.commit()

    despues = [
        sesion.scalar(select(func.count()).select_from(t)) for t in (Pedido, Parada, Ruta, Evento)
    ]
    assert despues == antes


def test_borde_de_la_fecha_de_alta_en_pedido_sin_paradas(sesion: Session) -> None:
    """Corte 02/10/2026 00:00 ART: dado de alta un segundo antes se purga; justo en el corte, no.

    Hay además un pedido con parada vieja, para que las subconsultas tengan filas y se vea que
    cada pedido se evalúa por sus propias paradas.
    """
    _parada(sesion, _pedido(sesion, 9), 90)
    antes = _pedido(sesion, 1)
    justo = _pedido(sesion, 2)
    corte = datetime(2026, 10, 2, 3, 0, tzinfo=UTC)  # 00:00 ART del 02/10
    for pedido, alta in ((antes, corte - timedelta(seconds=1)), (justo, corte)):
        sesion.execute(
            text("UPDATE pedido SET creado_en = :f WHERE id = :i"), {"f": alta, "i": pedido.id}
        )
    sesion.commit()

    resultado = purgar(sesion, AHORA)
    sesion.commit()
    sesion.refresh(antes)
    sesion.refresh(justo)

    assert resultado.pedidos == 2  # el de la parada vieja y el dado de alta antes del corte
    assert (antes.nombre, antes.telefono) == (None, None)
    assert (justo.nombre, justo.telefono) == ("Cliente Ficticio 2", "1100000002")
