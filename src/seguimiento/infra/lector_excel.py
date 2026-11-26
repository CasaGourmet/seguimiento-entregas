"""Lee un .xlsx en memoria y entrega sus solapas al lector de dominio (RNF-23).

El archivo nunca se escribe en disco: se trabaja sobre los bytes recibidos y se descartan.
"""

import zipfile
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from seguimiento.dominio.hoja_ruta import Solapa

TAMANO_MAXIMO = 5 * 1024 * 1024  # una hoja de 60 paradas pesa decenas de KB
FILAS_MAXIMAS = 2000  # más que cualquier ruta real; evita hojas con millones de filas vacías
_FIRMA_ZIP = b"PK\x03\x04"


class ArchivoInvalido(ValueError):
    """El archivo no es un .xlsx que se pueda leer; el mensaje se le muestra al usuario."""


def leer_solapas(contenido: bytes) -> list[Solapa]:
    if len(contenido) > TAMANO_MAXIMO:
        raise ArchivoInvalido("el archivo pesa más de 5 MB")
    if not contenido.startswith(_FIRMA_ZIP):
        raise ArchivoInvalido("el archivo no es un Excel .xlsx")
    try:
        libro = load_workbook(BytesIO(contenido), read_only=True, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, ValueError, OSError) as error:
        raise ArchivoInvalido("el archivo no es un Excel .xlsx válido") from error
    try:
        solapas = []
        for hoja in libro.worksheets:
            filas = []
            for fila in hoja.iter_rows(max_row=FILAS_MAXIMAS, values_only=True):
                filas.append(list(fila))
            solapas.append(Solapa(hoja.title, filas))
        return solapas
    finally:
        libro.close()
