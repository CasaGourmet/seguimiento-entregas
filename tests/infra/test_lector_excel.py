"""TT-03 + HU-02: los fixtures anonimizados pasan por el lector real (.xlsx) y el dominio."""

from datetime import date, time
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook

from seguimiento.dominio.entidades import FormaPago
from seguimiento.dominio.hoja_ruta import Lectura, leer_hoja_de_ruta
from seguimiento.infra.lector_excel import TAMANO_MAXIMO, ArchivoInvalido, leer_solapas

FIXTURES = Path(__file__).parent.parent / "fixtures"


def leer(nombre: str) -> Lectura:
    return leer_hoja_de_ruta(leer_solapas((FIXTURES / nombre).read_bytes()))


def test_valido_del_19_11_se_importa_sin_errores() -> None:
    lectura = leer("valido_1_solapa_19-11.xlsx")
    assert lectura.errores == ()
    (ruta,) = lectura.rutas
    assert (ruta.fecha, ruta.repartidor, ruta.hora_salida) == (
        date(2026, 11, 19),
        "Sergio",
        time(9, 30),
    )
    assert len(ruta.paradas) == 26
    assert [p.orden for p in ruta.paradas] == list(range(1, 27))
    assert len({p.comprobante for p in ruta.paradas}) == 26
    assert ruta.paradas[0].comprobante == "NOP0999-00090001"
    assert ruta.paradas[0].forma_pago is FormaPago.EFECTIVO
    assert ruta.paradas[0].hora == time(9, 40)
    # Paradas 8 y 22 sin teléfono (filas 12 y 26); la 24 con característica 294 es válida.
    assert [(a.fila, a.motivo) for a in ruta.advertencias] == [
        (12, "sin teléfono, no se puede avisar"),
        (26, "sin teléfono, no se puede avisar"),
    ]
    assert ruta.paradas[23].telefono == "2940000024"
    assert [p.reprogramado for p in ruta.paradas if p.reprogramado] == [True] * 3


def test_valido_de_dos_solapas_ignora_la_hoja_vacia() -> None:
    lectura = leer("valido_2_solapas_20-11.xlsx")
    assert lectura.errores == ()
    sergio, hernan = lectura.rutas
    assert (sergio.repartidor, hernan.repartidor) == ("Sergio", "Hernán")
    assert (hernan.hora_salida, len(hernan.paradas)) == (time(9, 45), 5)
    assert [(a.fila, a.motivo) for a in hernan.advertencias] == [
        (6, "sin hora aproximada"),
        (7, "teléfono inválido (11 5555), no se puede avisar"),
    ]
    # Teléfonos que se normalizan (RN-09).
    assert hernan.paradas[0].telefono == "1100000201"
    assert hernan.paradas[1].telefono == "1100000202"


@pytest.mark.parametrize(
    ("archivo", "esperados"),
    [
        (
            "invalido_sin_columna_telefono.xlsx",
            ["Solapa 'Hoja 1', fila 4: falta la columna Teléfono (RN-03)"],
        ),
        (
            "invalido_comprobante_repetido.xlsx",
            ["Solapa 'Hoja 1', fila 16: comprobante repetido: ya está en la fila 9 (RN-05)"],
        ),
        (
            "invalido_fecha_distinta.xlsx",
            ["Solapa 'Hoja 1', fila 14: la fecha no coincide con el título (RN-04)"],
        ),
    ],
)
def test_invalidos_con_un_defecto_dan_ese_error_y_ninguna_ruta(
    archivo: str, esperados: list[str]
) -> None:
    lectura = leer(archivo)
    assert [e.texto for e in lectura.errores] == esperados
    assert lectura.rutas == ()
    assert not lectura.importable


def test_parada_sin_comprobante_no_se_carga_pero_el_resto_si() -> None:
    """HU-02b: antes era un error que frenaba todo; ahora es una advertencia (RN-04)."""
    lectura = leer("invalido_sin_comprobante.xlsx")
    assert lectura.errores == ()
    (ruta,) = lectura.rutas
    assert len(ruta.paradas) == 25
    assert 7 not in [p.orden for p in ruta.paradas]
    assert (11, "sin comprobante: no se carga, ese cliente no recibe aviso") in [
        (a.fila, a.motivo) for a in ruta.advertencias
    ]


def test_sin_titulo() -> None:
    lectura = leer("invalido_sin_titulo.xlsx")
    assert [e.solapa for e in lectura.errores] == ["Hoja 1"]
    assert "no se encontró el título" in lectura.errores[0].motivo


def test_el_formato_viejo_del_18_11_se_rechaza_completo() -> None:
    lectura = leer("invalido_formato_viejo_18-11.xlsx")
    assert lectura.rutas == ()
    textos = [e.texto for e in lectura.errores]
    assert any("el título no dice el repartidor (RN-02)" in t for t in textos)
    assert any("falta la columna Hora aprox." in t and "(RN-03)" in t for t in textos)


def test_no_es_un_xlsx() -> None:
    with pytest.raises(ArchivoInvalido, match="no es un Excel"):
        leer_solapas(b"esto es texto, no un Excel")


def test_zip_que_no_es_un_excel() -> None:
    import zipfile

    destino = BytesIO()
    with zipfile.ZipFile(destino, "w") as z:
        z.writestr("hola.txt", "hola")
    with pytest.raises(ArchivoInvalido, match="no es un Excel"):
        leer_solapas(destino.getvalue())


def test_archivo_demasiado_grande() -> None:
    with pytest.raises(ArchivoInvalido, match="5 MB"):
        leer_solapas(b"PK\x03\x04" + b"0" * TAMANO_MAXIMO)


def test_lee_hojas_con_celdas_de_excel_tipadas() -> None:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Mi ruta"
    hoja["B2"] = "Ruta 19/11 - Sergio (salida 9:30 Depósito) - 1 entregas"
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
    hoja.append(
        [
            1,
            time(9, 40),
            date(2026, 11, 19),
            "Cliente Ficticio",
            "Calle 1 - Pilar",
            1100000001,
            "FB0010-00009001",
        ]
    )
    salida = BytesIO()
    libro.save(salida)
    lectura = leer_hoja_de_ruta(leer_solapas(salida.getvalue()))
    assert lectura.errores == ()
    assert lectura.rutas[0].paradas[0].hora == time(9, 40)
    assert lectura.rutas[0].paradas[0].telefono == "1100000001"
