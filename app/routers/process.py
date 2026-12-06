"""Chargement direct des courants HYCOM — remplace le workflow manuel.

- GET  /api/process/hycom-direct : le serveur télécharge le NetCDF HYCOM pour
  l'emprise affichée puis le convertit en CSV courants, chargé sur la carte
  en un clic.
"""
import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse, Response

from ..config import HYCOM_NCSS, USER_AGENT
from ..services.bbox import check_bbox, check_instant
from ..services.netcdf_convert import ConversionError, hycom_to_currents_csv
from ..services.ratelimit import rate_limit
from ..services.security import current_user

router = APIRouter(prefix="/api/process", tags=["process"],
                   dependencies=[Depends(current_user),
                                 Depends(rate_limit("process", 10, 60))])

@router.get("/hycom-direct", response_class=PlainTextResponse)
async def hycom_direct(north: float, south: float, west: float, east: float,
                       time: str, depth: float = 0):
    """Télécharge le NetCDF HYCOM côté serveur puis le convertit en CSV courants."""
    check_bbox(south, north, west, east)
    check_instant(time)
    w360 = west + 360 if west < 0 else west
    e360 = east + 360 if east < 0 else east
    params = {
        "var": ["water_u", "water_v"],
        "north": f"{north:.2f}", "south": f"{south:.2f}",
        "west": f"{w360:.2f}", "east": f"{e360:.2f}",
        "disableLLSubset": "on", "disableProjSubset": "on", "horizStride": "1",
        "time": time, "vertCoord": str(depth), "accept": "netcdf4",
    }
    async with httpx.AsyncClient(timeout=300, headers={"User-Agent": USER_AGENT}) as client:
        try:
            r = await client.get(HYCOM_NCSS, params=params)
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"HYCOM injoignable : {exc}") from exc
    if r.status_code != 200:
        raise HTTPException(r.status_code,
                            "HYCOM a refusé la requête (date/profondeur/emprise ?)")
    try:
        return PlainTextResponse(hycom_to_currents_csv(r.content), media_type="text/csv")
    except ConversionError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/hycom-temp-direct", response_class=PlainTextResponse)
async def hycom_temp_direct(north: float, south: float, west: float, east: float,
                            time: str, depth: float = 0):
    """Température de l'eau HYCOM (ts3z) à la profondeur choisie, pour l'emprise
    affichée — téléchargée et convertie côté serveur, sans clé API."""
    from ..config import HYCOM_TS_NCSS
    from ..services.netcdf_convert import hycom_to_scalar_csv
    check_bbox(south, north, west, east)
    check_instant(time)
    w360 = west + 360 if west < 0 else west
    e360 = east + 360 if east < 0 else east
    params = {
        "var": "water_temp",
        "north": f"{north:.2f}", "south": f"{south:.2f}",
        "west": f"{w360:.2f}", "east": f"{e360:.2f}",
        "disableLLSubset": "on", "disableProjSubset": "on", "horizStride": "1",
        "time": time, "vertCoord": str(depth), "accept": "netcdf4",
    }
    async with httpx.AsyncClient(timeout=300, headers={"User-Agent": USER_AGENT}) as client:
        try:
            r = await client.get(HYCOM_TS_NCSS, params=params)
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"HYCOM injoignable : {exc}") from exc
    if r.status_code != 200:
        raise HTTPException(r.status_code,
                            "HYCOM a refusé la requête (date/profondeur/emprise ?)")
    try:
        return PlainTextResponse(hycom_to_scalar_csv(r.content, "water_temp"),
                                 media_type="text/csv")
    except ConversionError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/waves-direct", response_class=PlainTextResponse)
async def waves_direct(south: float, north: float, west: float, east: float,
                       time: str):
    """Hauteur significative de vagues, quelle que soit la date.

    Deux sources complémentaires, choisies automatiquement :
    - **date récente ou à venir** → NOAA WaveWatch III (ERDDAP PacIOOS),
      grille complète 0,5°, fenêtre ≈ aujourd'hui → J+7 ;
    - **date passée** → archive Open-Meteo Marine (réanalyse), échantillonnée
      sur une grille de points couvrant la zone.

    La source retenue est indiquée dans l'en-tête `X-Data-Source`.
    Sans clé API dans les deux cas ; réponse mise en cache 30 min.
    """
    import hashlib
    from datetime import date, datetime, timedelta, timezone

    from ..config import CACHE_TTL_CLOUDS, ERDDAP_WW3, OPEN_METEO_MARINE
    from ..database import SessionLocal
    from ..services.cache import cache_get, cache_set
    from ..services.netcdf_convert import erddap_ww3_to_scalar_csv, openmeteo_marine_to_scalar_csv

    check_bbox(south, north, west, east)
    check_instant(time)
    jour = time[:10]
    heure = int(time[11:13])
    try:
        d = date.fromisoformat(jour)
    except ValueError as exc:
        raise HTTPException(400, "Date invalide") from exc

    # WaveWatch III ne porte que la prévision : au-delà d'un jour dans le
    # passé, on bascule sur l'archive.
    aujourdhui = datetime.now(timezone.utc).date()
    archive = d < aujourdhui - timedelta(days=1)
    source = "open-meteo-archive" if archive else "noaa-ww3"

    key = f"waves:{source}:" + hashlib.sha1(
        f"{south:.2f},{north:.2f},{west:.2f},{east:.2f},{time}".encode()).hexdigest()
    with SessionLocal() as db:
        cached = cache_get(db, key)
    if cached:
        return PlainTextResponse(cached[0].decode(), media_type="text/csv",
                                 headers={"X-Data-Source": source})

    if archive:
        # grille de points : Open-Meteo prend des listes de coordonnées
        n_side = 12
        lats, lons = [], []
        for i in range(n_side):
            for j in range(n_side):
                lats.append(f"{south + (north - south) * (i + 0.5) / n_side:.4f}")
                lons.append(f"{west + (east - west) * (j + 0.5) / n_side:.4f}")
        params = {"latitude": ",".join(lats), "longitude": ",".join(lons),
                  "hourly": "wave_height", "start_date": jour, "end_date": jour,
                  "timezone": "UTC"}
        async with httpx.AsyncClient(timeout=90,
                                     headers={"User-Agent": USER_AGENT}) as client:
            try:
                r = await client.get(OPEN_METEO_MARINE, params=params)
            except httpx.HTTPError as exc:
                raise HTTPException(502, f"Archive de vagues injoignable : {exc}") from exc
        if r.status_code != 200:
            raise HTTPException(422, "Archive de vagues : requête refusée "
                                     "(date trop ancienne ou zone non marine ?)")
        try:
            csv = openmeteo_marine_to_scalar_csv(r.json(), heure)
        except ConversionError as exc:
            raise HTTPException(422, str(exc)) from exc
    else:
        s_lat = max(south, -77.0)
        n_lat = min(north, 77.0)
        if s_lat >= n_lat:
            raise HTTPException(422, "Zone hors couverture WaveWatch III (±77,5°)")
        w360 = west + 360 if west < 0 else west
        e360 = east + 360 if east < 0 else east
        query = (f"?Thgt[({time})][(0.0)][({s_lat:.2f}):({n_lat:.2f})]"
                 f"[({w360:.2f}):({e360:.2f})]")
        async with httpx.AsyncClient(timeout=120,
                                     headers={"User-Agent": USER_AGENT}) as client:
            try:
                r = await client.get(ERDDAP_WW3 + query)
            except httpx.HTTPError as exc:
                raise HTTPException(502, f"ERDDAP WW3 injoignable : {exc}") from exc
        if r.status_code != 200:
            raise HTTPException(422, "WW3 a refusé la requête — la date doit être "
                                "dans la fenêtre de prévision (≈ aujourd'hui à J+7, "
                                "pas de 3 h). Pour une date passée, l'archive prend "
                                "le relais automatiquement.")
        try:
            csv = erddap_ww3_to_scalar_csv(r.text)
        except ConversionError as exc:
            raise HTTPException(422, str(exc)) from exc

    with SessionLocal() as db:
        cache_set(db, key, csv.encode(), "text/csv", CACHE_TTL_CLOUDS)
    return PlainTextResponse(csv, media_type="text/csv",
                             headers={"X-Data-Source": source})

@router.get("/sar-scenes")
async def sar_scenes(south: float, north: float, west: float, east: float,
                     start: str, end: str):
    """Scènes Sentinel-1 RTC disponibles sur l'emprise et la période (archive
    depuis 2014 — aucune limite de recul). Résultats mis en cache 6 h."""
    import hashlib
    import re as _re

    from starlette.concurrency import run_in_threadpool

    from ..database import SessionLocal
    from ..services.cache import cache_get, cache_set
    from ..services.sar import SarError, search_scenes
    check_bbox(south, north, west, east)
    if not _re.match(r"^\d{4}-\d{2}-\d{2}$", start) or not _re.match(r"^\d{4}-\d{2}-\d{2}$", end):
        raise HTTPException(400, "Dates au format YYYY-MM-DD")

    key = "sar:" + hashlib.sha1(
        f"{south:.2f},{north:.2f},{west:.2f},{east:.2f},{start},{end}".encode()).hexdigest()
    with SessionLocal() as db:
        cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type="application/json")
    try:
        scenes = await run_in_threadpool(search_scenes, south, north, west, east,
                                         start, end, 80, USER_AGENT)
    except SarError as exc:
        raise HTTPException(502, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"Planetary Computer injoignable : {exc}") from exc
    import json as _json
    body = _json.dumps({"scenes": scenes}).encode()
    with SessionLocal() as db:
        cache_set(db, key, body, "application/json", 6 * 3600)
    return Response(content=body, media_type="application/json")


@router.get("/sar-image")
async def sar_image(item_id: str, south: float, north: float,
                    west: float, east: float,
                    collection: str = "sentinel-1-rtc"):
    """Rend la fenêtre SAR (VV, dB, contraste 2-98 %) de la scène sur l'emprise.
    Scène historique = immuable → cache 30 jours."""
    import hashlib
    import re as _re

    from starlette.concurrency import run_in_threadpool

    from ..database import SessionLocal
    from ..services.cache import cache_get, cache_set
    from ..services.sar import SarError, render_scene
    check_bbox(south, north, west, east)
    if not _re.match(r"^[A-Za-z0-9_.\-]{5,120}$", item_id):
        raise HTTPException(400, "item_id invalide")

    key = "sarimg:" + hashlib.sha1(
        f"{item_id}|{collection}|{south:.3f},{north:.3f},{west:.3f},{east:.3f}".encode()).hexdigest()
    with SessionLocal() as db:
        cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type="application/json")
    try:
        result = await run_in_threadpool(render_scene, item_id,
                                         south, north, west, east, USER_AGENT,
                                         collection)
    except SarError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"Lecture de la scène échouée : {exc}") from exc
    import json as _json
    body = _json.dumps(result).encode()
    with SessionLocal() as db:
        cache_set(db, key, body, "application/json", 30 * 86400)
    return Response(content=body, media_type="application/json")


@router.get("/hycom-profile")
async def hycom_profile(lat: float, lon: float, time: str,
                        var: str = "water_temp"):
    """Profil vertical de la colonne d'eau au point donné (HYCOM ts3z).

    Renvoie température (ou salinité) du niveau 0 jusqu'au fond disponible.
    Un point + une date = résultat immuable → cache 7 jours.
    """
    check_instant(time)
    import hashlib
    import json as _json

    from starlette.concurrency import run_in_threadpool

    from ..config import HYCOM_TS_NCSS
    from ..database import SessionLocal
    from ..services.cache import cache_get, cache_set
    from ..services.netcdf_convert import hycom_profile_from_nc

    if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        raise HTTPException(400, "Coordonnées invalides")
    if var not in ("water_temp", "salinity"):
        raise HTTPException(400, "var = water_temp | salinity")
    check_instant(time)

    key = "hyprof:" + hashlib.sha1(f"{lat:.3f},{lon:.3f},{time},{var}".encode()).hexdigest()
    with SessionLocal() as db:
        cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type="application/json")

    # micro-fenêtre autour du point (HYCOM refuse un point strict)
    lon360 = lon + 360 if lon < 0 else lon
    params = {
        "var": var,
        "north": f"{min(90, lat + 0.08):.3f}", "south": f"{max(-90, lat - 0.08):.3f}",
        "west": f"{lon360 - 0.08:.3f}", "east": f"{lon360 + 0.08:.3f}",
        "disableLLSubset": "on", "disableProjSubset": "on", "horizStride": "1",
        "time": time, "vertStride": "1", "accept": "netcdf4",
    }
    async with httpx.AsyncClient(timeout=300, headers={"User-Agent": USER_AGENT}) as client:
        try:
            r = await client.get(HYCOM_TS_NCSS, params=params)
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"HYCOM injoignable : {exc}") from exc
    if r.status_code != 200:
        raise HTTPException(r.status_code,
                            "HYCOM a refusé la requête (date hors couverture ?)")
    try:
        profile = await run_in_threadpool(hycom_profile_from_nc, r.content, var)
    except ConversionError as exc:
        raise HTTPException(422, str(exc)) from exc

    body = _json.dumps({"lat": lat, "lon": lon, "time": time, "var": var,
                        "unit": "°C" if var == "water_temp" else "PSU",
                        "profile": profile}).encode()
    with SessionLocal() as db:
        cache_set(db, key, body, "application/json", 7 * 86400)
    return Response(content=body, media_type="application/json")


@router.get("/sar-change")
async def sar_change(item_a: str, item_b: str, south: float, north: float,
                     west: float, east: float,
                     collection: str = "sentinel-1-rtc"):
    """Détection de changement bi-date : composite coloré de deux scènes SAR.

    Rouge = présent sur A seulement, cyan = présent sur B seulement,
    gris = inchangé. C'est la lecture classique d'un composite R/G-B en
    télédétection radar.
    """
    import hashlib
    import json as _json
    import re as _re

    from starlette.concurrency import run_in_threadpool

    from ..database import SessionLocal
    from ..services.cache import cache_get, cache_set
    from ..services.sar import SarError, render_change

    check_bbox(south, north, west, east)
    for it in (item_a, item_b):
        if not _re.match(r"^[A-Za-z0-9_.\-]{5,120}$", it):
            raise HTTPException(400, "item_id invalide")
    if item_a == item_b:
        raise HTTPException(400, "Choisissez deux scènes différentes")

    key = "sarchg:" + hashlib.sha1(
        f"{item_a}|{item_b}|{collection}|{south:.3f},{north:.3f},{west:.3f},{east:.3f}".encode()).hexdigest()
    with SessionLocal() as db:
        cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type="application/json")
    try:
        result = await run_in_threadpool(render_change, item_a, item_b,
                                         south, north, west, east, USER_AGENT,
                                         collection)
    except SarError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"Comparaison SAR échouée : {exc}") from exc
    body = _json.dumps(result).encode()
    with SessionLocal() as db:
        cache_set(db, key, body, "application/json", 30 * 86400)
    return Response(content=body, media_type="application/json")


# Variables solaires exposées par Open-Meteo, avec leur unité d'affichage.
SUN_VARS = {
    "sunshine_duration": ("min", 1 / 60),      # secondes → minutes
    "direct_normal_irradiance": ("W/m²", 1.0),
    "shortwave_radiation": ("W/m²", 1.0),
    "cloud_cover": ("%", 1.0),
}


@router.get("/sunshine-direct", response_class=PlainTextResponse)
async def sunshine_direct(south: float, north: float, west: float, east: float,
                          time: str, variable: str = "sunshine_duration"):
    """Ensoleillement réellement observé ou prévu, sur la zone affichée.

    ``sunshine_duration`` compte les secondes d'ensoleillement de l'heure
    écoulée, au sens de l'OMM (irradiance normale directe supérieure à
    120 W/m²) : c'est la mesure du soleil *effectivement visible*, par
    opposition à la géométrie, qui dit seulement s'il est au-dessus de
    l'horizon. Converti en minutes à l'affichage.

    La source bascule automatiquement entre prévision et archive (jusqu'à
    1940) selon la date ; elle est indiquée dans l'en-tête ``X-Data-Source``.
    Sans clé API, comme les autres couches.
    """
    import hashlib
    from datetime import date, datetime, timedelta, timezone

    from ..config import (
        CACHE_TTL_SUN,
        OPEN_METEO_ARCHIVE,
        OPEN_METEO_FORECAST,
    )
    from ..database import SessionLocal
    from ..services.cache import cache_get, cache_set
    from ..services.netcdf_convert import openmeteo_marine_to_scalar_csv

    check_bbox(south, north, west, east)
    if variable not in SUN_VARS:
        raise HTTPException(400, f"Variable inconnue : {variable}")
    check_instant(time)
    jour, heure = time[:10], int(time[11:13])
    try:
        d = date.fromisoformat(jour)
    except ValueError as exc:
        raise HTTPException(400, "Date invalide") from exc

    # La prévision couvre une fenêtre de quelques jours autour d'aujourd'hui ;
    # au-delà dans le passé, l'archive ERA5 prend le relais.
    aujourdhui = datetime.now(timezone.utc).date()
    archive = d < aujourdhui - timedelta(days=5)
    source = "open-meteo-archive" if archive else "open-meteo-forecast"
    url = OPEN_METEO_ARCHIVE if archive else OPEN_METEO_FORECAST

    key = f"sun:{source}:{variable}:" + hashlib.sha1(
        f"{south:.2f},{north:.2f},{west:.2f},{east:.2f},{time}".encode()).hexdigest()
    with SessionLocal() as db:
        cached = cache_get(db, key)
    if cached:
        return PlainTextResponse(cached[0].decode(), media_type="text/csv",
                                 headers={"X-Data-Source": source,
                                          "X-Unit": SUN_VARS[variable][0]})

    n_side = 12
    lats, lons = [], []
    for i in range(n_side):
        for j in range(n_side):
            lats.append(f"{south + (north - south) * (i + 0.5) / n_side:.4f}")
            lons.append(f"{west + (east - west) * (j + 0.5) / n_side:.4f}")
    params = {"latitude": ",".join(lats), "longitude": ",".join(lons),
              "hourly": variable, "start_date": jour, "end_date": jour,
              "timezone": "UTC"}
    async with httpx.AsyncClient(timeout=90,
                                 headers={"User-Agent": USER_AGENT}) as client:
        try:
            r = await client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"Open-Meteo injoignable : {exc}") from exc
    if r.status_code != 200:
        raise HTTPException(422, "Open-Meteo a refusé la requête "
                                 "(date hors couverture ?)")
    try:
        csv = openmeteo_marine_to_scalar_csv(r.json(), heure, variable=variable)
    except ConversionError as exc:
        raise HTTPException(422, str(exc)) from exc

    # Les secondes d'ensoleillement sont plus parlantes en minutes.
    facteur = SUN_VARS[variable][1]
    if facteur != 1.0:
        lignes = csv.strip().split("\n")
        out = [lignes[0]]
        for ligne in lignes[1:]:
            a, b, c = ligne.split(",")
            out.append(f"{a},{b},{float(c) * facteur:.4f}")
        csv = "\n".join(out) + "\n"

    with SessionLocal() as db:
        cache_set(db, key, csv.encode(), "text/csv", CACHE_TTL_SUN)
    return PlainTextResponse(csv, media_type="text/csv",
                             headers={"X-Data-Source": source,
                                      "X-Unit": SUN_VARS[variable][0]})
