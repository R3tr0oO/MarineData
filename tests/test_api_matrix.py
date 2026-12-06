"""Matrice des routes : authentification, entrées invalides, cohérence.

Objectif : qu'aucune route ne réponde 500 ni ne laisse fuir une trace Python,
et que chaque refus porte un message compréhensible plutôt qu'un code nu.
"""
import json
from datetime import date

import pytest
from fastapi.routing import APIRoute

from app.main import app

AUJOURDHUI = f"{date.today()}T12:00:00Z"
EMPRISE = {"south": 36.6, "north": 37.4, "west": 136.8, "east": 137.8}

#: Paramètres valides minimaux par route, pour atteindre la logique métier.
PARAMS = {
    "/api/proxy/etopo": {"s": 36.6, "n": 37.4, "w": 136.8, "e": 137.8},
    "/api/proxy/hycom": {"south": 36.6, "north": 37.4, "west": 136.8, "east": 137.8,
                         "time": AUJOURDHUI},
    "/api/proxy/ais/vessels": EMPRISE,
    "/api/proxy/ais/track/{mmsi}": {},
    "/api/process/hycom-direct": {**EMPRISE, "time": AUJOURDHUI},
    "/api/process/hycom-temp-direct": {**EMPRISE, "time": AUJOURDHUI, "depth": 200},
    "/api/process/hycom-profile": {"lat": 37.0, "lon": 137.3, "time": AUJOURDHUI},
    "/api/process/waves-direct": {**EMPRISE, "time": AUJOURDHUI},
    "/api/process/sunshine-direct": {**EMPRISE, "time": AUJOURDHUI},
    "/api/process/sar-scenes": {"south": 36.6, "north": 37.4, "west": 136.8,
                                "east": 137.8, "start": "2026-11-01", "end": "2026-11-30"},
    "/api/process/sar-image": {"item_id": "X", "collection": "sentinel-1-rtc",
                               "south": 36.6, "north": 37.4, "west": 136.8, "east": 137.8},
    "/api/process/sar-change": {"item_a": "A", "item_b": "B",
                                "collection": "sentinel-1-rtc", "south": 36.6,
                                "north": 37.4, "west": 136.8, "east": 137.8},
    "/api/geocode/search": {"q": "Toyama"},
}


def _toutes_les_routes(conteneur=None):
    """Parcourt récursivement les routeurs inclus.

    Les routeurs montés par ``include_router`` n'apparaissent pas comme des
    APIRoute dans ``app.routes`` mais comme des conteneurs : une boucle plate
    ne voyait qu'une route sur quarante et un, et validait donc dans le vide.
    """
    conteneur = app if conteneur is None else conteneur
    for r in getattr(conteneur, "routes", []) or []:
        if isinstance(r, APIRoute):
            yield r
            continue
        # include_router enveloppe le routeur ; son contenu est accessible
        # par original_router selon les versions de FastAPI.
        for attribut in ("original_router", "router", "app"):
            interne = getattr(r, attribut, None)
            if interne is not None and getattr(interne, "routes", None):
                yield from _toutes_les_routes(interne)
                break


def routes_get():
    """Toutes les routes GET de l'API."""
    return sorted({r.path for r in _toutes_les_routes()
                   if "GET" in r.methods and r.path.startswith("/api/")})


def test_l_inventaire_des_routes_est_complet():
    """Garde-fou : si ce compte s'effondre, les tests de routes mentent."""
    toutes = list(_toutes_les_routes())
    assert len(toutes) >= 35, f"seulement {len(toutes)} routes vues"
    assert len(routes_get()) >= 20, f"seulement {len(routes_get())} routes GET"


def _concret(chemin: str) -> str:
    """Remplace les paramètres de chemin par des valeurs plausibles."""
    return (chemin.replace("{mmsi}", "227001000")
                  .replace("{dataset_id}", "999999")
                  .replace("{project_id}", "999999")
                  .replace("{name}", "users")
                  .replace("{mode}", "forecast"))


# ───────────────────── authentification ─────────────────────

#: Routes volontairement ouvertes : sonde de disponibilité et pages partagées.
PUBLIQUES = {"/api/auth/register", "/api/auth/login", "/api/shared/{token}",
             "/api/health"}


def test_toutes_les_routes_get_exigent_un_compte(client):
    """Aucune route de données ne doit répondre sans authentification."""
    fuites = []
    for chemin in routes_get():
        if chemin in PUBLIQUES or chemin.startswith("/api/shared"):
            continue
        url = _concret(chemin)
        r = client.get(url, params=PARAMS.get(chemin, {}))
        if r.status_code not in (401, 403):
            fuites.append(f"{url} → {r.status_code}")
    assert not fuites, "routes accessibles sans compte : " + "; ".join(fuites)


def test_jeton_invalide_refuse(client):
    faux = {"Authorization": "Bearer pas-un-jeton"}
    for chemin in ["/api/auth/me", "/api/projects", "/api/datasets", "/api/history"]:
        r = client.get(chemin, headers=faux)
        assert r.status_code == 401, f"{chemin} → {r.status_code}"


# ───────────────────── robustesse des entrées ─────────────────────

EMPRISES_INVALIDES = [
    ({"south": 40, "north": 30, "west": 10, "east": 20}, "sud au-dessus du nord"),
    ({"south": -95, "north": 10, "west": 10, "east": 20}, "latitude hors bornes"),
    ({"south": 10, "north": 20, "west": 200, "east": 210}, "longitude hors bornes"),
    ({"south": -18, "north": -16, "west": 178, "east": -178}, "antiméridien"),
    ({"south": 10, "north": 10, "west": 20, "east": 20}, "emprise nulle"),
]

ROUTES_EMPRISE = [
    "/api/process/hycom-direct", "/api/process/hycom-temp-direct",
    "/api/process/waves-direct", "/api/process/sunshine-direct",
    "/api/proxy/ais/vessels",
]


@pytest.mark.parametrize("chemin", ROUTES_EMPRISE)
@pytest.mark.parametrize("bbox,etiquette", EMPRISES_INVALIDES)
def test_emprises_invalides_refusees_proprement(client, auth, chemin, bbox, etiquette):
    p = dict(PARAMS.get(chemin, {}))
    p.update(bbox)
    r = client.get(chemin, headers=auth, params=p)
    assert r.status_code != 500, f"{etiquette} → 500 sur {chemin}"
    if r.status_code in (400, 422):
        detail = r.json().get("detail")
        texte = json.dumps(detail, ensure_ascii=False)
        assert "Traceback" not in texte and "File \\\"" not in texte
        assert len(texte) > 10, f"message trop court : {texte}"


@pytest.mark.parametrize("chemin", [
    "/api/process/hycom-direct", "/api/process/hycom-temp-direct",
    "/api/process/waves-direct", "/api/process/sunshine-direct",
])
@pytest.mark.parametrize("mauvaise_date", ["hier", "2026-13-45T99:00:00Z", "", "2026-12-05"])
def test_dates_invalides_refusees(client, auth, chemin, mauvaise_date):
    p = dict(PARAMS.get(chemin, {}))
    p["time"] = mauvaise_date
    r = client.get(chemin, headers=auth, params=p)
    assert r.status_code in (400, 422), f"{mauvaise_date!r} → {r.status_code}"
    assert "Traceback" not in r.text


def test_aucune_route_ne_renvoie_500_sur_parametres_vides(client, auth):
    """Sans aucun paramètre, une route doit répondre 422, jamais 500."""
    casses = []
    for chemin in routes_get():
        if chemin.startswith("/api/shared"):
            continue
        url = _concret(chemin)
        r = client.get(url, headers=auth)
        if r.status_code == 500:
            casses.append(f"{url} → 500")
    assert not casses, "; ".join(casses)


def test_identifiants_inexistants_donnent_404(client, auth):
    for url in ["/api/projects/999999", "/api/datasets/999999/download"]:
        r = client.get(url, headers=auth)
        assert r.status_code == 404, f"{url} → {r.status_code}"


def test_lien_de_partage_inconnu(client):
    r = client.get("/api/shared/jeton-inexistant")
    assert r.status_code == 404


# ───────────────────── rapport PDF ─────────────────────

TOUS_LES_CALQUES = ["bathymetry", "currents", "lithology", "scalar", "markers",
                    "clouds", "earthquakes", "eez", "bathy3d", "sar", "ais"]


def test_tous_les_types_de_page_sont_connus(client, auth):
    """Un type de page inconnu doit être refusé, pas ignoré en silence."""
    r = client.post("/api/report/pdf", headers=auth, json={
        "bbox": {"s": 36.6, "n": 37.4, "w": 136.8, "e": 137.8},
        "title": "T", "pages": [{"layer": "licorne", "basemap": "dark", "title": "X"}]})
    assert r.status_code == 422


@pytest.mark.parametrize("calque", TOUS_LES_CALQUES)
def test_chaque_calque_sans_donnee_est_refuse_avec_un_message(client, auth, calque):
    """Aucune page ne doit partir en 500 faute de données."""
    r = client.post("/api/report/pdf", headers=auth, json={
        "bbox": {"s": 36.6, "n": 37.4, "w": 136.8, "e": 137.8},
        "title": "T", "pages": [{"layer": calque, "basemap": "dark", "title": "X"}]})
    assert r.status_code != 500, f"{calque} → 500"
    assert "Traceback" not in r.text
    if r.status_code == 422:
        # detail : chaîne pour une HTTPException, liste pour la validation pydantic
        detail = json.dumps(r.json()["detail"], ensure_ascii=False).lower()
        assert calque in detail or "page" in detail or "field" in detail


def test_rapport_sans_page_refuse(client, auth):
    r = client.post("/api/report/pdf", headers=auth, json={
        "bbox": {"s": 36.6, "n": 37.4, "w": 136.8, "e": 137.8},
        "title": "T", "pages": []})
    assert r.status_code == 422


def test_trop_de_pages_refuse(client, auth):
    page = {"layer": "eez", "basemap": "dark", "title": "X"}
    r = client.post("/api/report/pdf", headers=auth, json={
        "bbox": {"s": 36.6, "n": 37.4, "w": 136.8, "e": 137.8},
        "title": "T", "pages": [page] * 40})
    assert r.status_code == 422
    assert "page" in json.dumps(r.json()["detail"], ensure_ascii=False).lower()


# ───────────────────── relais ouvert (régression) ─────────────────────

def test_les_proxys_externes_exigent_un_compte(client):
    """Régression : /api/proxy et /api/geocode étaient ouverts.

    Une instance exposée sur Internet servait de relais anonyme vers ETOPO,
    HYCOM, USGS, Open-Meteo et Open Waters AIS, aux frais de son quota.
    """
    ouvertes = []
    for url, params in [
        ("/api/proxy/earthquakes", {}),
        ("/api/proxy/etopo", {"s": 36.6, "n": 37.4, "w": 136.8, "e": 137.8}),
        ("/api/proxy/clouds/forecast", {}),
        ("/api/proxy/hycom", {"south": 36.6, "north": 37.4, "west": 136.8,
                              "east": 137.8, "time": AUJOURDHUI}),
        ("/api/proxy/ais/vessels", EMPRISE),
        ("/api/proxy/ais/stats", {}),
        ("/api/geocode/search", {"q": "Toyama"}),
    ]:
        r = client.get(url, params=params)
        if r.status_code != 401:
            ouvertes.append(f"{url} → {r.status_code}")
    assert not ouvertes, "accessibles sans compte : " + "; ".join(ouvertes)


def test_les_proxys_restent_accessibles_avec_un_compte(client, auth):
    """Le verrou ne doit pas casser l'usage normal : 401 interdit, 502 permis."""
    for url, params in [("/api/proxy/earthquakes", {}),
                        ("/api/geocode/search", {"q": "Toyama"})]:
        r = client.get(url, headers=auth, params=params)
        assert r.status_code != 401, f"{url} refusé à un compte valide"


def test_la_page_partagee_reste_publique(client, auth):
    """Un lien de partage doit fonctionner sans compte, c'est sa raison d'être."""
    cr = client.post("/api/projects", headers=auth, json={
        "name": "PartagePublic", "location": "Toyama", "depth": 651,
        "bbox": "36.6,37.4,136.8,137.8", "layers": "{}", "data": {"view": {"zoom": 9}}})
    assert cr.status_code in (200, 201), cr.text
    pid = cr.json()["id"]
    sr = client.post(f"/api/projects/{pid}/share", headers=auth)
    assert sr.status_code == 200
    jeton = sr.json()["url"].rsplit("/", 1)[-1]

    r = client.get(f"/api/shared/{jeton}")          # sans en-tête d'authentification
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "PartagePublic"
