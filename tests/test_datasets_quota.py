"""Fichiers archivés, quotas par utilisateur, entretien du cache."""
from datetime import UTC


def _upload(client, auth, name, content: bytes, kind="bathymetry"):
    return client.post(f"/api/datasets/upload?kind={kind}",
                       files={"file": (name, content, "text/csv")}, headers=auth)


def test_upload_et_telechargement(client, auth, bathy_csv):
    r = _upload(client, auth, "bathy.csv", bathy_csv.encode())
    assert r.status_code == 201, r.text
    meta = r.json()
    assert meta["rows"] > 0 and meta["lat_min"] is not None
    dl = client.get(f"/api/datasets/{meta['id']}/download", headers=auth)
    assert dl.status_code == 200 and b"latitude" in dl.content


def test_extension_refusee(client, auth):
    assert _upload(client, auth, "virus.exe", b"MZ\x00\x00").status_code == 415


def test_binaire_refuse(client, auth):
    assert _upload(client, auth, "faux.csv", b"\x00\x01\x02binaire").status_code == 415


def test_suppression(client, auth, bathy_csv):
    did = _upload(client, auth, "a-supprimer.csv", bathy_csv.encode()).json()["id"]
    assert client.delete(f"/api/datasets/{did}", headers=auth).status_code == 204
    assert client.get(f"/api/datasets/{did}/download", headers=auth).status_code == 404


def test_endpoint_quota(client, auth):
    q = client.get("/api/auth/quota", headers=auth).json()
    assert set(q) == {"datasets", "projects"}
    assert q["datasets"]["max_count"] > 0
    assert q["datasets"]["bytes"] >= 0


def test_quota_compte_la_consommation(client, auth, bathy_csv):
    avant = client.get("/api/auth/quota", headers=auth).json()["datasets"]
    _upload(client, auth, "compte.csv", bathy_csv.encode())
    apres = client.get("/api/auth/quota", headers=auth).json()["datasets"]
    assert apres["count"] == avant["count"] + 1
    assert apres["bytes"] > avant["bytes"]


def test_ecrasement_projet_ne_double_pas_le_quota(client, auth):
    gj = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [1, 2]},
         "properties": {"_type": "marker", "name": "x" * 20000}}]}
    client.post("/api/projects", json={"name": "Poids", "location": "x", "depth": 1,
                                       "data": gj}, headers=auth)
    a = client.get("/api/auth/quota", headers=auth).json()["projects"]["bytes"]
    client.post("/api/projects", json={"name": "Poids", "location": "x", "depth": 1,
                                       "data": gj}, headers=auth)
    b = client.get("/api/auth/quota", headers=auth).json()["projects"]["bytes"]
    assert a == b


def test_quota_refuse_au_dela(client, auth, monkeypatch):
    from app.services import quota
    monkeypatch.setattr(quota, "QUOTA_PROJECTS", 1)
    monkeypatch.setattr(quota, "QUOTA_PROJECT_MB", 1)
    gj = {"type": "FeatureCollection", "features": []}
    # le compte a déjà des projets : la création suivante doit être refusée
    r = client.post("/api/projects", json={"name": "Trop", "location": "x", "depth": 1,
                                           "data": gj}, headers=auth)
    assert r.status_code == 413
    assert "Quota" in r.json()["detail"]


def test_entretien_du_cache(app_env):
    from datetime import datetime, timedelta

    from app.database import SessionLocal
    from app.models import ProxyCache
    from app.services.quota import enforce_cache_cap, maintenance, purge_expired_cache
    now = datetime.now(UTC)
    with SessionLocal() as db:
        db.add(ProxyCache(key="perime", content_type="text/plain", body=b"x" * 100,
                          expires_at=now - timedelta(hours=1)))
        db.add(ProxyCache(key="valide", content_type="text/plain", body=b"y" * 100,
                          expires_at=now + timedelta(hours=1)))
        db.commit()
        assert purge_expired_cache(db) >= 1
        assert db.get(ProxyCache, "valide") is not None
        assert db.get(ProxyCache, "perime") is None
        assert isinstance(enforce_cache_cap(db), int)
        assert "cache" in maintenance(db)


def test_plafond_du_cache(app_env, monkeypatch):
    from datetime import datetime, timedelta

    from app.database import SessionLocal
    from app.models import ProxyCache
    from app.services import quota
    monkeypatch.setattr(quota, "CACHE_MAX_MB", 0)       # plafond quasi nul
    now = datetime.now(UTC)
    with SessionLocal() as db:
        for i in range(5):
            db.add(ProxyCache(key=f"gros{i}", content_type="text/plain", body=b"z" * 50_000,
                              expires_at=now + timedelta(hours=i + 1)))
        db.commit()
        assert quota.enforce_cache_cap(db) > 0


def test_reponses_servies_depuis_le_cache(client, auth, app_env):
    """Régression : les endpoints SAR/profil renvoyaient un objet Response
    jamais importé — invisible tant que le réseau échouait avant."""
    import hashlib
    import json
    from datetime import datetime, timedelta, timezone

    from app.database import SessionLocal
    from app.models import ProxyCache

    params = "36.60,37.40,136.80,137.80,2026-01-01,2026-12-04"
    key = "sar:" + hashlib.sha1(params.encode()).hexdigest()
    payload = json.dumps({"scenes": [{"id": "TEST", "datetime": "2026-11-28 20:47",
                                      "orbit": "ascending", "platform": "sentinel-1a",
                                      "collection": "sentinel-1-rtc"}]}).encode()
    with SessionLocal() as db:
        db.merge(ProxyCache(key=key, content_type="application/json", body=payload,
                            expires_at=datetime.now(timezone.utc) + timedelta(hours=6)))
        db.commit()

    r = client.get("/api/process/sar-scenes", headers=auth, params={
        "south": 36.6, "north": 37.4, "west": 136.8, "east": 137.8,
        "start": "2026-01-01", "end": "2026-12-04"})
    assert r.status_code == 200, r.text
    assert r.json()["scenes"][0]["id"] == "TEST"
