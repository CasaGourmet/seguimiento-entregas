"""Tipo de cliente (columna "Tipo"): vista previa, importación y reimportación. Datos ficticios."""

import io
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from seguimiento.dominio.hoja_ruta import leer_hoja_de_ruta
from seguimiento.dominio.tipo_cliente import GrupoAviso, TipoCliente, grupo_de
from seguimiento.infra.lector_excel import leer_solapas
from seguimiento.infra.modelos import Parada
from seguimiento.infra.servicio_acceso import crear_usuario
from seguimiento.infra.servicio_importacion import importar
from tests.api.test_importacion import IMPORTAR, VISTA, XLSX, cliente, entrar  # noqa: F401

pytestmark = pytest.mark.integracion

AHORA = datetime(2026, 11, 19, 11, 0, tzinfo=UTC)
TITULO = "Ruta 19/11 - Sergio (salida 9:30 Depósito Ficticio 1) - 4 entregas"


def excel(tipos: list[str | None], con_columna: bool = True) -> bytes:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja["B1"] = "Entregas a clientes"
    hoja["B2"] = TITULO
    hoja.append([])
    cab = ["Orden", "Hora aprox.", "Fecha", "Razón social", "Dirección para entrega", "Teléfono"]
    cab += ["Comentario"]
    hoja.append(["Orden", "Tipo", *cab[1:]] if con_columna else cab)
    for n, tipo in enumerate(tipos, start=1):
        fila = [
            n,
            "9:40",
            "19/11/26",
            f"Cliente Ficticio {n}",
            f"Calle Inventada {n} - Martínez",
            f"110000000{n}",
            f"FB0010-{9100 + n:08d} - abona en efectivo",
        ]
        if con_columna:
            fila.insert(1, tipo)
        hoja.append(fila)
    buf = io.BytesIO()
    libro.save(buf)
    return buf.getvalue()


def lectura(datos: bytes):  # type: ignore[no-untyped-def]
    return leer_hoja_de_ruta(leer_solapas(datos))


def test_se_guarda_el_tipo_y_el_grupo_se_deriva(engine: Engine) -> None:
    with Session(engine) as s:
        uid = crear_usuario(s, "operadora", "clave-ficticia-1").id
        importar(s, lectura(excel(["P", "m", "C", None])), uid, "r.xlsx", AHORA)
        s.commit()
    with Session(engine) as s:
        paradas = s.scalars(select(Parada).order_by(Parada.orden)).all()
        tipos = [p.tipo_cliente for p in paradas]
        assert tipos == [
            TipoCliente.PARTICULAR,
            TipoCliente.MAYORISTA,
            TipoCliente.CONSUMIDOR_FINAL,
            None,
        ]
        assert [grupo_de(t) for t in tipos] == [
            GrupoAviso.AUTOMATICO,
            GrupoAviso.MANUAL,
            GrupoAviso.AUTOMATICO,
            GrupoAviso.MANUAL,
        ]


def test_reimportar_corrige_el_tipo_y_lo_informa(engine: Engine) -> None:
    with Session(engine) as s:
        uid = crear_usuario(s, "operadora", "clave-ficticia-1").id
        importar(s, lectura(excel(["P", "M", "C", None])), uid, "r.xlsx", AHORA)
        s.commit()
    with Session(engine) as s:
        resultado = importar(s, lectura(excel(["P", "R", "C", "C"])), uid, "r.xlsx", AHORA)
        s.commit()
        assert resultado
    with Session(engine) as s:
        tipos = [
            p.tipo_cliente.value if p.tipo_cliente else None
            for p in s.scalars(select(Parada).order_by(Parada.orden))
        ]
        assert tipos == ["P", "R", "C", "C"]


def test_vista_previa_cuenta_automaticos_manuales_y_sin_clasificar(
    cliente: TestClient,  # noqa: F811
) -> None:
    csrf = entrar(cliente)
    r = cliente.post(
        VISTA,
        files={"archivo": ("r.xlsx", excel(["P", "C", "M", None]), XLSX)},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200
    ruta = r.json()["rutas"][0]
    assert ruta["avisos"] == {
        "automaticos": 2,
        "manuales": 2,
        "sin_clasificar": 1,
        "sin_columna_tipo": False,
    }
    assert [p["tipo"] for p in ruta["paradas"]] == ["P", "C", "M", "?"]
    assert any("sin tipo de cliente" in a["motivo"] for a in ruta["advertencias"])


def test_hoja_sin_columna_tipo_se_importa_y_todo_queda_manual(
    cliente: TestClient,  # noqa: F811
) -> None:
    csrf = entrar(cliente)
    r = cliente.post(
        VISTA,
        files={"archivo": ("r.xlsx", excel([None, None], con_columna=False), XLSX)},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200
    avisos = r.json()["rutas"][0]["avisos"]
    assert avisos["automaticos"] == 0
    assert avisos["manuales"] == 2
    assert avisos["sin_columna_tipo"] is True
