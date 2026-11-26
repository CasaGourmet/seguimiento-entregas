"""HU-02: importar la hoja de ruta por la API del panel, con sesión real y Postgres real."""

import re
import time
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from seguimiento.api.main import app
from seguimiento.infra.db import get_session
from seguimiento.infra.modelos import Evento, Importacion, Parada, Pedido, Ruta
from seguimiento.infra.servicio_acceso import crear_usuario

pytestmark = pytest.mark.integracion

FIXTURES = Path(__file__).parent.parent / "fixtures"
CLAVE = "clave-ficticia-1"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
VISTA = "/api/panel/importaciones/vista-previa"
IMPORTAR = "/api/panel/importaciones"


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


def entrar(cliente: TestClient) -> str:
    """Inicia sesión y devuelve el token CSRF de la sesión."""
    pagina = cliente.get("/login")
    csrf = re.search(r'name="csrf" value="([^"]+)"', pagina.text).group(1)  # type: ignore[union-attr]
    r = cliente.post("/login", data={"usuario": "maria", "clave": CLAVE, "csrf": csrf})
    assert r.status_code == 303
    portada = cliente.get("/")
    return re.search(r'name="csrf-token" content="([^"]+)"', portada.text).group(1)  # type: ignore[union-attr]


def archivo(nombre: str) -> dict[str, tuple[str, bytes, str]]:
    return {"archivo": (nombre, (FIXTURES / nombre).read_bytes(), XLSX)}


def cuentas(engine: Engine) -> list[int]:
    with Session(engine) as s:
        return [
            s.scalar(select(func.count()).select_from(t)) or 0
            for t in (Importacion, Ruta, Pedido, Parada, Evento)
        ]


def test_sin_sesion_nada_funciona(cliente: TestClient) -> None:
    assert cliente.post(VISTA, files=archivo("valido_1_solapa_19-11.xlsx")).status_code == 401
    assert cliente.post(IMPORTAR, files=archivo("valido_1_solapa_19-11.xlsx")).status_code == 401
    r = cliente.get("/importar")
    assert (r.status_code, r.headers["location"]) == (303, "/login")


def test_sin_token_csrf_se_rechaza(cliente: TestClient, engine: Engine) -> None:
    entrar(cliente)
    r = cliente.post(IMPORTAR, files=archivo("valido_1_solapa_19-11.xlsx"))
    assert r.status_code == 403
    assert cuentas(engine) == [0] * 5


def test_la_pantalla_carga_con_sesion_y_esta_en_la_portada(cliente: TestClient) -> None:
    entrar(cliente)
    pantalla = cliente.get("/importar")
    assert pantalla.status_code == 200
    assert pantalla.headers["cache-control"] == "no-store"
    assert 'type="file"' in pantalla.text
    assert "Confirmar importación" in pantalla.text
    assert 'href="/importar"' in cliente.get("/").text


def test_vista_previa_del_fixture_valido_no_guarda_nada(
    cliente: TestClient, engine: Engine
) -> None:
    csrf = entrar(cliente)
    r = cliente.post(
        VISTA, files=archivo("valido_1_solapa_19-11.xlsx"), headers={"X-CSRF-Token": csrf}
    )
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["puede_confirmar"] is True
    assert cuerpo["errores"] == []
    (ruta,) = cuerpo["rutas"]
    assert (ruta["fecha_texto"], ruta["repartidor"], ruta["salida"]) == (
        "19/11/2026",
        "Sergio",
        "09:30",
    )
    assert ruta["cantidad_paradas"] == 26
    assert [a["fila"] for a in ruta["advertencias"]] == [12, 26]
    assert ruta["paradas"][0] == {
        "fila": 5,
        "orden": 1,
        "hora": "09:40",
        "cliente": "Particular Ana Pérez",
        "localidad": "Martínez",
        "forma_pago": "Efectivo",
        "telefono": "válido",
    }
    assert ruta["paradas"][7]["telefono"] == "sin teléfono"
    assert cuentas(engine) == [0] * 5


def test_confirmar_crea_la_ruta_y_responde_201(cliente: TestClient, engine: Engine) -> None:
    csrf = entrar(cliente)
    r = cliente.post(
        IMPORTAR, files=archivo("valido_1_solapa_19-11.xlsx"), headers={"X-CSRF-Token": csrf}
    )
    assert r.status_code == 201
    (creada,) = r.json()["rutas"]
    assert (creada["fecha"], creada["repartidor"], creada["paradas"]) == (
        "2026-11-19",
        "Sergio",
        26,
    )
    assert cuentas(engine) == [1, 1, 26, 26, 26]
    with Session(engine) as s:
        importacion = s.scalars(select(Importacion)).one()
        assert importacion.nombre_archivo == "valido_1_solapa_19-11.xlsx"
        assert (
            importacion.usuario_id is not None
        )  # quien tiene la sesión, no lo que mande el cuerpo


def test_un_error_no_crea_nada_y_los_lista_todos(cliente: TestClient, engine: Engine) -> None:
    csrf = entrar(cliente)
    encabezado = {"X-CSRF-Token": csrf}
    r = cliente.post(
        IMPORTAR, files=archivo("invalido_formato_viejo_18-11.xlsx"), headers=encabezado
    )
    assert r.status_code == 422
    cuerpo = r.json()
    assert cuerpo["puede_confirmar"] is False
    assert cuerpo["rutas"] == []
    assert len(cuerpo["errores"]) > 1
    assert cuerpo["errores"][0]["solapa"] == "Hoja 1"
    assert cuentas(engine) == [0] * 5
    # La vista previa muestra los mismos errores.
    vista = cliente.post(
        VISTA, files=archivo("invalido_formato_viejo_18-11.xlsx"), headers=encabezado
    )
    assert vista.json() == cuerpo


def test_un_archivo_que_no_es_excel_se_informa_sin_romper(cliente: TestClient) -> None:
    csrf = entrar(cliente)
    r = cliente.post(
        VISTA,
        files={"archivo": ("ruta.xlsx", b"no soy un excel", XLSX)},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200
    assert r.json()["errores"] == [
        {
            "solapa": None,
            "fila": None,
            "motivo": "el archivo no es un Excel .xlsx",
            "texto": "el archivo no es un Excel .xlsx",
        }
    ]


def test_importar_dos_veces_la_misma_ruta_es_un_error_y_no_duplica(
    cliente: TestClient, engine: Engine
) -> None:
    csrf = entrar(cliente)
    encabezado = {"X-CSRF-Token": csrf}
    cliente.post(IMPORTAR, files=archivo("valido_1_solapa_19-11.xlsx"), headers=encabezado)
    r = cliente.post(IMPORTAR, files=archivo("valido_1_solapa_19-11.xlsx"), headers=encabezado)
    assert r.status_code == 422
    assert "ya existe la ruta del 19/11 de Sergio" in r.json()["errores"][0]["texto"]
    assert cuentas(engine) == [1, 1, 26, 26, 26]


def test_el_archivo_original_no_se_guarda(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RNF-23: solo quedan los datos extraídos; no se escribe ningún archivo."""
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    csrf = entrar(cliente)
    cliente.post(
        IMPORTAR, files=archivo("valido_1_solapa_19-11.xlsx"), headers={"X-CSRF-Token": csrf}
    )
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []
    modelos = {c.name for t in (Importacion.__table__,) for c in t.columns}
    assert not any("contenido" in n or "archivo_original" in n or "bytes" in n for n in modelos)


def _excel_grande(solapas: int, paradas_por_solapa: int) -> bytes:
    libro = Workbook()
    libro.remove(libro.active)
    for n in range(solapas):
        hoja = libro.create_sheet(f"Hoja {n + 1}")
        titulo = f"Ruta 19/11 - Repartidor {n + 1} (salida 9:30 Depósito Ficticio)"
        hoja["B2"] = f"{titulo} - {paradas_por_solapa} entregas"
        hoja.append([])
        hoja.append(
            [
                "Orden",
                "Hora aprox.",
                "Fecha",
                "Razón social",
                "Dirección para entrega",
                "Teléfono",
                "Comentario",
            ]
        )
        for i in range(1, paradas_por_solapa + 1):
            hoja.append(
                [
                    i,
                    "09:40",
                    "19/11/26",
                    f"Cliente Ficticio {n}-{i}",
                    f"Calle Inventada {i} - Pilar",
                    f"11000{n}{i:04d}",
                    f"FB0010-{n * 1000 + i:08d} - abona en efectivo",
                ]
            )
    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()


def test_dos_solapas_y_60_paradas_en_5_segundos_o_menos(
    cliente: TestClient, engine: Engine
) -> None:
    contenido = _excel_grande(2, 30)
    csrf = entrar(cliente)
    files = {"archivo": ("grande.xlsx", contenido, XLSX)}
    t0 = time.perf_counter()
    vista = cliente.post(VISTA, files=files, headers={"X-CSRF-Token": csrf})
    t_vista = time.perf_counter() - t0
    assert vista.json()["puede_confirmar"] is True
    t0 = time.perf_counter()
    r = cliente.post(IMPORTAR, files=files, headers={"X-CSRF-Token": csrf})
    t_importar = time.perf_counter() - t0
    assert r.status_code == 201
    print(f"vista previa {t_vista:.2f} s, importar {t_importar:.2f} s")
    assert t_vista <= 5
    assert t_importar <= 5
    assert cuentas(engine) == [1, 2, 60, 60, 60]
