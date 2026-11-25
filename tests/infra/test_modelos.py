"""Forma del modelo (sin base de datos): tablas, unicidades, purgables y zona horaria."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint, event
from sqlalchemy.dialects import postgresql

from seguimiento.dominio.entidades import CAMPOS_PURGABLES, Cobro, EstadoParada, TipoLink
from seguimiento.infra import modelos
from seguimiento.infra.db import Base
from seguimiento.infra.modelos import (
    Evento,
    FechaHoraUTC,
    Importacion,
    LinkAcceso,
    Parada,
    Pedido,
    Ruta,
    Usuario,
)


def tabla(nombre: str):
    return Base.metadata.tables[nombre]


def uniques(nombre: str) -> set[frozenset[str]]:
    return {
        frozenset(c.name for c in u.columns)
        for u in tabla(nombre).constraints
        if isinstance(u, UniqueConstraint)
    } | {frozenset(c.name for c in i.columns) for i in tabla(nombre).indexes if i.unique}


def test_estan_las_tablas_del_srs_16_y_la_de_sesiones() -> None:
    assert set(Base.metadata.tables) == {
        "usuario",
        "importacion",
        "ruta",
        "pedido",
        "parada",
        "evento",
        "link_acceso",
        "sesion_panel",  # HU-01, no está en el SRS §16
    }


def test_pedido_es_unico_por_comprobante_rn_07() -> None:
    assert frozenset({"comprobante"}) in uniques("pedido")


def test_ruta_es_unica_por_fecha_y_repartidor_normalizado_rn_07() -> None:
    assert frozenset({"fecha", "repartidor_normalizado"}) in uniques("ruta")


def test_el_repartidor_se_normaliza_al_asignarlo() -> None:
    ruta = Ruta(repartidor="  SÉRGIO  ")
    assert ruta.repartidor == "SÉRGIO"
    assert ruta.repartidor_normalizado == "sergio"


def test_una_parada_por_pedido_y_orden_unico_dentro_de_la_ruta() -> None:
    assert frozenset({"ruta_id", "orden"}) in uniques("parada")
    assert frozenset({"ruta_id", "pedido_id"}) in uniques("parada")


def test_usuario_es_unico_sin_distinguir_mayusculas() -> None:
    nombres = [i.name for i in tabla("usuario").indexes if i.unique]
    assert any("username" in (n or "") for n in nombres)


def test_los_campos_personales_estan_marcados_purgables_rnf_22() -> None:
    marcados: dict[str, set[str]] = {}
    for nombre, t in Base.metadata.tables.items():
        for col in t.columns:
            if col.info.get("purgable"):
                marcados.setdefault(nombre, set()).add(col.name)
    assert {k: frozenset(v) for k, v in marcados.items()} == dict(CAMPOS_PURGABLES)


def test_los_campos_purgables_aceptan_null_para_poder_purgarse() -> None:
    for nombre, campos in CAMPOS_PURGABLES.items():
        for campo in campos:
            assert tabla(nombre).c[campo].nullable, f"{nombre}.{campo}"


def test_evento_no_tiene_campos_personales() -> None:
    assert not [c for c in tabla("evento").columns if c.info.get("purgable")]


def test_todas_las_fechas_hora_son_utc_con_zona_rn_19() -> None:
    for t in Base.metadata.tables.values():
        for col in t.columns:
            if col.type.python_type is datetime:
                assert isinstance(col.type, FechaHoraUTC), f"{t.name}.{col.name}"


def test_fecha_hora_utc_rechaza_fechas_sin_zona() -> None:
    tipo = FechaHoraUTC()
    with pytest.raises(ValueError, match="zona horaria"):
        tipo.process_bind_param(datetime(2026, 11, 19, 9, 0), postgresql.dialect())


def test_fecha_hora_utc_guarda_en_utc_y_devuelve_utc() -> None:
    tipo = FechaHoraUTC()
    art = timezone(timedelta(hours=-3))
    guardado = tipo.process_bind_param(
        datetime(2026, 11, 19, 9, 0, tzinfo=art), postgresql.dialect()
    )
    assert guardado == datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
    leido = tipo.process_result_value(
        datetime(2026, 11, 19, 12, 0, tzinfo=art), postgresql.dialect()
    )
    assert leido is not None and leido.utcoffset() == timedelta(0)
    assert tipo.process_bind_param(None, postgresql.dialect()) is None
    assert tipo.process_result_value(None, postgresql.dialect()) is None


def test_evento_tiene_restriccion_de_motivo_para_no_entregada() -> None:
    checks = [c for c in tabla("evento").constraints if isinstance(c, CheckConstraint)]
    assert any("motivo" in str(c.sqltext) for c in checks)


def test_el_orm_prohibe_modificar_o_borrar_un_evento() -> None:
    evento = Evento(parada_id=1, estado_nuevo=EstadoParada.PROGRAMADA, origen="IMPORTACION")
    with pytest.raises(RuntimeError, match="inmutable"):
        modelos.rechazar_cambio_de_evento(None, None, evento)
    for nombre in ("before_update", "before_delete"):
        assert event.contains(Evento, nombre, modelos.rechazar_cambio_de_evento)


def test_enums_de_las_columnas_usan_los_valores_del_dominio() -> None:
    assert list(tabla("parada").c.estado.type.enums) == [e.value for e in EstadoParada]
    assert list(tabla("parada").c.cobro.type.enums) == [e.value for e in Cobro]
    assert list(tabla("link_acceso").c.tipo.type.enums) == [e.value for e in TipoLink]


def test_se_exportan_los_siete_modelos() -> None:
    assert {Usuario, Importacion, Ruta, Pedido, Parada, Evento, LinkAcceso}
