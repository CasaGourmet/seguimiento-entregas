"""RNF-31: el dominio no depende del framework web ni de la base de datos."""

import ast
from pathlib import Path

import seguimiento.dominio

PROHIBIDOS = (
    "fastapi",
    "starlette",
    "sqlalchemy",
    "alembic",
    "psycopg",
    "seguimiento.infra",
    "seguimiento.api",
)


def _imports(archivo: Path) -> list[str]:
    arbol = ast.parse(archivo.read_text(encoding="utf-8"))
    nombres: list[str] = []
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            nombres.extend(a.name for a in nodo.names)
        elif isinstance(nodo, ast.ImportFrom) and nodo.module:
            nombres.append(nodo.module)
    return nombres


def test_dominio_no_importa_infraestructura() -> None:
    carpeta = Path(seguimiento.dominio.__file__).parent
    violaciones = [
        f"{archivo.name}: {nombre}"
        for archivo in carpeta.rglob("*.py")
        for nombre in _imports(archivo)
        if nombre.startswith(PROHIBIDOS)
    ]
    assert violaciones == []
