"""HU-05 / CU-03: reimportar la hoja por la API del panel, con sesión y Postgres reales."""

from collections.abc import Iterator
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from seguimiento.api.main import app
from seguimiento.dominio.entidades import EstadoParada, OrigenEvento
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import Evento, Parada, Ruta
from seguimiento.infra.servicio_acceso import crear_usuario
from seguimiento.infra.servicio_recorrido import salir_ruta
from tests.api.test_importacion import IMPORTAR, VISTA, XLSX, entrar

pytestmark = pytest.mark.integracion

FIXTURE = Path(__file__).parent.parent / "fixtures" / "valido_1_solapa_19-11.xlsx"
CLAVE = "clave-ficticia-1"


@pytest.fixture
def cliente(engine: Engine) -> Iterator[TestClient]:
    def sesion() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    with Session(engine) as s:
        crear_usuario(s, "maria", CLAVE)
        s.commit()
    app.dependency_overrides[get_session] = sesion
    yield TestClient(app, base_url="https://testserver", follow_redirects=False)
    app.dependency_overrides.clear()


def hoja(quitar_fila: int | None = None, hora_fila: int | None = None) -> dict:
    """El fixture del 19/11, sin una fila o con otra hora en una (filas del Excel)."""
    libro = load_workbook(FIXTURE)
    ws = libro.active
    assert ws is not None
    if hora_fila is not None:
        ws.cell(row=hora_fila, column=2).value = "18:30"
    if quitar_fila is not None:
        ws.delete_rows(quitar_fila)
    salida = BytesIO()
    libro.save(salida)
    return {"archivo": ("ruta.xlsx", salida.getvalue(), XLSX)}


def subir(cliente: TestClient, csrf: str, archivo: dict, url: str = IMPORTAR, **datos: str):
    return cliente.post(url, files=archivo, data=datos, headers={"X-CSRF-Token": csrf})


@pytest.fixture
def csrf(cliente: TestClient) -> str:
    token = entrar(cliente)
    assert subir(cliente, token, hoja()).status_code == 201
    return token


def hacer_salir(engine: Engine) -> None:
    with Session(engine) as s:
        salir_ruta(s, s.scalars(select(Ruta)).one().id, OrigenEvento.PANEL, datetime.now(UTC))
        s.commit()


def test_la_vista_previa_de_una_ruta_nueva_no_trae_resumen(cliente: TestClient) -> None:
    token = entrar(cliente)
    (ruta,) = subir(cliente, token, hoja(), VISTA).json()["rutas"]
    assert ruta["reimportacion"] is None


def test_la_vista_previa_resume_nuevas_quitadas_y_cambios(
    cliente: TestClient, csrf: str, engine: Engine
) -> None:
    antes = subir(cliente, csrf, hoja(), VISTA).json()["rutas"][0]["reimportacion"]
    assert antes["hay_cambios"] is False and antes["sin_cambios"] == 26

    # Se quita la fila de la parada 5 (fila 9 del Excel) y se cambia la hora de la 2 (fila 6).
    cuerpo = subir(cliente, csrf, hoja(quitar_fila=9, hora_fila=6), VISTA).json()
    assert cuerpo["puede_confirmar"] is True
    resumen = cuerpo["rutas"][0]["reimportacion"]
    assert resumen["hay_cambios"] is True and resumen["ya_salio"] is False
    assert [q["orden"] for q in resumen["quitadas"]] == [5]
    assert resumen["con_cambios"][0]["campos"] == ["hora"]
    assert resumen["con_cambios"][0]["orden"] == 2
    assert resumen["nuevas"] == []
    with Session(engine) as s:  # la vista previa no guarda nada
        assert {p.estado for p in s.scalars(select(Parada))} == {EstadoParada.PROGRAMADA}


def test_confirmar_aplica_los_cambios_y_cuenta_el_resumen(
    cliente: TestClient, csrf: str, engine: Engine
) -> None:
    r = subir(cliente, csrf, hoja(quitar_fila=9))
    assert r.status_code == 201
    (ruta,) = r.json()["rutas"]
    assert ruta["reimportada"] is True and ruta["quitadas"] == 1
    with Session(engine) as s:
        quitadas = s.scalars(select(Parada).where(Parada.estado == EstadoParada.QUITADA)).all()
        assert [p.orden for p in quitadas] != [] and len(quitadas) == 1
        eventos = s.scalars(select(Evento).where(Evento.parada_id == quitadas[0].id)).all()
        assert eventos[-1].origen is OrigenEvento.IMPORTACION


def test_ruta_que_ya_salio_pide_confirmacion_adicional(
    cliente: TestClient, csrf: str, engine: Engine
) -> None:
    hacer_salir(engine)
    r = subir(cliente, csrf, hoja(quitar_fila=9))
    assert r.status_code == 409
    assert r.json()["requiere_confirmacion"] is True
    assert r.json()["detail"] == "Esta ruta ya salió. ¿Reemplazarla?"
    with Session(engine) as s:  # no se tocó nada
        assert s.scalars(select(Parada).where(Parada.estado == EstadoParada.QUITADA)).all() == []

    r = subir(cliente, csrf, hoja(quitar_fila=9), reemplazar_ruta_que_salio="true")
    assert r.status_code == 201
    with Session(engine) as s:
        assert (
            len(s.scalars(select(Parada).where(Parada.estado == EstadoParada.QUITADA)).all()) == 1
        )


def test_el_mismo_archivo_en_una_ruta_que_salio_no_pide_confirmacion(
    cliente: TestClient, csrf: str, engine: Engine
) -> None:
    hacer_salir(engine)
    resumen = subir(cliente, csrf, hoja(), VISTA).json()["rutas"][0]["reimportacion"]
    assert resumen["ya_salio"] is True and resumen["hay_cambios"] is False
    assert subir(cliente, csrf, hoja()).status_code == 201


def test_el_historial_de_la_parada_muestra_el_cambio_de_datos(
    cliente: TestClient, csrf: str, engine: Engine
) -> None:
    assert subir(cliente, csrf, hoja(hora_fila=6)).status_code == 201
    with Session(engine) as s:
        parada = s.scalars(select(Parada).where(Parada.orden == 2)).one()
        id_ = parada.id
    historial = cliente.get(f"/api/panel/paradas/{id_}/historial").json()
    assert [(e["estado_nuevo"], e["origen"]) for e in historial] == [
        ("PROGRAMADA", "IMPORTACION"),
        ("PROGRAMADA", "IMPORTACION"),
    ]
    assert historial[0]["campos_cambiados"] == [] and historial[1]["campos_cambiados"] == ["hora"]


def test_reimportar_la_hoja_del_dia_anterior_no_cambia_ni_duplica_los_links(
    cliente: TestClient, csrf: str, engine: Engine
) -> None:
    """RN-22: el link mandado el día anterior sobrevive a la reimportación de la hoja."""
    from seguimiento.dominio.entidades import TipoLink
    from seguimiento.infra.modelos import LinkAcceso
    from seguimiento.infra.servicio_seguimiento import link_de_seguimiento, seguimiento_por_token

    dia_anterior = datetime(2026, 11, 18, 21, 0, tzinfo=UTC)  # 18:00 ART del 18/11
    with Session(engine) as s:
        tokens = {
            p.id: link_de_seguimiento(s, p.id, dia_anterior).link.token
            for p in s.scalars(select(Parada))
        }
        s.commit()

    assert subir(cliente, csrf, hoja(quitar_fila=9, hora_fila=10)).status_code == 201

    with Session(engine) as s:
        links = s.scalars(select(LinkAcceso).where(LinkAcceso.tipo == TipoLink.SEGUIMIENTO)).all()
        assert {link.parada_id: link.token for link in links} == tokens
        for parada in s.scalars(select(Parada)):
            vista = seguimiento_por_token(s, tokens[parada.id], dia_anterior)
            assert vista is not None
            esperado = "QUITADA" if parada.estado is EstadoParada.QUITADA else "PROGRAMADA"
            assert vista.estado == esperado
            for _ in range(2):  # pedirlo otra vez no crea otro
                assert link_de_seguimiento(s, parada.id, dia_anterior).creado is False
