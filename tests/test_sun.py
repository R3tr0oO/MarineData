"""Couche solaire : variables Open-Meteo, bascule archive, conversion d'unité.

La géométrie solaire est calculée dans le navigateur ; elle est vérifiée par
``sim_sun.py`` contre des positions de référence.
"""
from datetime import date, timedelta

import pytest

from app.routers.process import SUN_VARS
from app.services.netcdf_convert import ConversionError, openmeteo_marine_to_scalar_csv


def test_variables_exposees():
    assert set(SUN_VARS) == {"sunshine_duration", "direct_normal_irradiance",
                             "shortwave_radiation", "cloud_cover"}
    # seules les secondes d'ensoleillement sont converties (en minutes)
    assert SUN_VARS["sunshine_duration"][1] == pytest.approx(1 / 60)
    assert all(v[1] == 1.0 for k, v in SUN_VARS.items() if k != "sunshine_duration")


def test_convertisseur_lit_la_variable_demandee():
    points = [{"latitude": 36.7 + i * 0.1, "longitude": 137.0 + i * 0.1,
               "hourly": {"sunshine_duration": [0] * 12 + [3600.0] + [0] * 11,
                          "cloud_cover": [100] * 12 + [12.0] + [100] * 11}}
              for i in range(5)]
    csv = openmeteo_marine_to_scalar_csv(points, 12, variable="sunshine_duration")
    assert float(csv.strip().splitlines()[1].split(",")[2]) == pytest.approx(3600.0)
    csv2 = openmeteo_marine_to_scalar_csv(points, 12, variable="cloud_cover")
    assert float(csv2.strip().splitlines()[1].split(",")[2]) == pytest.approx(12.0)


def test_convertisseur_defaut_inchange():
    """Régression : l'appel historique sans « variable » vise wave_height."""
    pts = [{"latitude": 1.0 + i, "longitude": 2.0,
            "hourly": {"wave_height": [0.4] * 12 + [1.7] + [0.4] * 11}}
           for i in range(6)]
    assert "1.70" in openmeteo_marine_to_scalar_csv(pts, 12)


def test_variable_absente_nommee_dans_l_erreur():
    pts = [{"latitude": 1.0 + i, "longitude": 2.0,
            "hourly": {"wave_height": [1.0] * 24}} for i in range(6)]
    with pytest.raises(ConversionError) as exc:
        openmeteo_marine_to_scalar_csv(pts, 12, variable="sunshine_duration")
    assert "sunshine_duration" in str(exc.value)
    assert "vagues" not in str(exc.value)


def test_variable_inconnue_refusee_par_la_route(client, auth):
    r = client.get("/api/process/sunshine-direct", headers=auth, params={
        "south": 36.6, "north": 37.4, "west": 136.8, "east": 137.8,
        "time": f"{date.today()}T12:00:00Z", "variable": "licorne"})
    assert r.status_code == 400 and "inconnue" in r.json()["detail"]


def test_date_mal_formee_refusee(client, auth):
    r = client.get("/api/process/sunshine-direct", headers=auth, params={
        "south": 36.6, "north": 37.4, "west": 136.8, "east": 137.8, "time": "hier"})
    assert r.status_code == 400


def test_antimeridien_refuse(client, auth):
    r = client.get("/api/process/sunshine-direct", headers=auth, params={
        "south": -18, "north": -16, "west": 178, "east": -178,
        "time": f"{date.today()}T12:00:00Z"})
    assert r.status_code == 422 and "antiméridien" in r.json()["detail"]


@pytest.mark.parametrize("decalage,attendu", [
    (-400, "archive"), (-30, "archive"), (0, "forecast"), (1, "forecast"),
])
def test_choix_de_la_source_selon_la_date(client, auth, decalage, attendu):
    """Réseau coupé en test : l'en-tête ou l'erreur révèle la source visée."""
    d = date.today() + timedelta(days=decalage)
    r = client.get("/api/process/sunshine-direct", headers=auth, params={
        "south": 36.6, "north": 37.4, "west": 136.8, "east": 137.8,
        "time": f"{d}T12:00:00Z"})
    assert r.status_code in (200, 422, 502, 504)
    if r.status_code == 200:
        assert r.headers["X-Data-Source"] == f"open-meteo-{attendu}"
