"""Lancement de MarineData depuis un terminal, sans Docker.

Usage :
  python run.py                  # http://localhost:8000  (dev, reload)
  python run.py --https          # https://localhost:8443 (certs/local.*)
  python run.py --port 9000 --host 0.0.0.0 --no-reload

Prérequis : pip install -r requirements.txt
(ou utiliser start.bat / start.sh qui créent le venv automatiquement)
"""
import argparse
from pathlib import Path

import uvicorn

CERT = Path("certs/local.crt")
KEY = Path("certs/local.key")

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="MarineData — serveur local")
    p.add_argument("--host", default="127.0.0.1",
                   help="0.0.0.0 pour exposer sur le réseau local")
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--https", action="store_true",
                   help="TLS avec certs/local.crt|key (générés via scripts/gen-local-cert.sh)")
    p.add_argument("--no-reload", action="store_true")
    a = p.parse_args()

    kwargs = dict(host=a.host, port=a.port or (8443 if a.https else 8000),
                  reload=not a.no_reload)
    if a.https:
        if not (CERT.exists() and KEY.exists()):
            raise SystemExit("Certificats absents — lancer scripts/gen-local-cert.sh d'abord")
        kwargs.update(ssl_certfile=str(CERT), ssl_keyfile=str(KEY))

    scheme = "https" if a.https else "http"
    print(f"→ MarineData sur {scheme}://{'localhost' if a.host=='127.0.0.1' else a.host}:{kwargs['port']}"
          f"   (docs API : /docs, admin : /admin)")
    uvicorn.run("app.main:app", **kwargs)
