#!/bin/sh
# Prueba de restauracion: baja la copia mas reciente del repo de backups, la descifra y la restaura
# en una base temporal (restore_test) dentro del mismo Postgres, compara y la borra. No toca la base real.
# Usar como "Custom Start Command" temporal: /usr/local/bin/verify.sh  (y volver a backup.sh despues).
set -eu
: "${DATABASE_URL:?}" "${BACKUP_PASSPHRASE:?}" "${GH_TOKEN:?}" "${GH_REPO:?}"
WORK=/tmp/v; rm -rf "$WORK"
git clone --depth 1 "https://x-access-token:${GH_TOKEN}@github.com/${GH_REPO}.git" "$WORK" 2>&1 | sed "s/${GH_TOKEN}/***/g"
LATEST="$(ls "$WORK"/seguimiento-*.dump.enc | sort | tail -1)"
echo "Copia mas reciente: $(basename "$LATEST") ($(wc -c < "$LATEST") bytes)"
openssl enc -d -aes-256-cbc -pbkdf2 -pass env:BACKUP_PASSPHRASE -in "$LATEST" -out /tmp/v.dump
pg_restore --list /tmp/v.dump | head -5 >/dev/null && echo "Descifrado OK, el dump es valido"
BASE="${DATABASE_URL%/*}"
psql "$DATABASE_URL" -c "DROP DATABASE IF EXISTS restore_test" -c "CREATE DATABASE restore_test"
pg_restore --no-owner --dbname "$BASE/restore_test" /tmp/v.dump
for DB in "${DATABASE_URL}" "$BASE/restore_test"; do
  echo "--- $(echo "$DB" | sed 's#.*/##') ---"
  psql "$DB" -At -c "select table_name, (xpath('/row/c/text()', query_to_xml('select count(*) as c from '||quote_ident(table_name), false, true, '')))[1]::text from information_schema.tables where table_schema='public' order by 1"
done
psql "$DATABASE_URL" -c "DROP DATABASE restore_test"
echo "VERIFICACION TERMINADA"
