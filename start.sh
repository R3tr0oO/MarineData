#!/usr/bin/env bash
# MarineData — lancement sans Docker (crée le venv au premier lancement)
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -d .venv ]]; then
  echo "[1/3] Création de l'environnement virtuel…"
  python3 -m venv .venv
fi
source .venv/bin/activate
echo "[2/3] Installation des dépendances…"
pip install -q -r requirements.txt
echo "[3/3] Démarrage — http://localhost:8000  (Ctrl+C pour arrêter)"
exec python run.py "$@"
