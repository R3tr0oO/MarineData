"""Projets : CRUD, résumé serveur, aller-retour GeoJSON, partage."""
import copy

BASE_GJ = {
    "type": "FeatureCollection",
    "properties": {"generator": "Marine Data", "version": 2},
    "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [137.3, 37.0]},
         "properties": {"_type": "view", "schema": 3, "zoom": 9,
                        "location": "Toyama", "depth": 651, "eez": True}},
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [137.25, 37.05]},
         "properties": {"_type": "marker", "name": "Sphère"}},
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [137.2, 36.9]},
         "properties": {"_type": "mcda", "mode": "mean", "res": 70,
                        "crits": [{"id": "depth", "label": "Profondeur", "weight": 3,
                                   "target": 651, "tol": 80, "unit": "m", "kind": "target"}]}},
    ],
}


def test_creation_et_resume(client, auth):
    r = client.post("/api/projects", json={"name": "Résumé", "location": "Toyama",
                                           "depth": 651, "data": BASE_GJ}, headers=auth)
    assert r.status_code == 201, r.text
    meta = r.json()
    assert meta["schema_version"] == 3
    assert "37.0" in meta["bbox"]
    import json
    layers = json.loads(meta["layers"])
    assert layers["markers"] == 1
    assert layers["view"]["eez"] is True
    assert "mcda" in layers.get("other", [])


def test_aller_retour_identique(client, auth):
    r = client.post("/api/projects", json={"name": "AllerRetour", "location": "T",
                                           "depth": 651, "data": BASE_GJ}, headers=auth)
    pid = r.json()["id"]
    assert client.get(f"/api/projects/{pid}", headers=auth).json() == BASE_GJ


def test_ecrasement_meme_nom(client, auth):
    a = client.post("/api/projects", json={"name": "Même", "location": "T", "depth": 1,
                                           "data": BASE_GJ}, headers=auth).json()
    gj2 = copy.deepcopy(BASE_GJ)
    gj2["features"] = gj2["features"][:1]
    b = client.post("/api/projects", json={"name": "Même", "location": "T", "depth": 1,
                                           "data": gj2}, headers=auth).json()
    assert a["id"] == b["id"]
    import json
    assert "markers" not in json.loads(b["layers"])


def test_projet_inexistant(client, auth):
    assert client.get("/api/projects/999999", headers=auth).status_code == 404


def test_nom_vide_refuse(client, auth):
    r = client.post("/api/projects", json={"name": "", "location": "x", "depth": 1,
                                           "data": BASE_GJ}, headers=auth)
    assert r.status_code == 422


def test_geojson_non_objet_refuse(client, auth):
    r = client.post("/api/projects", json={"name": "Bad", "location": "x", "depth": 1,
                                           "data": "pas-du-geojson"}, headers=auth)
    assert r.status_code == 422


def test_partage_lecture_seule(client, auth):
    pid = client.post("/api/projects", json={"name": "Partagé", "location": "T", "depth": 1,
                                             "data": BASE_GJ}, headers=auth).json()["id"]
    sh = client.post(f"/api/projects/{pid}/share", headers=auth)
    assert sh.status_code == 200
    token = sh.json()["token"]

    pub = client.get(f"/api/shared/{token}")          # sans authentification
    assert pub.status_code == 200
    assert pub.json()["name"] == "Partagé"
    assert pub.json()["data"] == BASE_GJ

    assert client.get("/api/shared/jetonbidonquinexistepas").status_code == 404
    assert client.get(f"/s/{token}").status_code == 200

    assert client.delete(f"/api/projects/{pid}/share", headers=auth).status_code == 204
    assert client.get(f"/api/shared/{token}").status_code == 404


def test_partage_n_expose_pas_les_autres_projets(client, auth):
    pid = client.post("/api/projects", json={"name": "Visible", "location": "T", "depth": 1,
                                             "data": BASE_GJ}, headers=auth).json()["id"]
    token = client.post(f"/api/projects/{pid}/share", headers=auth).json()["token"]
    client.post("/api/projects", json={"name": "Caché", "location": "T", "depth": 1,
                                       "data": BASE_GJ}, headers=auth)
    assert client.get(f"/api/shared/{token}").json()["name"] == "Visible"
