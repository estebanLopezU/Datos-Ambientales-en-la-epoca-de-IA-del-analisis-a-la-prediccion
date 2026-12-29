#!/usr/bin/env bash
# Publica en Vercel cada 30 minutos si hay datos nuevos (servidor Linux).
#
# Uso, en el servidor que recibe los datos:
#   PYTHON=/ruta/venv/bin/python bash scripts/publicacion_automatica.sh
#   bash scripts/publicacion_automatica.sh 15        # otro intervalo
#   bash scripts/publicacion_automatica.sh quitar    # la desactiva
#
# No activarla en dos equipos: cada uno taparia los datos del otro.
set -euo pipefail
cd "$(dirname "$0")/.."
marca="# clima-unal-publicar"
resto="$(crontab -l 2>/dev/null | grep -vF "$marca" || true)"

if [ "${1:-}" = "quitar" ]; then
  printf '%s\n' "$resto" | crontab -
  echo "Publicacion automatica desactivada."
  exit 0
fi

minutos="${1:-30}"
case "$minutos" in
  10|15|20|30) cuando="*/$minutos * * * *" ;;
  60) cuando="0 * * * *" ;;
  *) echo "Usa 10, 15, 20, 30 o 60 minutos." >&2; exit 1 ;;
esac
python="${PYTHON:-$(command -v python3)}"
"$python" -c "import django" || { echo "Indica el Python del entorno: PYTHON=/ruta/venv/bin/python" >&2; exit 1; }
command -v vercel >/dev/null || { echo "Falta Vercel CLI: npm install -g vercel" >&2; exit 1; }
[ -f .vercel/project.json ] || { echo "Falta enlazar el proyecto: vercel login && vercel link" >&2; exit 1; }
mkdir -p logs

# cron arranca con un PATH minimo: se le pasa el actual para encontrar vercel.
# La base se pasa solo si esta en otra ruta.
base="${ESTCAMPUS_DB_PATH:+ESTCAMPUS_DB_PATH='$ESTCAMPUS_DB_PATH' }"
linea="$cuando cd '$PWD' && PATH='$PATH' $base'$python' manage.py publicar --cada $minutos >> logs/publicar.log 2>&1 $marca"
{ [ -z "$resto" ] || printf '%s\n' "$resto"; printf '%s\n' "$linea"; } | crontab -
echo "Activada: revisa cada $minutos minutos y publica si hay datos nuevos."
echo "Registro: $PWD/logs/publicar.log"
