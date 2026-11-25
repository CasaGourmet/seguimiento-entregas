"""Gestión de usuarios del panel por comando (SRS RF-04).

    python -m seguimiento.usuarios crear <usuario>
    python -m seguimiento.usuarios desactivar <usuario>
    python -m seguimiento.usuarios cambiar-clave <usuario>

La contraseña se pide por teclado (no se escribe como argumento para que no quede en el
historial de la terminal ni en los logs). Todos los usuarios tienen los mismos permisos.
"""

import argparse
import sys
from getpass import getpass

from sqlalchemy.orm import Session

from seguimiento.dominio.acceso import ContrasenaInvalida
from seguimiento.infra.db import get_engine
from seguimiento.infra.servicio_acceso import (
    UsuarioExistente,
    cambiar_contrasena,
    crear_usuario,
    desactivar_usuario,
)


def _pedir_clave() -> str:
    clave = getpass("Contraseña (mínimo 10 caracteres): ")
    if getpass("Repetí la contraseña: ") != clave:
        raise ContrasenaInvalida("Las contraseñas no coinciden")
    return clave


def principal(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m seguimiento.usuarios", description=__doc__)
    sub = parser.add_subparsers(dest="orden", required=True)
    for orden, ayuda in (
        ("crear", "Crea un usuario"),
        ("desactivar", "Desactiva un usuario y cierra sus sesiones"),
        ("cambiar-clave", "Cambia la contraseña, cierra sus sesiones y lo desbloquea"),
    ):
        sub.add_parser(orden, help=ayuda).add_argument("usuario")
    args = parser.parse_args(argumentos)

    try:
        with Session(get_engine()) as sesion:
            if args.orden == "crear":
                crear_usuario(sesion, args.usuario, _pedir_clave())
                mensaje = f"Usuario {args.usuario!r} creado."
            elif args.orden == "desactivar":
                desactivar_usuario(sesion, args.usuario)
                mensaje = f"Usuario {args.usuario!r} desactivado."
            else:
                cambiar_contrasena(sesion, args.usuario, _pedir_clave())
                mensaje = f"Contraseña de {args.usuario!r} cambiada."
            sesion.commit()
    except (ContrasenaInvalida, UsuarioExistente, LookupError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(mensaje)
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
