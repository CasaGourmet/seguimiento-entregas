"""Usuarios, contraseñas, bloqueo y sesiones del panel (HU-01; SRS RF-01..RF-04, RNF-16).

No hace commit: quien llama (la web o el comando) confirma la transacción. Los fallos de
ingreso se confirman aunque el ingreso falle, por eso `iniciar_sesion` los deja anotados y
avisa con una excepción: la web hace commit antes de contestar.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from seguimiento.dominio.acceso import (
    DURACION_SESION,
    Intentos,
    bloqueado,
    contrasena_valida,
    registrar_exito,
    registrar_fallo,
    sesion_vigente,
)
from seguimiento.infra.modelos import SesionPanel, Usuario

MENSAJE_CREDENCIALES = "Usuario o contraseña incorrectos"

_hasher = PasswordHasher()  # Argon2id con los parámetros por defecto de la librería (RNF-16)
_HASH_FALSO = _hasher.hash("no-es-una-clave-real")  # iguala el tiempo cuando el usuario no existe


class CredencialesIncorrectas(Exception):
    def __init__(self) -> None:
        super().__init__(MENSAJE_CREDENCIALES)


class UsuarioBloqueado(Exception):
    def __init__(self) -> None:
        super().__init__("Demasiados intentos fallidos. Probá de nuevo en 15 minutos.")


class UsuarioExistente(Exception):
    pass


@dataclass(frozen=True)
class SesionNueva:
    token: str  # va solo en la cookie; en la base queda su hash
    csrf: str
    vence_en: datetime


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _buscar(sesion: Session, username: str) -> Usuario | None:
    return sesion.scalars(
        select(Usuario).where(func.lower(Usuario.username) == username.strip().lower())
    ).first()


def _obtener(sesion: Session, username: str) -> Usuario:
    usuario = _buscar(sesion, username)
    if usuario is None:
        raise LookupError(f"No existe el usuario {username!r}")
    return usuario


def _cortar_sesiones(sesion: Session, usuario: Usuario) -> None:
    sesion.execute(delete(SesionPanel).where(SesionPanel.usuario_id == usuario.id))


def crear_usuario(sesion: Session, username: str, contrasena: str) -> Usuario:
    username = username.strip()
    if not username:
        raise ValueError("El nombre de usuario no puede estar vacío")
    contrasena_valida(contrasena)
    if _buscar(sesion, username) is not None:
        raise UsuarioExistente(f"Ya existe el usuario {username!r}")
    usuario = Usuario(username=username, password_hash=_hasher.hash(contrasena))
    sesion.add(usuario)
    sesion.flush()
    return usuario


def desactivar_usuario(sesion: Session, username: str) -> None:
    usuario = _obtener(sesion, username)
    usuario.activo = False
    _cortar_sesiones(sesion, usuario)


def cambiar_contrasena(sesion: Session, username: str, contrasena: str) -> None:
    contrasena_valida(contrasena)
    usuario = _obtener(sesion, username)
    usuario.password_hash = _hasher.hash(contrasena)
    usuario.intentos_fallidos = 0
    usuario.bloqueado_hasta = None
    _cortar_sesiones(sesion, usuario)


def _clave_correcta(hash_guardado: str, contrasena: str) -> bool:
    try:
        return _hasher.verify(hash_guardado, contrasena)
    except (VerificationError, InvalidHashError):
        return False


def iniciar_sesion(sesion: Session, username: str, contrasena: str, ahora: datetime) -> SesionNueva:
    """Valida usuario y clave. Anota los fallos (el que llama debe confirmarlos)."""
    usuario = _buscar(sesion, username)
    if usuario is None or not usuario.activo:
        _clave_correcta(_HASH_FALSO, contrasena)
        raise CredencialesIncorrectas
    estado = Intentos(usuario.intentos_fallidos, usuario.bloqueado_hasta)
    if bloqueado(estado, ahora):
        # No se prueba la clave: se rechaza aunque sea correcta. Pero se gasta el mismo tiempo que
        # en cualquier otro fallo, para que la demora no delate que el usuario existe (TT-08).
        _clave_correcta(_HASH_FALSO, contrasena)
        raise UsuarioBloqueado
    if not _clave_correcta(usuario.password_hash, contrasena):
        estado = registrar_fallo(estado, ahora)
        usuario.intentos_fallidos, usuario.bloqueado_hasta = estado.fallidos, estado.bloqueado_hasta
        raise CredencialesIncorrectas
    estado = registrar_exito()
    usuario.intentos_fallidos, usuario.bloqueado_hasta = estado.fallidos, estado.bloqueado_hasta
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    vence_en = ahora + DURACION_SESION
    # TT-08: las sesiones vencidas que nadie volvió a usar no se acumulan para siempre.
    sesion.execute(delete(SesionPanel).where(SesionPanel.vence_en < ahora))
    sesion.add(
        SesionPanel(
            token_hash=_hash_token(token),
            usuario_id=usuario.id,
            csrf=csrf,
            creada_en=ahora,
            vence_en=vence_en,
        )
    )
    return SesionNueva(token=token, csrf=csrf, vence_en=vence_en)


def sesion_activa(
    sesion: Session, token: str, ahora: datetime
) -> tuple[Usuario, SesionPanel] | None:
    """El usuario y la sesión del token, o None si no existe, venció o el usuario se desactivó."""
    fila = sesion.get(SesionPanel, _hash_token(token))
    if fila is None:
        return None
    if not sesion_vigente(fila.vence_en, ahora):
        sesion.delete(fila)
        return None
    usuario = sesion.get(Usuario, fila.usuario_id)
    if usuario is None or not usuario.activo:
        return None
    return usuario, fila


def usuario_de_sesion(sesion: Session, token: str, ahora: datetime) -> Usuario | None:
    encontrada = sesion_activa(sesion, token, ahora)
    return encontrada[0] if encontrada else None


def cerrar_sesion(sesion: Session, token: str) -> None:
    sesion.execute(delete(SesionPanel).where(SesionPanel.token_hash == _hash_token(token)))
