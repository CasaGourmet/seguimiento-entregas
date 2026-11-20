"""Genera los fixtures del Excel RUTA (TT-03).

Todos los datos son INVENTADOS (RNF-28): nombres, teléfonos, direcciones y
números de comprobante. Lo único que se copió de las hojas reales del 18/11 y
del 19/11/2026 es la ESTRUCTURA: filas de título, encabezado, tipos de celda
(todo texto), horas, formas de pago, restricciones horarias, "reprogramado",
paradas sin teléfono y el bloque de QR del final (acá con imágenes grises en
lugar de los QR reales, que tenían el recorrido real).

Uso (desde la raíz del repo):
    python tests/fixtures/generar_fixtures.py

Necesita openpyxl. Pillow es opcional (sin Pillow no se agregan las imágenes).
El script NUNCA lee las hojas reales: se puede correr en cualquier máquina.
"""

from __future__ import annotations

import copy
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

DIR = Path(__file__).resolve().parent

# Base del 19/11 (formato válido). Una fila por parada:
# (hora, razón social, dirección, teléfono, comentario)
# Teléfonos: 110000NNNN no está asignado en Argentina. Comprobantes: series
# 9xxx / 8xxx / 0009xxxx que no existen en Bondarea.
PARADAS_19_11 = [
    ("09:40", "Particular Ana Pérez", "Calle Ficticia 760, Depto 3C - Martínez", "1100000001",
     "NOP0999-00090001 - abona en efectivo - antes de 12 hs - portero: marcar 101 y tecla de llamada"),
    ("09:55", "Café del Ejemplo", "Pasaje Prueba 435 - Martínez", "1100000002", "FA0010-00008001 -"),
    ("10:10", "Particular Laura Gómez", "Calle Inventada 680 - Martínez", "1100000003",
     "NOP0999-00090002 - abona en efectivo - es un local comercial, abren a las 10 hs"),
    ("10:30", "Rosa Fernández", "Calle Modelo 883, Casa - Acassuso", "1100000004",
     "FB0010-00009001 - abonado - entre 10.30 y 12 hs"),
    ("10:50", "Jorge Ramírez", "Av. Siempre Verde 971, Dpto. 2 A - Olivos", "1100000005",
     "FB0010-00009002 - abonado"),
    ("11:05", "Particular Raúl Sosa", "Calle Demo 973, 7° piso dto 12 - CABA", "1100000006",
     "NOP0999-00090003 - abona en efectivo - antes de 13 hs"),
    ("11:20", "Particular Silvia Díaz", "Calle Muestra 138, Piso 9 C - CABA", "1100000007",
     "NOP0999-00090004 - abona en efectivo"),
    ("11:35", "Rotisería La Prueba", "Av. Ejemplo 289 - CABA", "", "NOP0999-00090005 -"),
    ("11:45", "Particular Carla Romero", "Calle Ficticia 686, 11 A - CABA", "1100000009",
     "NOP0999-00090006 - abona en efectivo"),
    ("12:00", "Particular Lucía Herrera", "Calle Imaginaria 895, Piso 8 - CABA", "1100000010",
     "FB0010-00009003 - abona en efectivo"),
    ("12:10", "Pedro Álvarez", "Pasaje Ensayo 306, Dpto. 3 - CABA", "1100000011",
     "FB0010-00009004 - abonado - antes de 15 hs"),
    ("12:30", "Norma Castro", "Calle Simulada 57, Dpto. 5 - CABA", "1100000012",
     "FB0010-00009005 - abona en efectivo - antes de 13 hs"),
    ("12:45", "Elena Beatriz Quiroga", "Calle Prueba 585, Dpto. PB A - CABA", "1100000013",
     "FB0010-00009006 - abonado"),
    ("13:05", "Martín López Herrera", "Calle Supuesta 964 - Villa Maipú", "1100000014",
     "FB0010-00009007 - abonado - reprogramado - antes de 16 hs"),
    ("13:30", "Graciela Inés Molina", "Calle Ejemplar 700 - CABA", "1100000015",
     "FB0010-00009008 - abona en efectivo"),
    ("13:50", "Particular Daniela Ortiz", "Dr. Falso 593, 2do B - CABA", "1100000016",
     "FB0010-00009009 - abonado - reprogramado"),
    ("14:05", "Bar Ficticio - Av. Central", "Av. Central 842 - CABA", "1100000017", "NOP0999-00090007 -"),
    ("14:20", "Sofía Medina", "Calle Modelo 359, Dpto. 4b - CABA", "1100000018",
     "FB0010-00009010 - abonado - antes de 16 hs"),
    ("14:35", "Pizzería Modelo - Recoleta", "Calle Ensayo 406 - CABA", "1100000019", "FA0010-00008002 -"),
    ("14:45", "Distribuidora Demo SA", "Calle Ilustrativa 367 - CABA", "1100000020", "NOP0999-00090008 -"),
    ("15:10", "Café Muestra Avellaneda", "Av. Prueba 411 - Avellaneda", "1100000021", "FA0010-00008003 -"),
    ("15:30", "Parrilla Inventada - Recoleta", "Calle Ficticia 588 - CABA", "", "NOP0999-00090009 -"),
    ("15:45", "Tomás Benítez", "Av. Ejemplo 310, Dpto. 7 C - CABA", "1100000023",
     "FB0010-00009011 - abona en efectivo - reprogramado"),
    ("16:00", "Ramón Acosta", "Calle Imaginaria 525, Dpto. 6B - CABA", "2940000024",
     "FB0010-00009012 - abonado"),
    ("16:15", "Esteban Pereyra", "Calle Simulada 979 - CABA", "1100000025",
     "FB0010-00009013 - abona en efectivo - a partir de 14:30 hs"),
    ("16:30", "Diner Ficticio - Costanera", "Av. Costanera Falsa 326 - CABA", "1100000026",
     "FA0010-00008004 -"),
]

ENCABEZADO = ["Orden", "Hora aprox.", "Fecha", "Razón social", "Dirección para entrega", "Teléfono", "Comentario"]
ANCHOS = {"A": 6.3, "B": 6.0, "C": 8.4, "D": 25.7, "E": 36.9, "F": 11.0, "G": 50.3}
SALIDA = "Besares 2063, Virreyes"  # depósito de Casa Gourmet (dato de la empresa, ya en el SRS)


def _titulo(fecha: str, repartidor: str, hora: str, n: int) -> str:
    return f"Ruta {fecha} - {repartidor} (salida {hora} {SALIDA}) - {n} entregas"


def _imagen_gris(ws, celda: str) -> None:
    """Rectángulo gris en lugar del QR real (el lector ignora todo lo de abajo)."""
    try:
        from openpyxl.drawing.image import Image as XLImage
        from PIL import Image
    except ImportError:
        return
    from io import BytesIO

    buf = BytesIO()
    Image.new("RGB", (64, 64), (200, 200, 200)).save(buf, format="PNG")
    buf.seek(0)
    img = XLImage(buf)
    img.width = img.height = 260
    ws.add_image(img, celda)


def hoja_ruta(ws, titulo: str | None, fecha_dma: str, paradas, *, encabezado=ENCABEZADO, qr=True,
              fechas=None) -> None:
    """Escribe una solapa con el layout del 19/11 (título B2, encabezado fila 4)."""
    for col, ancho in ANCHOS.items():
        ws.column_dimensions[col].width = ancho
    ws["B1"] = "Entregas a clientes"
    ws["B1"].font = Font(size=18)
    if titulo is not None:
        ws["B2"] = titulo
        ws["B2"].font = Font(bold=True, size=11)
    for i, nombre in enumerate(encabezado, start=1):
        c = ws.cell(row=4, column=i, value=nombre)
        c.font = Font(bold=True, size=10)
        c.alignment = Alignment(wrap_text=True)
    con_tel = "Teléfono" in encabezado
    for n, (hora, razon, direc, tel, coment) in enumerate(paradas, start=1):
        fila = 4 + n
        fecha = (fechas or {}).get(n, fecha_dma)
        valores = [n, hora, fecha, razon, direc] + ([tel] if con_tel else []) + [coment]
        for i, v in enumerate(valores, start=1):
            if v in ("", None):
                continue
            c = ws.cell(row=fila, column=i, value=v)
            c.font = Font(size=10)
            c.alignment = Alignment(wrap_text=True)
    if not qr:
        return
    fin = 4 + len(paradas)
    dia = fecha_dma[:5]
    ws.cell(row=fin + 1, column=1,
            value=f"Ruta {dia} - Google Maps: escanear cada código al empezar el tramo (arranca desde donde estés)")
    tramos = [paradas[i:i + 9] for i in range(0, len(paradas), 9)]
    cols = ["A", "E", "G"]
    inicio = 1
    for t, (tramo, col) in enumerate(zip(tramos, cols), start=1):
        fin_t = inicio + len(tramo) - 1
        ws[f"{col}{fin + 3}"] = f"Tramo {t}: paradas {inicio} a {fin_t}"
        _imagen_gris(ws, f"{col}{fin + 5}")
        ws[f"{col}{fin + 7}"] = "\n".join(f"{inicio + k}. {p[1]}" for k, p in enumerate(tramo))
        ws[f"{col}{fin + 7}"].alignment = Alignment(wrap_text=True, vertical="top")
        inicio = fin_t + 1
    ws.merge_cells(f"A{fin + 7}:D{fin + 7}")
    ws.row_dimensions[fin + 7].height = 130


def libro() -> Workbook:
    wb = Workbook()
    wb.properties.creator = "fixture TT-03"
    wb.properties.lastModifiedBy = "fixture TT-03"
    return wb


def guardar(wb: Workbook, nombre: str) -> None:
    wb.save(DIR / nombre)
    print("ok", nombre)


def valido_1_solapa() -> None:
    wb = libro()
    ws = wb.active
    ws.title = "Hoja 1"
    hoja_ruta(ws, _titulo("19/11", "Sergio", "9:30", 26), "19/11/26", PARADAS_19_11)
    guardar(wb, "valido_1_solapa_19-11.xlsx")


def valido_2_solapas() -> None:
    sergio = [
        ("09:40", "Particular Ana Pérez", "Calle Ficticia 760, Depto 3C - Martínez", "1100000101",
         "NOP0999-00090101 - abona en efectivo - antes de 12 hs"),
        ("10:10", "Café del Ejemplo", "Pasaje Prueba 435 - Martínez", "1100000102", "FA0010-00008101 -"),
        ("10:50", "Jorge Ramírez", "Av. Siempre Verde 971, Dpto. 2 A - Olivos", "1100000103",
         "FB0010-00009101 - transfiere - antes de 13 hs"),
        ("11:30", "Rotisería La Prueba", "Av. Ejemplo 289 - CABA", "", "NOP0999-00090102 -"),
        ("12:15", "Martín López Herrera", "Calle Supuesta 964 - Villa Maipú", "1100000105",
         "FB0010-00009102 - abonado - reprogramado - antes de 16 hs"),
    ]
    hernan = [
        ("09:55", "Particular Carla Romero", "Calle Ensayo 682 - San Isidro", "+54 9 11 0000-0201",
         "FB0010-00009201 - transferencia"),
        ("", "Pizzería Modelo - Pilar", "Ruta Ficticia 8 Km 52 - Pilar", "011 15 0000-0202",
         "FA0010-00008201 -"),
        ("11:20", "Particular Lucía Herrera", "Barrio Inventado, Lote 7 - Escobar", "11 5555",
         "NOP0999-00090201 - abona en efectivo - Dejar en la guardia"),
        ("12:00", "Distribuidora Demo SA", "Calle Ilustrativa 413 - Tigre", "15-0000-0204",
         "entregar en recepción - FB0010-00009202 - abonado"),
        ("12:40", "Sofía Medina", "Calle Modelo 869 - Garín", "1100000205",
         "FB0010-00009203 - abona en efectivo - reprogramado - entre las 10 y 13 hs"),
    ]
    wb = libro()
    ws1 = wb.active
    ws1.title = "Hoja 1"
    hoja_ruta(ws1, _titulo("20/11", "Sergio", "9:30", len(sergio)), "20/11/26", sergio)
    ws2 = wb.create_sheet("Hoja 2")
    hoja_ruta(ws2, _titulo("20/11", "Hernán", "9:45", len(hernan)), "20/11/2026", hernan)
    wb.create_sheet("Hoja 3")  # solapa vacía: se ignora (RN-01)
    guardar(wb, "valido_2_solapas_20-11.xlsx")


def _variante(nombre: str, *, titulo=True, encabezado=ENCABEZADO, cambios=None, fechas=None) -> None:
    paradas = copy.deepcopy(PARADAS_19_11)
    for orden, (campo, valor) in (cambios or {}).items():
        fila = list(paradas[orden - 1])
        fila[campo] = valor
        paradas[orden - 1] = tuple(fila)
    if encabezado is not ENCABEZADO:
        paradas = [(h, r, d, "", c) for h, r, d, _t, c in paradas]
    wb = libro()
    ws = wb.active
    ws.title = "Hoja 1"
    t = _titulo("19/11", "Sergio", "9:30", 26) if titulo else None
    hoja_ruta(ws, t, "19/11/26", paradas, encabezado=encabezado, fechas=fechas)
    guardar(wb, nombre)


def invalidos() -> None:
    sin_tel = [c for c in ENCABEZADO if c != "Teléfono"]
    _variante("invalido_sin_columna_telefono.xlsx", encabezado=sin_tel)
    _variante("invalido_sin_titulo.xlsx", titulo=False)
    # La parada 12 repite el comprobante de la parada 5.
    _variante("invalido_comprobante_repetido.xlsx",
              cambios={12: (4, "FB0010-00009002 - abona en efectivo - antes de 13 hs")})
    # La parada 10 dice 20/11 y el título 19/11.
    _variante("invalido_fecha_distinta.xlsx", fechas={10: "20/11/26"})
    # La parada 7 no tiene comprobante en Comentario.
    _variante("invalido_sin_comprobante.xlsx", cambios={7: (4, "abona en efectivo")})


def invalido_formato_viejo() -> None:
    """Layout del 18/11: título 'Ruta 18/11', encabezado en 2 filas, sin Hora aprox."""
    paradas = [
        ("Particular Ana Pérez", "Barrio Ficticio Los Robles F 3 1er piso - Tigre", "1100000301",
         "FB0010-00009301 - transfiere - antes de 12 hs"),
        ("Café del Ejemplo", "Colectora Inventada 731 - Don Torcuato", "1100000302", "FA0010-00008301 -"),
        ("Distribuidora Demo SA", "Calle Ficticia 20 - Parque Industrial Modelo - Tortuguitas", "1100000303",
         "NOP0999-00090301 -"),
        ("Logística Ejemplo", "Calle Inventada 461, Parque Modelo, Malvinas Argentinas", "1100000304",
         "FA0010-00008302 - transfiere - antes de 18 hs"),
        ("Kiosco Prueba Sucursal G", "Av. Ensayo y Calle Demo - Tortuguitas", "", "NOP0999-00090302 -"),
        ("Restaurante Muestra", "Panamericana Km 41 - Barrio Ficticio de Pilar", "1100000306",
         "NOP0999-00090303 -"),
        ("Jorge Ramírez", "Country Inventado, Fr 9 Lote 22 - Pilar", "1100000307",
         "FB0010-00009302 - abona en efectivo. entre las 10 y 13 hs"),
        ("Kiosco Prueba Sucursal C", "Calle Modelo 351 - Pilar", "", "NOP0999-00090304 -"),
        ("Particular Laura Gómez", "Calle Ejemplar 517. Country Ficticio. Lote 88 - La Lonja", "1100000309",
         "FB0010-00009303 - abonado"),
        ("Particular Raúl Sosa", "Calle Simulada 369, Del Viso, Pilar", "1100000310",
         "NOP0999-00090305 - abona en efectivo"),
        ("Rosa Fernández", "Calle Imaginaria 628 - Barrio Modelo, Garin", "1100000311",
         "FB0010-00009304 - abonado. antes de 14 hs"),
        ("Pizzería Modelo - Maschwitz", "Centro Comercial Ficticio, Ruta 9 - Maschwitz", "1100000312",
         "FA0010-00008303 -"),
        ("Particular Silvia Díaz", "Calle Demo 996 Torre 2 depto 105 - Ing. Maschwitz", "1100000313",
         "NOP0999-00090306 - abona en efectivo"),
        ("Almacén del Barrio Demo", "Barrio Cerrado Ficticio - Escobar", "1100000314", "NOP0999-00090307 -"),
        ("Pedro Álvarez", "Calle Ensayo 33, Dpto. 12 - Barrio Modelo - Pilar", "1100000315",
         "FB0010-00009305 - abonado"),
        ("Minimercado Prueba", "Calle Supuesta 413 - Barrio Ficticio - Zelaya", "1100000316",
         "NOP0999-00090308 -"),
        ("Particular Norma Castro", "Calle Ilustrativa 486 - Pilar", "1100000317",
         "NOP0999-00090309 - abona en efectivo"),
        ("Diner Ficticio - Moreno", "Av. Inventada 129 - colectora sur - La Reja", "1100000318",
         "FA0010-00008304 -"),
        ("Pizzería Modelo - Bella Vista", "Av. Ficticia 921, Piso 2 Local 31 - Los Polvorines", "1100000319",
         "FA0010-00008305 -"),
        ("Sofía Medina", "Calle Prueba 398, Lote 41 Barrio Modelo - Malvinas Argentinas", "1100000320",
         "FB0010-00009306 - abonado,  Dejar en la guardia"),
        ("Café Muestra Nordelta", "Av. Ejemplo 546. Shopping Ficticio - Nordelta", "1100000321",
         "NOP0999-00090310 - Abre 10.30 am"),
    ]
    wb = libro()
    ws = wb.active
    ws.title = "Hoja 1"
    for col, ancho in {"A": 6.3, "B": 8.4, "C": 25.7, "D": 36.9, "E": 11.0, "F": 50.3}.items():
        ws.column_dimensions[col].width = ancho
    ws["B1"] = "Entregas a clientes"
    ws["B1"].font = Font(size=18)
    ws["B2"] = "Ruta 18/11"
    ws["B2"].font = Font(bold=True, size=11)
    ws["A4"], ws["B4"], ws["C4"] = "Orden", "Fecha", "Cliente"
    for c, v in zip("CDEF", ["Razón social", "Dirección para entrega (línea 1)", "Teléfono", "Comentario"]):
        ws[f"{c}5"] = v
    for c in ("A4", "B4", "C4", "C5", "D5", "E5", "F5"):
        ws[c].font = Font(bold=True, size=10)
    ws.merge_cells("A4:A5")
    ws.merge_cells("B4:B5")
    for n, (razon, direc, tel, coment) in enumerate(paradas, start=1):
        fila = 5 + n
        for col, v in zip("ABCDEF", [n, "18/11/26", razon, direc, tel, coment]):
            if v != "":
                ws[f"{col}{fila}"] = v
    guardar(wb, "invalido_formato_viejo_18-11.xlsx")


if __name__ == "__main__":
    valido_1_solapa()
    valido_2_solapas()
    invalidos()
    invalido_formato_viejo()
