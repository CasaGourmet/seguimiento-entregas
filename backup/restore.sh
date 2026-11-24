#!/bin/sh
# Uso: restore.sh <archivo.dump.enc> <URL_de_base_destino>
# Restaura en una base NUEVA (no pisa la de produccion). Requiere BACKUP_PASSPHRASE.
set -eu
: "${BACKUP_PASSPHRASE:?}"
openssl enc -d -aes-256-cbc -pbkdf2 -pass env:BACKUP_PASSPHRASE -in "$1" -out /tmp/restore.dump
pg_restore --no-owner --dbname "$2" /tmp/restore.dump
