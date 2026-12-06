"""Authentification, sessions, isolation entre comptes."""


def test_premier_compte_est_admin(client, token):
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["is_admin"] is True


def test_me_sans_jeton_refuse(client):
    assert client.get("/api/auth/me").status_code == 401


def test_nom_trop_court_refuse(client):
    r = client.post("/api/auth/register", json={"username": "ab", "password": "motdepasse1"})
    assert r.status_code == 422


def test_mot_de_passe_trop_court_refuse(client):
    r = client.post("/api/auth/register", json={"username": "valide", "password": "court"})
    assert r.status_code == 422


def test_nom_avec_espace_refuse(client):
    r = client.post("/api/auth/register",
                    json={"username": "avec espace", "password": "motdepasse1"})
    assert r.status_code == 422


def test_nom_deja_pris(client, token):
    r = client.post("/api/auth/register",
                    json={"username": "testeur", "password": "motdepasse1"})
    assert r.status_code == 409


def test_inscription_valide_apres_echecs(client):
    """Régression : le quota anti-abus ne doit compter que les ÉCHECS."""
    for _ in range(3):
        client.post("/api/auth/register", json={"username": "ab", "password": "x"})
    r = client.post("/api/auth/register",
                    json={"username": "apreserreurs", "password": "motdepasse1"})
    assert r.status_code == 201, r.text


def test_connexion_mauvais_mot_de_passe(client, token):
    r = client.post("/api/auth/login", json={"username": "testeur", "password": "faux12345"})
    assert r.status_code == 401


def test_isolation_entre_comptes(client, auth):
    gj = {"type": "FeatureCollection", "features": []}
    client.post("/api/projects", json={"name": "Privé", "location": "x", "depth": 1,
                                       "data": gj}, headers=auth)
    other = client.post("/api/auth/register",
                        json={"username": "intrus", "password": "motdepasse1"}).json()["token"]
    h2 = {"Authorization": f"Bearer {other}"}
    assert client.get("/api/projects", headers=h2).json() == []
    assert client.get("/api/admin/tables", headers=h2).status_code == 403
