"""Parsing léger des fichiers importés — extraction des métadonnées (dimensions, emprise)."""
import io

import numpy as np


def probe_asc(text: str) -> dict:
    """En-tête ESRI ASCII Grid : ncols, nrows, xllcorner, yllcorner, cellsize."""
    hdr: dict[str, float] = {}
    for line in text.splitlines()[:8]:
        parts = line.split()
        if len(parts) == 2:
            try:
                hdr[parts[0].lower()] = float(parts[1])
            except ValueError:
                pass
    nc = int(hdr.get("ncols", 0))
    nr = int(hdr.get("nrows", 0))
    x0 = hdr.get("xllcorner", 0.0)
    y0 = hdr.get("yllcorner", 0.0)
    cs = hdr.get("cellsize", 0.0)
    return {
        "rows": nr, "cols": nc,
        "lat_min": y0, "lat_max": y0 + nr * cs,
        "lon_min": x0, "lon_max": x0 + nc * cs,
    }


def probe_csv(text: str) -> dict:
    """CSV lat,lon,valeur (format ERDDAP/ETOPO ou export utilisateur)."""
    buf = io.StringIO(text)
    _header = buf.readline()
    # ERDDAP insère parfois une 2e ligne d'unités
    pos = buf.tell()
    second = buf.readline()
    if second and any(c.isalpha() for c in second.split(",")[0]):
        pos = buf.tell()
    buf.seek(pos)
    try:
        data = np.genfromtxt(buf, delimiter=",", usecols=(0, 1), invalid_raise=False)
    except Exception:
        return {"rows": 0, "cols": 0, "lat_min": None, "lat_max": None,
                "lon_min": None, "lon_max": None}
    if data.ndim != 2 or data.shape[0] == 0:
        return {"rows": 0, "cols": 0, "lat_min": None, "lat_max": None,
                "lon_min": None, "lon_max": None}
    lats, lons = data[:, 0], data[:, 1]
    lats = lats[~np.isnan(lats)]
    lons = lons[~np.isnan(lons)]
    n_lat = len(np.unique(np.round(lats, 6)))
    n_lon = len(np.unique(np.round(lons, 6)))
    return {
        "rows": n_lat, "cols": n_lon,
        "lat_min": float(lats.min()) if lats.size else None,
        "lat_max": float(lats.max()) if lats.size else None,
        "lon_min": float(lons.min()) if lons.size else None,
        "lon_max": float(lons.max()) if lons.size else None,
    }


def probe_file(filename: str, text: str) -> dict:
    if filename.lower().endswith(".asc"):
        return probe_asc(text)
    return probe_csv(text)
