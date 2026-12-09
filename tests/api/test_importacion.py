"""HU-02: importar la hoja de ruta por la API del panel, con sesión real y Postgres real."""

import re
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from seguimiento.api.acceso import reloj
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
        "tipo": "?",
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


def test_importar_dos_veces_la_misma_ruta_la_reimporta_sin_duplicar(
    cliente: TestClient, engine: Engine
) -> None:
    csrf = entrar(cliente)
    encabezado = {"X-CSRF-Token": csrf}
    cliente.post(IMPORTAR, files=archivo("valido_1_solapa_19-11.xlsx"), headers=encabezado)
    r = cliente.post(IMPORTAR, files=archivo("valido_1_solapa_19-11.xlsx"), headers=encabezado)
    assert r.status_code == 201
    (ruta,) = r.json()["rutas"]
    assert ruta["reimportada"] is True
    assert (ruta["nuevas"], ruta["quitadas"], ruta["con_cambios"], ruta["sin_cambios"]) == (
        0,
        0,
        0,
        26,
    )
    # Una importación más (queda constancia de quién subió qué), pero nada más cambia.
    assert cuentas(engine) == [2, 1, 26, 26, 26]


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


def _excel_formato_real() -> bytes:
    """Como las hojas reales del 21 y 24/11 (con datos inventados): título con guiones largos,
    columna "Dirección", un viaje previo con Orden 0, un trámite sin comprobante y la solapa
    "Pedidos Bondarea"."""
    libro = Workbook()
    ruta = libro.active
    assert ruta is not None
    ruta.title = "Ruta 24-11"
    ruta["B1"] = "Entregas a clientes"
    ruta["B2"] = "Ruta 24/11 — Martes — Chofer: Juan — Salida 10:45 de Depósito Uno"
    ruta.append([])
    ruta.append(
        ["Orden", "Hora aprox.", "Fecha", "Razón social", "Dirección", "Teléfono", "Comentario"]
    )
    ruta.append(
        [
            0,
            "9:00",
            "24/11/26",
            "Cliente Cero",
            "Calle 0 - CABA",
            "1100000000",
            "FA0010-00009990 - antes",
        ]
    )
    ruta.append(
        [
            1,
            "10:52",
            "24/11/26",
            "Cliente Uno",
            "Calle 1 - CABA",
            "1100000001",
            "FB0010-00009991 - abonado",
        ]
    )
    ruta.append(
        [2, "11:10", "24/11/26", "Trámite", "Calle 2 - CABA", None, "IR A PAGAR $1.000 EN EFECTIVO"]
    )
    pedidos = libro.create_sheet("Pedidos Bondarea")
    pedidos.append(["Fecha", "Cliente", "Dirección (línea 1)", "Comprobante - Comentario"])
    pedidos.append(["24/11/26", "Cliente Uno", "Calle 1 - CABA", "FB0010-00009991 - abonado"])
    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()


def test_formato_real_se_importa_con_avisos(cliente: TestClient, engine: Engine) -> None:
    csrf = entrar(cliente)
    files = {"archivo": ("real.xlsx", _excel_formato_real(), XLSX)}
    vista = cliente.post(VISTA, files=files, headers={"X-CSRF-Token": csrf}).json()
    assert vista["puede_confirmar"] is True
    assert vista["ignoradas"] == ["Pedidos Bondarea"]
    (ruta,) = vista["rutas"]
    assert (ruta["repartidor"], ruta["salida"], ruta["lugar_salida"]) == (
        "Juan",
        "10:45",
        "Depósito Uno",
    )
    assert [p["orden"] for p in ruta["paradas"]] == [0, 1]
    assert {
        "fila": 7,
        "motivo": "sin comprobante: no se carga, ese cliente no recibe aviso",
    } in ruta["advertencias"]
    r = cliente.post(IMPORTAR, files=files, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 201
    assert cuentas(engine) == [1, 1, 2, 2, 2]


def _excel_del_09_12() -> bytes:
    """Como la hoja real del 09/12/2026 (con datos inventados): columna "Hora" en lugar de
    "Hora aprox.", fecha "dd/mm" sin año, columna "Tipo" en el medio, "Dirección " con un espacio
    al final y la localidad después de la coma."""
    libro = Workbook()
    ruta = libro.active
    assert ruta is not None
    ruta.title = "Ruta 09-12"
    ruta["A1"] = "Entregas a clientes"
    ruta["A2"] = "Ruta 09/12 - Juan - salida 9:30 Calle Depósito 1, Localidad Uno - 2 entregas"
    ruta.append([])
    ruta.append(
        ["Orden", "Hora", "Fecha", "Razón social", "Tipo", "Dirección ", "Teléfono", "Comentario"]
    )
    ruta.append(
        [
            1,
            "9:41",
            "09/12",
            "Cliente Uno",
            "M",
            "Calle 1, Don Inventado",
            "1100000001",
            "FA0010-00009981 - recibe hasta 13:30",
        ]
    )
    ruta.append(
        [
            2,
            "10:09",
            "09/12",
            "Cliente Dos",
            "P",
            "Calle 2, Villa Ficticia",
            "1100000002",
            "FB0010-00009982 - abona en efectivo",
        ]
    )
    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()


def test_hora_y_fecha_sin_anio_del_09_12_se_importan(cliente: TestClient, engine: Engine) -> None:
    app.dependency_overrides[reloj] = lambda: datetime(2026, 12, 9, 11, 0, tzinfo=UTC)
    csrf = entrar(cliente)
    files = {"archivo": ("09-12.xlsx", _excel_del_09_12(), XLSX)}
    vista = cliente.post(VISTA, files=files, headers={"X-CSRF-Token": csrf}).json()
    assert vista["puede_confirmar"] is True, vista
    (ruta,) = vista["rutas"]
    assert ruta["fecha"] == "2026-12-09"
    assert [p["hora"] for p in ruta["paradas"]] == ["09:41", "10:09"]
    assert [p["localidad"] for p in ruta["paradas"]] == ["Don Inventado", "Villa Ficticia"]
    assert {"fila": None, "motivo": "la fecha no dice el año: se tomó 2026 (RN-04)"} in ruta[
        "advertencias"
    ]
    r = cliente.post(IMPORTAR, files=files, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 201, r.text
    assert r.json()["rutas"][0]["fecha"] == "2026-12-09"
