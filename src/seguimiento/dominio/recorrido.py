"""Motor de una ruta: aplica transiciones (§10.2), registra eventos (§10.3) y RN-12.

Es el modelo en memoria de una ruta; no sabe de bases de datos. La capa de infraestructura
lo alimenta con los eventos guardados y persiste los eventos nuevos que devuelve.
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from uuid import UUID

from seguimiento.dominio.entidades import (
    EstadoParada,
    EstadoRuta,
    MotivoNoEntrega,
    OrigenEvento,
)
from seguimiento.dominio.eventos import (
    DeshacerEnConflicto,
    DeshacerNoPermitido,
    Evento,
    crear_evento,
    estado_actual,
)
from seguimiento.dominio.maquina_estados import TransicionInvalida
from seguimiento.dominio.proxima_parada import ParadaAbierta, cambios_llegando

_CERRADAS = (EstadoParada.ENTREGADA, EstadoParada.NO_ENTREGADA)
_ABIERTAS = (EstadoParada.EN_CAMINO, EstadoParada.LLEGANDO)


def _es_voy_a_esta(evento: Evento) -> bool:
    """El repartidor eligió esta parada como la próxima (RN-12 bis)."""
    return evento.origen is OrigenEvento.REPARTIDOR and evento.estado_nuevo is EstadoParada.LLEGANDO


class RutaYaSalio(ValueError):
    """La salida ya quedó registrada."""


class NadaParaCerrar(ValueError):
    """No queda ninguna parada abierta (EN_CAMINO o LLEGANDO) para marcar como entregada."""


class Recorrido:
    def __init__(self, fecha_ruta: date) -> None:
        self.fecha_ruta = fecha_ruta
        self.paradas: dict[int, int] = {}  # parada_id -> orden
        self.eventos: list[Evento] = []
        self._salio = False

    @classmethod
    def reconstruir(
        cls,
        fecha_ruta: date,
        paradas: Mapping[int, int],
        eventos: Sequence[Evento],
        *,
        salio: bool,
    ) -> "Recorrido":
        """Arma el recorrido desde lo guardado: paradas (id -> orden) y eventos en orden."""
        recorrido = cls(fecha_ruta)
        recorrido.paradas = dict(paradas)
        desconocidas = {e.parada_id for e in eventos} - recorrido.paradas.keys()
        if desconocidas:
            raise ValueError(f"Hay eventos de paradas desconocidas: {sorted(desconocidas)}")
        # Un evento sin cambio de estado (anterior == nuevo) solo deja constancia de que la
        # reimportación cambió datos de la parada (CU-03): no es parte del recorrido.
        recorrido.eventos = [e for e in eventos if e.estado_anterior is not e.estado_nuevo]
        recorrido._salio = salio
        return recorrido

    # --- consultas -------------------------------------------------------

    def historial(self, parada_id: int) -> list[Evento]:
        self._exigir(parada_id)
        return [e for e in self.eventos if e.parada_id == parada_id]

    def estado(self, parada_id: int) -> EstadoParada | None:
        return estado_actual(self.historial(parada_id))

    @property
    def estado_ruta(self) -> EstadoRuta:
        if not self._salio:
            return EstadoRuta.PROGRAMADA
        if any(self.estado(pid) in _ABIERTAS for pid in self.paradas):
            return EstadoRuta.EN_CAMINO
        return EstadoRuta.CERRADA

    @property
    def cantidad_abiertas(self) -> int:
        """Paradas EN_CAMINO o LLEGANDO: las que "quedan" al final del día (CU-12)."""
        return sum(1 for pid in self.paradas if self.estado(pid) in _ABIERTAS)

    # --- operaciones -----------------------------------------------------

    def alta(self, parada_id: int, orden: int, recibido_en: datetime) -> Evento:
        if parada_id in self.paradas:
            raise ValueError(f"La parada {parada_id} ya existe")
        if orden in self.paradas.values():
            raise ValueError(f"Ya hay una parada con orden {orden} en la ruta")
        evento = crear_evento(
            [],
            parada_id=parada_id,
            hacia=EstadoParada.PROGRAMADA,
            origen=OrigenEvento.IMPORTACION,
            recibido_en=recibido_en,
            fecha_ruta=self.fecha_ruta,
        )
        self.paradas[parada_id] = orden
        self.eventos.append(evento)
        return evento

    def salir(
        self, origen: OrigenEvento, recibido_en: datetime, *, usuario_id: int | None = None
    ) -> list[Evento]:
        """CU-05: las PROGRAMADA pasan a EN_CAMINO y la primera abierta a LLEGANDO."""
        if self._salio:
            raise RutaYaSalio("La ruta ya salió")
        programadas = sorted(
            (pid for pid in self.paradas if self.estado(pid) is EstadoParada.PROGRAMADA),
            key=self.paradas.__getitem__,
        )
        # Se validan todas antes de guardar nada: si una falla, no queda a medias.
        nuevos = [
            crear_evento(
                self.historial(pid),
                parada_id=pid,
                hacia=EstadoParada.EN_CAMINO,
                origen=origen,
                recibido_en=recibido_en,
                fecha_ruta=self.fecha_ruta,
                usuario_id=usuario_id,
            )
            for pid in programadas
        ]
        self.eventos.extend(nuevos)
        self._salio = True
        return nuevos + self._aplicar_rn12(recibido_en)

    def cerrar_resto(
        self, origen: OrigenEvento, recibido_en: datetime, *, usuario_id: int | None = None
    ) -> list[Evento]:
        """CU-12: todas las paradas abiertas pasan a ENTREGADA, en el orden de la hoja.

        Al no quedar ninguna abierta, RN-12 no deja nada en LLEGANDO y la ruta pasa a CERRADA.
        Se validan todas antes de guardar nada: si una falla, no cambia ninguna.
        """
        abiertas = sorted(
            (pid for pid in self.paradas if self.estado(pid) in _ABIERTAS),
            key=self.paradas.__getitem__,
        )
        if not abiertas:
            raise NadaParaCerrar("No queda ninguna parada abierta en la ruta")
        nuevos = [
            crear_evento(
                self.historial(pid),
                parada_id=pid,
                hacia=EstadoParada.ENTREGADA,
                origen=origen,
                recibido_en=recibido_en,
                fecha_ruta=self.fecha_ruta,
                usuario_id=usuario_id,
            )
            for pid in abiertas
        ]
        self.eventos.extend(nuevos)
        return nuevos

    def cambiar(
        self,
        parada_id: int,
        hacia: EstadoParada,
        origen: OrigenEvento,
        recibido_en: datetime,
        *,
        usuario_id: int | None = None,
        motivo: MotivoNoEntrega | None = None,
        ocurrido_en: datetime | None = None,
        id_accion: UUID | None = None,
    ) -> list[Evento]:
        """Un cambio pedido por alguien, más los cambios automáticos que dispara RN-12.

        Si la transición es inválida lanza `TransicionInvalida` y no cambia nada.
        """
        evento = crear_evento(
            self.historial(parada_id),
            parada_id=parada_id,
            hacia=hacia,
            origen=origen,
            recibido_en=recibido_en,
            fecha_ruta=self.fecha_ruta,
            usuario_id=usuario_id,
            motivo=motivo,
            ocurrido_en=ocurrido_en,
            id_accion=id_accion,
        )
        self.eventos.append(evento)
        nuevos = [evento]
        if self._salio:
            nuevos += self._aplicar_rn12(recibido_en)
        return nuevos

    def deshacer(
        self,
        parada_id: int,
        deshace: UUID,
        recibido_en: datetime,
        *,
        ocurrido_en: datetime | None = None,
        id_accion: UUID | None = None,
    ) -> list[Evento]:
        """CU-15 (HU-11): el repartidor deshace su última acción; la parada vuelve a EN_CAMINO.

        `deshace` es el `id_accion` del toque que se quiere deshacer. Solo se acepta si ese
        toque fue del repartidor, cerró esta parada y es lo último que pasó en la ruta: después
        solo pudo haber cambios automáticos (RN-12). Así nunca se pisa lo que hizo la oficina
        y se deshace una sola vez. El plazo de 2 minutos lo controla `crear_evento` con la hora
        de los dos toques (RN-20). Si algo no se cumple lanza `DeshacerNoPermitido` y no cambia
        nada. RN-12 (c) se recalcula con la última parada que sigue cerrada.
        """
        self._exigir(parada_id)
        posicion = next(
            (
                i
                for i, e in enumerate(self.eventos)
                if e.id_accion == deshace and e.parada_id == parada_id
            ),
            None,
        )
        if posicion is None:
            raise DeshacerNoPermitido("Esa acción no está registrada en esta parada")
        objetivo = self.eventos[posicion]
        if objetivo.origen is not OrigenEvento.REPARTIDOR or objetivo.estado_nuevo not in _CERRADAS:
            raise DeshacerNoPermitido("Solo se deshace un Entregado o No entregado del repartidor")
        # Un "Voy a esta" posterior no traba el deshacer: no cierra ni corrige nada.
        despues = {e.origen for e in self.eventos[posicion + 1 :] if not _es_voy_a_esta(e)} - {
            OrigenEvento.AUTOMATICO
        }
        if despues - {OrigenEvento.REPARTIDOR}:
            raise DeshacerEnConflicto(
                "La oficina ya cambió la ruta: ya no se puede deshacer desde el celular"
            )
        if despues:
            raise DeshacerEnConflicto("Solo se puede deshacer la última acción")
        return self.cambiar(
            parada_id,
            EstadoParada.EN_CAMINO,
            OrigenEvento.REPARTIDOR,
            recibido_en,
            ocurrido_en=ocurrido_en,
            id_accion=id_accion,
        )

    def voy_a_esta(
        self,
        parada_id: int,
        recibido_en: datetime,
        *,
        ocurrido_en: datetime | None = None,
        id_accion: UUID | None = None,
    ) -> list[Evento]:
        """RN-12 bis: el repartidor toca "Voy a esta" y esa parada pasa a ser la LLEGANDO.

        La que estaba LLEGANDO vuelve a EN_CAMINO con un evento AUTOMATICO, que se registra
        antes, así nunca hay dos LLEGANDO a la vez. Si la parada ya es la LLEGANDO no cambia
        nada y devuelve []. Solo sirve con la ruta en camino y la parada EN_CAMINO; si no,
        lanza `TransicionInvalida` sin cambiar nada.
        """
        if self.estado(parada_id) is EstadoParada.LLEGANDO:
            return []
        if not self._salio:
            raise TransicionInvalida("La ruta todavía no salió")
        elegida = crear_evento(  # valida antes de tocar nada
            self.historial(parada_id),
            parada_id=parada_id,
            hacia=EstadoParada.LLEGANDO,
            origen=OrigenEvento.REPARTIDOR,
            recibido_en=recibido_en,
            fecha_ruta=self.fecha_ruta,
            ocurrido_en=ocurrido_en,
            id_accion=id_accion,
        )
        nuevos = [
            crear_evento(
                self.historial(pid),
                parada_id=pid,
                hacia=EstadoParada.EN_CAMINO,
                origen=OrigenEvento.AUTOMATICO,
                recibido_en=recibido_en,
                fecha_ruta=self.fecha_ruta,
            )
            for pid in self.paradas
            if self.estado(pid) is EstadoParada.LLEGANDO
        ]
        nuevos.append(elegida)
        self.eventos.extend(nuevos)
        return nuevos

    # --- internos --------------------------------------------------------

    def _exigir(self, parada_id: int) -> None:
        if parada_id not in self.paradas:
            raise KeyError(f"No existe la parada {parada_id} en la ruta")

    def _orden_ultima_cerrada(self) -> int | None:
        """Orden de la parada cerrada cuyo cierre fue el más reciente (k de RN-12)."""
        for evento in reversed(self.eventos):
            if (
                evento.estado_anterior is not evento.estado_nuevo
                and evento.estado_nuevo in _CERRADAS
                and self.estado(evento.parada_id) in _CERRADAS
            ):
                return self.paradas[evento.parada_id]
        return None

    def _elegida_a_mano(self) -> int | None:
        """La parada que el repartidor eligió con "Voy a esta" después del último cierre vigente.

        Un cierre que se deshizo no cuenta (la parada ya no está cerrada). Si después de elegirla
        se cerró otra parada, la elección ya no vale y RN-12 vuelve al orden de la hoja.
        """
        for evento in reversed(self.eventos):
            if _es_voy_a_esta(evento):
                if self.estado(evento.parada_id) is EstadoParada.LLEGANDO:
                    return evento.parada_id
                return None
            if (
                evento.estado_nuevo in _CERRADAS
                and evento.estado_anterior is not evento.estado_nuevo
                and self.estado(evento.parada_id) in _CERRADAS
            ):
                return None
        return None

    def _aplicar_rn12(self, recibido_en: datetime) -> list[Evento]:
        fotos = [ParadaAbierta(pid, orden, self.estado(pid)) for pid, orden in self.paradas.items()]
        nuevos = []
        cambios = cambios_llegando(fotos, self._orden_ultima_cerrada(), self._elegida_a_mano())
        for parada_id, hacia in cambios:
            evento = crear_evento(
                self.historial(parada_id),
                parada_id=parada_id,
                hacia=hacia,
                origen=OrigenEvento.AUTOMATICO,
                recibido_en=recibido_en,
                fecha_ruta=self.fecha_ruta,
            )
            self.eventos.append(evento)
            nuevos.append(evento)
        return nuevos

    # --- reimportación (CU-03) -------------------------------------------

    def reordenar(self, ordenes: Mapping[int, int]) -> None:
        """Pone el orden nuevo de las paradas (id -> orden), sin repetir órdenes en la ruta."""
        for parada_id in ordenes:
            self._exigir(parada_id)
        nuevos = {**self.paradas, **ordenes}
        if len(set(nuevos.values())) != len(nuevos):
            raise ValueError("El nuevo orden repite números dentro de la ruta")
        self.paradas = nuevos

    def quitar(self, parada_id: int, recibido_en: datetime) -> Evento:
        """La parada ya no está en la hoja: pasa a QUITADA (no se borra)."""
        return self._por_importacion(parada_id, EstadoParada.QUITADA, recibido_en)

    def reaparecer(self, parada_id: int, recibido_en: datetime) -> Evento:
        """Una parada QUITADA vuelve a la hoja: PROGRAMADA, o EN_CAMINO si la ruta ya salió."""
        hacia = EstadoParada.EN_CAMINO if self._salio else EstadoParada.PROGRAMADA
        return self._por_importacion(parada_id, hacia, recibido_en)

    def alta_reimportada(self, parada_id: int, orden: int, recibido_en: datetime) -> list[Evento]:
        """Parada nueva en una ruta existente: PROGRAMADA, y EN_CAMINO si la ruta ya salió."""
        eventos = [self.alta(parada_id, orden, recibido_en)]
        if self._salio:
            eventos.append(self._por_importacion(parada_id, EstadoParada.EN_CAMINO, recibido_en))
        return eventos

    def reaplicar_llegando(self, recibido_en: datetime) -> list[Evento]:
        """RN-12 después de quitar, agregar o reordenar paradas con la ruta en camino."""
        return self._aplicar_rn12(recibido_en) if self._salio else []

    def _por_importacion(
        self, parada_id: int, hacia: EstadoParada, recibido_en: datetime
    ) -> Evento:
        evento = crear_evento(
            self.historial(parada_id),
            parada_id=parada_id,
            hacia=hacia,
            origen=OrigenEvento.IMPORTACION,
            recibido_en=recibido_en,
            fecha_ruta=self.fecha_ruta,
        )
        self.eventos.append(evento)
        return evento
