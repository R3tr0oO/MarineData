"""Géocodage (Nominatim) et ports (Overpass) — proxifiés et mis en cache."""
import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from ..config import CACHE_TTL_GEOCODE, NOMINATIM_URL, OVERPASS_URL, USER_AGENT
from ..database import get_db
from ..services.cache import cache_get, cache_set
from ..services.ratelimit import rate_limit
from .auth import current_user

router = APIRouter(prefix="/api/geocode", tags=["geocode"],
                   dependencies=[Depends(current_user), Depends(rate_limit("geocode", 60, 60))])


@router.get("/search")
async def search(q: str = Query(min_length=1), db: Session = Depends(get_db)):
    """Format de sortie identique à Nominatim : le frontend n'a que l'URL à changer."""
    key = f"geocode:{q.strip().lower()}"
    cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type=cached[1])

    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": USER_AGENT}) as client:
        try:
            r = await client.get(NOMINATIM_URL, params={"q": q, "format": "json", "limit": 1})
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise HTTPException(502, f"Nominatim indisponible : {e}") from e

    cache_set(db, key, r.content, "application/json", CACHE_TTL_GEOCODE)
    return Response(content=r.content, media_type="application/json")


@router.post("/ports")
async def ports(body: str = Body(media_type="text/plain"),
                db: Session = Depends(get_db)):
    """Proxy Overpass — reçoit le corps 'data=[out:json]...' construit par le frontend."""
    key = f"ports:{hash(body)}"
    cached = cache_get(db, key)
    if cached:
        return Response(content=cached[0], media_type=cached[1])

    async with httpx.AsyncClient(timeout=25, headers={"User-Agent": USER_AGENT}) as client:
        try:
            r = await client.post(OVERPASS_URL, content=body,
                                  headers={"Content-Type": "application/x-www-form-urlencoded"})
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise HTTPException(502, f"Overpass indisponible : {e}") from e

    cache_set(db, key, r.content, "application/json", CACHE_TTL_GEOCODE)
    return Response(content=r.content, media_type="application/json")
