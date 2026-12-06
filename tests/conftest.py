"""Fixtures partagées : application isolée sur une base temporaire.

L'environnement est posé à l'import de ce fichier, pas dans une fixture :
pytest importe conftest avant les modules de test, donc un module qui importe
``app.*`` en tête de fichier voit déjà le dossier jetable. Dans une fixture,
cet import aurait figé ``app.config.DATA_DIR`` sur la base de production.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="marinedata-tests-"))
os.environ["MARINEDATA_DATA_DIR"] = str(DATA_DIR)
os.environ["DATABASE_URL"] = f"sqlite:///{DATA_DIR / 'test.db'}"
os.environ.pop("MARINEDATA_ADMIN_USER", None)
os.environ["MARINEDATA_DISABLE_RATE_LIMIT"] = "1"   # la suite n'est pas un abus
os.environ["MARINEDATA_NO_TILES"] = "1"             # pas de réseau dans les tests
os.environ.pop("OPENWATERS_TOKEN", None)            # on teste les limites anonymes


@pytest.fixture(scope="session")
def app_env():
    """Dossier de données jetable, déjà actif depuis l'import de conftest."""
    yield DATA_DIR
    shutil.rmtree(DATA_DIR, ignore_errors=True)


@pytest.fixture(scope="session")
def client(app_env):
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def token(client):
    """Premier compte créé → administrateur."""
    r = client.post("/api/auth/register",
                    json={"username": "testeur", "password": "motdepasse1"})
    assert r.status_code == 201, r.text
    return r.json()["token"]


@pytest.fixture
def auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def bathy_csv() -> str:
    """Petite grille bathymétrique synthétique (en-tête explicite)."""
    import numpy as np
    la = np.linspace(36.6, 37.4, 12)
    lo = np.linspace(136.8, 137.8, 14)
    rows = ["latitude,longitude,elevation"]
    for a in la:
        for o in lo:
            d = 80 + 1100 * np.exp(-(((a - 37.0) / 0.25) ** 2 + ((o - 137.3) / 0.3) ** 2))
            rows.append(f"{a:.4f},{o:.4f},{-d:.1f}")
    return "\n".join(rows)


@pytest.fixture
def bbox() -> dict:
    return {"s": 36.6, "n": 37.4, "w": 136.8, "e": 137.8}


@pytest.fixture
def grid_page():
    """Page de rapport PDF minimale et valide."""
    import numpy as np

    def _make(nr=8, nc=9, layer="bathymetry"):
        return {"layer": layer, "basemap": "osm", "grid": {
            "nr": nr, "nc": nc,
            "la": list(np.linspace(36.6, 37.4, nr)),
            "lo": list(np.linspace(136.8, 137.8, nc)),
            "flat": [float(100 + i % 97) for i in range(nr * nc)]}}
    return _make
