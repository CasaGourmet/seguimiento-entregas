"""Reglas que tiene que hacer cumplir la base misma (Postgres real)."""

from datetime import UTC, date, datetime, time

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import (
    Cobro,
    EstadoParada,
    FormaPago,
    MotivoNoEntrega,
    OrigenEvento,
    TipoLink,
)
from seguimiento.infra.modelos import (
    Evento,
    Importacion,
    LinkAcceso,
    Parada,
    Pedido,
    Ruta,
    Usuario,
)

pytestmark = pytest.mark.integracion

AHORA = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)


def nueva_ruta(sesion: Session, repartidor: str = "Repartidor Uno", dia: int = 19) -> Ruta:
    ruta = Ruta(
        fecha=date(2026, 11, dia),
        repartidor=repartidor,
        hora_salida=time(9, 30),
        lugar_salida="Depósito",
    )
    sesion.add(ruta)
    sesion.flush()
    return ruta


def nuevo_pedido(sesion: Session, comprobante: str = "FA9999-00000001") -> Pedido:
    pedido = Pedido(comprobante=comprobante, nombre="Cliente Ficticio", telefono="1100000001")
    sesion.add(pedido)
    sesion.flush()
    return pedido


def nueva_parada(sesion: Session, ruta: Ruta, pedido: Pedido, orden: int = 1) -> Parada:
    parada = Parada(
        ruta_id=ruta.id,
        pedido_id=pedido.id,
        orden=orden,
        direccion="Calle Falsa 123 - Localidad Ficticia",
        localidad="Localidad Ficticia",
        comentario="FA9999-00000001 efectivo",
        forma_pago=FormaPago.EFECTIVO,
        cobro=Cobro.SIN_DATO,
    )
    sesion.add(parada)
    sesion.flush()
    return parada


def alta(sesion: Session, parada: Parada) -> Evento:
    evento = Evento(
        parada_id=parada.id,
        estado_anterior=None,
        estado_nuevo=EstadoParada.PROGRAMADA,
        origen=OrigenEvento.IMPORTACION,
        recibido_en=AHORA,
    )
    sesion.add(evento)
    sesion.flush()
    return evento


def test_el_pedido_es_unico_por_comprobante(engine) -> None:
    with Session(engine) as s:
        nuevo_pedido(s)
        with pytest.raises(IntegrityError):
            nuevo_pedido(s)


def test_la_ruta_es_unica_por_fecha_y_repartidor_normalizado(engine) -> None:
    with Session(engine) as s:
        nueva_ruta(s, "Sergio")
        with pytest.raises(IntegrityError):
            nueva_ruta(s, "  SÉRGIO ")


def test_mismo_repartidor_en_otro_dia_es_otra_ruta(engine) -> None:
    with Session(engine) as s:
        nueva_ruta(s, "Sergio", dia=19)
        nueva_ruta(s, "Sergio", dia=20)
        s.commit()


def test_el_orden_no_se_repite_y_no_es_negativo(engine) -> None:
    with Session(engine) as s:
        ruta = nueva_ruta(s)
        nueva_parada(s, ruta, nuevo_pedido(s), orden=1)
        with pytest.raises(IntegrityError):
            nueva_parada(s, ruta, nuevo_pedido(s, "FA9999-00000002"), orden=1)
    with Session(engine) as s:
        ruta = nueva_ruta(s)
        with pytest.raises(IntegrityError):
            nueva_parada(s, ruta, nuevo_pedido(s), orden=-1)
    with Session(engine) as s:
        ruta = nueva_ruta(s)
        nueva_parada(s, ruta, nuevo_pedido(s), orden=0)  # viaje previo (HU-02b)
        s.commit()


def test_un_pedido_tiene_varias_paradas_en_rutas_distintas(engine) -> None:
    with Session(engine) as s:
        pedido = nuevo_pedido(s)
        nueva_parada(s, nueva_ruta(s, dia=19), pedido)
        nueva_parada(s, nueva_ruta(s, dia=20), pedido)
        s.commit()
        assert len(pedido.paradas) == 2


def test_los_datos_personales_se_pueden_purgar(engine) -> None:
    with Session(engine) as s:
        pedido = nuevo_pedido(s)
        parada = nueva_parada(s, nueva_ruta(s), pedido)
        alta(s, parada)
        s.commit()
        pedido.nombre = pedido.telefono = None
        parada.direccion = parada.comentario = None
        s.commit()


def test_evento_acepta_altas_y_se_lee_en_orden(engine) -> None:
    with Session(engine) as s:
        parada = nueva_parada(s, nueva_ruta(s), nuevo_pedido(s))
        primero = alta(s, parada)
        segundo = Evento(
            parada_id=parada.id,
            estado_anterior=EstadoParada.PROGRAMADA,
            estado_nuevo=EstadoParada.EN_CAMINO,
            origen=OrigenEvento.PANEL,
            recibido_en=AHORA,
        )
        s.add(segundo)
        s.commit()
        assert [e.id for e in parada.eventos] == [primero.id, segundo.id]


def test_no_entregada_exige_motivo(engine) -> None:
    with Session(engine) as s:
        parada = nueva_parada(s, nueva_ruta(s), nuevo_pedido(s))
        s.add(
            Evento(
                parada_id=parada.id,
                estado_nuevo=EstadoParada.NO_ENTREGADA,
                origen=OrigenEvento.REPARTIDOR,
                recibido_en=AHORA,
            )
        )
        with pytest.raises(IntegrityError):
            s.flush()
    with Session(engine) as s:
        parada = nueva_parada(s, nueva_ruta(s), nuevo_pedido(s))
        s.add(
            Evento(
                parada_id=parada.id,
                estado_nuevo=EstadoParada.NO_ENTREGADA,
                motivo=MotivoNoEntrega.NO_HABIA_NADIE,
                origen=OrigenEvento.REPARTIDOR,
                recibido_en=AHORA,
            )
        )
        s.commit()


def test_evento_no_se_puede_modificar_con_sql(engine) -> None:
    with Session(engine) as s:
        evento = alta(s, nueva_parada(s, nueva_ruta(s), nuevo_pedido(s)))
        s.commit()
        eid = evento.id
    with Session(engine) as s, pytest.raises(DBAPIError, match="inmutable"):
        s.execute(text("UPDATE evento SET estado_nuevo = 'ENTREGADA' WHERE id = :i"), {"i": eid})
    with Session(engine) as s, pytest.raises(DBAPIError, match="inmutable"):
        s.execute(text("DELETE FROM evento WHERE id = :i"), {"i": eid})


def test_evento_no_se_puede_truncar_con_sql(engine) -> None:
    with Session(engine) as s:
        alta(s, nueva_parada(s, nueva_ruta(s), nuevo_pedido(s)))
        s.commit()

    with Session(engine) as s, pytest.raises(DBAPIError, match=r"inmutable.*TRUNCATE"):
        s.execute(text("TRUNCATE TABLE evento"))


def test_evento_no_se_puede_modificar_ni_borrar_con_el_orm(engine) -> None:
    with Session(engine) as s:
        evento = alta(s, nueva_parada(s, nueva_ruta(s), nuevo_pedido(s)))
        s.commit()
        evento.estado_nuevo = EstadoParada.ENTREGADA
        with pytest.raises(RuntimeError, match="inmutable"):
            s.flush()
        s.rollback()
        s.delete(evento)
        with pytest.raises(RuntimeError, match="inmutable"):
            s.flush()


def test_borrar_una_parada_con_eventos_esta_prohibido(engine) -> None:
    with Session(engine) as s:
        parada = nueva_parada(s, nueva_ruta(s), nuevo_pedido(s))
        alta(s, parada)
        s.commit()
        pid = parada.id
    with Session(engine) as s, pytest.raises(DBAPIError):
        s.execute(text("DELETE FROM parada WHERE id = :i"), {"i": pid})


def test_los_eventos_guardan_hora_del_celular_y_del_servidor_en_utc(engine) -> None:
    celular = datetime(2026, 11, 19, 12, 5, tzinfo=UTC)
    with Session(engine) as s:
        parada = nueva_parada(s, nueva_ruta(s), nuevo_pedido(s))
        s.add(
            Evento(
                parada_id=parada.id,
                estado_nuevo=EstadoParada.ENTREGADA,
                origen=OrigenEvento.REPARTIDOR,
                ocurrido_en=celular,
                recibido_en=AHORA,
            )
        )
        s.commit()
        leido = parada.eventos[0]
        assert leido.ocurrido_en == celular and leido.recibido_en == AHORA
        assert leido.ocurrido_en.tzinfo is not None


def test_el_link_exige_ruta_o_parada_segun_el_tipo(engine) -> None:
    with Session(engine) as s:
        ruta = nueva_ruta(s)
        parada = nueva_parada(s, ruta, nuevo_pedido(s))
        s.add(LinkAcceso(tipo=TipoLink.REPARTIDOR, token="a" * 22, ruta_id=ruta.id))
        s.add(LinkAcceso(tipo=TipoLink.SEGUIMIENTO, token="b" * 22, parada_id=parada.id))
        s.commit()
    for link in (
        LinkAcceso(tipo=TipoLink.REPARTIDOR, token="c" * 22),
        LinkAcceso(tipo=TipoLink.SEGUIMIENTO, token="d" * 22, ruta_id=1),
    ):
        with Session(engine) as s, pytest.raises(IntegrityError):
            s.add(link)
            s.flush()


def test_el_token_es_unico_y_tiene_al_menos_128_bits(engine) -> None:
    with Session(engine) as s:
        ruta = nueva_ruta(s)
        s.add(LinkAcceso(tipo=TipoLink.REPARTIDOR, token="a" * 22, ruta_id=ruta.id))
        s.commit()
        rid = ruta.id
    with Session(engine) as s, pytest.raises(IntegrityError):
        s.add(LinkAcceso(tipo=TipoLink.REPARTIDOR, token="a" * 22, ruta_id=rid))
        s.flush()
    with Session(engine) as s, pytest.raises(IntegrityError):
        s.add(LinkAcceso(tipo=TipoLink.REPARTIDOR, token="corto", ruta_id=rid))
        s.flush()


def test_usuario_unico_sin_distinguir_mayusculas(engine) -> None:
    with Session(engine) as s:
        s.add(Usuario(username="Alejo", password_hash="hash-ficticio"))
        s.commit()
    with Session(engine) as s, pytest.raises(IntegrityError):
        s.add(Usuario(username="ALEJO", password_hash="otro-hash"))
        s.flush()


def test_usuario_nuevo_esta_activo_y_sin_intentos(engine) -> None:
    with Session(engine) as s:
        u = Usuario(username="Fede", password_hash="hash-ficticio")
        s.add(u)
        s.commit()
        assert u.activo is True and u.intentos_fallidos == 0 and u.bloqueado_hasta is None


def test_importacion_registra_quien_y_cuando_sin_archivo(engine) -> None:
    with Session(engine) as s:
        u = Usuario(username="Alejo", password_hash="hash-ficticio")
        s.add(u)
        s.flush()
        imp = Importacion(usuario_id=u.id, nombre_archivo="ruta-ficticia.xlsx", realizada_en=AHORA)
        s.add(imp)
        s.commit()
        assert not hasattr(imp, "contenido")
        assert imp.realizada_en == AHORA
