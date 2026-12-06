"""Rapport PDF : types de pages, limites, robustesse des cas dégénérés."""
import pytest


def _pdf(client, auth, bbox, pages, title="Test"):
    return client.post("/api/report/pdf",
                       json={"title": title, "bbox": bbox, "pages": pages}, headers=auth)


def test_page_bathymetrie(client, auth, bbox, grid_page):
    r = _pdf(client, auth, bbox, [grid_page()])
    assert r.status_code == 200
    assert r.content[:5] == b"%PDF-"


@pytest.mark.parametrize("layer,extra", [
    ("scalar", {"unit": "°C", "label": "T° eau"}),
    ("scalar", {"cmap": "clouds", "unit": "%"}),
    ("scalar", {"cmap": "proba", "unit": "%"}),
])
def test_pages_scalaires(client, auth, bbox, grid_page, layer, extra):
    page = {**grid_page(layer=layer), **extra}
    assert _pdf(client, auth, bbox, [page]).status_code == 200


def test_page_marqueurs_et_seismes(client, auth, bbox):
    pages = [
        {"layer": "markers", "markers": [{"lat": 37.0, "lng": 137.3, "label": "<b>X</b> & 'y'"}]},
        {"layer": "earthquakes", "quakes": [{"lat": 37.0, "lng": 137.3, "mag": 5.4, "depth": 12},
                                            {"lat": 36.9, "lng": 137.1, "mag": 0, "depth": 0}]},
    ]
    assert _pdf(client, auth, bbox, pages).status_code == 200


def test_page_lithologie_sans_classes_refusee(client, auth, bbox, grid_page):
    r = _pdf(client, auth, bbox, [grid_page(layer="lithology")])
    assert r.status_code == 422


def test_page_3d(client, auth, bbox, grid_page):
    page = {**grid_page(nr=20, nc=20, layer="bathy3d"), "exaggeration": 40}
    assert _pdf(client, auth, bbox, [page]).status_code == 200


def test_grille_degeneree_message_clair(client, auth, bbox):
    """Régression : 1×1 provoquait un 500."""
    page = {"layer": "bathymetry", "grid": {"nr": 1, "nc": 1, "la": [37.0],
                                            "lo": [137.3], "flat": [100.0]}}
    r = _pdf(client, auth, bbox, [page])
    assert r.status_code == 422
    assert "trop petite" in r.json()["detail"]


def test_sar_image_illisible(client, auth, bbox):
    page = {"layer": "sar", "image_b64": "pas-du-base64!!",
            "bounds": [36.7, 136.9, 37.3, 137.7]}
    r = _pdf(client, auth, bbox, [page])
    assert r.status_code == 422


def test_limite_de_pages(client, auth, bbox, grid_page):
    """L'UI propose 12 cases : le plafond serveur doit les accepter."""
    assert _pdf(client, auth, bbox, [grid_page() for _ in range(12)]).status_code == 200
    r = _pdf(client, auth, bbox, [grid_page() for _ in range(20)])
    assert r.status_code == 422


def test_zero_page_refuse(client, auth, bbox):
    assert _pdf(client, auth, bbox, []).status_code == 422


def test_antimeridien_message_explicite(client, auth):
    r = _pdf(client, auth, {"s": -18, "n": -16, "w": 178, "e": -178},
             [{"layer": "markers", "markers": [{"lat": -17, "lng": 179, "label": "X"}]}])
    assert r.status_code == 422
    assert "antiméridien" in r.json()["detail"]


def test_emprises_mondiales(client, auth, grid_page):
    """Hémisphère sud, longitudes négatives, hautes latitudes."""
    for s, n, w, e in [(-40, -37, -75, -72), (43.5, 46, -4, -1), (70, 73, 30, 35)]:
        page = {"layer": "markers",
                "markers": [{"lat": (s + n) / 2, "lng": (w + e) / 2, "label": "X"}]}
        r = _pdf(client, auth, {"s": s, "n": n, "w": w, "e": e}, [page])
        assert r.status_code == 200, f"{s},{n},{w},{e} → {r.status_code}"
