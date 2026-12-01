#!/bin/sh
# Retencion por NOMBRE: conserva las N copias mas nuevas (el nombre lleva la fecha UTC) y borra el resto.
# No se usa la fecha de modificacion del archivo: al clonar el repo todos quedan con la fecha de hoy.
# Uso: retencion.sh <carpeta> <cantidad_a_conservar>
set -eu
DIR="$1"; KEEP="$2"
case "$KEEP" in ''|*[!0-9]*) echo "ERROR: cantidad invalida: $KEEP"; exit 1 ;; esac
[ "$KEEP" -ge 1 ] || { echo "ERROR: hay que conservar al menos 1 copia"; exit 1; }
cd "$DIR"
ls -1 seguimiento-*.dump.enc 2>/dev/null | sort -r | awk -v n="$KEEP" 'NR>n' | while read -r f; do
  echo "Borrando copia vieja: $f"
  rm -f -- "$f"
done
