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
OPEN_METEO_MARINE = "https://marine-api.open-meteo.com/v1/marine"
ERDDAP_WW3 = "https://pae-paha.pacioos.hawaii.edu/erddap/griddap/ww3_global.csv"

# Open Waters AIS — suivi de navires. L'API fonctionne sans jeton (100 degrés
# carrés par requête) ; un jeton personnel gratuit élargit l'emprise à 400.
OPENWATERS_AIS = os.getenv("OPENWATERS_AIS_URL", "https://ais.openwaters.io")
OPENWATERS_TOKEN = os.getenv("OPENWATERS_TOKEN", "").strip()
AIS_MAX_AREA_ANON = 100.0       # degrés carrés, limite anonyme de l'API
AIS_MAX_AREA_TOKEN = 400.0      # degrés carrés, limite d'un jeton personnel

# Open Waters exige un User-Agent nommant l'application et un moyen de contact.
# Renseignez MARINEDATA_CONTACT avec une URL ou une adresse e-mail réelle.
MARINEDATA_VERSION = "25"
_CONTACT = os.getenv("MARINEDATA_CONTACT", "https://github.com/marinedata").strip()
USER_AGENT = f"MarineData/{MARINEDATA_VERSION} (self-hosted; {_CONTACT})"

# Cache des réponses proxy (secondes)
CACHE_TTL_GEOCODE = 86400       # 24 h — les lieux ne bougent pas
CACHE_TTL_EARTHQUAKES = 300     # 5 min
CACHE_TTL_CLOUDS = 1800         # 30 min
CACHE_TTL_ETOPO = 30 * 86400    # 30 jours — bathymétrie statique
CACHE_TTL_SUN = 3600            # 1 h — ensoleillement horaire
CACHE_TTL_AIS = 60              # 1 min — les navires bougent
CACHE_TTL_AIS_TRACK = 600       # 10 min — traces historiques

MAX_UPLOAD_MB = 200

# ── Quotas par utilisateur (ajustables par variables d'environnement) ──
QUOTA_UPLOAD_MB = int(os.getenv("MARINEDATA_QUOTA_UPLOAD_MB", "500"))
QUOTA_DATASETS = int(os.getenv("MARINEDATA_QUOTA_DATASETS", "200"))
QUOTA_PROJECT_MB = int(os.getenv("MARINEDATA_QUOTA_PROJECT_MB", "150"))
QUOTA_PROJECTS = int(os.getenv("MARINEDATA_QUOTA_PROJECTS", "100"))
# Plafond du cache partagé (proxy_cache)
CACHE_MAX_MB = int(os.getenv("MARINEDATA_CACHE_MAX_MB", "1024"))
MAX_BODY_MB = int(os.getenv("MARINEDATA_MAX_BODY_MB", "250"))   # projets GeoJSON volumineux
HSTS = os.getenv("MARINEDATA_HSTS", "0") == "1"                  # activer derrière HTTPS
ALLOWED_HOSTS = [h.strip() for h in os.getenv("MARINEDATA_ALLOWED_HOSTS", "").split(",") if h.strip()]
ALLOWED_UPLOAD_EXT = {".asc", ".csv", ".txt", ".xyz"}

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
