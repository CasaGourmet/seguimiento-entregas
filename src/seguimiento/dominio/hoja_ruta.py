"""Lector de la hoja de ruta (CU-02, RN-01 a RN-06).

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

from seguimiento.dominio.comentario import ComentarioInvalido, interpretar_comentario
from seguimiento.dominio.entidades import FormaPago, normalizar_repartidor
from seguimiento.dominio.telefono import normalizar_telefono
from seguimiento.dominio.texto import normalizar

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

_TITULO = re.compile(
    r"^Ruta\s+(\d{1,2}/\d{1,2})\s*-\s*(.+?)\s*\(salida\s+(\d{1,2}:\d{2})\s+(.+)\)"
    r"\s*-\s*(\d+)\s+entregas$",
    re.IGNORECASE,
)
_HORA = re.compile(r"^(\d{1,2}):(\d{2})(?::\d{2})?$")
_FECHA = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})$")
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


@dataclass(frozen=True)
class RutaLeida:
    solapa: str
    fecha: date
    repartidor: str
    hora_salida: time
    lugar_salida: str
    entregas_declaradas: int
    paradas: tuple[ParadaLeida, ...]
    advertencias: tuple[Advertencia, ...]


@dataclass(frozen=True)
class Lectura:
    rutas: tuple[RutaLeida, ...] = ()
    errores: tuple[ErrorImportacion, ...] = field(default=())

    @property
    def importable(self) -> bool:
        """Sin un solo error y con al menos una ruta (RF-06)."""
        return not self.errores and bool(self.rutas)


def localidad_de(direccion: str) -> str | None:
    """El texto después del último " - " de la dirección (RN-14); si no hay, None."""
    if " - " not in direccion:
        return None
    resto = direccion.rsplit(" - ", 1)[1].strip()
    return resto or None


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


def _vacia(solapa: Solapa) -> bool:
    return all(_texto(celda) == "" for fila in solapa.filas for celda in fila)


@dataclass(frozen=True)
class _Titulo:
    dia: int
    mes: int
    repartidor: str
    salida: time
    lugar: str
    entregas: int
    fila: int


def _buscar_titulo(solapa: Solapa, errores: list[ErrorImportacion]) -> _Titulo | None:
    for numero, fila in enumerate(solapa.filas[:FILAS_PARA_EL_TITULO], start=1):
        for celda in fila:
            m = _TITULO.match(_texto(celda))
            if m is None:
                continue
            dia, mes = (int(p) for p in m.group(1).split("/"))
            salida = _hora(m.group(3))
            if salida is None or not (1 <= dia <= 31 and 1 <= mes <= 12):
                errores.append(
                    ErrorImportacion(
                        solapa.nombre, numero, "el título tiene una fecha u hora inválida (RN-02)"
                    )
                )
                return None
            return _Titulo(
                dia, mes, m.group(2).strip(), salida, m.group(4).strip(), int(m.group(5)), numero
            )
    errores.append(
        ErrorImportacion(
            solapa.nombre,
            None,
            "no se encontró el título 'Ruta dd/mm - Repartidor (salida HH:MM lugar) - N entregas' "
            "en las primeras 5 filas (RN-02)",
        )
    )
    return None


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
            clave = _columna(esperado)
            if clave in nombres:
                posiciones[esperado] = nombres.index(clave)
            else:
                faltan.append(esperado)
        for nombre in faltan:
            errores.append(
                ErrorImportacion(solapa.nombre, indice + 1, f"falta la columna {nombre} (RN-03)")
            )
        if faltan:
            return None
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


def leer_hoja_de_ruta(solapas: Sequence[Solapa]) -> Lectura:
    """Lee todas las solapas. Si hay un solo error, `rutas` queda vacía (RF-06).

    El comprobante no puede repetirse en todo el archivo, aunque esté en otra solapa (RN-05 a).
    """
    errores: list[ErrorImportacion] = []
    rutas: list[RutaLeida] = []
    vistos: dict[str, tuple[str, int]] = {}  # comprobante -> (solapa, fila)
    identidades: dict[tuple[date, str], str] = {}  # (fecha, repartidor normalizado) -> solapa

    for solapa in solapas:
        if _vacia(solapa):
            continue  # RN-01
        ruta = _leer_solapa(solapa, vistos, errores)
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
        errores.append(ErrorImportacion(None, None, "el archivo no tiene ninguna solapa con datos"))
    if errores:
        return Lectura(errores=tuple(errores))
    return Lectura(rutas=tuple(rutas))


def _leer_solapa(
    solapa: Solapa,
    vistos: dict[str, tuple[str, int]],
    errores: list[ErrorImportacion],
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

    for posicion in range(indice + 1, len(solapa.filas)):
        fila = solapa.filas[posicion]
        orden = _entero(_celda(fila, col["Orden"]))
        if orden is None:
            break  # RN-04: de acá para abajo se ignora todo
        numero = posicion + 1

        def error(motivo: str, numero: int = numero) -> None:
            errores.append(ErrorImportacion(solapa.nombre, numero, motivo))

        if orden < 1:
            error("el orden tiene que ser 1 o más (RN-04)")
        elif orden in ordenes:
            error(f"el orden {orden} está repetido (RN-04)")
        ordenes.add(orden)

        crudo_fecha = _celda(fila, col["Fecha"])
        fecha = _fecha_de_celda(crudo_fecha)
        if fecha is None:
            error("la fecha falta o no tiene formato dd/mm/aa (RN-04)")
        elif (fecha.day, fecha.month) != (titulo.dia, titulo.mes):
            error("la fecha no coincide con el título (RN-04)")
        elif anio is None:
            anio = fecha.year
        elif fecha.year != anio:
            error("la fecha tiene un año distinto al de las otras filas (RN-04)")

        crudo_hora = _celda(fila, col["Hora aprox."])
        hora = None
        if _texto(crudo_hora) == "" and not isinstance(crudo_hora, time | datetime):
            advertencias.append(Advertencia(numero, "sin hora aproximada"))
        else:
            hora = _hora_de_celda(crudo_hora)
            if hora is None:
                error("la hora aproximada no tiene formato H:MM (RN-04)")

        cliente = _texto(_celda(fila, col["Razón social"]))
        if not cliente:
            error("falta la razón social (RN-04)")
        direccion = _texto(_celda(fila, col["Dirección para entrega"]))
        if not direccion:
            error("falta la dirección para entrega (RN-04)")

        comentario_crudo = _celda(fila, col["Comentario"])
        comentario = "" if comentario_crudo is None else str(comentario_crudo).strip()
        try:
            interpretado = interpretar_comentario(comentario)
        except ComentarioInvalido:
            error("falta el comprobante en el comentario (RN-04, RN-05)")
            interpretado = None
        if interpretado is not None:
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

        crudo_telefono = _texto(_celda(fila, col["Teléfono"]))
        telefono = normalizar_telefono(crudo_telefono)
        if telefono is None:
            motivo = (
                "sin teléfono, no se puede avisar"
                if not crudo_telefono
                else f"teléfono inválido ({crudo_telefono}), no se puede avisar"
            )
            advertencias.append(Advertencia(numero, motivo))

        if interpretado is not None and fecha is not None:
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
                )
            )

    if not ordenes:
        errores.append(ErrorImportacion(solapa.nombre, None, "no hay ninguna parada (RN-04)"))
    if len(errores) > antes or anio is None:
        return None

    if len(ordenes) != titulo.entregas:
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
    )
