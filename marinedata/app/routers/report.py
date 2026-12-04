"""Rapport PDF — une page carte par couche choisie, fond de carte au choix."""
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..services.ratelimit import rate_limit
from ..services.report_pdf import render_pdf
from ..services.security import current_user

router = APIRouter(prefix="/api/report", tags=["report"],
                   dependencies=[Depends(current_user),
                                 Depends(rate_limit("report", 5, 60))])

MAX_PAGES = 8
MAX_GRID_CELLS = 90_000       # les grilles sont décimées côté client avant envoi


class Bbox(BaseModel):
    s: float
    n: float
    w: float
    e: float


class Page(BaseModel):
    layer: Literal["bathymetry", "scalar", "currents", "markers", "lithology",
                   "earthquakes", "eez", "bathy3d", "sar"]
    basemap: Literal["osm", "satellite", "dark"] = "osm"
    title: str = ""
    label: str = ""
    unit: str = ""
    source: str = ""
    cmap: Literal["default", "clouds"] = "default"
    grid: dict[str, Any] | None = None       # {nr, nc, la[], lo[], flat[]}
    classes: dict[str, Any] | None = None    # lithology : id → {color:[r,g,b], label}
    vectors: dict[str, Any] | None = None    # {lats[], lons[], u[], v[]}
    markers: list[dict[str, Any]] | None = None
    quakes: list[dict[str, Any]] | None = None   # [{lat,lng,mag,depth}]
    image_b64: str | None = None                 # page sar : PNG base64
    bounds: list[float] | None = None            # page sar : [s, w, n, e]
    exaggeration: float = 25.0                   # page bathy3d


class ReportRequest(BaseModel):
    title: str = "Rapport MarineData"
    bbox: Bbox
    pages: list[Page] = Field(min_length=1, max_length=MAX_PAGES)


def _check(p: Page) -> None:
    if p.layer == "lithology" and not p.classes:
        raise HTTPException(422, "Page lithology : classes manquantes")
    if p.layer == "sar":
        if not p.image_b64 or not p.bounds or len(p.bounds) != 4:
            raise HTTPException(422, "Page sar : image ou emprise manquante")
        if len(p.image_b64) > 12_000_000:
            raise HTTPException(413, "Page sar : image trop volumineuse")
    if p.layer == "earthquakes" and not p.quakes:
        raise HTTPException(422, "Page earthquakes : aucun séisme fourni")
    if p.layer == "earthquakes" and len(p.quakes or []) > 2000:
        raise HTTPException(422, "Page earthquakes : trop de points (max 2000)")
    if p.layer in ("bathymetry", "scalar", "lithology", "bathy3d"):
        g = p.grid or {}
        if not all(k in g for k in ("nr", "nc", "la", "lo", "flat")):
            raise HTTPException(422, f"Page {p.layer} : grille incomplète")
        if g["nr"] * g["nc"] > MAX_GRID_CELLS or g["nr"] * g["nc"] != len(g["flat"]):
            raise HTTPException(422, f"Page {p.layer} : grille invalide ou trop dense")
    elif p.layer == "currents":
        v = p.vectors or {}
        if not all(k in v for k in ("lats", "lons", "u", "v")):
            raise HTTPException(422, "Page currents : vecteurs incomplets")
        if len(v["lats"]) * len(v["lons"]) > MAX_GRID_CELLS:
            raise HTTPException(422, "Page currents : grille trop dense")
    elif p.layer == "markers" and not p.markers:
        raise HTTPException(422, "Page markers : aucun marqueur fourni")


@router.post("/pdf")
async def report_pdf(req: ReportRequest):
    bb = req.bbox
    if not (-90 <= bb.s < bb.n <= 90) or not (-180 <= bb.w < bb.e <= 180):
        raise HTTPException(400, "Emprise invalide")
    for p in req.pages:
        _check(p)
    try:
        # matplotlib + téléchargement de tuiles = travail bloquant → threadpool
        pdf_bytes = await run_in_threadpool(render_pdf, req.model_dump())
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"Génération PDF échouée : {exc}") from exc
    fname = "marinedata_rapport.pdf"
    return Response(pdf_bytes, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})
