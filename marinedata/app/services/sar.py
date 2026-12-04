"""Sentinel-1 SAR via Microsoft Planetary Computer — sans clé API.

Deux opérations :
- search_scenes : recherche STAC des scènes RTC (Radiometric Terrain Corrected,
  prêtes à l'analyse) intersectant l'emprise sur une période libre. L'archive
  remonte à 2014 — aucune limite de recul imposée ici.
- render_scene : lecture FENÊTRÉE du COG distant (requêtes de plage HTTP via
  GDAL/vsicurl : on ne télécharge que les octets de la zone, au niveau de
  pyramide adapté), reprojection à la volée en EPSG:4326 (WarpedVRT),
  conversion en dB, étirement de contraste percentile 2-98, PNG en niveaux de
  gris avec nodata transparent.

L'accès anonyme passe par le jeton SAS public de la collection (renouvelé à
chaque appel, aucune inscription requise).
"""
import base64
import io
import math

import httpx
import numpy as np
from PIL import Image

STAC_SEARCH = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
STAC_ITEM = ("https://planetarycomputer.microsoft.com/api/stac/v1/"
             "collections/sentinel-1-rtc/items/{item_id}")
SAS_TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel-1-rtc"
COLLECTION = "sentinel-1-rtc"
MAX_PX = 1100


class SarError(ValueError):
    pass


def search_scenes(s: float, n: float, w: float, e: float,
                  start: str, end: str, limit: int = 80,
                  user_agent: str = "MarineData") -> list[dict]:
    body = {
        "collections": [COLLECTION],
        "bbox": [w, s, e, n],
        "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
        "limit": min(limit, 200),
        "sortby": [{"field": "properties.datetime", "direction": "desc"}],
    }
    with httpx.Client(timeout=40, headers={"User-Agent": user_agent}) as client:
        r = client.post(STAC_SEARCH, json=body)
    if r.status_code != 200:
        raise SarError(f"Recherche STAC refusée (HTTP {r.status_code})")
    out = []
    for it in r.json().get("features", []):
        p = it.get("properties", {})
        out.append({
            "id": it["id"],
            "datetime": p.get("datetime", "")[:16].replace("T", " "),
            "orbit": p.get("sat:orbit_state", "?"),
            "platform": p.get("platform", "sentinel-1"),
            "polarizations": p.get("sar:polarizations", []),
        })
    return out


def _signed_vv_href(item_id: str, user_agent: str) -> str:
    with httpx.Client(timeout=40, headers={"User-Agent": user_agent}) as client:
        r = client.get(STAC_ITEM.format(item_id=item_id))
        if r.status_code != 200:
            raise SarError(f"Scène introuvable (HTTP {r.status_code})")
        assets = r.json().get("assets", {})
        asset = assets.get("vv") or assets.get("vh")
        if not asset:
            raise SarError("Aucun asset VV/VH dans cette scène")
        tok = client.get(SAS_TOKEN)
        if tok.status_code != 200:
            raise SarError(f"Jeton SAS refusé (HTTP {tok.status_code})")
        token = tok.json().get("token", "")
    href = asset["href"]
    return f"{href}?{token}" if token else href


def render_scene(item_id: str, s: float, n: float, w: float, e: float,
                 user_agent: str = "MarineData") -> dict:
    """Retourne {png_b64, bounds:[s,w,n,e], width, height} pour la fenêtre demandée."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT
    from rasterio.windows import from_bounds

    href = _signed_vv_href(item_id, user_agent)
    env = rasterio.Env(
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.tiff",
        GDAL_HTTP_MULTIPLEX="YES",
        GDAL_HTTP_MAX_RETRY="3",
        VSI_CACHE="TRUE",
    )
    with env, rasterio.open(f"/vsicurl/{href}") as src, \
            WarpedVRT(src, crs="EPSG:4326", resampling=Resampling.bilinear) as vrt:
        vb = vrt.bounds  # left, bottom, right, top (lon/lat)
        iw = max(vb.left, w)
        ie = min(vb.right, e)
        is_ = max(vb.bottom, s)
        in_ = min(vb.top, n)
        if iw >= ie or is_ >= in_:
            raise SarError("La scène ne recouvre pas la zone affichée")

        win = from_bounds(iw, is_, ie, in_, vrt.transform)
        scale = min(1.0, MAX_PX / max(win.width, win.height))
        out_w = max(8, int(win.width * scale))
        out_h = max(8, int(win.height * scale))
        data = vrt.read(1, window=win, out_shape=(out_h, out_w),
                        resampling=Resampling.average).astype("float64")

    valid = np.isfinite(data) & (data > 0)
    if valid.sum() < 50:
        raise SarError("Fenêtre vide (bord de scène ou nodata)")
    db = np.full(data.shape, np.nan)
    db[valid] = 10.0 * np.log10(data[valid])
    lo, hi = np.nanpercentile(db[valid], [2, 98])
    if not math.isfinite(lo) or hi <= lo:
        raise SarError("Dynamique radiométrique invalide")
    stretched = np.clip((db - lo) / (hi - lo), 0, 1)

    rgba = np.zeros((out_h, out_w, 4), dtype=np.uint8)
    gray = (stretched * 255).astype(np.uint8)
    rgba[..., 0] = gray
    rgba[..., 1] = gray
    rgba[..., 2] = gray
    rgba[..., 3] = np.where(valid, 255, 0).astype(np.uint8)

    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG", optimize=True)
    return {
        "png_b64": base64.b64encode(buf.getvalue()).decode(),
        "bounds": [is_, iw, in_, ie],        # s, w, n, e
        "width": out_w, "height": out_h,
        "stretch_db": [round(float(lo), 1), round(float(hi), 1)],
    }
