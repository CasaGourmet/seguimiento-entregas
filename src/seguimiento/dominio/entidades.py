"""Vocabulario del modelo de dominio (SRS §10 y §16). Python puro, sin base de datos."""

from enum import StrEnum

from seguimiento.dominio.texto import normalizar


class EstadoParada(StrEnum):
    PROGRAMADA = "PROGRAMADA"
    EN_CAMINO = "EN_CAMINO"
    LLEGANDO = "LLEGANDO"
    ENTREGADA = "ENTREGADA"
    NO_ENTREGADA = "NO_ENTREGADA"
    QUITADA = "QUITADA"


class EstadoRuta(StrEnum):
    PROGRAMADA = "PROGRAMADA"
    EN_CAMINO = "EN_CAMINO"
    CERRADA = "CERRADA"


class ResolucionPedido(StrEnum):
    """Solo se usa después de una NO_ENTREGADA (§10.1)."""

    NINGUNA = "NINGUNA"
    A_REPROGRAMAR = "A_REPROGRAMAR"
    DEVUELTO = "DEVUELTO"


class FormaPago(StrEnum):
    EFECTIVO = "EFECTIVO"
    TRANSFERENCIA = "TRANSFERENCIA"
    ABONADO = "ABONADO"
    SIN_DATO = "SIN_DATO"


class Cobro(StrEnum):
    SI = "SI"
    NO = "NO"
    SIN_DATO = "SIN_DATO"
    NO_APLICA = "NO_APLICA"


class MotivoNoEntrega(StrEnum):
    NO_HABIA_NADIE = "NO_HABIA_NADIE"
    DIRECCION_INCORRECTA = "DIRECCION_INCORRECTA"
    RECHAZO = "RECHAZO"
    OTRO = "OTRO"


class OrigenEvento(StrEnum):
    """Quién generó el cambio de estado (columna «Quién» de §10.2)."""

    IMPORTACION = "IMPORTACION"
    PANEL = "PANEL"
    REPARTIDOR = "REPARTIDOR"
    AUTOMATICO = "AUTOMATICO"


class TipoLink(StrEnum):
    REPARTIDOR = "REPARTIDOR"  # da acceso a una Ruta
    SEGUIMIENTO = "SEGUIMIENTO"  # da acceso a una Parada


# Campos <<purgable>> (RN-18, RNF-22, D6): se borran a los 60 días.
# Se conservan comprobante, localidad, fechas, estados, eventos, forma de pago y cobro.
CAMPOS_PURGABLES: dict[str, frozenset[str]] = {
    "pedido": frozenset({"nombre", "telefono"}),
    "parada": frozenset(
        {
            "direccion",
            "comentario",
            "nota_no_entrega",
            "kommo_lead_id",
            "kommo_identidad",
            "kommo_huella_verificada",
            "kommo_verificado_en",
        }
    ),
}


def normalizar_repartidor(nombre: str) -> str:
    """Sin mayúsculas, acentos ni espacios sobrantes (RN-07)."""
    return normalizar(nombre)
