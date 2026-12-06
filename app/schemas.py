"""Schémas Pydantic (validation entrée/sortie API)."""
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# ── Projets ──
class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    location: str = ""
    depth: float = 651.0
    data: dict[str, Any]           # GeoJSON FeatureCollection


class ProjectMeta(BaseModel):
    id: int
    name: str
    location: str
    depth: float
    size_bytes: int
    schema_version: int = 3
    layers: str = "{}"
    bbox: str = ""
    share_token: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ── Historique ──
class HistoryCreate(BaseModel):
    location: str
    depth: float = 0
    lat: float
    lon: float
    bbox: list[float] = []         # [s, n, w, e]


class HistoryOut(BaseModel):
    id: int
    location: str
    depth: float
    lat: float
    lon: float
    bbox: str
    created_at: datetime

    model_config = {"from_attributes": True}


# ── Datasets ──
class DatasetOut(BaseModel):
    id: int
    kind: str
    filename: str
    size_bytes: int
    rows: int
    cols: int
    lat_min: float | None
    lat_max: float | None
    lon_min: float | None
    lon_max: float | None
    created_at: datetime

    model_config = {"from_attributes": True}


# ── Isobathes serveur ──
class IsobathRequest(BaseModel):
    nr: int
    nc: int
    la: list[float]                # latitudes (nr)
    lo: list[float]                # longitudes (nc)
    flat: list[float]              # grille aplatie nr*nc (profondeurs positives, NaN = terre)
    thresholds: list[float]        # profondeurs des isobathes à extraire
