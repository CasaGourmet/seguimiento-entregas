from pathlib import Path

from alembic.config import Config

RAIZ = Path(__file__).resolve().parents[2]


def configuracion_alembic() -> Config:
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))
    return cfg
