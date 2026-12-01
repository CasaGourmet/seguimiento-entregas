"""Comando `python -m seguimiento.tareas purgar` (TT-07), contra Postgres real."""

from datetime import timedelta

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from seguimiento.dominio.tiempo import ahora_utc
from seguimiento.infra.modelos import Parada, Pedido, Ruta
from seguimiento.tareas import principal

pytestmark = pytest.mark.integracion


def _cargar(engine: Engine) -> int:
    with Session(engine) as s:
        pedido = Pedido(comprobante="900001", nombre="Cliente Ficticio", telefono="1100000000")
        ruta = Ruta(fecha=(ahora_utc() - timedelta(days=90)).date(), repartidor="Reparto Uno")
        s.add_all([pedido, ruta])
        s.flush()
        parada = Parada(ruta_id=ruta.id, pedido_id=pedido.id, orden=1, direccion="Calle Falsa 1")
        s.add(parada)
        s.commit()
        return parada.id


def test_simular_no_toca_nada_y_purgar_si(
    engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    parada_id = _cargar(engine)

    assert principal(["purgar", "--simular"]) == 0
    salida = capsys.readouterr().out
    assert "simulación" in salida
    assert "1 paradas" in salida
    with Session(engine) as s:
        assert s.get_one(Parada, parada_id).direccion == "Calle Falsa 1"

    assert principal(["purgar"]) == 0
    salida = capsys.readouterr().out
    assert "Calle Falsa" not in salida
    assert "Cliente Ficticio" not in salida
    with Session(engine) as s:
        parada = s.get_one(Parada, parada_id)
        assert parada.direccion is None
        assert s.get_one(Pedido, parada.pedido_id).nombre is None


def test_si_falla_devuelve_error_sin_mostrar_datos(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def romper(*_a: object, **_k: object) -> None:
        raise RuntimeError("Cliente Ficticio 11000")

    monkeypatch.setattr("seguimiento.tareas.purgar", romper)
    assert principal(["purgar"]) == 1
    captura = capsys.readouterr()
    assert "Cliente Ficticio" not in captura.out + captura.err
