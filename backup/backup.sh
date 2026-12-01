#!/bin/sh
# Backup nocturno: pg_dump -Fc -> cifrado AES-256 -> repo PRIVADO de GitHub. Retiene RETENTION_DAYS dias.
# Variables (todas de entorno, nada en archivos):
#   DATABASE_URL (postgresql://..., SIN +psycopg), BACKUP_PASSPHRASE,
#   GH_TOKEN (fine-grained, solo ese repo, permiso Contents: write), GH_REPO (owner/nombre),
#   RETENTION_COPIES (default 7: una por noche = 7 dias), HEALTHCHECK_URL (opcional; healthchecks.io)
#   GIT_BASE (solo para pruebas; default https://x-access-token:TOKEN@github.com)
set -eu
AQUI="$(cd "$(dirname "$0")" && pwd)"
: "${DATABASE_URL:?}" "${BACKUP_PASSPHRASE:?}" "${GH_TOKEN:?}" "${GH_REPO:?}"
RETENTION_COPIES="${RETENTION_COPIES:-${RETENTION_DAYS:-7}}"
# Aviso de falla: si algo sale mal, healthchecks.io recibe /fail y manda el mail al instante
# (y si el script ni siquiera arranca, el aviso de exito no llega y el mail sale igual).
fallo() {
  [ -z "${HEALTHCHECK_URL:-}" ] || curl -fsS -m 10 "${HEALTHCHECK_URL%/}/fail" >/dev/null 2>&1 || true
}
trap 'fallo' EXIT
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
NAME="seguimiento-$STAMP.dump.enc"
WORK=/tmp/repo; rm -rf "$WORK"
GIT_BASE="${GIT_BASE:-https://x-access-token:${GH_TOKEN}@github.com}"
# (sin tuberias hacia sed: una tuberia esconde el error de git y el script seguiria como si nada)
salida="$(git clone --depth 1 "${GIT_BASE}/${GH_REPO}.git" "$WORK" 2>&1)" || { echo "$salida" | sed "s/${GH_TOKEN}/***/g"; echo "ERROR: no se pudo clonar el repo de backups"; exit 1; }
cd "$WORK"
# Primero el dump a un archivo temporal (si pg_dump falla se corta aca) y recien despues se cifra.
pg_dump --format=custom --no-owner --file=/tmp/dump.tmp "$DATABASE_URL"
openssl enc -aes-256-cbc -pbkdf2 -salt -pass env:BACKUP_PASSPHRASE -in /tmp/dump.tmp -out "$NAME"
rm -f /tmp/dump.tmp
SIZE="$(wc -c < "$NAME")"
[ "$SIZE" -gt 1000 ] || { echo "ERROR: backup sospechosamente chico ($SIZE bytes)"; exit 1; }
[ "$SIZE" -lt 50000000 ] || { echo "ERROR: backup > 50 MB, repasar el enfoque (limite de GitHub 100 MB)"; exit 1; }
# Retencion: conservar las RETENTION_COPIES mas nuevas (por nombre, no por fecha de archivo)
sh "$AQUI/retencion.sh" . "$RETENTION_COPIES"
git config user.name "backup-bot"; git config user.email "backup-bot@users.noreply.github.com"
git add -A
# Historia de un solo commit: se pisa cada noche para que el repo no crezca y lo borrado no quede en el historial
git checkout --orphan nuevo >/dev/null 2>&1
git add -A; git commit -q -m "backup $STAMP"
salida="$(git push -q --force origin nuevo:main 2>&1)" || { echo "$salida" | sed "s/${GH_TOKEN}/***/g"; echo "ERROR: no se pudo subir el backup"; exit 1; }
echo "OK $STAMP $SIZE bytes; copias en el repo: $(ls seguimiento-*.dump.enc | wc -l)"
trap - EXIT
[ -z "${HEALTHCHECK_URL:-}" ] || curl -fsS -m 10 "$HEALTHCHECK_URL" >/dev/null
