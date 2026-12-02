# Seguimiento de entregas · Casa Gourmet

Sistema para seguir el reparto del día: se importa la hoja de ruta (Excel RUTA), el repartidor marca
entregas desde el celular y el cliente ve el estado de su pedido. Los requisitos están en
[docs/SRS.md](docs/SRS.md).

> Repositorio **privado** de la cuenta de GitHub de Casa Gourmet. No subir datos reales de clientes
> (nombres, teléfonos, direcciones), contraseñas, tokens ni links con token. En ejemplos y pruebas,
> solo datos ficticios. Las hojas de ruta reales (`.xlsx`) están ignoradas por git.

**Si lo que buscás es qué hacer cuando el sistema falla durante el reparto**, andá a
[docs/instructivo-contingencia.md](docs/instructivo-contingencia.md) (una página, para Administración).
La guía para el responsable (qué hacer si el sitio estuvo caído y cómo ponerlo al día) está en
[docs/contingencia-sitio.md](docs/contingencia-sitio.md).

## Índice

1. [Cómo se trabaja](#cómo-se-trabaja) · 2. [Estructura](#estructura) · 3. [Levantarlo en local](#levantarlo-en-local)
4. [Comandos útiles](#comandos-útiles) · 5. [Variables de entorno](#variables-de-entorno)
6. [Despliegue en Railway](#despliegue-en-railway) · 7. [Usuarios del panel](#usuarios-del-panel)
8. [Links del repartidor y del cliente](#links-del-repartidor-y-del-cliente)
9. [Backup y restauración](#backup-y-restauración) · 10. [Purga a los 60 días](#purga-de-datos-a-los-60-días)
11. [Monitoreo y avisos](#monitoreo-y-avisos) · 12. [Renovaciones y vencimientos](#renovaciones-y-vencimientos)
13. [Versiones fijas](#versiones-fijas-de-las-librerías) · 14. [CI](#ci-github-actions)

## Cómo se trabaja

- **Tablero:** [Seguimiento de entregas - Casa Gourmet](https://trello.com/b/Rg7eUUnU/seguimiento-de-entregas-casa-gourmet) en Trello.
  Leer primero la tarjeta "CÓMO LEER EL TABLERO".
- **Sprints:** cada tarjeta se llama `S<sprint> · <MoSCoW> · <ID> · <título>` y cita los
  RF/RNF/RN del SRS que cubre.
- **Flujo:** Backlog → Listo para desarrollar → En desarrollo (máx. 2) → Revisión de código →
  Testing → Validación humana → Terminado → Entregado.
- **Ramas:** nadie pushea directo a `main`. Todo cambio entra por pull request y se mergea
  con los 5 checks del CI en verde (ver [docs/configurar-github.md](docs/configurar-github.md)).
  Nombre de rama sugerido: `tt-02-esqueleto`, `hu-01-login`, etc. El PR lleva el link a la tarjeta.

## Estructura

```
src/seguimiento/
  dominio/   reglas de negocio RN-xx, funciones puras (sin FastAPI ni base de datos)
  infra/     configuración, base de datos (SQLAlchemy) y servicios
  api/       FastAPI: valida, delega en el dominio y responde
  usuarios.py   comando para gestionar usuarios del panel
  tareas.py     comando de tareas programadas (purga)
migrations/  migraciones de Alembic
backup/      servicio de backup nocturno y restauración (ver backup/LEEME.md)
tests/       dominio/, api/, infra/ y fixtures/ (solo archivos anonimizados)
docs/        SRS, diagramas y guías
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

El `.env.example` trae una contraseña de desarrollo (`cambiar-en-local`) que sirve tal cual para local.
Si la cambiás, evitá caracteres como `@`, `/` o `:` y cambiala también en `DATABASE_URL`.
El `.env` no se sube a git.

Probar: <http://localhost:8000/health> debe responder `{"status":"ok","database":"ok"}`.
Las páginas de documentación de la API (`/docs`, `/redoc`) están **cerradas** por seguridad; para verlas
en local, agregá `DOCS_ABIERTAS=true` al `.env` y reiniciá. En producción no se definen.

### Sin Docker para la API (más cómodo para desarrollar)

Requiere el `.env` del paso anterior, con `DATABASE_URL` apuntando a la misma contraseña que `POSTGRES_PASSWORD`.

```bash
docker compose up -d db                     # solo la base
python -m venv .venv
source .venv/bin/activate                   # en Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt         # versiones fijas
pip install --no-deps -e .
alembic upgrade head                        # corre las migraciones
uvicorn seguimiento.api.main:app --reload
```

Para correr la API sin https hay que dejar `COOKIE_SEGURO=false` (ya viene así en `.env.example`).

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

Algunas pruebas de integración necesitan una base real: definí `TEST_DATABASE_URL` apuntando a una base
**de prueba** (nunca a la de producción). Sin esa variable se omiten.

## Variables de entorno

Sin valores: los reales de producción viven solo en Railway. Los de desarrollo están en `.env.example`.

| Variable | Qué hace | Obligatoria | En producción |
|---|---|---|---|
| `DATABASE_URL` | Conexión a Postgres. Para la app debe empezar con `postgresql+psycopg://`. | Sí (sin ella la app no arranca) | La arma Railway con la referencia al servicio Postgres |
| `BASE_PUBLICA` | Dirección pública; con ella se arman los links del repartidor y del cliente. | No (por defecto `http://localhost:8000`) | La dirección `https://…` real |
| `WHATSAPP_CONSULTAS` | WhatsApp de consultas de Casa Gourmet: el botón «Escribinos por WhatsApp» de la página del cliente. Acepta cualquier formato de teléfono argentino. | No (sin él, la página pide responder el mensaje donde llegó el link) | El número de consultas de Casa Gourmet |
| `PROXIES_DE_CONFIANZA` | Cuántos proxies propios hay delante (para la IP real, el tope de intentos y la redirección a https). | No (por defecto 0) | `1` |
| `COOKIE_SEGURO` | La cookie de sesión viaja solo por https. | No (por defecto `true`) | **No se define** |
| `FORZAR_HTTPS` | Redirige http a https y manda HSTS. Solo actúa con proxy delante y `BASE_PUBLICA` en https. | No (por defecto `true`) | No se define |
| `DOCS_ABIERTAS` | Abre `/docs`, `/redoc` y `/openapi.json`. | No (por defecto `false`) | **No se define** |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_PORT` | Solo para `docker-compose` en local. | Solo en local | No aplican |
| `TEST_DATABASE_URL` | Base de prueba para las pruebas de integración. | Solo para esas pruebas | No aplica |

Variables del servicio de backup (`BACKUP_PASSPHRASE`, `GH_TOKEN`, `GH_REPO`, `RETENTION_COPIES`,
`HEALTHCHECK_URL`): ver [backup/LEEME.md](backup/LEEME.md).

## Despliegue en Railway

La app se despliega en Railway desde este repositorio (rama `main`). El proyecto tiene cuatro servicios:

| Servicio | Qué es | Cómo se configura |
|---|---|---|
| **app** | La API y las pantallas | Raíz del repo, usa el `Dockerfile`. Al arrancar corre `alembic upgrade head` y después `uvicorn`, así que **las migraciones se aplican solas en cada despliegue**. Puerto 8000; `/health` sirve de chequeo de salud. |
| **Postgres** | La base de datos | Servicio de base de Railway. |
| **purga** | Tarea diaria de purga | Misma imagen que la app, **cron** `45 5 * * *` (05:45 UTC = 02:45 ART), comando `python -m seguimiento.tareas purgar`. |
| **backup** | Backup nocturno | Carpeta raíz `backup/`, cron `0 6 * * *` (06:00 UTC = 03:00 ART). Ver [backup/LEEME.md](backup/LEEME.md). |

Pasos para armarlo de cero:

1. Crear el proyecto en Railway y el servicio **Postgres**.
2. Crear el servicio **app** desde el repo (rama `main`). Cargar las variables de la tabla de arriba:
   `DATABASE_URL` (referencia al Postgres, con el prefijo `postgresql+psycopg://`), `BASE_PUBLICA` (la dirección
   `https://` que asigne Railway o el dominio propio) y `PROXIES_DE_CONFIANZA=1`. **No** definir
   `COOKIE_SEGURO` ni `DOCS_ABIERTAS`.
3. En Railway, los cambios de variables quedan pendientes hasta aplicarlos (botón de despliegue / "Apply changes").
   Si `BASE_PUBLICA` queda sin aplicar, los links salen con `localhost:8000`.
4. Verificar: `https://<BASE_PUBLICA>/health` responde `{"status":"ok","database":"ok"}`, `/docs` da 404
   y `http://` redirige a `https://`.
5. Crear los usuarios del panel (sección siguiente).
6. Crear los servicios **purga** y **backup** (secciones más abajo). La primera vez de la purga, correrla con `--simular`.

Cada merge a `main` redespliega la app desde Railway.

## Usuarios del panel

Los usuarios se gestionan por comando; la contraseña se pide por teclado (mínimo 10 caracteres) y nunca se
escribe como argumento ni queda en el historial:

```bash
python -m seguimiento.usuarios crear <usuario>
python -m seguimiento.usuarios desactivar <usuario>
python -m seguimiento.usuarios cambiar-clave <usuario>
```

- **Local con Docker:** `docker compose exec api python -m seguimiento.usuarios crear <usuario>`.
- **Producción:** desde la consola del servicio **app** en Railway. Si la consola web no deja escribir la
  contraseña, definir una variable temporal en el servicio, usarla y **borrarla** después (las claves no se
  mandan por chat).
- Después de crear un usuario, entrar en `/login`. La sesión dura 12 horas; 5 intentos fallidos bloquean al
  usuario 15 minutos (`cambiar-clave` lo desbloquea). Hay un tope de 10 intentos por minuto por IP.
- Todos los usuarios tienen los mismos permisos. `desactivar` cierra sus sesiones.

La API del panel está en `/api/panel/...` y exige la sesión (y la cabecera `X-CSRF-Token` en los POST).

## Links del repartidor y del cliente

- **Repartidor:** en el panel, "Link del repartidor" de una ruta (copiar o enviar por WhatsApp). Vence a las
  23:59:59 ART del día de la ruta, o antes si se regenera (el anterior deja de servir). Con la ruta abierta
  una vez con señal, funciona sin señal y sincroniza al volver.
- **Cliente:** se crea al enviar el primer aviso y vence 3 días después del estado final.
- Un link vencido o revocado responde "no disponible".
- Los tokens no aparecen en los logs. **Nunca** pegar un link con token en el repositorio, en un chat o en un documento.

## Backup y restauración

Backup nocturno cifrado (03:00 ART) a un repo privado de GitHub, con las 7 copias más nuevas. El detalle está en
[backup/LEEME.md](backup/LEEME.md); lo esencial:

- **Restaurar siempre en una base nueva**, nunca encima de la de producción.
- Hace falta la frase de cifrado (`BACKUP_PASSPHRASE`, guardada fuera de Railway) y acceso al repo de backups.
- Paso a paso en `backup/LEEME.md`, sección "Restaurar paso a paso": crear base nueva, correr `restore.sh`
  con el archivo `.dump.enc`, verificar tablas y conteos.
- `verify.sh` hace la restauración de prueba solo, con la copia más reciente, en una base temporal que después borra.
  Verificar siempre con una copia recién hecha: una copia de horas antes puede diferir por antigüedad y no por error.

## Purga de datos a los 60 días

Una tarea diaria borra dirección, comentario y nota de no entrega de las paradas de rutas de hace
61 días o más, y nombre y teléfono de los pedidos cuya parada más nueva también cumplió 61 días
(RN-18). No borra filas, ni eventos, ni comprobante, pagos o cobros.

```bash
python -m seguimiento.tareas purgar --simular   # cuenta qué borraría y no toca nada
python -m seguimiento.tareas purgar             # purga de verdad (una sola transacción)
```

En Railway va como servicio cron (ver tabla de despliegue), antes del backup. Si falla sale con error y el
servicio queda en rojo. El log dice solo cantidades, nunca datos de clientes. Es seguro correrla de nuevo.
Los datos purgados siguen cifrados en los backups hasta 7 días más.

## Monitoreo y avisos

- **Disponibilidad:** monitor gratuito de UptimeRobot sobre `/health`, cada 5 minutos, con aviso por mail
  cuando cae y cuando vuelve. Objetivo: 99 % de martes a sábado de 7:00 a 21:00 ART (el plan gratis avisa
  también fuera de ese horario).
- **Backup:** chequeo de healthchecks.io (periodo 1 día, margen 2 horas). Si el backup falla, avisa por mail;
  si no llega el ping, avisa cuando vence el margen. Variable `HEALTHCHECK_URL` del servicio de backup.
- **Servicios en Railway:** si la purga o el backup fallan, el servicio queda en rojo.
- Revisar cada mañana del piloto: ping verde del backup de las 03:00 y disponibilidad en UptimeRobot.

## Renovaciones y vencimientos

| Qué | Cuándo |
|---|---|
| Token de GitHub del backup (`GH_TOKEN`, fine-grained, solo el repo de backups) | Vence el **24/11/2027**: renovarlo y actualizar la variable en Railway antes |
| Frase de cifrado del backup | No vence, pero sin ella los backups no se abren: copia fuera de Railway (gestor de claves y papel) |
| Certificado https | Lo renueva Railway; con HSTS de un año, si falla no hay forma de entrar por http |

El registro de dónde está cada acceso (sin valores) se lleva en un índice aparte, fuera del repositorio.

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
