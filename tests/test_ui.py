"""Parcours navigateur de bout en bout (Playwright).

Marqué « ui » : exclu par défaut (`pytest -m "not ui"`), lancé dans un job
dédié en intégration continue. Nécessite un navigateur Chromium et un accès
réseau pour Leaflet (CDN).
"""
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.ui
ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    """Serveur réel, base jetable, limites de débit désactivées."""
    import os
    data = tmp_path_factory.mktemp("ui")
    port = _free_port()
    env = {**os.environ,
           "MARINEDATA_DATA_DIR": str(data),
           "DATABASE_URL": f"sqlite:///{data / 'ui.db'}",
           "MARINEDATA_DISABLE_RATE_LIMIT": "1"}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", str(port), "--no-access-log"],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            import urllib.request
            urllib.request.urlopen(base + "/api/health", timeout=1)
            break
        except Exception:
            time.sleep(0.5)
    else:
        proc.kill()
        pytest.fail("le serveur de test n'a pas démarré")
    yield base
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="module")
def page(server):
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage",
                                          "--use-gl=angle", "--use-angle=swiftshader",
                                          "--enable-unsafe-swiftshader"])
        pg = browser.new_page(viewport={"width": 1440, "height": 900})
        erreurs = []
        pg.on("pageerror", lambda e: erreurs.append(str(e)))
        pg.goto(server, wait_until="load", timeout=60000)
        pg.wait_for_timeout(2500)
        if not pg.evaluate("typeof L !== 'undefined'"):
            browser.close()
            pytest.skip("Leaflet (CDN) inaccessible — parcours navigateur ignoré")
        pg.fill("#authU", "uitest")
        pg.fill("#authP", "motdepasse1")
        pg.click("button:has-text('Créer un compte')")
        pg.wait_for_timeout(1500)
        pg.erreurs = erreurs
        yield pg
        browser.close()


def _csv_bathy(path: Path) -> Path:
    import numpy as np
    la, lo = np.linspace(36.6, 37.4, 30), np.linspace(136.8, 137.8, 34)
    rows = ["latitude,longitude,elevation"]
    for a in la:
        for o in lo:
            d = 80 + 1100 * np.exp(-(((a - 37.0) / 0.25) ** 2 + ((o - 137.3) / 0.3) ** 2))
            rows.append(f"{a:.4f},{o:.4f},{-d:.1f}")
    path.write_text("\n".join(rows))
    return path


def test_page_chargee_et_connectee(page):
    assert page.evaluate("typeof L !== 'undefined'"), "Leaflet non chargé"
    assert page.evaluate("typeof M !== 'undefined' && !!M.getBounds")
    assert page.eval_on_selector("#authOv", "e => getComputedStyle(e).display") == "none"


def test_chargement_bathymetrie_et_outils(page, tmp_path):
    page.evaluate("M.setView([37.0,137.3],9); $('inLoc').value='Toyama'; $('inD').value=651;")
    page.set_input_files("#fIn", str(_csv_bathy(tmp_path / "b.csv")))
    page.wait_for_timeout(4000)
    g = page.evaluate("() => G ? [G.nr, G.nc] : null")
    assert g == [30, 34], f"grille inattendue : {g}"

    # règle de mesure
    r = page.evaluate("""() => { measureAddPoint({lat:36.8,lng:137.0});
        measureAddPoint({lat:37.2,lng:137.6}); var t = $('msVals').textContent;
        measureClear(); return t; }""")
    assert "km" in r

    # transect (régression : la distance valait NaN)
    t = page.evaluate("""() => { TRN_A=L.latLng(36.8,137.0); TRN_B=L.latLng(37.2,137.6);
        computeTransect(); return $('trnMeta').textContent; }""")
    assert "NaN" not in t and "km" in t

    # analyse multicritère
    mc = page.evaluate("""() => { mcDetect(null); $('mcRes').value='40'; mcRun(null);
        return MC_GRID ? MC_GRID.top[0].v : null; }""")
    assert mc is not None and 0 <= mc <= 100


def test_aller_retour_projet(page):
    avant = page.evaluate("() => G ? [G.nr, G.nc] : null")
    page.evaluate("""async () => { window.prompt = function(){ return 'UITest'; };
        await saveProjectServer(); }""")
    page.wait_for_timeout(1500)
    page.evaluate("window.confirm = function(){ return true; }; clearAllData();")
    page.wait_for_timeout(800)
    assert page.evaluate("() => !!G") is False
    page.evaluate("""async () => {
        var l = await (await fetch('/api/projects')).json();
        var p = l.filter(function(x){ return x.name === 'UITest'; })[0];
        await restoreProject(await (await fetch('/api/projects/' + p.id)).json()); }""")
    page.wait_for_timeout(3000)
    assert page.evaluate("() => G ? [G.nr, G.nc] : null") == avant


def test_aucune_erreur_javascript(page):
    assert not page.erreurs, f"erreurs JS : {page.erreurs[:3]}"
