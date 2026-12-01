# Seguimiento de entregas · Casa Gourmet

Sistema para seguir el reparto del día: se importa la hoja de ruta (Excel RUTA), el
repartidor marca entregas desde el celular y el cliente ve el estado de su pedido.
Los requisitos están en [docs/SRS.md](docs/SRS.md).

> Repositorio **privado**. Por ahora está en la cuenta de GitHub de Toto y se transfiere
> a una organización de Casa Gourmet cuando exista (R-03). No subir datos reales de clientes
> (nombres, teléfonos, direcciones) ni contraseñas. Las hojas de ruta reales (`.xlsx`)
> están ignoradas por git.

## Cómo se trabaja

- **Tablero:** [Seguimiento de entregas - Casa Gourmet](https://trello.com/b/Rg7eUUnU/seguimiento-de-entregas-casa-gourmet) en Trello.
  Leer primero la tarjeta "CÓMO LEER EL TABLERO".
- **Sprints:** cada tarjeta se llama `S<sprint> · <MoSCoW> · <ID> · <título>` y cita los
  RF/RNF/RN del SRS que cubre.
- **Flujo:** Backlog → Listo para desarrollar → En desarrollo (máx. 2) → Revisión de código →
  Testing → Validación humana → Terminado → Entregado.
- **Ramas:** nadie pushea directo a `main`. Todo cambio entra por pull request y se mergea
  con los 4 checks del CI en verde (ver [docs/configurar-github.md](docs/configurar-github.md)).
  Nombre de rama sugerido: `tt-02-esqueleto`, `hu-01-login`, etc. El PR lleva el link a la tarjeta.

## Estructura

```
src/seguimiento/
  dominio/   reglas de negocio RN-xx, funciones puras (sin FastAPI ni base de datos)
  infra/     configuración, base de datos (SQLAlchemy) y otros adaptadores
  api/       FastAPI: valida, delega en el dominio y responde
migrations/  migraciones de Alembic
tests/
  dominio/   pruebas unitarias del dominio (cobertura ≥ 80 %, RNF-28)
  api/       pruebas de la API
  fixtures/  solo archivos anonimizados
docs/        SRS y diagramas
```

## Levantarlo en local

Requisitos: Python 3.12+, Docker con Docker Compose y git.

Primero hay que crear el archivo `.env` (copiando `.env.example`); sin él `docker compose` falla.

En **Windows (PowerShell)**:

```powershell
copy .env.example .env
docker compose up --build       # levanta Postgres + API y corre las migraciones
```

En **Linux o Mac**:

```bash
cp .env.example .env
docker compose up --build
```

El `.env.example` ya trae una contraseña de desarrollo (`cambiar-en-local`) que sirve tal cual para local.
Si la cambiás, evitá caracteres como `@`, `/` o `:` y cambiala también en `DATABASE_URL`.
El `.env` no se sube a git.

Probar: <http://localhost:8000/health> debe responder `{"status":"ok","database":"ok"}`.
La documentación de la API queda en <http://localhost:8000/docs>.

### Sin Docker para la API (más cómodo para desarrollar)

Requiere el `.env` del paso anterior, con `DATABASE_URL` apuntando a la misma contraseña que `POSTGRES_PASSWORD`.

```bash
docker compose up -d db                     # solo la base
python -m venv .venv
source .venv/bin/activate                   # en Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt      # versiones fijas
pip install --no-deps -e .
alembic upgrade head                        # corre las migraciones
uvicorn seguimiento.api.main:app --reload
```

## Comandos útiles

| Qué | Comando |
|---|---|
| Correr los tests | `pytest` |
| Tests con cobertura del dominio | `pytest --cov && coverage report --include="src/seguimiento/dominio/*" --fail-under=80` |
| Revisar estilo | `ruff check .` |
| Formatear | `ruff format .` |
| Aplicar migraciones | `alembic upgrade head` |
| Crear una migración | `alembic revision --autogenerate -m "descripcion"` |
| Deshacer todas las migraciones | `alembic downgrade base` |
| Revisar vulnerabilidades | `pip-audit --no-deps --disable-pip -r requirements.txt -r requirements-dev.txt` |

## Purga de datos a los 60 días (TT-07)

Una tarea diaria borra dirección, comentario y nota de no entrega de las paradas de rutas de hace
61 días o más, y nombre y teléfono de los pedidos cuya parada más nueva también cumplió 61 días
(RN-18). No borra filas, ni eventos, ni comprobante, pagos o cobros.

```bash
python -m seguimiento.tareas purgar --simular   # cuenta qué borraría y no toca nada
python -m seguimiento.tareas purgar             # purga de verdad (una sola transacción)
```

En Railway va como servicio cron con la misma imagen de la app, a las **05:45 UTC (02:45 ART)**,
antes del backup de las 03:00. Comando del servicio: `python -m seguimiento.tareas purgar`, con
la variable `DATABASE_URL` del proyecto. Si falla sale con error y el servicio queda en rojo. El
log dice solo cantidades. Primera vez en producción: correr antes con `--simular`.

## Usuarios del panel (HU-01)

Los usuarios se gestionan por comando; la contraseña se pide por teclado (mínimo 10 caracteres):

```bash
python -m seguimiento.usuarios crear <usuario>
python -m seguimiento.usuarios desactivar <usuario>
python -m seguimiento.usuarios cambiar-clave <usuario>
```

En local con Docker: `docker compose exec api python -m seguimiento.usuarios crear <usuario>`.
En producción se corren desde la consola del servicio en Railway. Después de crear uno, entrar en
`/login`. La sesión dura 12 horas; 5 intentos fallidos bloquean al usuario 15 minutos.
La API del panel está en `/api/panel/...` y exige la sesión (y la cabecera `X-CSRF-Token` en los POST).

## Versiones fijas de las librerías

`requirements.txt` (producción) y `requirements-dev.txt` (desarrollo) tienen las versiones exactas y se
generan desde `pyproject.toml`. Para actualizarlas (con Python 3.12):

```bash
pip install pip-tools
pip-compile --strip-extras --no-header --annotation-style=line pyproject.toml -o requirements.txt
pip-compile --strip-extras --no-header --annotation-style=line --extra dev pyproject.toml -o requirements-dev.txt
```

## CI (GitHub Actions)

En cada push y PR corren cinco trabajos, y los cinco tienen que estar en verde para mergear a `main`:

1. **Lint y formato:** `ruff check` y `ruff format --check`.
2. **Tests y cobertura del dominio:** falla si un test se rompe o si la cobertura de
   `seguimiento.dominio` baja de 80 % (RNF-28).
3. **Migraciones contra base vacía:** `upgrade head`, `downgrade base` y otra vez `upgrade head`.
4. **Escaneo de vulnerabilidades:** `pip-audit` sobre las dependencias (RNF-21).
5. **Imagen Docker:** construye la imagen, levanta API + Postgres con `docker compose` y verifica `/health`.

Dependabot propone actualizaciones cada semana.

## Pendiente (otras tarjetas)

- Cómo desplegar y crear usuarios (RNF-29): falta completar el paso a paso de despliegue.
  Backup, restauración paso a paso y monitor: ver `backup/LEEME.md` (TT-09).
