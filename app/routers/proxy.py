"""Proxys anti-CORS vers les sources de données externes, avec cache serveur.

- /api/proxy/clouds/{forecast|archive} : Open-Meteo (couverture nuageuse)
- /api/proxy/earthquakes              : USGS FDSN
- /api/proxy/etopo                    : ERDDAP ETOPO (CSV bathymétrie) — téléchargé côté serveur
- /api/proxy/hycom                    : HYCOM NCSS (NetCDF courants) — streamé côté serveur
- /api/proxy/ais/{vessels|track|stats} : Open Waters AIS (suivi de navires)
"""
import hashlib
import json

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..config import (
    CACHE_TTL_AIS,
    CACHE_TTL_AIS_TRACK,
    CACHE_TTL_CLOUDS,
    CACHE_TTL_EARTHQUAKES,
    CACHE_TTL_ETOPO,
    ERDDAP_ETOPO,
    HYCOM_NCSS,
    OPEN_METEO_ARCHIVE,
    OPEN_METEO_FORECAST,
    USER_AGENT,
    USGS_URL,
)
from ..database import get_db
from ..services import ais as ais_service
from ..services.cache import cache_get, cache_set
from ..services.ratelimit import rate_limit
from .auth import current_user

router = APIRouter(prefix="/api/proxy", tags=["proxy"],
                   dependencies=[Depends(current_user), Depends(rate_limit("proxy", 120, 60))])


def _key(prefix: str, qs: str) -> str:
    return f"{prefix}:{hashlib.sha1(qs.encode()).hexdigest()}"


async def _forward_get(url: str, params: dict, timeout: int = 30) -> httpx.Response:
    async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent": USER_AGENT},
                                 follow_redirects=True) as client:
        try:
            r = await client.get(url, params=params)
            r.raise_for_status()
            return r
        except httpx.HTTPStatusError as e:
            raise HTTPException(e.response.status_code,
                                f"Source distante : HTTP {e.response.status_code}") from e
        except httpx.HTTPError as e:
            raise HTTPException(502, f"Source distante injoignable : {e}") from e


async def _clouds_impl(mode: str, params: dict, db: Session) -> Response:
    if mode not in ("forecast", "archive"):
        raise HTTPException(400, "mode = forecast | archive")
    base = OPEN_METEO_FORECAST if mode == "forecast" else OPEN_METEO_ARCHIVE
    key = _key(f"clouds:{mode}", str(sorted(params.items())))
    cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type=cached[1])
    r = await _forward_get(base, params, timeout=60)
    cache_set(db, key, r.content, "application/json", CACHE_TTL_CLOUDS)
    return Response(content=r.content, media_type="application/json")


@router.get("/clouds/{mode}")
async def clouds(mode: str, request: Request, db: Session = Depends(get_db)):
    return await _clouds_impl(mode, dict(request.query_params), db)


@router.post("/clouds/{mode}")
async def clouds_post(mode: str, request: Request, db: Session = Depends(get_db)):
    """Variante POST : la chaîne de paramètres arrive dans le corps — contourne
    la limite de longueur d'URL (414) pour les grandes grilles de points."""
    from urllib.parse import parse_qsl
    body = (await request.body()).decode("utf-8", errors="replace")
    if len(body) > 2_000_000:
        raise HTTPException(413, "Paramètres trop volumineux")
    params: dict = {}
    for k, v in parse_qsl(body, keep_blank_values=True):
        if k in params:
            prev = params[k]
            params[k] = (prev if isinstance(prev, list) else [prev]) + [v]
        else:
            params[k] = v
    return await _clouds_impl(mode, params, db)


@router.get("/earthquakes")
async def earthquakes(request: Request, db: Session = Depends(get_db)):
    params = dict(request.query_params)
    params.setdefault("format", "geojson")
    key = _key("eq", str(sorted(params.items())))
    cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type=cached[1])

    r = await _forward_get(USGS_URL, params)
    cache_set(db, key, r.content, "application/json", CACHE_TTL_EARTHQUAKES)
    return Response(content=r.content, media_type="application/json")


@router.get("/etopo")
async def etopo(s: float, n: float, w: float, e: float, stride: float = 0.01,
                db: Session = Depends(get_db)):
    """Bathymétrie ETOPO via ERDDAP — le serveur télécharge (fini le CORS) et met en cache."""
    if not (-90 <= s < n <= 90) or not (-180 <= w < e <= 180):
        raise HTTPException(400, "Emprise invalide")
    query = (f"?altitude[({s:.3f}):({stride}):({n:.3f})]"
             f"[({w:.3f}):({stride}):({e:.3f})]")
    key = _key("etopo", query)
    cached = cache_get(db, key)
    fname = f"etopo_{s:.1f}_{n:.1f}.csv"
    headers = {"Content-Disposition": f'attachment; filename="{fname}"'}
    if cached:
        return Response(content=cached[0], media_type="text/csv", headers=headers)

    async with httpx.AsyncClient(timeout=120, headers={"User-Agent": USER_AGENT}) as client:
        try:
            r = await client.get(ERDDAP_ETOPO + query)
            r.raise_for_status()
        except httpx.HTTPStatusError as e:
            raise HTTPException(e.response.status_code,
                                "ERDDAP a refusé la requête (emprise/stride ?)") from e
        except httpx.HTTPError as e:
            raise HTTPException(502, f"ERDDAP injoignable : {e}") from e

    if len(r.content) < 50:
        raise HTTPException(502, "Réponse ERDDAP vide ou hors limites")
    cache_set(db, key, r.content, "text/csv", CACHE_TTL_ETOPO)
    return Response(content=r.content, media_type="text/csv", headers=headers)


@router.get("/hycom")
async def hycom(north: float, south: float, west: float, east: float,
                time: str, depth: float = 200):
    """Courants HYCOM ESPC-D-V02 — NetCDF streamé à travers le serveur."""
    w360 = west + 360 if west < 0 else west
    e360 = east + 360 if east < 0 else east
    params = {
        "var": ["water_u", "water_v"],
        "north": f"{north:.2f}", "south": f"{south:.2f}",
        "west": f"{w360:.2f}", "east": f"{e360:.2f}",
        "disableLLSubset": "on", "disableProjSubset": "on", "horizStride": "1",
        "time": time, "vertCoord": str(depth), "accept": "netcdf4",
    }

    client = httpx.AsyncClient(timeout=300, headers={"User-Agent": USER_AGENT})
    req = client.build_request("GET", HYCOM_NCSS, params=params)
    try:
        resp = await client.send(req, stream=True)
    except httpx.HTTPError as e:
        await client.aclose()
        raise HTTPException(502, f"HYCOM injoignable : {e}") from e
    if resp.status_code != 200:
        await resp.aclose()
        await client.aclose()
        raise HTTPException(resp.status_code, "HYCOM a refusé la requête")

    async def _stream():
        try:
            async for chunk in resp.aiter_bytes(65536):
                yield chunk
        finally:
            await resp.aclose()
            await client.aclose()

    fname = f"hycom_uv_{time[:10]}_{int(depth)}m.nc"
    return StreamingResponse(_stream(), media_type="application/x-netcdf",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"'})


# ─────────────────────────── Open Waters AIS ───────────────────────────
# Le cache sert surtout de garde-fou : l'API anonyme plafonne à 120 requêtes
# par minute et par adresse, partagée par tous les utilisateurs du serveur.

@router.get("/ais/vessels")
async def ais_vessels(south: float, north: float, west: float, east: float,
                      max_age: str = "1h", kind: str = "vessel",
                      min_sog: float = 0.0, clamp: bool = True,
                      db: Session = Depends(get_db)):
    """Positions AIS de l'emprise, en GeoJSON."""
    key = _key("ais", f"{south:.3f},{north:.3f},{west:.3f},{east:.3f},"
                      f"{max_age},{kind},{min_sog},{clamp}")
    cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type="application/json")

    fc = await ais_service.fetch_vessels(south, north, west, east,
                                         max_age=max_age, kind=kind,
                                         min_sog=min_sog or None, clamp=clamp)
    body = json.dumps(fc).encode()
    cache_set(db, key, body, "application/json", CACHE_TTL_AIS)
    return Response(content=body, media_type="application/json")


@router.get("/ais/track/{mmsi}")
async def ais_track(mmsi: str, hours: int = 24, interval: str = "5m",
                    db: Session = Depends(get_db)):
    """Trace d'un navire sur les dernières heures, en GeoJSON."""
    key = _key("aistrk", f"{mmsi},{hours},{interval}")
    cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type="application/json")

    gj = await ais_service.fetch_track(mmsi, hours=hours, interval=interval)
    body = json.dumps(gj).encode()
    cache_set(db, key, body, "application/json", CACHE_TTL_AIS_TRACK)
    return Response(content=body, media_type="application/json")


@router.get("/ais/stats")
async def ais_stats(db: Session = Depends(get_db)):
    """État du réseau AIS — sert à dire honnêtement d'où viennent les données."""
    key = _key("aisstats", "v1")
    cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type="application/json")

    body = json.dumps(await ais_service.fetch_stats()).encode()
    cache_set(db, key, body, "application/json", 300)
    return Response(content=body, media_type="application/json")
