"""Suivi de navires Open Waters AIS : quota d'emprise, enrichissement, erreurs.

Les coroutines sont lancées par ``run()`` plutôt que par un plugin pytest
asynchrone : aucune dépendance de test supplémentaire n'est nécessaire.
"""
import asyncio
import json

import httpx
import pytest

from app.services import ais


def run(coro):
    """Exécute une coroutine dans un test synchrone."""
    return asyncio.run(coro)


# ───────────────────────── quota d'emprise ─────────────────────────

@pytest.mark.parametrize("bbox,attendu", [
    ((36.6, 37.4, 136.8, 137.8), False),      # 0.8 deg² — passe tel quel
    ((36.0, 46.0, 130.0, 140.0), False),      # 100 deg² — pile la limite
    ((-20.0, 20.0, 100.0, 140.0), True),      # 1600 deg² — réduit
])
def test_reduction_d_emprise(bbox, attendu):
    s, n, w, e, reduit = ais.clamp_bbox(*bbox)
    assert reduit is attendu
    assert (n - s) * (e - w) <= ais.AIS_MAX_AREA_ANON + 1e-9
    if reduit:
        # le rectangle réduit reste centré sur le même point
        assert (s + n) / 2 == pytest.approx((bbox[0] + bbox[1]) / 2)
        assert (w + e) / 2 == pytest.approx((bbox[2] + bbox[3]) / 2)
    else:
        assert (s, n, w, e) == bbox


def test_reduction_reste_dans_les_bornes_du_globe():
    s, n, w, e, reduit = ais.clamp_bbox(-90, 90, -180, 180)
    assert reduit and -90 <= s < n <= 90 and -180 <= w < e <= 180


def test_emprise_trop_grande_refusee_sans_reduction():
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        ais.check_area(-20, 20, 100, 140)
    assert exc.value.status_code == 422
    assert "degrés carrés" in exc.value.detail
    assert "OPENWATERS_TOKEN" in exc.value.detail   # dit comment faire mieux


def test_antimeridien_refuse():
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        ais.check_area(-18, -16, 178, -178)
    assert exc.value.status_code == 400 and "antiméridien" in exc.value.detail


# ───────────────────────── classement des types ITU ─────────────────────────

@pytest.mark.parametrize("code,attendu", [
    (30, "fishing"), (31, "towing"), (32, "towing"), (35, "service"),
    (36, "pleasure"), (37, "pleasure"), (60, "passenger"), (69, "passenger"),
    (70, "cargo"), (79, "cargo"), (80, "tanker"), (89, "tanker"),
    (0, "other"), (99, "other"), (None, "other"),
])
def test_categorie_de_type(code, attendu):
    assert ais.group_of(code)[1] == attendu


# ───────────────────────── appels à l'API ─────────────────────────

def _transport(handler):
    return httpx.MockTransport(handler)


@pytest.fixture
def faux_api(monkeypatch):
    """Remplace le client httpx du service par un transport contrôlé."""
    appels = []

    def installer(handler):
        vrai = httpx.AsyncClient

        def fabrique(*a, **kw):
            kw["transport"] = _transport(handler)
            return vrai(*a, **kw)

        monkeypatch.setattr(ais.httpx, "AsyncClient", fabrique)
        return appels

    return installer


def test_vessels_enrichit_et_compte(faux_api):
    vus = []

    def handler(request):
        vus.append(request)
        return httpx.Response(200, json={
            "type": "FeatureCollection",
            "attribution": "Open Waters AIS · AISHub",
            "features": [
                {"type": "Feature",
                 "geometry": {"type": "Point", "coordinates": [137.1, 36.9]},
                 "properties": {"mmsi": "227001000", "type": 70, "sog": 12.3}},
                {"type": "Feature",
                 "geometry": {"type": "Point", "coordinates": [137.2, 37.0]},
                 "properties": {"mmsi": "227001001", "type": 80, "sog": 0}},
                {"type": "Feature",
                 "geometry": {"type": "Point", "coordinates": [137.3, 37.1]},
                 "properties": {"mmsi": "227001002", "type": 70}},
            ],
        })

    faux_api(handler)
    fc = run(ais.fetch_vessels(36.6, 37.4, 136.8, 137.8))

    assert fc["count"] == 3
    assert fc["groups"] == {"cargo": 2, "tanker": 1}
    assert fc["clamped"] is False
    assert fc["bbox_used"] == [36.6, 136.8, 37.4, 137.8]
    assert fc["attribution"] == "Open Waters AIS · AISHub"
    assert fc["features"][0]["properties"]["group"] == "cargo"

    # bbox envoyé à l'API : minLat,minLon,maxLat,maxLon
    q = dict(vus[0].url.params)
    assert q["bbox"] == "36.6,136.8,37.4,137.8"
    assert q["kind"] == "vessel" and q["max_age"] == "1h"
    assert "min_sog" not in q           # 0 ne doit pas être envoyé
    assert "MarineData/" in vus[0].headers["user-agent"]


def test_vessels_reduit_l_emprise_avant_d_appeler(faux_api):
    vus = []

    def handler(request):
        vus.append(request)
        return httpx.Response(200, json={"type": "FeatureCollection", "features": []})

    faux_api(handler)
    fc = run(ais.fetch_vessels(-20, 20, 100, 140))
    assert fc["clamped"] is True
    s, w, n, e = fc["bbox_used"]
    assert (n - s) * (e - w) <= ais.AIS_MAX_AREA_ANON + 1e-9
    assert dict(vus[0].url.params)["bbox"] == f"{s},{w},{n},{e}"


@pytest.mark.parametrize("status,extrait", [
    (401, "Jeton AIS refusé"),
    (403, "niveau supérieur"),
    (429, "Trop de requêtes"),
    (503, "ne reçoit plus de données"),
])
def test_erreurs_de_l_api_traduites(faux_api, status, extrait):
    from fastapi import HTTPException
    faux_api(lambda request: httpx.Response(status, text="nope"))
    with pytest.raises(HTTPException) as exc:
        run(ais.fetch_vessels(36.6, 37.4, 136.8, 137.8))
    assert extrait in exc.value.detail


def test_reponse_inattendue_signalee(faux_api):
    from fastapi import HTTPException
    faux_api(lambda request: httpx.Response(200, json={"type": "Feature"}))
    with pytest.raises(HTTPException) as exc:
        run(ais.fetch_vessels(36.6, 37.4, 136.8, 137.8))
    assert exc.value.status_code == 502


def test_trace_bornes_et_fenetre(faux_api):
    vus = []

    def handler(request):
        vus.append(request)
        return httpx.Response(200, json={
            "type": "Feature",
            "geometry": {"type": "LineString",
                         "coordinates": [[137.0, 36.9], [137.1, 37.0]]},
            "properties": {"times": ["2026-12-04T10:00:00Z", "2026-12-04T10:05:00Z"]},
        })

    faux_api(handler)
    gj = run(ais.fetch_track("227001000", hours=12))
    assert gj["geometry"]["type"] == "LineString"
    q = dict(vus[0].url.params)
    assert q["format"] == "geojson" and q["interval"] == "5m"
    assert q["from"].endswith("Z") and q["to"].endswith("Z")


def test_trace_sans_position_renvoie_404(faux_api):
    from fastapi import HTTPException
    faux_api(lambda r: httpx.Response(200, json={"type": "Feature", "geometry": None}))
    with pytest.raises(HTTPException) as exc:
        run(ais.fetch_track("227001000"))
    assert exc.value.status_code == 404


@pytest.mark.parametrize("mmsi", ["ABC", "12345", "2270010001"])
def test_mmsi_invalide(mmsi):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        run(ais.fetch_track(mmsi))
    assert exc.value.status_code == 400


# ───────────────────────── route HTTP et cache ─────────────────────────

def test_route_refuse_un_kind_inconnu(client, auth):
    r = client.get("/api/proxy/ais/vessels", headers=auth, params={
        "south": 36.6, "north": 37.4, "west": 136.8, "east": 137.8, "kind": "licorne"})
    assert r.status_code == 400


def test_route_sert_depuis_le_cache(client, auth, monkeypatch):
    """Deuxième appel identique : aucune requête réseau supplémentaire."""
    appels = {"n": 0}

    async def faux_fetch(*a, **kw):
        appels["n"] += 1
        return {"type": "FeatureCollection", "features": [], "count": 0,
                "groups": {}, "bbox_used": [1, 2, 3, 4], "clamped": False,
                "attribution": "test"}

    monkeypatch.setattr("app.services.ais.fetch_vessels", faux_fetch)
    p = {"south": 10.0, "north": 11.0, "west": 20.0, "east": 21.0}
    r1 = client.get("/api/proxy/ais/vessels", headers=auth, params=p)
    r2 = client.get("/api/proxy/ais/vessels", headers=auth, params=p)
    assert r1.status_code == r2.status_code == 200
    assert json.loads(r2.content)["attribution"] == "test"
    assert appels["n"] == 1, "la deuxième réponse aurait dû venir du cache"


# ───────────────────────── page PDF « navires » ─────────────────────────

def _navires(n=12):
    return [{"lat": 36.7 + (i % 4) * 0.15, "lng": 137.0 + (i // 4) * 0.2,
             "group": ["cargo", "tanker", "fishing", "other"][i % 4],
             "sog": 0 if i % 3 == 0 else 8.5, "cog": (i * 37) % 360,
             "name": f"NAVIRE {i}"} for i in range(n)]


def test_page_navires_rendue(client, auth):
    r = client.post("/api/report/pdf", headers=auth, json={
        "bbox": {"s": 36.6, "n": 37.4, "w": 136.8, "e": 137.8},
        "title": "Trafic", "pages": [
            {"layer": "ais", "basemap": "dark", "title": "Navires",
             "label": "12 navires", "source": "Open Waters AIS",
             "vessels": _navires()}]})
    assert r.status_code == 200, r.text
    assert r.content[:5] == b"%PDF-"
    assert len(r.content) > 8000


def test_page_navires_sans_navire_refusee(client, auth):
    r = client.post("/api/report/pdf", headers=auth, json={
        "bbox": {"s": 36.6, "n": 37.4, "w": 136.8, "e": 137.8},
        "title": "Trafic",
        "pages": [{"layer": "ais", "basemap": "dark", "title": "Navires"}]})
    assert r.status_code == 422 and "aucun navire" in r.json()["detail"].lower()


def test_page_navires_trop_dense_refusee(client, auth):
    r = client.post("/api/report/pdf", headers=auth, json={
        "bbox": {"s": 36.6, "n": 37.4, "w": 136.8, "e": 137.8},
        "title": "Trafic", "pages": [
            {"layer": "ais", "basemap": "dark", "title": "Navires",
             "vessels": _navires(3001)}]})
    assert r.status_code == 422 and "max 3000" in r.json()["detail"]


def test_page_navires_tolere_cap_et_vitesse_absents(client, auth):
    """Un navire sans route ni vitesse est un point, pas une erreur."""
    r = client.post("/api/report/pdf", headers=auth, json={
        "bbox": {"s": 36.6, "n": 37.4, "w": 136.8, "e": 137.8},
        "title": "Trafic", "pages": [
            {"layer": "ais", "basemap": "dark", "title": "Navires",
             "vessels": [{"lat": 37.0, "lng": 137.3, "group": "cargo"},
                         {"lat": 37.1, "lng": 137.4, "group": "other",
                          "cog": None, "sog": None}]}]})
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
