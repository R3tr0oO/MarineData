"""Chargement direct des courants HYCOM — remplace le workflow manuel.

- GET  /api/process/hycom-direct : le serveur télécharge le NetCDF HYCOM pour
  l'emprise affichée puis le convertit en CSV courants, chargé sur la carte
  en un clic.
"""
import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse

from ..config import HYCOM_NCSS, USER_AGENT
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
    if not (-90 <= south < north <= 90) or not (-180 <= west < east <= 180):
        raise HTTPException(400, "Emprise invalide (s<n, w<e)")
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
    if not (-90 <= south < north <= 90) or not (-180 <= west < east <= 180):
        raise HTTPException(400, "Emprise invalide (s<n, w<e)")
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
    """Hauteur significative de vagues (NOAA WaveWatch III via ERDDAP PacIOOS)
    pour l'emprise affichée — grille 0.5°, pas de 3 h, fenêtre ~J à J+7.
    Sans clé API ; réponse mise en cache 30 min côté serveur."""
    import hashlib

    from ..config import CACHE_TTL_CLOUDS, ERDDAP_WW3
    from ..database import SessionLocal
    from ..services.cache import cache_get, cache_set
    from ..services.netcdf_convert import erddap_ww3_to_scalar_csv
    if not (-90 <= south < north <= 90) or not (-180 <= west < east <= 180):
        raise HTTPException(400, "Emprise invalide (s<n, w<e)")
    # WW3 : latitudes ±77.5°, longitudes 0..359.5
    s = max(south, -77.0)
    n = min(north, 77.0)
    if s >= n:
        raise HTTPException(422, "Zone hors couverture WaveWatch III (±77.5°)")
    w360 = west + 360 if west < 0 else west
    e360 = east + 360 if east < 0 else east
    query = (f"?Thgt[({time})][(0.0)][({s:.2f}):({n:.2f})]"
             f"[({w360:.2f}):({e360:.2f})]")

    key = "ww3:" + hashlib.sha1(query.encode()).hexdigest()
    with SessionLocal() as db:
        cached = cache_get(db, key)
    if cached:
        return PlainTextResponse(cached[0].decode(), media_type="text/csv")

    async with httpx.AsyncClient(timeout=120, headers={"User-Agent": USER_AGENT}) as client:
        try:
            r = await client.get(ERDDAP_WW3 + query)
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"ERDDAP WW3 injoignable : {exc}") from exc
    if r.status_code != 200:
        raise HTTPException(422, "WW3 a refusé la requête — la date doit être "
                            "dans la fenêtre de prévision (~aujourd'hui à J+7, pas de 3 h)")
    try:
        csv = erddap_ww3_to_scalar_csv(r.text)
    except ConversionError as exc:
        raise HTTPException(422, str(exc)) from exc
    with SessionLocal() as db:
        cache_set(db, key, csv.encode(), "text/csv", CACHE_TTL_CLOUDS)
    return PlainTextResponse(csv, media_type="text/csv")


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
    if not (-90 <= south < north <= 90) or not (-180 <= west < east <= 180):
        raise HTTPException(400, "Emprise invalide")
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
                    west: float, east: float):
    """Rend la fenêtre SAR (VV, dB, contraste 2-98 %) de la scène sur l'emprise.
    Scène historique = immuable → cache 30 jours."""
    import hashlib
    import re as _re

    from starlette.concurrency import run_in_threadpool

    from ..database import SessionLocal
    from ..services.cache import cache_get, cache_set
    from ..services.sar import SarError, render_scene
    if not (-90 <= south < north <= 90) or not (-180 <= west < east <= 180):
        raise HTTPException(400, "Emprise invalide")
    if not _re.match(r"^[A-Za-z0-9_.\-]{5,120}$", item_id):
        raise HTTPException(400, "item_id invalide")

    key = "sarimg:" + hashlib.sha1(
        f"{item_id}|{south:.3f},{north:.3f},{west:.3f},{east:.3f}".encode()).hexdigest()
    with SessionLocal() as db:
        cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type="application/json")
    try:
        result = await run_in_threadpool(render_scene, item_id,
                                         south, north, west, east, USER_AGENT)
    except SarError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"Lecture de la scène échouée : {exc}") from exc
    import json as _json
    body = _json.dumps(result).encode()
    with SessionLocal() as db:
        cache_set(db, key, body, "application/json", 30 * 86400)
    return Response(content=body, media_type="application/json")
