"""Usuarios, contraseñas, bloqueo y sesiones contra Postgres real (HU-01)."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from seguimiento.dominio.acceso import ContrasenaInvalida
from seguimiento.infra.modelos import SesionPanel, Usuario
from seguimiento.infra.servicio_acceso import (
    CredencialesIncorrectas,
    UsuarioBloqueado,
    UsuarioExistente,
    cambiar_contrasena,
    cerrar_sesion,
    crear_usuario,
    desactivar_usuario,
    iniciar_sesion,
    usuario_de_sesion,
)

pytestmark = pytest.mark.integracion

T0 = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
CLAVE = "clave-ficticia-1"  # dato de prueba, no es una clave real


@pytest.fixture
def sesion(engine: Engine) -> Iterator[Session]:
    with Session(engine) as s:
        yield s


def _usuario(sesion: Session, nombre: str = "maria") -> Usuario:
    usuario = crear_usuario(sesion, nombre, CLAVE)
    sesion.commit()
    return usuario


def test_la_clave_se_guarda_con_argon2id_y_no_en_texto_plano(sesion: Session) -> None:
    usuario = _usuario(sesion)
    assert usuario.password_hash.startswith("$argon2id$")
    assert CLAVE not in usuario.password_hash


def test_clave_de_9_caracteres_se_rechaza_y_no_crea_usuario(sesion: Session) -> None:
    with pytest.raises(ContrasenaInvalida):
        crear_usuario(sesion, "maria", "123456789")
    assert sesion.scalar(select(func.count()).select_from(Usuario)) == 0


def test_usuario_repetido_ignorando_mayusculas(sesion: Session) -> None:
    _usuario(sesion, "Maria")
    with pytest.raises(UsuarioExistente):
        crear_usuario(sesion, "maria", CLAVE)


def test_login_correcto_devuelve_sesion_que_vence_a_las_12_horas(sesion: Session) -> None:
    usuario = _usuario(sesion)
    nueva = iniciar_sesion(sesion, "MARIA", CLAVE, T0)
    sesion.commit()
    assert nueva.token
    fila = sesion.scalars(select(SesionPanel)).one()
    assert fila.usuario_id == usuario.id
    assert fila.vence_en == T0 + timedelta(hours=12)
    assert nueva.token not in (fila.token_hash, fila.csrf)  # solo se guarda el hash


def test_clave_o_usuario_incorrectos_dan_el_mismo_error(sesion: Session) -> None:
    _usuario(sesion)
    with pytest.raises(CredencialesIncorrectas) as mala_clave:
        iniciar_sesion(sesion, "maria", "otra-clave-larga", T0)
    with pytest.raises(CredencialesIncorrectas) as no_existe:
        iniciar_sesion(sesion, "fantasma", CLAVE, T0)
    assert str(mala_clave.value) == str(no_existe.value) == "Usuario o contraseña incorrectos"


def test_un_usuario_bloqueado_gasta_el_mismo_tiempo_que_uno_inexistente(
    sesion: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TT-08 (H-02): sin una verificación de clave, el bloqueo respondería más rápido y delataría
    que el usuario existe."""
    from seguimiento.infra import servicio_acceso

    _usuario(sesion)
    for _ in range(5):
        with pytest.raises(CredencialesIncorrectas):
            iniciar_sesion(sesion, "maria", "otra-clave-larga", T0)
    verificados: list[str] = []
    original = servicio_acceso._clave_correcta

    def registrar(hash_guardado: str, contrasena: str) -> bool:
        verificados.append(hash_guardado)
        return original(hash_guardado, contrasena)

    monkeypatch.setattr(servicio_acceso, "_clave_correcta", registrar)
    with pytest.raises(UsuarioBloqueado):
        iniciar_sesion(sesion, "maria", CLAVE, T0)
    assert verificados == [servicio_acceso._HASH_FALSO]  # se gastó un hash, y no el de ella


def test_el_sexto_intento_se_rechaza_aunque_la_clave_sea_correcta(sesion: Session) -> None:
    _usuario(sesion)
    for _ in range(5):
        with pytest.raises(CredencialesIncorrectas):
            iniciar_sesion(sesion, "maria", "incorrecta-larga", T0)
        sesion.commit()
    with pytest.raises(UsuarioBloqueado):
        iniciar_sesion(sesion, "maria", CLAVE, T0 + timedelta(minutes=14))
    sesion.rollback()
    # pasados los 15 minutos vuelve a entrar y los fallos se borran
    iniciar_sesion(sesion, "maria", CLAVE, T0 + timedelta(minutes=15))
    sesion.commit()
    usuario = sesion.scalars(select(Usuario)).one()
    assert (usuario.intentos_fallidos, usuario.bloqueado_hasta) == (0, None)


def test_un_login_correcto_borra_los_fallos_previos(sesion: Session) -> None:
    _usuario(sesion)
    for _ in range(4):
        with pytest.raises(CredencialesIncorrectas):
            iniciar_sesion(sesion, "maria", "incorrecta-larga", T0)
        sesion.commit()
    iniciar_sesion(sesion, "maria", CLAVE, T0)
    sesion.commit()
    assert sesion.scalars(select(Usuario)).one().intentos_fallidos == 0


def test_sesion_valida_vencida_y_cerrada(sesion: Session) -> None:
    _usuario(sesion)
    nueva = iniciar_sesion(sesion, "maria", CLAVE, T0)
    sesion.commit()
    assert usuario_de_sesion(sesion, nueva.token, T0 + timedelta(hours=11, minutes=59))
    assert usuario_de_sesion(sesion, nueva.token, T0 + timedelta(hours=12)) is None
    assert usuario_de_sesion(sesion, "token-inventado", T0) is None
    cerrar_sesion(sesion, nueva.token)
    sesion.commit()
    assert usuario_de_sesion(sesion, nueva.token, T0) is None


def test_usuario_desactivado_no_entra_y_pierde_sus_sesiones(sesion: Session) -> None:
    _usuario(sesion)
    nueva = iniciar_sesion(sesion, "maria", CLAVE, T0)
    sesion.commit()
    desactivar_usuario(sesion, "maria")
    sesion.commit()
    assert usuario_de_sesion(sesion, nueva.token, T0) is None
    with pytest.raises(CredencialesIncorrectas):
        iniciar_sesion(sesion, "maria", CLAVE, T0)


def test_cambiar_contrasena_corta_sesiones_y_desbloquea(sesion: Session) -> None:
    _usuario(sesion)
    vieja = iniciar_sesion(sesion, "maria", CLAVE, T0)
    sesion.commit()
    cambiar_contrasena(sesion, "maria", "otra-clave-nueva")
    sesion.commit()
    assert usuario_de_sesion(sesion, vieja.token, T0) is None
    with pytest.raises(CredencialesIncorrectas):
        iniciar_sesion(sesion, "maria", CLAVE, T0)
    iniciar_sesion(sesion, "maria", "otra-clave-nueva", T0)


def test_cambiar_a_clave_corta_se_rechaza(sesion: Session) -> None:
    _usuario(sesion)
    with pytest.raises(ContrasenaInvalida):
        cambiar_contrasena(sesion, "maria", "corta")


def test_usuario_inexistente_en_comandos(sesion: Session) -> None:
    with pytest.raises(LookupError):
        desactivar_usuario(sesion, "nadie")
    with pytest.raises(LookupError):
        cambiar_contrasena(sesion, "nadie", CLAVE)
