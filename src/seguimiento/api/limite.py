"""Tope de peticiones por IP en los links públicos (HU-06; SRS RNF-18).

Ventana deslizante en memoria: alcanza para una sola instancia (el MVP corre en una). Si algún
día hay varias, el tope pasa a ser por instancia y habría que moverlo a la base o a Redis.
"""

import time
from collections import deque
from collections.abc import Callable

from fastapi import HTTPException, Request, status

from seguimiento.infra.config import get_settings

PETICIONES_POR_MINUTO = 60
VENTANA_SEGUNDOS = 60.0


def ip_desde(x_forwarded_for: str | None, ip_conexion: str, *, saltos_de_confianza: int) -> str:
    """IP real del cliente.

    Con `saltos_de_confianza = 0` (corriendo sin proxy) se ignora X-Forwarded-For, porque
    cualquiera puede mandarlo inventado. Con N proxies propios se toma la entrada N desde la
    derecha: es la que agregó nuestro proxy y el cliente no puede falsificarla.
    """
    if saltos_de_confianza > 0 and x_forwarded_for:
        entradas = [e.strip() for e in x_forwarded_for.split(",") if e.strip()]
        if len(entradas) >= saltos_de_confianza:
            return entradas[-saltos_de_confianza]
    return ip_conexion


class LimitadorPorIp:
    def __init__(
        self,
        maximo: int = PETICIONES_POR_MINUTO,
        ventana: float = VENTANA_SEGUNDOS,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._maximo = maximo
        self._ventana = ventana
        self._reloj = reloj
        self._pedidos: dict[str, deque[float]] = {}

    def permitir(self, ip: str) -> bool:
        """True si la IP puede hacer una petición más. Las rechazadas no cuentan."""
        ahora = self._reloj()
        recientes = self._pedidos.setdefault(ip, deque())
        while recientes and ahora - recientes[0] >= self._ventana:
            recientes.popleft()
        if len(recientes) >= self._maximo:
            return False
        recientes.append(ahora)
        self._limpiar(ahora)
        return True

    def _limpiar(self, ahora: float) -> None:
        """Olvida las IP inactivas para que el diccionario no crezca sin límite."""
        if len(self._pedidos) < 1000:
            return
        inactivas = [
            ip for ip, q in self._pedidos.items() if not q or ahora - q[-1] >= self._ventana
        ]
        for ip in inactivas:
            del self._pedidos[ip]

    def reiniciar(self) -> None:
        self._pedidos.clear()


limitador_publico = LimitadorPorIp()
# TT-08: el login también tiene tope por IP (10 por minuto), aparte del bloqueo por usuario (RF-03).
INTENTOS_DE_LOGIN_POR_MINUTO = 10
limitador_login = LimitadorPorIp(INTENTOS_DE_LOGIN_POR_MINUTO)


def _ip_de(request: Request) -> str:
    return ip_desde(
        request.headers.get("x-forwarded-for"),
        request.client.host if request.client else "desconocida",
        saltos_de_confianza=get_settings().proxies_de_confianza,
    )


def limitar_login(request: Request) -> None:
    """Dependencia de POST /login: 429 si la IP intenta entrar demasiadas veces por minuto."""
    if not limitador_login.permitir(_ip_de(request)):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Demasiados intentos. Esperá un minuto.",
            headers={"Retry-After": str(int(VENTANA_SEGUNDOS))},
        )


def limitar_peticiones(request: Request) -> None:
    """Dependencia de las rutas públicas: 429 si la IP se pasó del tope."""
    if not limitador_publico.permitir(_ip_de(request)):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Demasiadas peticiones",
            headers={"Retry-After": str(int(VENTANA_SEGUNDOS))},
        )
