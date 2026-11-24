#!/bin/sh
# Backup nocturno: pg_dump -Fc -> cifrado AES-256 -> repo PRIVADO de GitHub. Retiene RETENTION_DAYS dias.
# Variables (todas de entorno, nada en archivos):
#   DATABASE_URL (postgresql://..., SIN +psycopg), BACKUP_PASSPHRASE,
#   GH_TOKEN (fine-grained, solo ese repo, permiso Contents: write), GH_REPO (owner/nombre),
#   RETENTION_DAYS (default 7), HEALTHCHECK_URL (opcional)
set -eu
: "${DATABASE_URL:?}" "${BACKUP_PASSPHRASE:?}" "${GH_TOKEN:?}" "${GH_REPO:?}"
RETENTION_DAYS="${RETENTION_DAYS:-7}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
NAME="seguimiento-$STAMP.dump.enc"
WORK=/tmp/repo; rm -rf "$WORK"
git clone --depth 1 "https://x-access-token:${GH_TOKEN}@github.com/${GH_REPO}.git" "$WORK" 2>&1 | sed "s/${GH_TOKEN}/***/g"
cd "$WORK"
pg_dump --format=custom --no-owner "$DATABASE_URL" \
  | openssl enc -aes-256-cbc -pbkdf2 -salt -pass env:BACKUP_PASSPHRASE -out "$NAME"
SIZE="$(wc -c < "$NAME")"
[ "$SIZE" -gt 1000 ] || { echo "ERROR: backup sospechosamente chico ($SIZE bytes)"; exit 1; }
[ "$SIZE" -lt 50000000 ] || { echo "ERROR: backup > 50 MB, repasar el enfoque (limite de GitHub 100 MB)"; exit 1; }
# Retencion: borrar copias con mas de RETENTION_DAYS dias
find . -maxdepth 1 -name 'seguimiento-*.dump.enc' -mtime +"$RETENTION_DAYS" -delete
git config user.name "backup-bot"; git config user.email "backup-bot@users.noreply.github.com"
git add -A
# Historia de un solo commit: se pisa cada noche para que el repo no crezca y lo borrado no quede en el historial
git checkout --orphan nuevo >/dev/null 2>&1
git add -A; git commit -q -m "backup $STAMP"
git push -q --force origin nuevo:main 2>&1 | sed "s/${GH_TOKEN}/***/g"
echo "OK $STAMP $SIZE bytes; copias en el repo: $(ls seguimiento-*.dump.enc | wc -l)"
[ -z "${HEALTHCHECK_URL:-}" ] || curl -fsS -m 10 "$HEALTHCHECK_URL" >/dev/null
