"""Tareas programadas (SRS CU-20, CU-21, RF-34, RF-35).

    python -m seguimiento.tareas purgar             # borra los datos personales de más de 60 días
    python -m seguimiento.tareas purgar --simular   # cuenta qué borraría y no toca nada

Se corre una vez por día a las 02:45 ART (05:45 UTC), antes del backup de las 03:00, desde un
servicio cron de Railway con la misma imagen de la app. Es seguro correrla de nuevo: no hace
nada de más. Si un día no corre, la siguiente corrida se pone al día.

Los links no necesitan tarea: vencen solos en cada acceso (RN-15). Marcarlos acá rompería la
regla de que un link de seguimiento se reactiva si la parada se vuelve a abrir.
El log dice solo cantidades, nunca datos de clientes.
"""

import argparse
import logging
import sys

from sqlalchemy.orm import Session

from seguimiento.dominio.tiempo import ahora_utc
from seguimiento.infra.db import get_engine
from seguimiento.infra.servicio_purga import purgar

log = logging.getLogger("seguimiento.tareas")


def principal(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m seguimiento.tareas", description=__doc__)
    sub = parser.add_subparsers(dest="orden", required=True)
    purga = sub.add_parser("purgar", help="Purga de datos personales a los 60 días (RN-18)")
    purga.add_argument("--simular", action="store_true", help="Cuenta sin borrar nada")
    args = parser.parse_args(argumentos)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    try:
        with Session(get_engine()) as sesion:
            resultado = purgar(sesion, ahora_utc(), simular=args.simular)
            if args.simular:
                sesion.rollback()
            else:
                sesion.commit()
    except Exception as error:  # una tarea que falla debe verse en rojo en Railway
        log.error("purga fallida: %s", type(error).__name__)
        print(f"Error: {type(error).__name__}", file=sys.stderr)
        return 1
    log.info(resultado.resumen())
    print(resultado.resumen())
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
