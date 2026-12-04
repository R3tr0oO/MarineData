"""Configuration centrale de MarineData."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("MARINEDATA_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"

# SQLite par défaut, PostgreSQL/PostGIS en prod :
#   DATABASE_URL=postgresql+psycopg://user:pass@db:5432/marinedata
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'marinedata.db'}")

# Proxies externes
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
USGS_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
ERDDAP_ETOPO = "https://coastwatch.pfeg.noaa.gov/erddap/griddap/etopo180.csv"
HYCOM_NCSS = ("https://ncss.hycom.org/thredds/ncss/grid/"
              "FMRC_ESPC-D-V02_uv3z/FMRC_ESPC-D-V02_uv3z_best.ncd")
HYCOM_TS_NCSS = ("https://ncss.hycom.org/thredds/ncss/grid/"
                 "FMRC_ESPC-D-V02_ts3z/FMRC_ESPC-D-V02_ts3z_best.ncd")
ERDDAP_WW3 = "https://pae-paha.pacioos.hawaii.edu/erddap/griddap/ww3_global.csv"

USER_AGENT = "MarineData/2.0 (self-hosted; contact: admin@localhost)"

# Cache des réponses proxy (secondes)
CACHE_TTL_GEOCODE = 86400       # 24 h — les lieux ne bougent pas
CACHE_TTL_EARTHQUAKES = 300     # 5 min
CACHE_TTL_CLOUDS = 1800         # 30 min
CACHE_TTL_ETOPO = 30 * 86400    # 30 jours — bathymétrie statique

MAX_UPLOAD_MB = 200
MAX_BODY_MB = int(os.getenv("MARINEDATA_MAX_BODY_MB", "250"))   # projets GeoJSON volumineux
HSTS = os.getenv("MARINEDATA_HSTS", "0") == "1"                  # activer derrière HTTPS
ALLOWED_HOSTS = [h.strip() for h in os.getenv("MARINEDATA_ALLOWED_HOSTS", "").split(",") if h.strip()]
ALLOWED_UPLOAD_EXT = {".asc", ".csv", ".txt", ".xyz"}

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
