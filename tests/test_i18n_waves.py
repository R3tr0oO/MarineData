"""Internationalisation, unités, démo, et double source de vagues."""
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "app" / "static" / "index.html"


@pytest.fixture(scope="module")
def js() -> str:
    html = INDEX.read_text(encoding="utf-8")
    return "\n;\n".join(re.findall(r"<script>(.*?)</script>", html, re.S))


# ───────────────────────── interface bilingue ─────────────────────────

PAIRE = r'"((?:[^"\\]|\\.)*)"\s*:\s*\n?\s*"((?:[^"\\]|\\.)*)"'


def _dictionnaire(html: str) -> set:
    bloc = html[html.index("var I18N_EN = {"):html.index("var LANG =")]
    return {k.replace('\\"', '"').replace("\\'", "'")
            for k, _ in re.findall(PAIRE, bloc)}


def test_dictionnaire_fourni(js):
    assert "var I18N_EN = {" in js
    cles = _dictionnaire(INDEX.read_text(encoding="utf-8"))
    assert len(cles) > 180, f"dictionnaire trop maigre : {len(cles)} entrées"


def test_pas_de_traduction_morte():
    """Une clé qui ne correspond plus à aucun texte est une traduction morte."""
    html = INDEX.read_text(encoding="utf-8")
    reste = html[html.index("<body"):]
    mortes = sorted(k for k in _dictionnaire(html) if k not in reste)
    assert not mortes, f"traductions sans texte correspondant : {mortes[:8]}"


def test_couverture_de_traduction():
    """Au moins 90 % des textes visibles doivent être traduits."""
    html = INDEX.read_text(encoding="utf-8")
    lignes = html.splitlines()
    bs = next(i for i, ln in enumerate(lignes) if ln.startswith("<body"))
    se = next(i for i, ln in enumerate(lignes) if i > bs and "<script>" in ln)
    corps = "\n".join(lignes[bs:se])
    fr = re.compile(r"[A-Za-zÀ-ÿ]{3,}")
    textes = set()
    for m in re.finditer(r"<(button|label|span|div|p|h[1-4]|option|th)([^>]*)>([^<>]{2,140})</\1>", corps):
        t = m.group(3).strip()
        if t and fr.search(t):
            textes.add(t)
    for attr in ("title", "placeholder"):
        for m in re.finditer(attr + r'="([^"]{3,140})"', corps):
            if fr.search(m.group(1)):
                textes.add(m.group(1))
    # noms propres, exemples de format et extraits de code : hors périmètre
    hors = {"GEBCO", "MARINE DATA", "OSM", "Satellite", "Suruga Bay, Japan",
            "Pass", "User", "English", "Français", "Langue / Language"}
    textes = {t for t in textes
              if not (t.startswith(("#", "//", "ex:")) or "ncols" in t
                      or t.startswith("Degrés") or t.startswith("UTM —") or t in hors)}
    cles = _dictionnaire(html)
    manquants = sorted(t for t in textes if t not in cles)
    couverture = (len(textes) - len(manquants)) / max(1, len(textes))
    assert couverture >= 0.90, (
        f"couverture {couverture:.0%} — non traduits : {manquants[:10]}")


def test_collecte_des_originaux_une_seule_fois(js):
    """Régression : retraduire écrasait le français d'origine."""
    assert "I18N_SEEN" in js
    assert "function i18nCollect(append)" in js


def test_formatteurs_unites(js):
    for f in ("function fmtDepth(", "function fmtLength(", "function fmtArea2(",
              "function fmtSpeed(", "function fmtTemp(", "function fmtLatLon(",
              "function toDMS(", "function toUTM("):
        assert f in js, f"formateur manquant : {f}"


def test_pas_de_collision_avec_fmtCoord(js):
    """fmtCoord(v, isLat) existait déjà : le nouveau doit porter un autre nom."""
    assert len(re.findall(r"function fmtCoord\(", js)) == 1


def test_toast_ne_masque_pas_la_fonction_de_traduction(js):
    """Régression : « var t » dans T() masquait la fonction t() par hoisting."""
    corps = js[js.index("function T(m, kind)"):]
    corps = corps[:corps.index("\n}")]
    assert "window.t" in corps
    assert not re.search(r"\bvar t\b", corps)


# ───────────────────────── démo et visite guidée ─────────────────────────

def test_demo_et_visite_presentes(js):
    for f in ("function loadDemo(", "function startTour(", "function maybeWelcome(",
              "function demoBathy(", "function demoCurrents(", "function demoLitho("):
        assert f in js, f"fonction manquante : {f}"


def test_visite_guidee_bilingue(js):
    bloc = js[js.index("var TOUR = ["):js.index("function startTour()")]
    fr = len(re.findall(r"\bfr:", bloc))
    en = len(re.findall(r"\ben:", bloc))
    assert fr >= 5 and fr == en, f"étapes non bilingues : {fr} fr / {en} en"


def test_demo_annoncee_comme_synthetique(js):
    assert "synthétiques" in js or "synthetic" in js


# ───────────────────────── vagues : deux sources ─────────────────────────

def test_archive_vagues_convertisseur():
    from app.services.netcdf_convert import ConversionError, openmeteo_marine_to_scalar_csv
    points = [{"latitude": 36.7 + i * 0.05, "longitude": 137.0 + i * 0.05,
               "hourly": {"wave_height": [0.5] * 12 + [1.2 + i * 0.1] + [0.4] * 11}}
              for i in range(8)]
    csv = openmeteo_marine_to_scalar_csv(points, 12)
    lignes = csv.strip().splitlines()
    assert lignes[0] == "lat,lon,value"
    assert len(lignes) - 1 == 8
    assert abs(float(lignes[1].split(",")[2]) - 1.2) < 1e-6

    # valeurs nulles ignorées, heure hors série ignorée
    with pytest.raises(ConversionError):
        openmeteo_marine_to_scalar_csv(points, 99)
    with pytest.raises(ConversionError):
        openmeteo_marine_to_scalar_csv(
            [{"latitude": 1, "longitude": 2, "hourly": {"wave_height": [None] * 24}}], 12)


@pytest.mark.parametrize("decalage_jours,attendu", [
    (-400, "Archive"),     # passé lointain → archive
    (-30, "Archive"),      # passé récent  → archive
    (1, "WW3"),            # prévision     → WaveWatch III
])
def test_choix_de_la_source_selon_la_date(client, auth, decalage_jours, attendu):
    """Le réseau est coupé en test : le message d'erreur révèle la source visée."""
    d = date.today() + timedelta(days=decalage_jours)
    r = client.get("/api/process/waves-direct", headers=auth, params={
        "south": 36.6, "north": 37.4, "west": 136.8, "east": 137.8,
        "time": f"{d}T12:00:00Z"})
    assert r.status_code in (200, 422, 502, 504)
    if r.status_code == 200:
        assert r.headers.get("X-Data-Source") in ("noaa-ww3", "open-meteo-archive")
    else:
        assert attendu in r.json()["detail"], r.json()["detail"]


def test_date_mal_formee_refusee(client, auth):
    r = client.get("/api/process/waves-direct", headers=auth, params={
        "south": 36.6, "north": 37.4, "west": 136.8, "east": 137.8, "time": "hier"})
    assert r.status_code == 400


def test_antimeridien_refuse_pour_les_vagues(client, auth):
    r = client.get("/api/process/waves-direct", headers=auth, params={
        "south": -18, "north": -16, "west": 178, "east": -178,
        "time": f"{date.today()}T12:00:00Z"})
    assert r.status_code == 422 and "antiméridien" in r.json()["detail"]
