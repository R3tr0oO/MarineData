# MarineData

**Self-hostable web platform for exploring open ocean data on a single map.**

MarineData brings together public oceanographic and satellite sources (bathymetry, currents, waves, water temperature, sediments, maritime boundaries, Sentinel imagery) in one interface. It handles the format quirks server-side: ERDDAP queries, NetCDF, STAC catalogs, 0–360° longitudes and model depth levels. You get a usable map instead of a folder of scripts.

It started as a tool for an OSINT investigation that required cross-referencing bathymetry, bottom currents and SAR imagery in a Japanese bay. It is meant for OSINT researchers, students, journalists and small marine projects that need this kind of analysis without a commercial GIS stack.

<!-- Add a screenshot: ![MarineData screenshot](docs/screenshot.png) -->

---

## Features

### Data layers
- **Bathymetry**: GEBCO (ASC) and NOAA ERDDAP (CSV) grids, with automatic downsampling of large files and land pixels excluded
- **Isobaths**: exact contour extraction (marching squares), computed client- or server-side
- **Ocean currents**: HYCOM, with automatic snapping to the nearest model depth level, plus NetCDF processing and direct server-side download
- **Water temperature** (HYCOM) and **wave height** (NOAA WaveWatch III), with date/hour/depth selectors
- **Sedimentology / lithology** from CSV, filtered to a target depth band
- **Exclusive Economic Zones** (Marine Regions WMS)
- **Earthquakes** and **cloud cover** overlays

### Satellite imagery
- **Sentinel-1 SAR** scene search across the full archive (2014 →) via Microsoft Planetary Computer STAC, with windowed COG reading and dB rendering
- **Sentinel-2** optical imagery and **Copernicus DEM**

### Analysis tools
- **3D bathymetry** view (three.js) with vertical exaggeration, markers in relief and PNG export
- **Measurement ruler**: haversine distance, bearing, polygon area
- **Coastline matching** to help geolocate images
- **User markers** with GeoJSON export
- **PDF reports**: multi-page export of the active layers (bathymetry with isobaths, lithology, SAR, 3D, earthquakes, EEZ, scalar fields)

### Platform
- **Projects** saved per user (GeoJSON-based schema with layer and provenance metadata)
- **Multi-user authentication** with an **admin console** (`/admin`, read-only database browser, secrets masked)
- **Interactive API docs** (OpenAPI) at `/docs`

---

## Tech stack

| Layer | Technologies |
|---|---|
| Backend | Python 3.11+, FastAPI, SQLAlchemy, Pydantic, httpx, NumPy |
| Geo / imagery | rasterio, matplotlib (PDF reports) |
| Frontend | Leaflet, three.js |
| Database | SQLite (default), PostgreSQL via `DATABASE_URL` |
| Deployment | Docker, Caddy (automatic HTTPS) |

---

## Quick start

### Option 1: local, without Docker

Requires **Python 3.11+**.

```bash
git clone https://github.com/YOUR-USERNAME/marinedata.git
cd marinedata
```

**Windows (PowerShell)**
```powershell
.\start.bat
```

**Linux / macOS / Raspberry Pi**
```bash
./start.sh
```

On first launch, the script creates a virtual environment and installs dependencies. Then open **http://localhost:8000**.

You can also run the server directly with options:

```bash
python run.py                  # http://localhost:8000
python run.py --https          # https://localhost:8443 (local certificates in certs/)
python run.py --host 0.0.0.0   # reachable from other devices on your network
python run.py --port 9000      # custom port
```

### Option 2: Docker + automatic HTTPS

```bash
docker compose up -d --build
```

- **Local**: open **https://localhost**. Caddy issues a self-signed certificate. Accept the browser warning once, or trust Caddy's root with `docker compose exec caddy caddy trust`.
- **Production**: set `MARINEDATA_DOMAIN=your-domain.com` in `.env`, with DNS pointing to the host and ports 80/443 open. Caddy obtains and renews a Let's Encrypt certificate automatically.

The API container is never exposed directly. Only Caddy can reach it, over the internal Docker network.

### First account

**The first account registered becomes administrator.** You can also create or promote an admin at startup with the environment variables below.

---

## Configuration

Copy `.env.example` to `.env` and adjust as needed:

| Variable | Description | Default |
|---|---|---|
| `DATABASE_URL` | SQLAlchemy database URL (e.g. PostgreSQL) | SQLite in `data/` |
| `MARINEDATA_DATA_DIR` | Directory for the database and uploads | `data/` |
| `MARINEDATA_DOMAIN` | Public domain used by Caddy for TLS | `localhost` |
| `MARINEDATA_ADMIN_USER` / `MARINEDATA_ADMIN_PASSWORD` | Admin account created or promoted at startup | — |
| `MARINEDATA_HSTS` | Send the HSTS header (enable only behind TLS) | off (on in Docker) |
| `MARINEDATA_ALLOWED_HOSTS` | Allowed `Host` headers | — |

> **Schema changes**: database migrations are not automated yet. After an update that changes the schema, delete `data/marinedata.db` (or run `python scripts/reset_db.py --all`) and recreate your account.

---

## Security

Security was a design goal from the start:

- Passwords hashed (PBKDF2), session tokens stored hashed, anti-enumeration responses on login
- Per-IP rate limiting on authentication (failures only), uploads and proxies
- Security headers (CSP, anti-clickjacking, HSTS behind TLS)
- Upload validation (extensions and content)
- SQL injection mitigated by the ORM
- Non-root Docker container; API reachable only through the TLS proxy
- Admin console is read-only and never returns full password or token hashes

Known limitation: rate limiting is in-memory. That is fine for a single instance; a multi-instance deployment would need a shared store such as Redis.

**Reporting a vulnerability**: please do not open a public issue. Contact the maintainer privately at `YOUR-EMAIL`.

---

## Project structure

```
marinedata/
├── app/
│   ├── main.py            # FastAPI application
│   ├── config.py
│   ├── database.py
│   ├── models.py          # SQLAlchemy models
│   ├── routers/           # auth, projects, proxy, datasets, admin…
│   ├── services/          # security, processing, reports…
│   └── static/            # Leaflet frontend (index.html)
├── scripts/               # maintenance (reset_db.py…)
├── certs/                 # local development certificates
├── run.py                 # CLI launcher
├── start.bat / start.sh   # one-command setup + launch
├── Dockerfile
├── docker-compose.yml
├── Caddyfile
└── requirements.txt
```

---

## Roadmap

- [ ] Database migrations (Alembic)
- [ ] Automated test suite and CI
- [ ] PostGIS support for spatial queries
- [ ] Shared rate-limit store for multi-instance deployments
- [ ] Contributor documentation

---

## Data sources and attribution

MarineData does not host any data. It queries or processes data published by third parties, including GEBCO, NOAA (ERDDAP, WaveWatch III), HYCOM, Marine Regions, the Copernicus programme (Sentinel-1, Sentinel-2, Copernicus DEM) and Microsoft Planetary Computer.

**Each provider's own license and terms of use apply to its data.** Check them before publishing or redistributing any map, report or export, and credit the sources as they require.

MarineData is a research and visualization tool. **It is not intended for navigation.**

---

## Contributing

Issues and pull requests are welcome. For significant changes, please open an issue first to discuss what you would like to change.

---

## License

Released under the [MIT License](LICENSE). © 2026 Maxime Herque.
