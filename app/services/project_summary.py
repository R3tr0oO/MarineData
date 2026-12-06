"""Analyse serveur du GeoJSON de projet (schéma v3) au moment de la sauvegarde.

Extrait un résumé structuré stocké en colonnes interrogeables :
- layers : quelles couches sont présentes et leurs dimensions/compteurs
- bbox   : emprise englobante de toutes les features géolocalisées
- schema_version : version du schéma déclarée par le frontend
"""
import json
from typing import Any


def summarize(geojson: dict[str, Any]) -> tuple[str, str, int]:
    """Retourne (layers_json, bbox_str, schema_version)."""
    layers: dict[str, Any] = {}
    lats: list[float] = []
    lons: list[float] = []
    version = 2

    for f in geojson.get("features", []):
        p = f.get("properties") or {}
        t = p.get("_type")
        geom = f.get("geometry") or {}
        coords = geom.get("coordinates")
        if isinstance(coords, list) and len(coords) >= 2 \
                and all(isinstance(c, (int, float)) for c in coords[:2]):
            lons.append(float(coords[0]))
            lats.append(float(coords[1]))

        if t == "view":
            version = int(p.get("schema", 2))
            layers["view"] = {"zoom": p.get("zoom"), "eez": bool(p.get("eez"))}
        elif t in ("bathymetry", "currents", "lithology", "clouds", "temperature"):
            layers[t] = {"nr": p.get("nr"), "nc": p.get("nc")}
        elif t == "scalar":
            layers["scalar"] = {"nr": p.get("nr"), "nc": p.get("nc"),
                                "label": (p.get("label") or "")[:60],
                                "unit": p.get("unit") or "",
                                "source": (p.get("source") or "")[:80]}
        elif t == "marker":
            layers["markers"] = int(layers.get("markers", 0)) + 1
        elif t:
            layers.setdefault("other", []).append(str(t)[:30])

    bbox = ""
    if lats and lons:
        bbox = f"{min(lats):.4f},{max(lats):.4f},{min(lons):.4f},{max(lons):.4f}"
    return json.dumps(layers, ensure_ascii=False), bbox, version
