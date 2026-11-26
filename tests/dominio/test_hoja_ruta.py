"""CU-02 / RN-01 a RN-06: lectura de la hoja de ruta. Todos los datos son ficticios."""

from datetime import date, datetime, time
from typing import Any

import pytest

from seguimiento.dominio.entidades import FormaPago
from seguimiento.dominio.hoja_ruta import (
    COLUMNAS,
    Lectura,
    Solapa,
    leer_hoja_de_ruta,
    localidad_de,
)

TITULO = "Ruta 19/11 - Sergio (salida 9:30 Depósito Ficticio 1) - 2 entregas"


def parada(orden: int, serie: int = 9000, **cambios: Any) -> list[Any]:
    base: dict[str, Any] = {
        "orden": orden,
        "hora": "09:40",
        "fecha": "19/11/26",
        "cliente": f"Cliente Ficticio {orden}",
        "direccion": f"Calle Inventada {orden} - Martínez",
        "telefono": f"110000000{orden}",
        "comentario": f"FB0010-{serie + orden:08d} - abona en efectivo",
    }
    base.update(cambios)
    return [
        base["orden"],
        base["hora"],
        base["fecha"],
        base["cliente"],
        base["direccion"],
        base["telefono"],
        base["comentario"],
    ]


def solapa(
    nombre: str = "Hoja 1", *, titulo: str = TITULO, paradas: int = 2, serie: int = 9000, extra=()
) -> Solapa:
    filas: list[list[Any]] = [
        [None, "Entregas a clientes"],
        [None, titulo],
        [],
        list(COLUMNAS),
        *[parada(n, serie) for n in range(1, paradas + 1)],
        *extra,
    ]
    return Solapa(nombre, filas)


def errores_de(lectura: Lectura) -> list[str]:
    return [e.texto for e in lectura.errores]


def test_lee_una_ruta_valida() -> None:
    lectura = leer_hoja_de_ruta([solapa()])
    assert lectura.importable
    (ruta,) = lectura.rutas
    assert (ruta.fecha, ruta.repartidor, ruta.hora_salida) == (
        date(2026, 11, 19),
        "Sergio",
        time(9, 30),
    )
    assert ruta.lugar_salida == "Depósito Ficticio 1"
    assert ruta.entregas_declaradas == 2
    primera = ruta.paradas[0]
    assert primera.comprobante == "FB0010-00009001"
    assert primera.forma_pago is FormaPago.EFECTIVO
    assert primera.hora == time(9, 40)
    assert primera.localidad == "Martínez"
    assert primera.telefono == "1100000001"
    assert primera.comentario == "FB0010-00009001 - abona en efectivo"
    assert ruta.advertencias == ()


def test_el_titulo_ignora_mayusculas_y_espacios_y_puede_estar_en_la_fila_5() -> None:
    titulo = "  RUTA  19/11 -  Sergio  (SALIDA 9:30 Depósito)  - 2   ENTREGAS "
    filas = [[], [], [], [None, titulo], list(COLUMNAS), parada(1), parada(2)]
    lectura = leer_hoja_de_ruta([Solapa("A", filas)])
    assert lectura.importable
    assert lectura.rutas[0].repartidor == "Sergio"


def test_el_titulo_en_la_fila_6_ya_no_cuenta() -> None:
    filas = [[], [], [], [], [], [None, TITULO], list(COLUMNAS), parada(1), parada(2)]
    lectura = leer_hoja_de_ruta([Solapa("A", filas)])
    assert not lectura.importable
    assert "título" in errores_de(lectura)[0]


def test_lo_que_esta_debajo_de_las_paradas_se_ignora() -> None:
    qr = [["Ruta 19/11 - Google Maps: https://ejemplo.invalid"], [None, None, "Mapa 1"]]
    lectura = leer_hoja_de_ruta([solapa(extra=qr)])
    assert lectura.importable
    assert len(lectura.rutas[0].paradas) == 2


def test_las_solapas_vacias_se_ignoran_y_cada_solapa_es_una_ruta() -> None:
    otra = solapa("Hoja 2", titulo=TITULO.replace("Sergio", "Hernán"), serie=9100)
    vacia = Solapa("Hoja 3", [[None, None], []])
    lectura = leer_hoja_de_ruta([solapa(), otra, vacia])
    assert [r.repartidor for r in lectura.rutas] == ["Sergio", "Hernán"]


def test_un_archivo_sin_solapas_con_datos_es_un_error() -> None:
    lectura = leer_hoja_de_ruta([Solapa("Hoja 1", [[]])])
    assert errores_de(lectura) == ["el archivo no tiene ninguna solapa con datos"]


def test_un_solo_error_deja_el_archivo_sin_rutas_y_lista_todos() -> None:
    mala1 = solapa("Hoja 1")
    mala1.filas[4][5] = "tel"  # solo advertencia
    mala1.filas[5][2] = "20/11/26"  # error: fecha
    otra = solapa("Hoja 2", titulo=TITULO.replace("Sergio", "Hernán"), serie=9100)
    otra.filas[4][6] = "sin comprobante"  # error: comprobante
    lectura = leer_hoja_de_ruta([mala1, otra])
    assert lectura.rutas == ()
    assert errores_de(lectura) == [
        "Solapa 'Hoja 1', fila 6: la fecha no coincide con el título (RN-04)",
        "Solapa 'Hoja 2', fila 5: falta el comprobante en el comentario (RN-04, RN-05)",
    ]


def test_el_comprobante_no_se_repite_ni_entre_solapas() -> None:
    otra = solapa("Hoja 2", titulo=TITULO.replace("Sergio", "Hernán"))
    lectura = leer_hoja_de_ruta([solapa(), otra])
    assert errores_de(lectura) == [
        "Solapa 'Hoja 2', fila 5: comprobante repetido: ya está en la fila 5 de la solapa "
        "'Hoja 1' (RN-05)",
        "Solapa 'Hoja 2', fila 6: comprobante repetido: ya está en la fila 6 de la solapa "
        "'Hoja 1' (RN-05)",
    ]


def test_dos_solapas_de_la_misma_ruta_son_un_error() -> None:
    otra = solapa("Hoja 2")
    otra.filas[4][6] = "FB0010-00009101"
    otra.filas[5][6] = "FB0010-00009102"
    lectura = leer_hoja_de_ruta([solapa(), otra])
    assert "ya está en la solapa 'Hoja 1'" in errores_de(lectura)[0]


def test_falta_el_titulo() -> None:
    lectura = leer_hoja_de_ruta([solapa(titulo="Ruta 19/11")])
    assert "no se encontró el título" in errores_de(lectura)[0]


def test_titulo_con_fecha_imposible() -> None:
    lectura = leer_hoja_de_ruta([solapa(titulo=TITULO.replace("19/11", "31/13"))])
    assert "fecha u hora inválida" in errores_de(lectura)[0]


def test_falta_una_columna_del_encabezado() -> None:
    s = solapa()
    s.filas[3] = [c for c in COLUMNAS if c != "Teléfono"]
    lectura = leer_hoja_de_ruta([s])
    assert errores_de(lectura) == ["Solapa 'Hoja 1', fila 4: falta la columna Teléfono (RN-03)"]


def test_el_encabezado_ignora_mayusculas_acentos_espacios_y_punto_final() -> None:
    s = solapa()
    s.filas[3] = [
        "ORDEN",
        " hora aprox ",
        "fecha",
        "razon social",
        "Direccion para entrega",
        "telefono",
        "COMENTARIO",
    ]
    assert leer_hoja_de_ruta([s]).importable


def test_columnas_fuera_de_orden() -> None:
    s = solapa()
    s.filas[3][5], s.filas[3][6] = s.filas[3][6], s.filas[3][5]
    lectura = leer_hoja_de_ruta([s])
    assert "orden esperado" in errores_de(lectura)[0]


def test_sin_encabezado() -> None:
    s = solapa()
    s.filas[3] = ["a", "b"]
    assert "no se encontró el encabezado" in errores_de(leer_hoja_de_ruta([s]))[0]


def test_filas_con_errores_de_datos() -> None:
    s = solapa(paradas=0)
    s.filas.extend(
        [
            parada(1),
            parada(1, 9100),  # orden repetido
            parada(0),  # orden menor que 1
            parada(3, hora="25:99"),
            parada(4, cliente=" "),
            parada(5, direccion=None),
            parada(6, fecha="19/11/2027"),  # año distinto
            parada(7, fecha="texto"),
        ]
    )
    motivos = [e.motivo for e in leer_hoja_de_ruta([s]).errores]
    assert motivos == [
        "el orden 1 está repetido (RN-04)",
        "el orden tiene que ser 1 o más (RN-04)",
        "la hora aproximada no tiene formato H:MM (RN-04)",
        "falta la razón social (RN-04)",
        "falta la dirección para entrega (RN-04)",
        "la fecha tiene un año distinto al de las otras filas (RN-04)",
        "la fecha falta o no tiene formato dd/mm/aa (RN-04)",
    ]


def test_sin_paradas_es_un_error() -> None:
    lectura = leer_hoja_de_ruta([solapa(paradas=0)])
    assert errores_de(lectura) == ["Solapa 'Hoja 1': no hay ninguna parada (RN-04)"]


def test_celdas_con_tipos_de_excel() -> None:
    s = solapa(paradas=0)
    s.filas.append(
        parada(
            1,
            hora=time(10, 15),
            fecha=datetime(2026, 11, 19),
            telefono=1100000001.0,
        )
    )
    s.filas.append(parada(2, hora=0.5, fecha="19/11/2026"))
    s.filas[-2][0] = 1.0  # orden como número decimal entero
    lectura = leer_hoja_de_ruta([s])
    assert lectura.importable
    a, b = lectura.rutas[0].paradas
    assert (a.hora, a.telefono, b.hora) == (time(10, 15), "1100000001", time(12, 0))


@pytest.mark.parametrize(
    ("campo", "valor", "advertencia"),
    [
        ("telefono", None, "sin teléfono, no se puede avisar"),
        ("telefono", "11 5555", "teléfono inválido (11 5555), no se puede avisar"),
        ("hora", None, "sin hora aproximada"),
    ],
)
def test_advertencias_de_la_parada_no_bloquean(campo: str, valor: Any, advertencia: str) -> None:
    s = solapa(paradas=0)
    s.filas.extend([parada(1, **{campo: valor}), parada(2)])
    lectura = leer_hoja_de_ruta([s])
    assert lectura.importable
    assert [(a.fila, a.motivo) for a in lectura.rutas[0].advertencias] == [(5, advertencia)]


def test_advertencia_cuando_la_cantidad_no_coincide_con_el_titulo() -> None:
    lectura = leer_hoja_de_ruta([solapa(titulo=TITULO.replace("2 entregas", "3 entregas"))])
    assert lectura.importable
    (a,) = lectura.rutas[0].advertencias
    assert (a.fila, a.motivo) == (None, "el título dice 3 entregas y la hoja tiene 2 paradas")


def test_formas_de_pago_y_reprogramado_vienen_del_comentario() -> None:
    s = solapa(paradas=0)
    s.filas.append(parada(1, comentario="FA0010-00008001 - transfiere - REPROGRAMADO"))
    lectura = leer_hoja_de_ruta([s])
    p = lectura.rutas[0].paradas[0]
    assert (p.forma_pago, p.reprogramado) == (FormaPago.TRANSFERENCIA, True)


@pytest.mark.parametrize(
    ("direccion", "esperada"),
    [
        ("Calle Falsa 123, Depto 4B - Martínez", "Martínez"),
        ("A - B - Pilar", "Pilar"),
        ("Sin localidad 123", None),
        ("Termina en guion - ", None),
    ],
)
def test_localidad_es_lo_que_sigue_al_ultimo_guion(direccion: str, esperada: str | None) -> None:
    assert localidad_de(direccion) == esperada
