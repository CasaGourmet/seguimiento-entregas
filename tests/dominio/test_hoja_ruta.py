"""CU-02 / RN-01 a RN-06: lectura de la hoja de ruta. Todos los datos son ficticios."""

from datetime import date, datetime, time
from typing import Any

import pytest

from seguimiento.dominio.entidades import FormaPago
from seguimiento.dominio.hoja_ruta import (
    COLUMNAS,
    Lectura,
    Solapa,
    Titulo,
    interpretar_titulo,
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
    otra.filas[4][3] = ""  # error: razón social
    lectura = leer_hoja_de_ruta([mala1, otra])
    assert lectura.rutas == ()
    assert errores_de(lectura) == [
        "Solapa 'Hoja 1', fila 6: la fecha no coincide con el título (RN-04)",
        "Solapa 'Hoja 2', fila 5: falta la razón social (RN-04)",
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
    lectura = leer_hoja_de_ruta([solapa(titulo="Entregas del día")])
    assert "no se encontró el título" in errores_de(lectura)[0]


def test_titulo_sin_repartidor() -> None:
    lectura = leer_hoja_de_ruta([solapa(titulo="Ruta 19/11")])
    assert errores_de(lectura) == [
        "Solapa 'Hoja 1', fila 2: el título no dice el repartidor (RN-02)"
    ]


def test_titulo_con_fecha_imposible() -> None:
    lectura = leer_hoja_de_ruta([solapa(titulo=TITULO.replace("19/11", "31/13"))])
    assert "fecha inválida" in errores_de(lectura)[0]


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
            parada(-1),  # orden negativo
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
        "el orden no puede ser negativo (RN-04)",
        "la hora aproximada no tiene formato H:MM (RN-04)",
        "falta la razón social (RN-04)",
        "falta la dirección para entrega (RN-04)",
        "la fecha tiene un año distinto al de las otras filas (RN-04)",
        "la fecha falta o no tiene formato dd/mm, dd/mm/aa o dd/mm/aaaa (RN-04)",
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
        # Hoja real del 09/12/2026: localidad después de la coma, sin guion.
        ("Calle Inventada 3199, Don Torcuato", "Don Torcuato"),
        ("Calle Inventada 10, Barrio Ficticio, Pilar", "Pilar"),
        ("Calle Inventada 10, Depto 4B", None),  # con números no es una localidad
        ("Calle Inventada 10, ", None),
    ],
)
def test_localidad_es_lo_que_sigue_al_ultimo_guion(direccion: str, esperada: str | None) -> None:
    assert localidad_de(direccion) == esperada


# --- HU-02b: variantes vistas en las hojas reales (acá con datos inventados) ---------------

LARGO = "\u2014"  # guion largo, como en las hojas reales del 21 y 24/11


@pytest.mark.parametrize(
    ("texto", "repartidor", "salida", "lugar", "entregas"),
    [
        (
            "Ruta 19/11 - Juan (salida 9:30 Depósito Uno) - 26 entregas",
            "Juan",
            time(9, 30),
            "Depósito Uno",
            26,
        ),
        (
            f"Ruta 21/11 {LARGO} Sábado {LARGO} Chofer: Juan {LARGO} Salida 9:30 de Depósito Uno",
            "Juan",
            time(9, 30),
            "Depósito Uno",
            None,
        ),
        (
            "Ruta 26/11 - Juan (sale 9:30 de Depósito Uno; termina cerca de Pacheco) - 25 entregas",
            "Juan",
            time(9, 30),
            "Depósito Uno",
            25,
        ),
        (
            f"Ruta 24/11 {LARGO} Martes {LARGO} Chofer: Juan Pérez {LARGO} Salida 10:45 de Depo",
            "Juan Pérez",
            time(10, 45),
            "Depo",
            None,
        ),
        (
            "Ruta 27/11 - Camioneta Dos (sale 9:30 de Depósito Uno) - 12 entregas",
            "Camioneta Dos",
            time(9, 30),
            "Depósito Uno",
            12,
        ),
        ("Ruta 20/11 - Juan", "Juan", None, None, None),
        (
            "ruta 20/11 - Juan (SALIDA 8.30 hs desde Depósito)",
            "Juan",
            time(8, 30),
            "Depósito",
            None,
        ),
    ],
)
def test_titulos_aceptados(
    texto: str, repartidor: str, salida: time | None, lugar: str | None, entregas: int | None
) -> None:
    titulo = interpretar_titulo(texto)
    assert isinstance(titulo, Titulo)
    assert (titulo.repartidor, titulo.salida, titulo.lugar, titulo.entregas) == (
        repartidor,
        salida,
        lugar,
        entregas,
    )


@pytest.mark.parametrize(
    ("texto", "motivo"),
    [
        ("Ruta 18/11", "el título no dice el repartidor"),
        ("Ruta 18/11 - 21 entregas", "el título no dice el repartidor"),
        ("Ruta 32/11 - Juan", "el título tiene una fecha inválida"),
        (
            "Ruta 20/11 - Juan (salida 25:00 Depósito)",
            "el título tiene una hora de salida inválida",
        ),
        ("Ruta Panamericana 8, Km 36", "el título tiene que empezar con 'Ruta dd/mm'"),
    ],
)
def test_titulos_rechazados(texto: str, motivo: str) -> None:
    assert interpretar_titulo(texto) == motivo


def test_la_columna_direccion_sirve_como_direccion_para_entrega() -> None:
    s = solapa()
    s.filas[3][4] = "Dirección"
    lectura = leer_hoja_de_ruta([s])
    assert lectura.importable
    assert lectura.rutas[0].paradas[0].localidad == "Martínez"


def test_una_solapa_que_no_es_una_ruta_se_ignora_y_se_avisa() -> None:
    pedidos = Solapa(
        "Pedidos Bondarea",
        [
            ["Fecha", "Razón social", "Dirección (línea 1)", "Teléfono", "Comentario"],
            [
                "19/11/26",
                "Cliente Ficticio",
                "Ruta Panamericana 8, Km 36 - Tigre",
                "1100000000",
                "FB0010-00009001",
            ],
        ],
    )
    lectura = leer_hoja_de_ruta([solapa(), pedidos])
    assert lectura.importable
    assert lectura.ignoradas == ("Pedidos Bondarea",)
    assert [r.solapa for r in lectura.rutas] == ["Hoja 1"]


def test_si_ninguna_solapa_es_una_ruta_es_un_error() -> None:
    lectura = leer_hoja_de_ruta([Solapa("Pedidos Bondarea", [["Fecha", "Cliente"], ["x", "y"]])])
    assert lectura.ignoradas == ("Pedidos Bondarea",)
    assert "ninguna solapa parece una hoja de ruta" in errores_de(lectura)[0]


def test_una_solapa_con_encabezado_pero_sin_titulo_sigue_siendo_un_error() -> None:
    lectura = leer_hoja_de_ruta([solapa(titulo="Entregas a clientes")])
    assert lectura.ignoradas == ()
    assert "no se encontró el título" in errores_de(lectura)[0]


def test_una_parada_sin_comprobante_se_carga_igual_y_se_avisa() -> None:
    s = solapa(paradas=0, titulo=TITULO.replace("2 entregas", "3 entregas"))
    s.filas.extend(
        [
            parada(1, comentario="IR A PAGAR $1.000 EN EFECTIVO - cierra 16 hs", fecha=None),
            parada(2),
            parada(3, comentario="Remito 0001-00000001 - faltante del pedido anterior"),
        ]
    )
    lectura = leer_hoja_de_ruta([s])
    assert lectura.importable
    ruta = lectura.rutas[0]
    assert [p.orden for p in ruta.paradas] == [1, 2, 3]
    provisorios = [p.comprobante for p in ruta.paradas if p.comprobante.startswith("SC")]
    assert len(provisorios) == 2 and len(set(provisorios)) == 2
    assert all(len(c) <= 30 for c in provisorios)
    assert ruta.paradas[0].forma_pago.value == "EFECTIVO"
    assert [a.fila for a in ruta.advertencias] == [5, 7]
    assert all("sin comprobante" in a.motivo for a in ruta.advertencias)


def test_si_ninguna_parada_tiene_comprobante_se_cargan_todas_con_aviso() -> None:
    s = solapa(paradas=0)
    s.filas.append(parada(1, comentario="IR A PAGAR"))
    lectura = leer_hoja_de_ruta([s])
    assert lectura.importable
    assert [p.orden for p in lectura.rutas[0].paradas] == [1]
    assert any("sin comprobante" in a.motivo for a in lectura.rutas[0].advertencias)


def test_la_fila_sin_comprobante_sin_comentario_tambien_se_carga() -> None:
    s = solapa(paradas=0, titulo=TITULO.replace("2 entregas", "1 entregas"))
    s.filas.append(parada(1, comentario=""))
    lectura = leer_hoja_de_ruta([s])
    assert lectura.importable and len(lectura.rutas[0].paradas) == 1


def test_el_orden_0_es_un_viaje_previo_y_se_acepta() -> None:
    s = solapa(paradas=0)
    s.filas.extend([parada(0), parada(1), parada(2)])
    lectura = leer_hoja_de_ruta([s])
    assert lectura.importable
    assert [p.orden for p in lectura.rutas[0].paradas] == [0, 1, 2]


def test_titulo_sin_hora_de_salida_avisa() -> None:
    lectura = leer_hoja_de_ruta([solapa(titulo="Ruta 19/11 - Juan - 2 entregas")])
    ruta = lectura.rutas[0]
    assert (ruta.hora_salida, ruta.lugar_salida) == (None, None)
    assert [a.motivo for a in ruta.advertencias] == ["el título no dice la hora de salida"]


def test_dos_camionetas_el_mismo_dia_son_dos_rutas() -> None:
    otra = solapa(
        "Camioneta 2",
        titulo=f"Ruta 19/11 {LARGO} Viernes {LARGO} Chofer: Camioneta Dos {LARGO} Salida 9:30",
        serie=9100,
    )
    lectura = leer_hoja_de_ruta([solapa(), otra])
    assert [r.repartidor for r in lectura.rutas] == ["Sergio", "Camioneta Dos"]


# --- Hoja real del 09/12/2026: "Hora" y fecha "dd/mm" sin año (acá con datos inventados) ------

HOY = date(2026, 11, 19)


def test_la_columna_hora_sirve_como_hora_aprox() -> None:
    s = solapa()
    s.filas[3] = ["Orden", "Hora", *COLUMNAS[2:]]
    lectura = leer_hoja_de_ruta([s])
    assert lectura.importable
    assert lectura.rutas[0].paradas[0].hora == time(9, 40)


def test_el_encabezado_con_espacios_de_mas_se_reconoce() -> None:
    s = solapa()
    s.filas[3] = [
        "Orden ",
        " Hora ",
        "Fecha",
        "Razón social",
        "Dirección ",
        "Teléfono",
        "Comentario",
    ]
    assert leer_hoja_de_ruta([s]).importable


def test_la_fecha_sin_anio_toma_el_anio_del_dia_de_importacion_y_avisa() -> None:
    s = solapa(paradas=0)
    s.filas.extend([parada(1, fecha="19/11"), parada(2, fecha="19/11")])
    lectura = leer_hoja_de_ruta([s], hoy=HOY)
    assert lectura.importable
    ruta = lectura.rutas[0]
    assert ruta.fecha == date(2026, 11, 19)
    assert "la fecha no dice el año: se tomó 2026 (RN-04)" in [a.motivo for a in ruta.advertencias]


def test_la_fecha_sin_anio_usa_el_anio_de_las_otras_filas_sin_avisar() -> None:
    s = solapa(paradas=0)
    s.filas.extend([parada(1, fecha="19/11"), parada(2, fecha=datetime(2025, 11, 19))])
    lectura = leer_hoja_de_ruta([s], hoy=HOY)
    assert lectura.importable
    ruta = lectura.rutas[0]
    assert ruta.fecha == date(2025, 11, 19)
    assert not any("no dice el año" in a.motivo for a in ruta.advertencias)


@pytest.mark.parametrize(
    ("titulo", "fecha", "hoy", "esperada"),
    [
        ("Ruta 02/01 - Sergio", "02/01", date(2026, 12, 31), date(2027, 1, 2)),
        ("Ruta 31/12 - Sergio", "31/12", date(2027, 1, 2), date(2026, 12, 31)),
        ("Ruta 09/12 - Sergio", "9/12", date(2026, 12, 8), date(2026, 12, 9)),
    ],
)
def test_la_fecha_sin_anio_cae_en_el_anio_mas_cercano(
    titulo: str, fecha: str, hoy: date, esperada: date
) -> None:
    s = solapa(titulo=titulo, paradas=0)
    s.filas.append(parada(1, fecha=fecha))
    lectura = leer_hoja_de_ruta([s], hoy=hoy)
    assert lectura.importable
    assert lectura.rutas[0].fecha == esperada


def test_la_fecha_sin_anio_tiene_que_coincidir_con_el_titulo() -> None:
    s = solapa(paradas=0)
    s.filas.extend([parada(1, fecha="20/11"), parada(2, fecha="19/11")])
    motivos = [e.motivo for e in leer_hoja_de_ruta([s], hoy=HOY).errores]
    assert motivos == ["la fecha no coincide con el título (RN-04)"]


def test_la_fecha_sin_anio_y_sin_dia_de_referencia_es_un_error() -> None:
    s = solapa(paradas=0)
    s.filas.append(parada(1, fecha="19/11"))
    assert errores_de(leer_hoja_de_ruta([s])) == [
        "Solapa 'Hoja 1': la fecha no dice el año y no se pudo deducir: usá dd/mm/aa (RN-04)"
    ]


def test_29_de_febrero_sin_anio_busca_un_anio_bisiesto_cercano() -> None:
    s = solapa(titulo="Ruta 29/02 - Sergio", paradas=0)
    s.filas.append(parada(1, fecha="29/02"))
    lectura = leer_hoja_de_ruta([s], hoy=date(2028, 2, 27))
    assert lectura.rutas[0].fecha == date(2028, 2, 29)


@pytest.mark.parametrize(
    "fecha", ["19/11/26", "19/11/2026", datetime(2026, 11, 19), date(2026, 11, 19)]
)
def test_siguen_valiendo_las_fechas_con_anio(fecha: Any) -> None:
    s = solapa(paradas=0)
    s.filas.append(parada(1, fecha=fecha))
    lectura = leer_hoja_de_ruta([s], hoy=HOY)
    assert lectura.importable
    assert lectura.rutas[0].fecha == date(2026, 11, 19)
    assert not any("no dice el año" in a.motivo for a in lectura.rutas[0].advertencias)
