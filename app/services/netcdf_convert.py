"""Conversion NetCDF HYCOM → CSV courants chargeable par le frontend.

Entrée : sortie NCSS HYCOM (variables water_u / water_v).
Sortie : CSV 'lat,lon,u,v' (lu par parseCurrCSV), longitudes 0-360 renormalisées
en -180..180, cellules terrestres (masquées) exclues, décimation si trop dense.
"""
import io

import numpy as np

try:
    import netCDF4
except ImportError:                      # dépendance absente → erreur claire à l'usage,
    netCDF4 = None                       # mais l'application démarre quand même

_LAT_NAMES = ("lat", "latitude", "y")
_LON_NAMES = ("lon", "longitude", "x")


class ConversionError(ValueError):
    pass


def _open(nc_bytes: bytes):
    if netCDF4 is None:
        raise ConversionError("Dépendance netCDF4 absente sur le serveur — "
                              "lancer : pip install netCDF4 (ou relancer start.bat)")
    try:
        return netCDF4.Dataset("inmem.nc", mode="r", memory=nc_bytes)
    except Exception as e:
        raise ConversionError(f"Fichier NetCDF illisible : {e}") from e


def _find_coord(ds, names):
    for v in ds.variables:
        if v.lower() in names:
            return v
    raise ConversionError(f"Coordonnée introuvable (cherché : {names})")


def _decimate(n_rows: int, n_cols: int, max_cells: int) -> int:
    stride = 1
    while (n_rows // stride) * (n_cols // stride) > max_cells:
        stride += 1
    return stride


def hycom_to_currents_csv(nc_bytes: bytes, max_cells: int = 120_000) -> str:
    """HYCOM NCSS (water_u/water_v) → CSV 'lat,lon,u,v' — premier pas de temps/profondeur."""
    ds = _open(nc_bytes)
    try:
        lat_n = _find_coord(ds, _LAT_NAMES)
        lon_n = _find_coord(ds, _LON_NAMES)
        if "water_u" not in ds.variables or "water_v" not in ds.variables:
            raise ConversionError("Variables water_u/water_v absentes — "
                                  "est-ce bien un export HYCOM uv3z ?")
        lats = np.asarray(ds[lat_n][:], dtype=np.float64)
        lons = np.asarray(ds[lon_n][:], dtype=np.float64)
        lons[lons > 180] -= 360

        def first_slice(var):
            a = var[:]
            while a.ndim > 2:                   # (time, depth, lat, lon) → (lat, lon)
                a = a[0]
            return np.ma.filled(np.ma.masked_invalid(a), np.nan).astype(np.float64)

        u = first_slice(ds["water_u"])
        v = first_slice(ds["water_v"])
        stride = _decimate(lats.size, lons.size, max_cells)
        lats, lons = lats[::stride], lons[::stride]
        u, v = u[::stride, ::stride], v[::stride, ::stride]

        buf = io.StringIO()
        buf.write("lat,lon,u,v\n")
        for i, la in enumerate(lats):
            for j, lo in enumerate(lons):
                uu, vv = u[i, j], v[i, j]
                if np.isnan(uu) or np.isnan(vv):
                    continue
                buf.write(f"{la:.4f},{lo:.4f},{uu:.4f},{vv:.4f}\n")
        out = buf.getvalue()
        if out.count("\n") < 5:
            raise ConversionError("Aucun vecteur valide (zone entièrement terrestre ?)")
        return out
    finally:
        ds.close()


def hycom_to_scalar_csv(nc_bytes: bytes, var: str = "water_temp",
                        max_cells: int = 120_000) -> str:
    """HYCOM NCSS ts3z → CSV 'lat,lon,value' (température ou salinité au fond choisi)."""
    ds = _open(nc_bytes)
    try:
        lat_n = _find_coord(ds, _LAT_NAMES)
        lon_n = _find_coord(ds, _LON_NAMES)
        if var not in ds.variables:
            raise ConversionError(f"Variable {var!r} absente — export HYCOM ts3z attendu")
        lats = np.asarray(ds[lat_n][:], dtype=np.float64)
        lons = np.asarray(ds[lon_n][:], dtype=np.float64)
        lons[lons > 180] -= 360

        a = ds[var][:]
        while a.ndim > 2:
            a = a[0]
        grid = np.ma.filled(np.ma.masked_invalid(a), np.nan).astype(np.float64)

        stride = _decimate(lats.size, lons.size, max_cells)
        lats, lons, grid = lats[::stride], lons[::stride], grid[::stride, ::stride]

        buf = io.StringIO()
        buf.write("lat,lon,value\n")
        for i, la in enumerate(lats):
            for j, lo in enumerate(lons):
                v = grid[i, j]
                if np.isnan(v):
                    continue
                buf.write(f"{la:.4f},{lo:.4f},{v:.3f}\n")
        out = buf.getvalue()
        if out.count("\n") < 5:
            raise ConversionError("Aucune valeur (zone terrestre ou profondeur trop grande ?)")
        return out
    finally:
        ds.close()


def erddap_ww3_to_scalar_csv(text: str) -> str:
    """CSV griddap WaveWatch III (time,z,latitude,longitude,Thgt) → 'lat,lon,value'.

    ERDDAP renvoie 2 lignes d'en-tête (noms puis unités) ; les longitudes sont
    en 0-360 et sont renormalisées ; les cellules terrestres (NaN) sont exclues.
    """
    lines = text.splitlines()
    if len(lines) < 3:
        raise ConversionError("Réponse ERDDAP vide")
    header = [h.strip().lower() for h in lines[0].split(",")]
    try:
        i_lat = header.index("latitude")
        i_lon = header.index("longitude")
        i_val = len(header) - 1          # la variable demandée est en dernière colonne
    except ValueError as e:
        raise ConversionError("En-tête ERDDAP inattendu") from e

    buf = io.StringIO()
    buf.write("lat,lon,value\n")
    start = 2 if any(ch.isalpha() for ch in lines[1].split(",")[i_val]) else 1
    for line in lines[start:]:
        p = line.split(",")
        if len(p) <= i_val:
            continue
        try:
            la, lo, v = float(p[i_lat]), float(p[i_lon]), float(p[i_val])
        except ValueError:
            continue
        if np.isnan(v):
            continue
        if lo > 180:
            lo -= 360
        buf.write(f"{la:.3f},{lo:.3f},{v:.2f}\n")
    out = buf.getvalue()
    if out.count("\n") < 5:
        raise ConversionError("Aucune donnée de vagues (zone terrestre, date hors "
                              "fenêtre de prévision, ou hors couverture ±77.5°)")
    return out


def hycom_profile_from_nc(nc_bytes: bytes, var: str = "water_temp") -> list[dict]:
    """HYCOM ts3z multi-niveaux → profil vertical [{depth, value}, ...].

    Le NetCDF contient un seul point horizontal (ou une micro-fenêtre dont on
    prend la moyenne) et tous les niveaux de profondeur disponibles.
    """
    ds = _open(nc_bytes)
    try:
        if var not in ds.variables:
            raise ConversionError(f"Variable {var!r} absente du fichier HYCOM")
        depth_name = next((v for v in ds.variables
                           if v.lower() in ("depth", "lev", "z")), None)
        if depth_name is None:
            raise ConversionError("Axe de profondeur introuvable")
        depths = np.asarray(ds[depth_name][:], dtype=float).ravel()

        a = ds[var][:]
        arr = np.ma.filled(np.ma.masked_invalid(a), np.nan).astype(float)
        # (time, depth, lat, lon) → (depth,) en moyennant l'espace
        while arr.ndim > 1 and arr.shape[0] == 1:
            arr = arr[0]
        if arr.ndim > 1:
            axes = tuple(range(1, arr.ndim))
            import warnings
            with np.errstate(invalid="ignore"), warnings.catch_warnings():
                # niveaux entièrement masqués (sous le fond) → NaN attendu
                warnings.simplefilter("ignore", RuntimeWarning)
                arr = np.nanmean(arr, axis=axes)
        arr = np.asarray(arr).ravel()

        n = min(len(depths), len(arr))
        out = [{"depth": round(float(depths[i]), 1), "value": round(float(arr[i]), 3)}
               for i in range(n) if np.isfinite(arr[i])]
        if len(out) < 2:
            raise ConversionError("Profil vide — point à terre ou hors couverture")
        return out
    finally:
        ds.close()


def openmeteo_marine_to_scalar_csv(payload, hour: int,
                                   variable: str = "wave_height") -> str:
    """Réponse Open-Meteo (un objet, ou une liste de points) → CSV
    'lat,lon,value' à l'heure demandée.

    Open-Meteo renvoie un objet par coordonnée quand on lui passe des listes.
    Sert à l'ARCHIVE de hauteur de vagues (réanalyse), là où le modèle de
    prévision WaveWatch III ne couvre que la fenêtre à venir, et aux variables
    solaires (ensoleillement, irradiance, nébulosité) via ``variable``.
    """
    points = payload if isinstance(payload, list) else [payload]
    buf = io.StringIO()
    buf.write("lat,lon,value\n")
    kept = 0
    for pt in points:
        if not isinstance(pt, dict):
            continue
        hourly = pt.get("hourly") or {}
        serie = hourly.get(variable) or []
        if hour >= len(serie):
            continue
        v = serie[hour]
        if v is None:
            continue
        try:
            lat = float(pt["latitude"])
            lon = float(pt["longitude"])
            val = float(v)
        except (KeyError, TypeError, ValueError):
            continue
        if lon > 180:
            lon -= 360
        buf.write(f"{lat:.4f},{lon:.4f},{val:.2f}\n")
        kept += 1
    if kept < 5:
        quoi = "de vagues" if variable == "wave_height" else f"« {variable} »"
        detail = ("points à terre, ou date hors archive" if variable == "wave_height"
                  else "date hors archive, ou variable absente du modèle")
        raise ConversionError(f"Aucune donnée {quoi} sur cette zone ({detail})")
    return buf.getvalue()
