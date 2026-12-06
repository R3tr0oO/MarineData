"""Services purs : conversions NetCDF, résumé de projet, SAR, emprises."""
import numpy as np
import pytest

netCDF4 = pytest.importorskip("netCDF4")


@pytest.fixture
def nc_hycom(tmp_path):
    """NetCDF HYCOM synthétique : uv3z (courants) et ts3z multi-niveaux."""
    p = tmp_path / "uv.nc"
    ds = netCDF4.Dataset(p, "w")
    lat = np.arange(36.0, 37.5, 0.1)
    lon = np.arange(496.5, 498.0, 0.1)          # longitudes 0-360
    for d, n in [("time", 1), ("depth", 1), ("lat", lat.size), ("lon", lon.size)]:
        ds.createDimension(d, n)
    ds.createVariable("lat", "f8", ("lat",))[:] = lat
    ds.createVariable("lon", "f8", ("lon",))[:] = lon
    for name in ("water_u", "water_v"):
        v = ds.createVariable(name, "f4", ("time", "depth", "lat", "lon"), fill_value=-30000.)
        arr = np.full((1, 1, lat.size, lon.size), 0.25, dtype="f4")
        arr[0, 0, 0, 0] = -30000.               # cellule terrestre
        v[:] = arr
    ds.close()
    return p


def test_hycom_vers_courants(nc_hycom):
    from app.services.netcdf_convert import hycom_to_currents_csv
    csv = hycom_to_currents_csv(nc_hycom.read_bytes())
    lines = csv.strip().splitlines()
    assert lines[0] == "lat,lon,u,v"
    lons = [float(ln.split(",")[1]) for ln in lines[1:]]
    assert all(-180 <= x <= 180 for x in lons), "longitudes 0-360 non normalisées"
    assert len(lines) - 1 == 15 * 15 - 1, "cellule masquée non exclue"


def test_hycom_mauvais_fichier(nc_hycom, tmp_path):
    from app.services.netcdf_convert import ConversionError, hycom_to_scalar_csv
    with pytest.raises(ConversionError):
        hycom_to_scalar_csv(nc_hycom.read_bytes(), "water_temp")
    with pytest.raises(ConversionError):
        hycom_to_scalar_csv(b"pas du netcdf", "water_temp")


def test_profil_vertical(tmp_path):
    from app.services.netcdf_convert import hycom_profile_from_nc
    p = tmp_path / "ts.nc"
    ds = netCDF4.Dataset(p, "w")
    depths = np.array([0, 50, 200, 651, 1000], dtype="f4")
    for d, n in [("time", 1), ("depth", len(depths)), ("lat", 2), ("lon", 2)]:
        ds.createDimension(d, n)
    ds.createVariable("depth", "f4", ("depth",))[:] = depths
    ds.createVariable("lat", "f8", ("lat",))[:] = [36.9, 37.0]
    ds.createVariable("lon", "f8", ("lon",))[:] = [137.2, 137.3]
    v = ds.createVariable("water_temp", "f4", ("time", "depth", "lat", "lon"),
                          fill_value=-30000.)
    prof = 18 - 16 * (1 - np.exp(-depths / 180))
    arr = np.tile(prof[None, :, None, None], (1, 1, 2, 2)).astype("f4")
    arr[0, -1] = -30000.                        # dernier niveau sous le fond
    v[:] = arr
    ds.close()
    out = hycom_profile_from_nc(p.read_bytes(), "water_temp")
    assert len(out) == len(depths) - 1
    assert out[0]["depth"] == 0 and out[0]["value"] > out[-1]["value"]
    assert any(abs(x["depth"] - 651) < 0.01 for x in out)


def test_parseur_ww3():
    from app.services.netcdf_convert import ConversionError, erddap_ww3_to_scalar_csv
    sample = ("time,z,latitude,longitude,Thgt\n"
              "UTC,m,degrees_north,degrees_east,meters\n"
              "2026-07-09T12:00:00Z,0.0,36.5,497.0,1.42\n"
              "2026-07-09T12:00:00Z,0.0,37.0,497.5,NaN\n"
              "2026-07-09T12:00:00Z,0.0,37.5,497.0,1.38\n"
              "2026-07-09T12:00:00Z,0.0,37.5,497.5,1.44\n"
              "2026-07-09T12:00:00Z,0.0,36.5,497.5,1.55\n"
              "2026-07-09T12:00:00Z,0.0,37.0,497.0,1.61\n")
    csv = erddap_ww3_to_scalar_csv(sample)
    lines = csv.strip().splitlines()
    assert len(lines) - 1 == 5, "NaN non exclu"
    assert all(-180 <= float(ln.split(",")[1]) <= 180 for ln in lines[1:])
    with pytest.raises(ConversionError):
        erddap_ww3_to_scalar_csv("time,z,latitude,longitude,Thgt\nUTC,m,d,d,m\n")


def test_resume_de_projet():
    from app.services.project_summary import summarize
    gj = {"features": [
        {"geometry": {"type": "Point", "coordinates": [137.3, 37.0]},
         "properties": {"_type": "view", "schema": 3, "zoom": 9, "eez": True}},
        {"geometry": {"type": "Point", "coordinates": [137.1, 36.8]},
         "properties": {"_type": "bathymetry", "nr": 60, "nc": 70}},
        {"geometry": {"type": "Point", "coordinates": [137.2, 36.9]},
         "properties": {"_type": "marker", "name": "A"}},
        {"geometry": {"type": "Point", "coordinates": [137.25, 36.95]},
         "properties": {"_type": "marker", "name": "B"}},
    ]}
    layers, bbox, version = summarize(gj)
    import json
    ly = json.loads(layers)
    assert ly["markers"] == 2 and ly["bathymetry"]["nr"] == 60 and version == 3
    s, n, w, e = [float(x) for x in bbox.split(",")]
    assert s <= n and w <= e


def test_validation_emprise():
    from fastapi import HTTPException

    from app.services.bbox import check_bbox
    check_bbox(36.6, 37.4, 136.8, 137.8)          # valide
    check_bbox(-40, -37, -75, -72)                # hémisphère sud
    with pytest.raises(HTTPException) as ex:
        check_bbox(-18, -16, 178, -178)           # antiméridien
    assert "antiméridien" in ex.value.detail
    with pytest.raises(HTTPException):
        check_bbox(37.4, 36.6, 136.8, 137.8)      # sud > nord
    with pytest.raises(HTTPException):
        check_bbox(-95, 37, 136, 137)             # latitude impossible


def test_conversion_db_sar():
    from app.services.sar import _to_db
    data = np.array([[1.0, 0.1], [0.0, np.nan]])
    db, valid = _to_db(data)
    assert valid.sum() == 2
    assert abs(db[0, 0] - 0.0) < 1e-9 and abs(db[0, 1] + 10.0) < 1e-9
    db_amp, _ = _to_db(data, amplitude=True)
    assert abs(db_amp[0, 1] + 20.0) < 1e-9       # 20·log10 pour une amplitude


def test_collections_sar_declarees():
    from app.services.sar import COLLECTIONS
    assert COLLECTIONS[0] == "sentinel-1-rtc" and "sentinel-1-grd" in COLLECTIONS


def test_troncature_pied_de_page():
    from app.services.report_pdf import _clip
    assert _clip("court", 20) == "court"
    long = "x" * 200
    assert len(_clip(long, 50)) == 50 and _clip(long, 50).endswith("…")
