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
             "collections/{collection}/items/{item_id}")
SAS_TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/{collection}"
# RTC (corrigé du terrain) est le plus propre mais sa couverture est partielle ;
# GRD couvre tout ce que Sentinel-1 a acquis. On tente RTC puis on se rabat.
COLLECTIONS = ["sentinel-1-rtc", "sentinel-1-grd"]
MAX_PX = 1100


class SarError(ValueError):
    pass


def search_scenes(s: float, n: float, w: float, e: float,
                  start: str, end: str, limit: int = 80,
                  user_agent: str = "MarineData") -> list[dict]:
    """Cherche dans RTC, puis dans GRD si RTC ne couvre pas la zone."""
    last_err = None
    for coll in COLLECTIONS:
        try:
            found = _search_one(coll, s, n, w, e, start, end, limit, user_agent)
        except SarError as exc:
            last_err = exc
            continue
        if found:
            return found
    if last_err:
        raise last_err
    return []


def _search_one(collection: str, s: float, n: float, w: float, e: float,
                start: str, end: str, limit: int, user_agent: str) -> list[dict]:
    body = {
        "collections": [collection],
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
            "collection": collection,
            "datetime": p.get("datetime", "")[:16].replace("T", " "),
            "orbit": p.get("sat:orbit_state", "?"),
            "platform": p.get("platform", "sentinel-1"),
            "polarizations": p.get("sar:polarizations", []),
        })
    return out


def _signed_vv_href(item_id: str, user_agent: str,
                    collection: str = "sentinel-1-rtc") -> str:
    if collection not in COLLECTIONS:
        raise SarError("Collection SAR inconnue")
    with httpx.Client(timeout=40, headers={"User-Agent": user_agent}) as client:
        r = client.get(STAC_ITEM.format(collection=collection, item_id=item_id))
        if r.status_code != 200:
            raise SarError(f"Scène introuvable (HTTP {r.status_code})")
        assets = r.json().get("assets", {})
        asset = assets.get("vv") or assets.get("vh")
        if not asset:
            raise SarError("Aucun asset VV/VH dans cette scène")
        tok = client.get(SAS_TOKEN.format(collection=collection))
        if tok.status_code != 200:
            raise SarError(f"Jeton SAS refusé (HTTP {tok.status_code})")
        token = tok.json().get("token", "")
    href = asset["href"]
    return f"{href}?{token}" if token else href


def _open_window(href, s: float, n: float, w: float, e: float,
                 out_shape=None, force_bounds=None):
    """Lit une fenêtre du COG distant (requêtes de plage HTTP) en EPSG:4326.

    force_bounds / out_shape permettent d'aligner deux scènes sur exactement
    la même grille (nécessaire pour la détection de changement).
    Retourne (tableau float, (is_, iw, in_, ie), (h, w)).
    """
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT
    from rasterio.windows import from_bounds

    env = rasterio.Env(
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.tiff",
        GDAL_HTTP_MULTIPLEX="YES", GDAL_HTTP_MAX_RETRY="3", VSI_CACHE="TRUE",
    )
    with env, rasterio.open(f"/vsicurl/{href}") as src, \
            WarpedVRT(src, crs="EPSG:4326", resampling=Resampling.bilinear) as vrt:
        vb = vrt.bounds
        if force_bounds:
            is_, iw, in_, ie = force_bounds
        else:
            iw, ie = max(vb.left, w), min(vb.right, e)
            is_, in_ = max(vb.bottom, s), min(vb.top, n)
        if iw >= ie or is_ >= in_:
            raise SarError("La scène ne recouvre pas la zone affichée")
        win = from_bounds(iw, is_, ie, in_, vrt.transform)
        if out_shape is None:
            scale = min(1.0, MAX_PX / max(win.width, win.height))
            out_shape = (max(8, int(win.height * scale)), max(8, int(win.width * scale)))
        # NB : WarpedVRT interdit les lectures « boundless » ; la fenêtre est
        # déjà bornée à l'intersection, donc une lecture normale suffit.
        data = vrt.read(1, window=win, out_shape=out_shape,
                        resampling=Resampling.average).astype("float64")
    return data, (is_, iw, in_, ie), out_shape


def _scene_bounds(href) -> tuple:
    import rasterio
    import rasterio as _r
    from rasterio.vrt import WarpedVRT
    env = _r.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
                 CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.tiff", VSI_CACHE="TRUE")
    with env, rasterio.open(f"/vsicurl/{href}") as src, \
            WarpedVRT(src, crs="EPSG:4326") as vrt:
        b = vrt.bounds
    return b.left, b.bottom, b.right, b.top


def _to_db(data, amplitude: bool = False):
    """Rétrodiffusion → dB, avec masque des pixels invalides."""
    valid = np.isfinite(data) & (data > 0)
    db = np.full(data.shape, np.nan)
    db[valid] = (20.0 if amplitude else 10.0) * np.log10(data[valid])
    return db, valid


def _png_b64(rgba: np.ndarray) -> str:
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def render_scene(item_id: str, s: float, n: float, w: float, e: float,
                 user_agent: str = "MarineData",
                 collection: str = "sentinel-1-rtc") -> dict:
    """Fenêtre SAR d'une scène : PNG niveaux de gris, nodata transparent."""
    href = _signed_vv_href(item_id, user_agent, collection)
    data, (is_, iw, in_, ie), (out_h, out_w) = _open_window(href, s, n, w, e)

    # GRD stocke une amplitude (DN) et RTC un gamma0 en puissance :
    # 20·log10 pour l'amplitude, 10·log10 pour la puissance.
    db, valid = _to_db(data, amplitude=(collection == "sentinel-1-grd"))
    if valid.sum() < 50:
        raise SarError("Fenêtre vide (bord de scène ou nodata)")
    lo, hi = np.nanpercentile(db[valid], [2, 98])
    if not math.isfinite(lo) or hi <= lo:
        raise SarError("Dynamique radiométrique invalide")
    stretched = np.clip((db - lo) / (hi - lo), 0, 1)

    rgba = np.zeros((out_h, out_w, 4), dtype=np.uint8)
    gray = np.nan_to_num(stretched * 255).astype(np.uint8)
    rgba[..., 0] = rgba[..., 1] = rgba[..., 2] = gray
    rgba[..., 3] = np.where(valid, 255, 0).astype(np.uint8)
    return {
        "png_b64": _png_b64(rgba),
        "bounds": [is_, iw, in_, ie],
        "width": out_w, "height": out_h,
        "stretch_db": [round(float(lo), 1), round(float(hi), 1)],
    }


def render_change(item_a: str, item_b: str, s: float, n: float, w: float, e: float,
                  user_agent: str = "MarineData",
                  collection: str = "sentinel-1-rtc") -> dict:
    """Composite bi-date de deux scènes alignées sur la même grille.

    Canal rouge = scène A, canaux vert+bleu = scène B. Lecture :
      · gris   → identique sur les deux dates (mer calme, terre stable)
      · rouge  → présent seulement sur A (objet parti depuis)
      · cyan   → présent seulement sur B (objet arrivé)
    Renvoie aussi la part de pixels ayant changé au-delà du seuil (3 dB).
    """
    href_a = _signed_vv_href(item_a, user_agent, collection)
    href_b = _signed_vv_href(item_b, user_agent, collection)

    # Emprise commune aux deux scènes et à la zone demandée
    la, ba, ra, ta = _scene_bounds(href_a)
    lb, bb, rb, tb = _scene_bounds(href_b)
    iw, ie = max(la, lb, w), min(ra, rb, e)
    is_, in_ = max(ba, bb, s), min(ta, tb, n)
    if iw >= ie or is_ >= in_:
        raise SarError("Les deux scènes ne se recouvrent pas sur la zone affichée")
    fb = (is_, iw, in_, ie)

    da, _, shape = _open_window(href_a, s, n, w, e, force_bounds=fb)
    dbv, _, _ = _open_window(href_b, s, n, w, e, out_shape=shape, force_bounds=fb)

    amp = (collection == "sentinel-1-grd")
    dba, va = _to_db(da, amplitude=amp)
    dbb, vb = _to_db(dbv, amplitude=amp)
    valid = va & vb
    if valid.sum() < 50:
        raise SarError("Recouvrement utile trop faible entre les deux scènes")

    # Étirement commun : même échelle pour les deux dates, sinon le composite ment
    both = np.concatenate([dba[valid], dbb[valid]])
    lo, hi = np.nanpercentile(both, [2, 98])
    if not math.isfinite(lo) or hi <= lo:
        raise SarError("Dynamique radiométrique invalide")
    na = np.clip((dba - lo) / (hi - lo), 0, 1)
    nb = np.clip((dbb - lo) / (hi - lo), 0, 1)

    out_h, out_w = shape
    rgba = np.zeros((out_h, out_w, 4), dtype=np.uint8)
    rgba[..., 0] = np.nan_to_num(na * 255).astype(np.uint8)        # A → rouge
    rgba[..., 1] = np.nan_to_num(nb * 255).astype(np.uint8)        # B → vert
    rgba[..., 2] = rgba[..., 1]                                     # B → bleu (cyan)
    rgba[..., 3] = np.where(valid, 255, 0).astype(np.uint8)

    diff = np.abs(dba - dbb)
    changed = float(np.nansum((diff > 3.0) & valid) / max(1, int(valid.sum())) * 100)
    return {
        "png_b64": _png_b64(rgba),
        "bounds": [is_, iw, in_, ie],
        "width": out_w, "height": out_h,
        "stretch_db": [round(float(lo), 1), round(float(hi), 1)],
        "changed_pct": round(changed, 2),
    }
