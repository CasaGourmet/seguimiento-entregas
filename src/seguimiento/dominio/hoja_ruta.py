"""Lector de la hoja de ruta (CU-02, RN-01 a RN-06).

El formato real cambia de un día a otro (lo arma un asistente a partir de Bondarea), así que el
lector es tolerante donde ya se vieron variantes (HU-02b, hojas reales del 19 al 26/11/2026):
  * Título: "Ruta dd/mm - X (salida H:MM lugar) - N entregas", "Ruta dd/mm -- Día -- Chofer: X
    -- Salida H:MM de lugar" (con guiones largos) o "Ruta dd/mm - X (sale H:MM de lugar;
    termina ...) - N entregas". La hora de salida y "N entregas" son opcionales.
  * Columna "Dirección" en lugar de "Dirección para entrega".
  * Solapas que no son rutas (por ejemplo "Pedidos Bondarea") se ignoran y se avisa.
  * Paradas sin comprobante (un trámite, un retiro): se cargan igual con un código provisorio
    (SCddmm-repartidor-orden) y se avisa; nunca frenan la importación (10/12/2026).
  * Columna "Hora" en lugar de "Hora aprox." (hoja real del 09/12/2026).
  * Fecha "dd/mm" sin año (hoja real del 09/12/2026): el año se toma de las otras filas que lo
    traen; si ninguna lo trae, del día de la importación (el año que deja la ruta más cerca de
    ese día, para que una hoja del 02/01 cargada el 31/12 caiga en el año siguiente).

Funciones puras: reciben las solapas ya leídas del Excel (listas de filas con los valores de las
celdas) y devuelven las rutas o la lista completa de errores. Sin base de datos ni web (RNF-31).
Si en el futuro cambia el formato del Excel, se adapta solo este módulo (SRS §14.1).

Las filas de los errores son las de Excel (la primera fila de la solapa es la 1).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

from seguimiento.dominio.comentario import (
    ComentarioInterpretado,
    ComentarioInvalido,
    detectar_forma_pago,
    es_reprogramado,
    interpretar_comentario,
)
from seguimiento.dominio.entidades import FormaPago, normalizar_repartidor
from seguimiento.dominio.telefono import normalizar_telefono
from seguimiento.dominio.texto import normalizar
from seguimiento.dominio.tipo_cliente import TipoCliente, resolver_tipo

FILAS_PARA_EL_TITULO = 5  # RN-02: el título está dentro de las primeras 5 filas
FILAS_PARA_EL_ENCABEZADO = 20  # el encabezado se busca cerca del principio

COLUMNAS = (
    "Orden",
    "Hora aprox.",
    "Fecha",
    "Razón social",
    "Dirección para entrega",
    "Teléfono",
    "Comentario",
)

# Alias aceptados por columna (comparados ya normalizados, ver `_columna`).
_ALIAS = {
    "Hora aprox.": ("hora", "hora aproximada"),
    "Dirección para entrega": ("direccion",),
}

_INICIO_TITULO = re.compile(r"^Ruta\s+(\d{1,2})/(\d{1,2})(?![/\d])\s*(.*)$", re.IGNORECASE)
_SALIDA = re.compile(
    r"\b(?:salida|sale)\s*:?\s*(?:a\s+las\s+)?(\d{1,2})[:.](\d{2})\s*(?:hs?\b\.?)?\s*"
    r"(?:(?:de|desde)\s+)?([^;()\u2014\u2013]*)",
    re.IGNORECASE,
)
_ENTREGAS = re.compile(r"\b(\d+)\s+entregas?\b", re.IGNORECASE)
_CHOFER = re.compile(
    r"\b(?:chofer|repartidor)\s*:\s*([^\u2014\u2013;()]+?)\s*(?:[-\u2014\u2013;(]|$)", re.IGNORECASE
)
_SEPARADOR = re.compile(r"\s+[-\u2014\u2013]\s+")
_PARENTESIS = re.compile(r"\([^)]*\)")
_DIAS = {"lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"}
_HORA = re.compile(r"^(\d{1,2}):(\d{2})(?::\d{2})?$")
_FECHA = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})$")
_FECHA_SIN_ANIO = re.compile(r"^(\d{1,2})/(\d{1,2})$")
_ENTERO = re.compile(r"^\d+$")


@dataclass(frozen=True)
class Solapa:
    """Una hoja del Excel: su nombre y sus filas (cada una, la lista de valores de sus celdas)."""

    nombre: str
    filas: Sequence[Sequence[Any]]


@dataclass(frozen=True)
class ErrorImportacion:
    """Algo que impide importar. `fila` es la de Excel; sin fila, es un error de la solapa."""

    solapa: str | None
    fila: int | None
    motivo: str

    @property
    def texto(self) -> str:
        if self.solapa is None:
            return self.motivo
        lugar = f"Solapa '{self.solapa}'"
        if self.fila is not None:
            lugar += f", fila {self.fila}"
        return f"{lugar}: {self.motivo}"


@dataclass(frozen=True)
class Advertencia:
    """Algo que se avisa pero no impide importar (RN-06)."""

    fila: int | None
    motivo: str


@dataclass(frozen=True)
class ParadaLeida:
    fila: int
    orden: int
    hora: time | None
    cliente: str
    direccion: str
    localidad: str | None
    telefono: str | None  # 10 dígitos si es válido (RN-09), si no None
    comprobante: str
    forma_pago: FormaPago
    reprogramado: bool
    comentario: str  # completo, tal cual (RN-05 d)
    tipo_cliente: TipoCliente | None = None  # None = sin clasificar (se avisa a mano)


@dataclass(frozen=True)
class RutaLeida:
    solapa: str
    fecha: date
    repartidor: str
    hora_salida: time | None
    lugar_salida: str | None
    entregas_declaradas: int | None
    paradas: tuple[ParadaLeida, ...]
    advertencias: tuple[Advertencia, ...]
    sin_columna_tipo: bool = False  # la solapa no trae la columna "Tipo" (se avisa a mano)


@dataclass(frozen=True)
class Lectura:
    rutas: tuple[RutaLeida, ...] = ()
    errores: tuple[ErrorImportacion, ...] = field(default=())
    ignoradas: tuple[str, ...] = ()  # solapas que no parecen una ruta (RN-01)

    @property
    def importable(self) -> bool:
        """Sin un solo error y con al menos una ruta (RF-06)."""
        return not self.errores and bool(self.rutas)


def localidad_de(direccion: str) -> str | None:
    """La localidad, al final de la dirección (RN-14); si no se reconoce, None.

    Es el texto después del último " - " ("Calle 123 - Martínez"). Si no hay guion, el texto
    después de la última coma ("Calle 123, Don Torcuato", hoja real del 09/12/2026), siempre que
    no tenga números: así "Calle 123, Depto 4B" no da "Depto 4B" como localidad.
    """
    if " - " in direccion:
        resto = direccion.rsplit(" - ", 1)[1].strip()
        return resto or None
    if "," not in direccion:
        return None
    resto = direccion.rsplit(",", 1)[1].strip(" .")
    if not resto or re.search(r"\d", resto) or not re.search(r"[^\W\d_]", resto):
        return None
    return resto


def _texto(valor: Any) -> str:
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))  # un teléfono numérico en Excel llega como número
    return " ".join(str(valor).split())


def _columna(nombre: str) -> str:
    return normalizar(nombre).rstrip(". ")


def _entero(valor: Any) -> int | None:
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, float) and valor.is_integer():
        return int(valor)
    if isinstance(valor, str) and _ENTERO.match(valor.strip()):
        return int(valor.strip())
    return None


def _hora(texto: str) -> time | None:
    m = _HORA.match(texto)
    if m is None:
        return None
    horas, minutos = int(m.group(1)), int(m.group(2))
    if horas > 23 or minutos > 59:
        return None
    return time(horas, minutos)


def _hora_de_celda(valor: Any) -> time | None:
    """Hora de una celda: texto "H:MM", hora de Excel o fracción de día. None si no se entiende."""
    if isinstance(valor, datetime):
        return time(valor.hour, valor.minute)
    if isinstance(valor, time):
        return time(valor.hour, valor.minute)
    if isinstance(valor, int | float) and not isinstance(valor, bool) and 0 <= valor < 1:
        minutos = round(valor * 24 * 60)
        return time(minutos // 60 % 24, minutos % 60)
    return _hora(_texto(valor))


def _fecha_de_celda(valor: Any) -> date | None:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    m = _FECHA.match(_texto(valor))
    if m is None:
        return None
    anio = int(m.group(3))
    anio = anio + 2000 if anio < 100 else anio
    try:
        return date(anio, int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def _dia_y_mes_de_celda(valor: Any) -> tuple[int, int] | None:
    """Fecha "dd/mm" sin año (texto). None si la celda no tiene esa forma."""
    if isinstance(valor, date | datetime):
        return None
    m = _FECHA_SIN_ANIO.match(_texto(valor))
    if m is None:
        return None
    dia, mes = int(m.group(1)), int(m.group(2))
    if not (1 <= dia <= 31 and 1 <= mes <= 12):
        return None
    return dia, mes


def anio_mas_cercano(dia: int, mes: int, hoy: date) -> int | None:
    """El año que deja el dd/mm más cerca de `hoy` (el anterior, el mismo o el siguiente).

    Así una hoja del 02/01 importada el 31/12 cae en el año siguiente, y una del 31/12 importada
    el 02/01 (una reimportación tardía), en el anterior. None si el día no existe en ninguno.
    """
    candidatos = []
    for anio in (hoy.year - 1, hoy.year, hoy.year + 1):
        try:
            candidatos.append(date(anio, mes, dia))
        except ValueError:
            continue
    if not candidatos:
        return None
    return min(candidatos, key=lambda f: abs((f - hoy).days)).year


def _vacia(solapa: Solapa) -> bool:
    return all(_texto(celda) == "" for fila in solapa.filas for celda in fila)


@dataclass(frozen=True)
class Titulo:
    """Lo que dice el título de la solapa (RN-02)."""

    dia: int
    mes: int
    repartidor: str
    salida: time | None
    lugar: str | None
    entregas: int | None


def comprobante_provisorio(titulo: Titulo, orden: int) -> str:
    """Código para una parada sin comprobante: SC + ddmm + repartidor + orden (≤ 30 letras)."""
    repartidor = re.sub(r"[^a-z0-9]", "", normalizar_repartidor(titulo.repartidor).casefold())
    return f"SC{titulo.dia:02d}{titulo.mes:02d}-{repartidor[:12] or 'ruta'}-{orden}"


def _es_titulo(texto: str) -> bool:
    return _INICIO_TITULO.match(texto) is not None


def interpretar_titulo(texto: str) -> Titulo | str:
    """El título interpretado, o el motivo por el que no se pudo (texto para el usuario)."""
    m = _INICIO_TITULO.match(" ".join(texto.split()))
    if m is None:
        return "el título tiene que empezar con 'Ruta dd/mm'"
    dia, mes, resto = int(m.group(1)), int(m.group(2)), m.group(3)
    if not (1 <= dia <= 31 and 1 <= mes <= 12):
        return "el título tiene una fecha inválida"

    salida = lugar = None
    s = _SALIDA.search(resto)
    if s is not None:
        horas, minutos = int(s.group(1)), int(s.group(2))
        if horas > 23 or minutos > 59:
            return "el título tiene una hora de salida inválida"
        salida = time(horas, minutos)
        lugar = re.sub(r"\s*-\s*\d+\s+entregas?\b.*$", "", s.group(3), flags=re.IGNORECASE)
        lugar = lugar.strip(" -,.") or None

    entregas = _ENTREGAS.search(resto)

    chofer = _CHOFER.search(resto)
    repartidor = chofer.group(1).strip() if chofer else _repartidor_por_partes(resto)
    if not repartidor or not re.search(r"[^\W\d_]", repartidor):
        return "el título no dice el repartidor"
    return Titulo(
        dia,
        mes,
        repartidor,
        salida,
        lugar[:120] if lugar else None,
        int(entregas.group(1)) if entregas else None,
    )


def _repartidor_por_partes(resto: str) -> str | None:
    """Primer tramo del título que no es el día, la salida ni la cantidad de entregas."""
    sin_parentesis = _PARENTESIS.sub(" ", resto)
    limpio = re.sub(r"^\s*[-\u2014\u2013:]\s*", "", sin_parentesis)
    for parte in _SEPARADOR.split(" " + limpio + " "):
        parte = parte.strip(" -\u2014\u2013")
        if not parte or normalizar(parte) in _DIAS:
            continue
        if re.fullmatch(r"\d+\s+entregas?", parte, re.IGNORECASE):
            continue
        if re.match(r"(?:salida|sale)\b", parte, re.IGNORECASE):
            continue
        return parte[:120]
    return None


def _buscar_titulo(solapa: Solapa, errores: list[ErrorImportacion]) -> Titulo | None:
    for numero, fila in enumerate(solapa.filas[:FILAS_PARA_EL_TITULO], start=1):
        for celda in fila:
            texto = _texto(celda)
            if not _es_titulo(texto):
                continue
            titulo = interpretar_titulo(texto)
            if isinstance(titulo, str):
                errores.append(ErrorImportacion(solapa.nombre, numero, f"{titulo} (RN-02)"))
                return None
            return titulo
    errores.append(
        ErrorImportacion(
            solapa.nombre,
            None,
            "no se encontró el título de la ruta (una celda que empiece con 'Ruta dd/mm', con "
            "el repartidor) en las primeras 5 filas (RN-02)",
        )
    )
    return None


def _parece_una_ruta(solapa: Solapa) -> bool:
    """Tiene un título de ruta o una fila de encabezado con "Orden" (RN-01)."""
    titulo = any(
        _es_titulo(_texto(c)) for fila in solapa.filas[:FILAS_PARA_EL_TITULO] for c in fila
    )
    encabezado = any(
        _columna(_texto(c)) == "orden"
        for fila in solapa.filas[:FILAS_PARA_EL_ENCABEZADO]
        for c in fila
    )
    return titulo or encabezado


def _buscar_encabezado(
    solapa: Solapa, errores: list[ErrorImportacion]
) -> tuple[int, dict[str, int]] | None:
    """Fila del encabezado (índice desde 0) y la posición de cada columna."""
    for indice, fila in enumerate(solapa.filas[:FILAS_PARA_EL_ENCABEZADO]):
        nombres = [_columna(_texto(c)) for c in fila]
        if "orden" not in nombres:
            continue
        posiciones = {}
        faltan = []
        for esperado in COLUMNAS:
            claves = (_columna(esperado), *_ALIAS.get(esperado, ()))
            encontrada = next((nombres.index(c) for c in claves if c in nombres), None)
            if encontrada is None:
                faltan.append(esperado)
            else:
                posiciones[esperado] = encontrada
        for nombre in faltan:
            errores.append(
                ErrorImportacion(solapa.nombre, indice + 1, f"falta la columna {nombre} (RN-03)")
            )
        if faltan:
            return None
        # Columna opcional "Tipo" (P, C, M, R). Por encabezado; si no está, la columna B cuando su
        # encabezado está vacío. Sin columna, el tipo se busca en el comentario.
        if "tipo" in nombres:
            posiciones["Tipo"] = nombres.index("tipo")
        elif len(nombres) > 1 and nombres[1] == "" and 1 not in posiciones.values():
            posiciones["Tipo"] = 1
        orden_real = [posiciones[c] for c in COLUMNAS]
        if orden_real != sorted(orden_real):
            errores.append(
                ErrorImportacion(
                    solapa.nombre,
                    indice + 1,
                    "las columnas no están en el orden esperado: "
                    + ", ".join(COLUMNAS)
                    + " (RN-03)",
                )
            )
            return None
        return indice, posiciones
    errores.append(
        ErrorImportacion(
            solapa.nombre,
            None,
            "no se encontró el encabezado (Orden, Hora aprox., Fecha, Razón social, "
            "Dirección para entrega, Teléfono, Comentario) (RN-03)",
        )
    )
    return None


def _celda(fila: Sequence[Any], posicion: int) -> Any:
    return fila[posicion] if posicion < len(fila) else None


def leer_hoja_de_ruta(solapas: Sequence[Solapa], hoy: date | None = None) -> Lectura:
    """Lee todas las solapas. Si hay un solo error, `rutas` queda vacía (RF-06).

    El comprobante no puede repetirse en todo el archivo, aunque esté en otra solapa (RN-05 a).
    `hoy` (fecha de Argentina) sirve solo para deducir el año cuando ninguna fila lo trae
    (fechas "dd/mm"); sin `hoy`, eso es un error.
    """
    errores: list[ErrorImportacion] = []
    rutas: list[RutaLeida] = []
    vistos: dict[str, tuple[str, int]] = {}  # comprobante -> (solapa, fila)
    identidades: dict[tuple[date, str], str] = {}  # (fecha, repartidor normalizado) -> solapa
    ignoradas: list[str] = []

    for solapa in solapas:
        if _vacia(solapa):
            continue  # RN-01
        if not _parece_una_ruta(solapa):
            ignoradas.append(solapa.nombre)  # RN-01: por ejemplo "Pedidos Bondarea"
            continue
        ruta = _leer_solapa(solapa, vistos, errores, hoy)
        if ruta is None:
            continue
        clave = (ruta.fecha, normalizar_repartidor(ruta.repartidor))
        if clave in identidades:
            errores.append(
                ErrorImportacion(
                    solapa.nombre,
                    None,
                    f"la ruta del {ruta.fecha:%d/%m} de {ruta.repartidor} ya está en la solapa "
                    f"'{identidades[clave]}' (RN-07)",
                )
            )
            continue
        identidades[clave] = solapa.nombre
        rutas.append(ruta)

    if not rutas and not errores:
        motivo = (
            "ninguna solapa parece una hoja de ruta (falta el título 'Ruta dd/mm' y el "
            "encabezado con 'Orden')"
            if ignoradas
            else "el archivo no tiene ninguna solapa con datos"
        )
        errores.append(ErrorImportacion(None, None, motivo))
    if errores:
        return Lectura(errores=tuple(errores), ignoradas=tuple(ignoradas))
    return Lectura(rutas=tuple(rutas), ignoradas=tuple(ignoradas))


def _leer_solapa(
    solapa: Solapa,
    vistos: dict[str, tuple[str, int]],
    errores: list[ErrorImportacion],
    hoy: date | None = None,
) -> RutaLeida | None:
    antes = len(errores)
    titulo = _buscar_titulo(solapa, errores)
    encabezado = _buscar_encabezado(solapa, errores)
    if titulo is None or encabezado is None:
        return None
    indice, col = encabezado

    leidas: list[ParadaLeida] = []
    advertencias: list[Advertencia] = []
    ordenes: set[int] = set()
    anio: int | None = None
    sin_anio = False  # alguna fila trae la fecha como "dd/mm"

    for posicion in range(indice + 1, len(solapa.filas)):
        fila = solapa.filas[posicion]
        orden = _entero(_celda(fila, col["Orden"]))
        if orden is None:
            break  # RN-04: de acá para abajo se ignora todo
        numero = posicion + 1

        def error(motivo: str, numero: int = numero) -> None:
            errores.append(ErrorImportacion(solapa.nombre, numero, motivo))

        if orden < 0:
            error("el orden no puede ser negativo (RN-04)")
        elif orden in ordenes:
            error(f"el orden {orden} está repetido (RN-04)")
        ordenes.add(orden)

        comentario_crudo = _celda(fila, col["Comentario"])
        comentario = "" if comentario_crudo is None else str(comentario_crudo).strip()
        provisorio = False
        try:
            interpretado = interpretar_comentario(comentario)
        except ComentarioInvalido:
            provisorio = True
            # Un trámite ("ir a pagar"), un retiro o una entrega sin factura en el comentario: se
            # carga igual, con un código propio (SC = sin comprobante), y se avisa (RN-04).
            interpretado = ComentarioInterpretado(
                comprobante=comprobante_provisorio(titulo, orden),
                forma_pago=detectar_forma_pago(comentario),
                reprogramado=es_reprogramado(comentario),
                texto=comentario,
            )
            advertencias.append(
                Advertencia(
                    numero,
                    f"sin comprobante en el comentario: se cargó igual con el código "
                    f"{interpretado.comprobante}; revisá la fila",
                )
            )

        crudo_fecha = _celda(fila, col["Fecha"])
        fecha = _fecha_de_celda(crudo_fecha)
        dia_y_mes = None if fecha is not None else _dia_y_mes_de_celda(crudo_fecha)
        fecha_valida = fecha is not None or dia_y_mes is not None
        if provisorio and _texto(crudo_fecha) == "":
            # Un trámite suele venir sin fecha: vale la del título.
            fecha_valida = True
            sin_anio = True
        elif dia_y_mes is not None:
            if dia_y_mes != (titulo.dia, titulo.mes):
                error("la fecha no coincide con el título (RN-04)")
            sin_anio = True
        elif fecha is None:
            error("la fecha falta o no tiene formato dd/mm, dd/mm/aa o dd/mm/aaaa (RN-04)")
        elif (fecha.day, fecha.month) != (titulo.dia, titulo.mes):
            error("la fecha no coincide con el título (RN-04)")
        elif anio is None:
            anio = fecha.year
        elif fecha.year != anio:
            error("la fecha tiene un año distinto al de las otras filas (RN-04)")

        crudo_hora = _celda(fila, col["Hora aprox."])  # o "Hora"
        hora = None
        if _texto(crudo_hora) == "" and not isinstance(crudo_hora, time | datetime):
            advertencias.append(Advertencia(numero, "sin hora aproximada"))
        else:
            hora = _hora_de_celda(crudo_hora)
            if hora is None and provisorio:
                advertencias.append(Advertencia(numero, "la hora aproximada no se entiende"))
            elif hora is None:
                error("la hora aproximada no tiene formato H:MM (RN-04)")

        cliente = _texto(_celda(fila, col["Razón social"]))
        direccion = _texto(_celda(fila, col["Dirección para entrega"]))
        if provisorio:
            # Sin comprobante se carga todo lo que haya: lo que falta se completa y se avisa.
            if not cliente:
                cliente = "(sin razón social)"
                advertencias.append(Advertencia(numero, "falta la razón social"))
            if not direccion:
                direccion = "(sin dirección)"
                advertencias.append(Advertencia(numero, "falta la dirección para entrega"))
        else:
            if not cliente:
                error("falta la razón social (RN-04)")
            if not direccion:
                error("falta la dirección para entrega (RN-04)")

        previo = vistos.get(interpretado.comprobante)
        if previo is not None:
            donde = (
                f"la fila {previo[1]}"
                if previo[0] == solapa.nombre
                else f"la fila {previo[1]} de la solapa '{previo[0]}'"
            )
            error(f"comprobante repetido: ya está en {donde} (RN-05)")
        else:
            vistos[interpretado.comprobante] = (solapa.nombre, numero)

        crudo_tipo = _celda(fila, col["Tipo"]) if "Tipo" in col else None
        tipo, motivo_tipo = resolver_tipo(
            None if crudo_tipo is None else str(crudo_tipo), interpretado.texto
        )
        # Con columna "Tipo" se avisa fila por fila; sin columna, una sola advertencia al final.
        if motivo_tipo is not None and "Tipo" in col:
            advertencias.append(Advertencia(numero, motivo_tipo))

        crudo_telefono = _texto(_celda(fila, col["Teléfono"]))
        telefono = normalizar_telefono(crudo_telefono)
        if telefono is None:
            motivo = (
                "sin teléfono, no se puede avisar"
                if not crudo_telefono
                else f"teléfono inválido ({crudo_telefono}), no se puede avisar"
            )
            advertencias.append(Advertencia(numero, motivo))

        if fecha_valida:
            leidas.append(
                ParadaLeida(
                    fila=numero,
                    orden=orden,
                    hora=hora,
                    cliente=cliente,
                    direccion=direccion,
                    localidad=localidad_de(direccion),
                    telefono=telefono,
                    comprobante=interpretado.comprobante,
                    forma_pago=FormaPago(interpretado.forma_pago.value),
                    reprogramado=interpretado.reprogramado,
                    comentario=interpretado.texto,
                    tipo_cliente=tipo,
                )
            )

    if not ordenes:
        errores.append(ErrorImportacion(solapa.nombre, None, "no hay ninguna parada (RN-04)"))
    elif not leidas and len(errores) == antes:
        errores.append(
            ErrorImportacion(solapa.nombre, None, "ninguna parada tiene comprobante (RN-04)")
        )
    if len(errores) > antes:
        return None
    if anio is None and sin_anio:
        # Ninguna fila trae el año: se deduce del día de la importación y se avisa.
        anio = anio_mas_cercano(titulo.dia, titulo.mes, hoy) if hoy is not None else None
        if anio is None:
            motivo = (
                "la fecha no dice el año y no se pudo deducir: usá dd/mm/aa (RN-04)"
                if hoy is None
                else "el título tiene una fecha inválida (RN-02)"
            )
            errores.append(ErrorImportacion(solapa.nombre, None, motivo))
            return None
        advertencias.insert(
            0, Advertencia(None, f"la fecha no dice el año: se tomó {anio} (RN-04)")
        )
    if anio is None:
        return None

    if titulo.salida is None:
        advertencias.insert(0, Advertencia(None, "el título no dice la hora de salida"))
    if titulo.entregas is not None and len(ordenes) != titulo.entregas:
        advertencias.insert(
            0,
            Advertencia(
                None,
                f"el título dice {titulo.entregas} entregas y la hoja tiene {len(ordenes)} paradas",
            ),
        )
    return RutaLeida(
        solapa=solapa.nombre,
        fecha=date(anio, titulo.mes, titulo.dia),
        repartidor=" ".join(titulo.repartidor.split()),
        hora_salida=titulo.salida,
        lugar_salida=titulo.lugar,
        entregas_declaradas=titulo.entregas,
        paradas=tuple(sorted(leidas, key=lambda p: p.orden)),
        advertencias=tuple(advertencias),
        sin_columna_tipo="Tipo" not in col,
    )
