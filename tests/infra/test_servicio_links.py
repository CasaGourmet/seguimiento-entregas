"""HU-06: crear, regenerar y validar el link del repartidor contra Postgres real."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from seguimiento.dominio.entidades import TipoLink
from seguimiento.infra.modelos import LinkAcceso, Ruta
from seguimiento.infra.servicio_links import (
    LinkYaExiste,
    RutaYaPaso,
    buscar_ruta_por_token,
    crear_link_repartidor,
)

pytestmark = pytest.mark.integracion

AHORA = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)  # 12:00 ART del día de la ruta


@pytest.fixture
def sesion(engine: Engine) -> Iterator[Session]:
    with Session(engine) as s:
        yield s


@pytest.fixture
def ruta_id(sesion: Session) -> int:
    ruta = Ruta(fecha=date(2026, 11, 24), repartidor="Repartidor Uno")
    sesion.add(ruta)
    sesion.commit()
    return ruta.id


def test_crea_un_link_de_repartidor_con_vencimiento_de_la_ruta(
    sesion: Session, ruta_id: int
) -> None:
    creado = crear_link_repartidor(sesion, ruta_id, AHORA)
    sesion.commit()
    link = sesion.get(LinkAcceso, creado.link.id)
    assert link is not None
    assert (link.tipo, link.ruta_id, link.parada_id) == (TipoLink.REPARTIDOR, ruta_id, None)
    assert link.vence_en == datetime(2026, 11, 25, 2, 59, 59, tzinfo=UTC)
    assert link.revocado_en is None
    assert len(link.token) >= 22
    assert creado.reemplazo is False


def test_si_ya_hay_un_link_vigente_pide_confirmar_y_no_crea_otro(
    sesion: Session, ruta_id: int
) -> None:
    crear_link_repartidor(sesion, ruta_id, AHORA)
    sesion.commit()
    with pytest.raises(LinkYaExiste):
        crear_link_repartidor(sesion, ruta_id, AHORA + timedelta(minutes=1))
    sesion.rollback()
    assert len(sesion.scalars(select(LinkAcceso)).all()) == 1


def test_regenerar_revoca_el_anterior_al_instante(sesion: Session, ruta_id: int) -> None:
    viejo = crear_link_repartidor(sesion, ruta_id, AHORA).link
    sesion.commit()
    token_viejo = viejo.token
    otro_momento = AHORA + timedelta(minutes=10)

    nuevo = crear_link_repartidor(sesion, ruta_id, otro_momento, reemplazar=True)
    sesion.commit()

    assert nuevo.reemplazo is True
    assert nuevo.link.token != token_viejo
    assert viejo.revocado_en == otro_momento
    assert buscar_ruta_por_token(sesion, token_viejo, otro_momento) is None
    ruta = buscar_ruta_por_token(sesion, nuevo.link.token, otro_momento)
    assert ruta is not None
    assert ruta.id == ruta_id


def test_un_link_vencido_no_cuenta_como_existente(sesion: Session, ruta_id: int) -> None:
    # Ruta del 24/11 con link ya vencido: no se puede crear uno nuevo, la ruta ya pasó.
    pasado = datetime(2026, 11, 25, 3, 0, 0, tzinfo=UTC)
    with pytest.raises(RutaYaPaso):
        crear_link_repartidor(sesion, ruta_id, pasado)


def test_ruta_inexistente(sesion: Session) -> None:
    with pytest.raises(LookupError):
        crear_link_repartidor(sesion, 9999, AHORA)


def test_token_inexistente_vencido_y_revocado_dan_lo_mismo(sesion: Session, ruta_id: int) -> None:
    link = crear_link_repartidor(sesion, ruta_id, AHORA).link
    sesion.commit()
    token = link.token
    assert buscar_ruta_por_token(sesion, token, AHORA) is not None
    # Vencido (un segundo después de las 23:59:59 ART), inexistente y revocado: todos None.
    assert buscar_ruta_por_token(sesion, token, datetime(2026, 11, 25, 3, 0, 0, tzinfo=UTC)) is None
    assert buscar_ruta_por_token(sesion, "no-existe-" + "x" * 20, AHORA) is None
    link.revocado_en = AHORA
    sesion.commit()
    assert buscar_ruta_por_token(sesion, token, AHORA) is None


def test_el_link_del_repartidor_del_dia_anterior_ya_no_esta_disponible(
    sesion: Session, ruta_id: int
) -> None:
    """TT-07 / RF-35: vence a las 23:59:59 ART de la ruta; un segundo después, "no disponible"."""
    token = crear_link_repartidor(sesion, ruta_id, AHORA).link.token
    sesion.commit()

    ultimo_segundo = datetime(2026, 11, 25, 2, 59, 59, tzinfo=UTC)  # 23:59:59 ART del 24/11
    assert buscar_ruta_por_token(sesion, token, ultimo_segundo) is not None
    assert buscar_ruta_por_token(sesion, token, ultimo_segundo + timedelta(seconds=1)) is None
    # La corrida de la purga (02:45 ART del día siguiente) ya lo encuentra vencido.
    assert buscar_ruta_por_token(sesion, token, datetime(2026, 11, 25, 5, 45, tzinfo=UTC)) is None
