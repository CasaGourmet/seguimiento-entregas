"""Tipo de cliente (P, C, M, R) y grupo de aviso. Datos ficticios."""

from typing import Any

import pytest

from seguimiento.dominio.hoja_ruta import COLUMNAS, Solapa, leer_hoja_de_ruta
from seguimiento.dominio.tipo_cliente import (
    GrupoAviso,
    TipoCliente,
    grupo_de,
    interpretar_tipo,
    resolver_tipo,
    tipo_en_comentario,
)

P, C, M, R = (TipoCliente(x) for x in "PCMR")


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("P", P),
        ("p", P),
        (" c ", C),
        ("M", M),
        ("r", R),
        ("m.", M),
        ("Mayorista", M),
        ("consumidor  final", C),
        ("REVENDEDOR", R),
        ("Particular", P),
        ("", None),
        (None, None),
        ("X", None),
        ("PC", None),
        ("mayoristas", None),
    ],
)
def test_interpretar_tipo(texto: str | None, esperado: TipoCliente | None) -> None:
    assert interpretar_tipo(texto) is esperado


@pytest.mark.parametrize(
    ("comentario", "esperado"),
    [
        ("FB0010-00000001 [M]", M),
        ("(c) FB0010-00000001", C),
        ("Tipo: R", R),
        ("tipo = mayorista", M),
        ("Tipo: consumidor final", C),
        ("llamar a M antes de las 12", None),  # una letra suelta nunca cuenta
        ("[M] y también (P)", None),  # dos tipos distintos: no se sabe
        ("[M] y (m)", M),
        ("", None),
        (None, None),
    ],
)
def test_tipo_en_comentario(comentario: str | None, esperado: TipoCliente | None) -> None:
    assert tipo_en_comentario(comentario) is esperado


def test_la_columna_manda_y_el_comentario_completa() -> None:
    assert resolver_tipo("M", "") == (M, None)
    assert resolver_tipo("", "[P]") == (P, None)
    assert resolver_tipo("C", "(c)") == (C, None)


@pytest.mark.parametrize(
    ("columna", "comentario"),
    [("", ""), (None, None), ("X", ""), ("M", "[P]"), ("", "[M] (P)")],
)
def test_sin_tipo_claro_queda_sin_clasificar_con_motivo(columna: Any, comentario: Any) -> None:
    tipo, motivo = resolver_tipo(columna, comentario)
    assert tipo is None
    assert motivo


def test_grupos() -> None:
    assert grupo_de(P) is GrupoAviso.AUTOMATICO
    assert grupo_de(C) is GrupoAviso.AUTOMATICO
    assert grupo_de(M) is GrupoAviso.MANUAL
    assert grupo_de(R) is GrupoAviso.MANUAL
    assert grupo_de(None) is GrupoAviso.MANUAL


# --- lectura de la hoja ---------------------------------------------------------------------

TITULO = "Ruta 19/11 - Sergio (salida 9:30 Depósito Ficticio 1) - 3 entregas"


def _fila(orden: int, tipo: Any = ..., comentario: str | None = None) -> list[Any]:
    base = [
        orden,
        "09:40",
        "19/11/26",
        f"Cliente Ficticio {orden}",
        f"Calle Inventada {orden} - Martínez",
        f"110000000{orden}",
        comentario or f"FB0010-{9000 + orden:08d} - abona en efectivo",
    ]
    if tipo is not ...:
        base.insert(1, tipo)  # columna B
    return base


def _hoja(encabezado: list[Any], filas: list[list[Any]]) -> Solapa:
    return Solapa("Hoja 1", [[None, "Entregas"], [None, TITULO], [], encabezado, *filas])


def test_lee_la_columna_tipo_por_encabezado_en_la_columna_b() -> None:
    encabezado = [COLUMNAS[0], "Tipo", *COLUMNAS[1:]]
    lectura = leer_hoja_de_ruta([_hoja(encabezado, [_fila(1, "P"), _fila(2, "m"), _fila(3, "R")])])
    assert lectura.importable
    assert [p.tipo_cliente for p in lectura.rutas[0].paradas] == [P, M, R]


def test_columna_tipo_en_otra_posicion_se_encuentra_por_nombre() -> None:
    encabezado = [*COLUMNAS, "Tipo"]
    filas = [[*_fila(n), t] for n, t in ((1, "C"), (2, "M"), (3, "P"))]
    lectura = leer_hoja_de_ruta([_hoja(encabezado, filas)])
    assert [p.tipo_cliente for p in lectura.rutas[0].paradas] == [C, M, P]


def test_columna_b_sin_encabezado_se_toma_como_tipo() -> None:
    encabezado = [COLUMNAS[0], None, *COLUMNAS[1:]]
    lectura = leer_hoja_de_ruta([_hoja(encabezado, [_fila(1, "C"), _fila(2, "M"), _fila(3, "")])])
    assert [p.tipo_cliente for p in lectura.rutas[0].paradas] == [C, M, None]


def test_sin_columna_se_busca_en_el_comentario_y_no_rompe_hojas_viejas() -> None:
    filas = [
        _fila(1, comentario="FB0010-00009001 efectivo [M]"),
        _fila(2),
        _fila(3, comentario="FB0010-00009003 Tipo: P"),
    ]
    lectura = leer_hoja_de_ruta([_hoja(list(COLUMNAS), filas)])
    assert lectura.importable
    assert [p.tipo_cliente for p in lectura.rutas[0].paradas] == [M, None, P]


def test_la_falta_de_tipo_es_una_advertencia_nunca_un_error() -> None:
    encabezado = [COLUMNAS[0], "Tipo", *COLUMNAS[1:]]
    lectura = leer_hoja_de_ruta([_hoja(encabezado, [_fila(1, "P"), _fila(2, ""), _fila(3, "Z")])])
    assert lectura.importable
    ruta = lectura.rutas[0]
    assert [p.tipo_cliente for p in ruta.paradas] == [P, None, None]
    textos = [(a.fila, a.motivo) for a in ruta.advertencias if "tipo" in a.motivo]
    assert [f for f, _ in textos] == [6, 7]
    assert "no reconocido (Z)" in textos[1][1]


def test_el_tipo_no_cambia_el_resto_de_la_lectura() -> None:
    con = leer_hoja_de_ruta([_hoja([COLUMNAS[0], "Tipo", *COLUMNAS[1:]], [_fila(1, "M")])])
    sin = leer_hoja_de_ruta([_hoja(list(COLUMNAS), [_fila(1)])])
    a, b = con.rutas[0].paradas[0], sin.rutas[0].paradas[0]
    assert (a.orden, a.cliente, a.telefono, a.comprobante) == (
        b.orden,
        b.cliente,
        b.telefono,
        b.comprobante,
    )
