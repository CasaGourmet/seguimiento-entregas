"""Tablero del día (HU-03; SRS RF-10): textos y estados que se muestran por ruta y por parada.

Funciones puras: sin base de datos ni web (RNF-31).
"""

from collections.abc import Iterable, Mapping, Sequence
from enum import StrEnum

from seguimiento.dominio.entidades import Cobro, EstadoParada, FormaPago
from seguimiento.dominio.tipo_cliente import TipoCliente, grupo_de


class EstadoAviso(StrEnum):
    PENDIENTE = "PENDIENTE"
    ENVIADO = "ENVIADO"
    DESACTIVADO = "DESACTIVADO"
    SIN_TELEFONO = "SIN_TELEFONO"


TEXTO_AVISO = {
    EstadoAviso.PENDIENTE: "Pendiente",
    EstadoAviso.ENVIADO: "Enviado",
    EstadoAviso.DESACTIVADO: "Desactivado",
    EstadoAviso.SIN_TELEFONO: "Sin teléfono",
}

TEXTO_ESTADO = {
    EstadoParada.PROGRAMADA: "Programada",
    EstadoParada.EN_CAMINO: "En camino",
    EstadoParada.LLEGANDO: "Llegando",
    EstadoParada.ENTREGADA: "Entregada",
    EstadoParada.NO_ENTREGADA: "No entregada",
    EstadoParada.QUITADA: "Quitada",
}

# Orden y texto (singular, plural) del resumen: "3 entregadas, 1 llegando, 22 en camino".
_RESUMEN: tuple[tuple[EstadoParada, str, str], ...] = (
    (EstadoParada.ENTREGADA, "entregada", "entregadas"),
    (EstadoParada.NO_ENTREGADA, "no entregada", "no entregadas"),
    (EstadoParada.LLEGANDO, "llegando", "llegando"),
    (EstadoParada.EN_CAMINO, "en camino", "en camino"),
    (EstadoParada.PROGRAMADA, "programada", "programadas"),
    (EstadoParada.QUITADA, "quitada", "quitadas"),
)


def ordenes_faltantes(ordenes: Iterable[int]) -> list[int]:
    """Números que saltea la numeración de una ruta (de 1 al mayor orden).

    La hoja trae filas que no son un pedido (un trámite, un retiro) y no se cargan: dejan un
    hueco. El orden 0 (viaje previo, antes de salir) no cuenta en la numeración.
    """
    presentes = {o for o in ordenes if o >= 1}
    if not presentes:
        return []
    return [n for n in range(1, max(presentes) + 1) if n not in presentes]


def texto_ordenes_faltantes(faltantes: Sequence[int]) -> str | None:
    """'Falta el orden 1 en la hoja: no es un pedido'; None si no falta ninguno."""
    if not faltantes:
        return None
    if len(faltantes) == 1:
        return f"Falta el orden {faltantes[0]} en la hoja: no es un pedido"
    numeros = [str(n) for n in faltantes]
    lista = f"{', '.join(numeros[:-1])} y {numeros[-1]}"
    return f"Faltan los órdenes {lista} en la hoja: no son pedidos"


def estado_aviso(*, tiene_telefono: bool, aviso_activo: bool, enviado: bool = False) -> EstadoAviso:
    """Estado del aviso de una parada (RN-08).

    Sin teléfono válido el aviso no existe. Con teléfono, "enviado" gana sobre lo demás;
    después se distingue el desactivado a mano del pendiente. El envío lo registra HU-13.
    """
    if not tiene_telefono:
        return EstadoAviso.SIN_TELEFONO
    if enviado:
        return EstadoAviso.ENVIADO
    return EstadoAviso.PENDIENTE if aviso_activo else EstadoAviso.DESACTIVADO


def texto_pago(forma_pago: FormaPago, cobro: Cobro) -> str:
    """Forma de pago y, solo en efectivo, cómo va el cobro (RN-13)."""
    if forma_pago is FormaPago.EFECTIVO:
        detalle = {Cobro.SI: "cobrado", Cobro.NO: "no cobrado"}.get(cobro, "cobro sin dato")
        return f"Efectivo · {detalle}"
    return {
        FormaPago.TRANSFERENCIA: "Transferencia",
        FormaPago.ABONADO: "Abonado",
    }.get(forma_pago, "Sin dato")


def resumen_estados(conteo: Mapping[EstadoParada, int]) -> str:
    """'3 entregadas, 1 llegando, 22 en camino'; los estados en cero no se nombran."""
    partes = [
        f"{n} {singular if n == 1 else plural}"
        for estado, singular, plural in _RESUMEN
        if (n := conteo.get(estado, 0)) > 0
    ]
    return ", ".join(partes) if partes else "Sin paradas"


TEXTO_TIPO = {
    TipoCliente.PARTICULAR: "Particular",
    TipoCliente.CONSUMIDOR_FINAL: "Consumidor final",
    TipoCliente.MAYORISTA: "Mayorista",
    TipoCliente.REVENDEDOR: "Revendedor",
}
GRUPO_SIN_CLASIFICAR = "SIN_CLASIFICAR"


def insignia_tipo(tipo: TipoCliente | None) -> str:
    """La letra de la insignia del tablero: P, C, M, R o '?' si la parada no está clasificada."""
    return tipo.value if tipo is not None else "?"


def texto_tipo(tipo: TipoCliente | None) -> str:
    """Nombre del tipo para lectores de pantalla y ayuda emergente."""
    return TEXTO_TIPO[tipo] if tipo is not None else "Sin clasificar"


def grupo_tablero(tipo: TipoCliente | None) -> str:
    """Grupo del filtro: AUTOMATICO (P y C), MANUAL (M y R) o SIN_CLASIFICAR.

    Una parada sin clasificar se avisa a mano igual que M y R (RN-21), pero acá se separa para
    que se vea y se pueda corregir en la hoja. Nunca sale un aviso automático sin P o C clara.
    """
    if tipo is None:
        return GRUPO_SIN_CLASIFICAR
    return grupo_de(tipo).value


def sin_clasificar(tipos: Iterable[TipoCliente | None]) -> int:
    """Cuántas paradas no tienen tipo."""
    return sum(1 for t in tipos if t is None)


def texto_sin_clasificar(cantidad: int) -> str | None:
    """'1 parada sin clasificar: se avisa a mano'; None si no hay ninguna."""
    if cantidad <= 0:
        return None
    sujeto = "1 parada sin clasificar" if cantidad == 1 else f"{cantidad} paradas sin clasificar"
    return f"{sujeto}: se avisan a mano. Poné la letra en la columna Tipo de la hoja y reimportala."
