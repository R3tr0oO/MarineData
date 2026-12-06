"""Contrôles statiques de l'interface — les pièges déjà rencontrés en production."""
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "app" / "static" / "index.html"


@pytest.fixture(scope="module")
def html() -> str:
    return INDEX.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def js(html) -> str:
    return "\n;\n".join(re.findall(r"<script>(.*?)</script>", html, re.S))


def test_syntaxe_javascript(js, tmp_path):
    """Nécessite node ; ignoré s'il est absent."""
    if not shutil.which("node"):
        pytest.skip("node absent")
    f = tmp_path / "app.js"
    f.write_text(js, encoding="utf-8")
    r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[:600]


def test_code_du_worker_valide(js, tmp_path):
    """Le worker de parsing est construit par concaténation de chaînes :
    une erreur dedans ne se voit pas à la lecture du fichier principal."""
    if not shutil.which("node"):
        pytest.skip("node absent")
    m = re.search(r"var PARSE_WORKER_URL = \(function\(\) \{\s*var code = \[(.*?)\n  \]",
                  js, re.S)
    assert m, "worker de parsing introuvable"
    lines = re.findall(r"^\s*'(.*)',?$", m.group(1), re.M)
    code = "\n".join(ln.replace("\\\\", "\\").replace("\\'", "'") for ln in lines)
    f = tmp_path / "worker.js"
    f.write_text(code, encoding="utf-8")
    r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[:600]


def test_pas_d_identifiant_duplique(html):
    """Régression : deux curseurs partageaient l'id oSC."""
    ids = [i for i in re.findall(r'\bid="([^"]+)"', html) if "'" not in i and "+" not in i]
    dups = {k: v for k, v in Counter(ids).items() if v > 1}
    assert not dups, f"identifiants dupliqués : {dups}"


def test_pas_de_fonction_redefinie(js):
    """Régression : la règle de mesure avait écrasé haversine() du transect."""
    noms = re.findall(r"(?:^|\n)\s*(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(", js)
    dups = {k: v for k, v in Counter(noms).items() if v > 1}
    assert not dups, f"fonctions définies plusieurs fois : {dups}"


def test_references_dom_existantes(html, js):
    """$('x') doit correspondre à un id présent dans la page ou créé en JS."""
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    # Éléments injectés dynamiquement : o.id = 'x' ou id="x" dans un innerHTML
    ids |= set(re.findall(r"\.id\s*=\s*'([A-Za-z0-9_-]+)'", js))
    ids |= set(re.findall(r"id=\\?[\"']([A-Za-z0-9_-]+)\\?[\"']", js))
    refs = set(re.findall(r"\$\('([A-Za-z0-9_-]+)'\)", js))
    manquants = sorted(r for r in refs if r not in ids)
    assert not manquants, f"références DOM sans élément : {manquants}"


def test_telechargements_authentifies(js):
    """window.open ne transmet pas le jeton : interdit sur les routes /api/."""
    fautes = re.findall(r"window\.open\((['\"])(/api/[^'\"]*)\1", js)
    assert not fautes, f"window.open sur une route authentifiée : {fautes}"


def test_gestion_derreur_lisible(js):
    """Les erreurs d'API passent par apiErr(), sinon l'utilisateur voit
    « [object Object] » quand FastAPI renvoie une liste de validation."""
    brut = re.findall(r"throw new Error\(\((?:d|e1|dd) && (?:d|e1|dd)\.detail\)", js)
    assert not brut, f"gestion d'erreur brute détectée ({len(brut)}) — utiliser apiErr()"
    assert "function apiErr(" in js


def test_parseur_lit_len_tete(js):
    """Régression : lat/lon étaient inversés partout où |lon| <= 90."""
    assert "detectLatLonOrder" in js
    assert "latFirst" in js


def test_la_suite_ne_touche_pas_la_base_de_production(app_env):
    """Régression : un import de app.* en tête de module figeait DATA_DIR.

    L'application chargeait alors la vraie base, et les comptes de test
    entraient en collision avec les comptes réels.
    """
    from app import config
    assert Path(config.DATA_DIR) == Path(app_env), (
        f"l'application pointe sur {config.DATA_DIR} au lieu du dossier jetable")
    assert str(app_env) in config.DATABASE_URL
