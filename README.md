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

```bash
cp .env.example .env            # completar POSTGRES_PASSWORD con cualquier valor local
docker compose up --build       # levanta Postgres + API y corre las migraciones
```

Probar: <http://localhost:8000/health> debe responder `{"status":"ok","database":"ok"}`.
La documentación de la API queda en <http://localhost:8000/docs>.

### Sin Docker para la API (más cómodo para desarrollar)

```bash
docker compose up -d db                     # solo la base
python -m venv .venv
source .venv/bin/activate                   # en Windows: .venv\Scripts\activate
pip install -e ".[dev]"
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
| Revisar vulnerabilidades | `pip-audit --skip-editable` |

## CI (GitHub Actions)

En cada push y PR corren cuatro trabajos, y los cuatro tienen que estar en verde para mergear a `main`:

1. **Lint y formato:** `ruff check` y `ruff format --check`.
2. **Tests y cobertura del dominio:** falla si un test se rompe o si la cobertura de
   `seguimiento.dominio` baja de 80 % (RNF-28).
3. **Migraciones contra base vacía:** `upgrade head`, `downgrade base` y otra vez `upgrade head`.
4. **Escaneo de vulnerabilidades:** `pip-audit` sobre las dependencias (RNF-21).
   Además, Dependabot propone actualizaciones cada semana.

## Pendiente (otras tarjetas)

- Cómo desplegar, crear usuarios y restaurar un backup (RNF-29): se completa cuando se elija
  el hosting y exista el login (HU-01).
