# MarineData v27 — Python architecture (FastAPI)

*English version. Version française : [README.fr.md](README.fr.md).*

A marine-data visualisation tool: load bathymetry, currents, sediments,
weather, waves, earthquakes, satellite radar, vessel traffic and solar
geometry for any area on Earth, analyse them together, and export the result.

Originally a single HTML file, now a client/server application: **FastAPI**
backend, a database (**SQLite** by default, **PostgreSQL/PostGIS**-ready), and
a Leaflet frontend that is functionally unchanged but wired to the API.

```
Leaflet frontend (app/static/index.html)
        ↕  REST /api/*
FastAPI  ── CORS-bypass proxies + server-side cache (Nominatim, Overpass,
             Open-Meteo, USGS, ERDDAP/ETOPO, HYCOM, Open Waters AIS)
         ── persistence: projects, datasets, search history
         ── server-side geo compute: marching-squares isobaths (vectorised numpy)
        ↕  SQLAlchemy 2
SQLite (default)  /  PostgreSQL + PostGIS (DATABASE_URL)
```

**Every data source is free and key-free.** That is a design constraint, not an
accident: anyone can install this and have it working in five minutes, with no
sign-up anywhere. A source that requires registration stays optional and is
never needed for the tool to run.

**Projects — GeoJSON schema v3.** Saving and exporting covers *all* layers:
view (including the EEZ toggle), bathymetry, currents, sediments, clouds, air
temperature, the **scalar layer (water temperature / waves) with its grid,
source, date and opacity**, and **markers** — all restored identically on
import. On save, the server **parses the GeoJSON** and stores a queryable
summary in columns (`layers` JSON, `bbox`, `schema_version`), shown in the
project list (🗄️).

**Multi-user.** Each account owns its own projects, datasets and history
(`user_id` foreign keys, isolation covered by tests — cross-account access
returns 404). Passwords are hashed with PBKDF2-SHA256 (200k iterations,
per-user salt); sessions use Bearer tokens of which only the SHA-256 is
stored. The frontend shows a sign-in screen and injects the token into every
`/api/*` call; a 401 reopens it. Proxies and their cache stay shared across
users, so ETOPO, cloud and earthquake downloads are fetched once for everyone.

**Migration note.** The schema has changed over time (`user_id`, `is_admin`
columns). In development, delete `data/marinedata.db` before restarting; in
production, go through Alembic (`python -m app.services.migrate`).

## Contents

- [Quick start](#quick-start)
- [API](#api)
- [Project layout](#project-layout)
- [Key-free data sources](#key-free-data-sources)
- [Geographic coverage — what works where](#geographic-coverage--what-works-where)
- [Security layers](#security-layers)
- [Operations](#operations) — maintenance, administration
- [Testing](#testing)
- **[Roadmap](#roadmap)** — what comes next, and why
- [Version history](#version-history)

## Quick start

### Terminal, no Docker (Windows / Linux / Raspberry Pi)

```bash
./start.sh               # Linux/macOS — creates the venv, installs, runs
start.bat                # Windows — same (double-clickable)
```

Or by hand:

```bash
pip install -r requirements.txt
python run.py                    # http://localhost:8000
python run.py --https            # https://localhost:8443 (local certs)
python run.py --host 0.0.0.0     # expose on the local network
```

API docs: `/docs` — Administration: `/admin`.

### Docker + HTTPS (recommended for real deployments)

```bash
docker compose up --build     # https://localhost (self-signed certificate)
```

The stack runs **Caddy** as the TLS front end with the API on an internal
network, never exposed directly. Two modes:

- **Local, no domain** (default): the repository ships a local CA and a server
  certificate, already generated under `certs/` (SANs: localhost,
  marinedata.local, 127.0.0.1, ::1 — valid 825 days, the maximum browsers
  accept). For a **green padlock with no warning**, import the root
  `certs/marinedata-ca.crt` into Windows: double-click → Install certificate →
  Local machine → "Trusted Root Certification Authorities" (or, as
  administrator, `certutil -addstore -f Root certs\marinedata-ca.crt`), then
  restart the browser. To regenerate: `./scripts/gen-local-cert.sh` (Git Bash
  or WSL). ⚠️ These files are for local development only. Never commit them or
  reuse them elsewhere (`certs/` is in `.gitignore`); that CA key signs
  anything your OS will trust, so keep it on your own machine.
- **Production with a domain**: comment out the `tls` line in the Caddyfile,
  then set `MARINEDATA_DOMAIN=marinedata.example.com` in `.env` (DNS pointing
  at the machine, ports 80 and 443 open). Caddy obtains and **renews
  automatically** a Let's Encrypt certificate. HTTP→HTTPS and HTTP/3 come for
  free.

Behind TLS, `MARINEDATA_HSTS=1` and `MARINEDATA_ALLOWED_HOSTS` are already set
by the compose file, and Caddy forwards the real client IP
(`X-Forwarded-For`) so that rate limiting works.

The `marinedata_data` volume holds the SQLite database and uploaded files;
`caddy_data` holds the certificates — do not delete it, Let's Encrypt has
issuance quotas. For PostgreSQL/PostGIS: uncomment the `db` service in
`docker-compose.yml`, the `psycopg` line in `requirements.txt`, and the
`DATABASE_URL` variable. No code change is needed, thanks to SQLAlchemy.

### Optional environment variables

| Variable | Effect |
|---|---|
| `DATABASE_URL` | Switch to PostgreSQL/PostGIS |
| `MARINEDATA_DATA_DIR` | Where the database and uploads live |
| `MARINEDATA_ADMIN_USER` / `_PASSWORD` | Create or promote an admin account at startup |
| `MARINEDATA_HSTS=1` | Send HSTS headers (only behind TLS) |
| `MARINEDATA_ALLOWED_HOSTS` | Host-header allow-list |
| `OPENWATERS_TOKEN` | Free AIS token; raises the per-request area from 100 to 400 square degrees |
| `MARINEDATA_CONTACT` | URL or e-mail put in the `User-Agent`, which Open Waters requires |

## What changed from v1 (the single file)

| v1 problem | v2 solution |
|---|---|
| CORS on ETOPO/ERDDAP (`fetchAndSave` failed in some browsers) | `/api/proxy/etopo` — the **server** downloads and caches for 30 days |
| HYCOM opened in a tab, failing silently | `/api/proxy/hycom` — NetCDF **streamed** through the server, with a clean filename |
| Nominatim/Overpass/USGS/Open-Meteo called on every action | Proxies with a **database cache** (geocoding 24 h, earthquakes 5 min, clouds 30 min) |
| Projects only as a local `.geojson` file | **Server-side CRUD** at `/api/projects` — ☁️ (save) and 🗄️ (open/delete) buttons in the UI; file export still available |
| History in localStorage, lost when changing browser | Synchronised with `/api/history` (fire-and-forget writes, seeded at startup) |
| Source files (ASC/CSV) lost after import | Archived automatically under `/api/datasets` with metadata (dimensions, extent) |
| Marching squares on the JS main thread, slow on large grids | `POST /api/datasets/isobaths` — vectorised numpy, ready to wire in |

## API

A summary is below; the full interactive documentation is served at `/docs`.

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness probe (the only unauthenticated data route) |
| POST | `/api/auth/register` · `/login` · `/logout` | Accounts and Bearer tokens (30 days) |
| GET | `/api/auth/me` | Current user |
| GET | `/api/geocode/search?q=` | Geocoding (Nominatim format, cached 24 h) |
| POST | `/api/geocode/ports` | Ports and marinas from Overpass |
| GET | `/api/proxy/clouds/{forecast\|archive}` | Open-Meteo cloud cover |
| GET | `/api/proxy/earthquakes` | USGS FDSN earthquakes |
| GET | `/api/proxy/etopo?s&n&w&e&stride` | ETOPO bathymetry (CSV, cached 30 days) |
| GET | `/api/proxy/hycom?north&south&west&east&time&depth` | HYCOM currents (streamed NetCDF) |
| GET | `/api/proxy/ais/vessels?south&north&west&east` | AIS vessel positions (enriched GeoJSON) |
| GET | `/api/proxy/ais/track/{mmsi}` | One vessel's track, as GeoJSON |
| GET | `/api/proxy/ais/stats` | AIS network status: stations, vessels, sources |
| GET/POST | `/api/projects` | List / create-or-overwrite a project |
| GET/DELETE | `/api/projects/{id}` | Load / delete |
| POST/DELETE | `/api/projects/{id}/share` | Create / revoke a read-only link |
| GET | `/api/shared/{token}` | Public read of a shared project (no authentication) |
| GET/POST/DELETE | `/api/history` | Search history |
| GET/POST/DELETE | `/api/datasets` (+ `/upload`, `/{id}/download`) | Source-file library |
| POST | `/api/datasets/isobaths` | Server-side isobaths (numpy marching squares) |
| GET | `/api/process/hycom-direct` | Downloads HYCOM server-side *and* converts it → currents on the map in one click |
| GET | `/api/process/hycom-temp-direct` | Water temperature at a chosen depth |
| GET | `/api/process/hycom-profile` | Vertical temperature/salinity profile of the water column at a point |
| GET | `/api/process/waves-direct` | Wave height — forecast or archive, chosen automatically |
| GET | `/api/process/sunshine-direct` | Observed sunshine, irradiance or cloud cover |
| GET | `/api/process/sar-scenes` · `/sar-image` | Sentinel-1 scene search and rendering |
| GET | `/api/process/sar-change` | Two-date composite of two Sentinel-1 scenes (change detection) |
| POST | `/api/report/pdf` | Multi-page PDF report (one page per layer) |

## Project layout

```
marinedata/
├── docker-compose.yml        # api (+ PostGIS, commented out)
├── Dockerfile                # python:3.12-slim, uvicorn
├── requirements.txt          # runtime dependencies
├── requirements-dev.txt      # pytest, ruff, playwright
├── run.py                    # dev launcher (reload)
├── alembic.ini
├── migrations/               # versioned schema migrations
├── .env.example
├── tests/
│   ├── test_*.py             # 194 server-side tests
│   └── browser/              # Playwright simulations + fixtures
└── app/
    ├── main.py               # FastAPI app, router and frontend mounting
    ├── config.py             # source URLs, cache TTLs, paths
    ├── database.py           # SQLAlchemy engine (SQLite/PostgreSQL)
    ├── models.py             # Project, Dataset, SearchHistory, ProxyCache, User
    ├── schemas.py            # Pydantic
    ├── routers/
    │   ├── auth.py           # accounts, tokens
    │   ├── geocode.py        # Nominatim + Overpass
    │   ├── proxy.py          # clouds, earthquakes, etopo, hycom, AIS
    │   ├── process.py        # server-side download + conversion
    │   ├── report.py         # PDF report
    │   ├── projects.py       # project CRUD + share links
    │   ├── history.py        # search history
    │   ├── datasets.py       # uploads + server-side isobaths
    │   └── admin.py          # read-only database browser
    ├── services/
    │   ├── ais.py            # Open Waters AIS
    │   ├── bbox.py           # extent and date validation
    │   ├── cache.py          # key/value cache in the database
    │   ├── isobaths.py       # vectorised numpy marching squares
    │   ├── migrate.py        # Alembic upgrade at startup
    │   ├── netcdf_convert.py # NetCDF/JSON → CSV conversion
    │   ├── parsers.py         # ASC/CSV probing (metadata)
    │   ├── quota.py          # per-user quotas, cache cap
    │   ├── report_pdf.py     # matplotlib page rendering
    │   └── sar.py            # Sentinel-1 via Planetary Computer
    └── static/
        └── index.html        # the whole frontend
```

## Key-free data sources

The **🌐 Key-free data** panel section. Every source here is open, free, and
needs no API key or account:

| Layer | Source | Notes |
|---|---|---|
| Bathymetry | ETOPO / GEBCO via ERDDAP | Cached 30 days |
| Currents | HYCOM `uv3z` | Downloaded and converted server-side for the visible area |
| Water temperature | HYCOM `ts3z` | Date, time and depth chosen in dedicated selectors |
| Vertical profile | HYCOM | Temperature and salinity down the water column at one point |
| Wave height | NOAA WaveWatch III (ERDDAP PacIOOS) for forecasts, Open-Meteo Marine for the archive | The source is picked automatically from the date and reported in the legend |
| Sunshine, irradiance, cloud cover | Open-Meteo | Archive back to 1940 |
| Air temperature and clouds | Open-Meteo | ERA5 archive + 16-day forecast |
| Earthquakes | USGS FDSN | Size = magnitude, colour = focal depth |
| EEZ boundaries | Marine Regions WMS | Global static layer |
| Satellite radar | Sentinel-1 via Microsoft Planetary Computer | RTC, falling back to GRD |
| Vessels (AIS) | Open Waters AIS | Works with no token; a free token widens the area |
| Sun geometry | computed locally | No network at all, any date, anywhere |

Each layer has **its own date and time selectors** (and depth where it
applies); raster layers share the opacity slider and the ✕ button.

## Main features

### HYCOM currents — one-click load

The panel has a **⤓ Load currents (visible area)** button: the server downloads
the HYCOM NetCDF for the on-screen extent, converts it (longitudes
renormalised, land cells excluded, decimated), and the vectors appear. No
manual download or import.

### 3D bathymetry view

The **🏔** toolbar button (bathymetry must be loaded) turns the **area
currently visible on screen** — not the whole loaded grid — into a three.js
terrain, decimated to 220×220 at most: mesh coloured by depth, raking light
that reveals canyons and slopes, translucent water surface, true geographic
proportions (cos lat). **Markers are planted in the relief** at their depth
(pin, stem and label). Drag to orbit, scroll to zoom, a live **vertical
exaggeration slider from ×5 to ×80**, and **📷 PNG export** of the view.

If a date is set in the Sun section, the scene is lit by the **real solar
geometry** for that moment instead of an arbitrary source.

### PDF report and image export

- **📷 PNG export** (toolbar): captures the map with every layer, including the
  scalar layer and the markers with their names, plus the info bar and legend.
- **🖨 PDF report** (panel): tick the layers you want — bathymetry (**labelled
  isobath lines** in metres, clipped to the report extent), water temperature
  and waves (separate boxes, each keeping its own last load), sediments
  (classes and legend, filters respected), cloud cover, currents, **USGS
  earthquakes** (size = magnitude, colour = focal depth, M3/M5/M7 scale), **EEZ
  boundaries**, markers, **Sentinel-1 SAR** (the displayed scene, with date and
  dB stretch), **vessels (AIS)** (arrows oriented on their course, legend by
  vessel type), **sunshine**, and the **3D view** of the bathymetry
  (`plot_surface` clipped to the report extent, with the 3D slider's
  exaggeration and markers planted in the relief). Boxes are greyed out when
  there is no data. Pick **one basemap per page** (OSM / Satellite / Dark) and
  generate.

  The server assembles the basemap tiles (automatic zoom, at most 42 tiles per
  page, falling back to a graticule if the tiles are unreachable), projects the
  layer in Web Mercator on top (matplotlib: `pcolormesh`, `quiver`, annotated
  points), adds a colour bar, title, source, extent and attribution, and
  returns a multi-page PDF (`POST /api/report/pdf`, 5/min, grids decimated
  client-side to 220×220 at most).

### Measuring tool

The **📏** button: click to drop points — each segment shows its **distance and
bearing** in a tooltip, and the floating panel accumulates the total. **▣
Close** turns the path into a polygon and computes its **area** (m²/ha/km²,
spherical excess). Mutually exclusive with marker mode; double-click to finish,
✕ to clear.

### Markers and clearing

- **📍 Markers**: the 📍 button (toolbar or panel) enters placement mode; each
  click on the map creates a named point (popup: name, coordinates, delete).
  Markers are **included in project export and save** (features with
  `_type: marker`, restored on import) and can be exported on their own as
  standard GeoJSON.
- **🗑 Clear data**: removes every displayed layer (bathymetry, isobaths,
  currents, sediments, weather, scalars, WMS, vessels, sun) after
  confirmation. Markers are kept.

### Bilingual interface, units and coordinates

The interface exists in French and English, switched instantly by the `FR`/`EN`
toolbar button or from the ⚙ Preferences card. The browser language is
**detected on first visit**, and the choice is then remembered — including on
the sign-in screen. 229 translation entries cover 98 % of visible text.

| Quantity | Metric | Imperial |
|---|---|---|
| Depth, elevation | m | ft |
| Distance | km | NM |
| Area | km² | NM² |
| Current speed | m/s | kt |
| Temperature | °C | °F |

Three coordinate formats: decimal degrees (`37.0512°N, 137.2834°E`), degrees
minutes seconds (`37°03'04.3"N 137°17'00.2"E`), and UTM
(`53S 703047E 4102991N`).

### Guided start

On first sign-in, a welcome card offers two ways in: **load the demo** — a
synthetic dataset (bathymetry 90×110, currents, sediments, one marker) that
lets you try the transect, 3D view, PDF report and multi-criteria analysis
**without any network**, with a persistent yellow banner stating the data is
synthetic — or a **six-step guided tour**. Both are bilingual and can be
replayed at any time from the 🧭 button.

### Vessel tracking (AIS)

The `🚢 Vessels` layer shows marine traffic in near real time, from
[Open Waters AIS](https://openwaters.io/ais/). The REST API **works without a
token**: 100 square degrees per request and 120 requests per minute per
address. A free personal token, obtained in one click with no account or
e-mail, raises the limit to 400 square degrees — set it in `OPENWATERS_TOKEN`
and the application picks it up on its own.

| Element | Detail |
|---|---|
| Position | A triangle oriented on the course for a moving vessel, a dot for a stopped one |
| Colour | ITU category: cargo, tanker, passenger, fishing, towing, service, pleasure, other |
| Popup | Name, MMSI, type, speed, course, navigation status, position, age, **and the source of the datum** |
| Track | A button in the popup — the last 24 hours (the API goes back up to 366 days) |
| Legend | Count per category, opacity slider, attribution notice |

Filters: maximum position age (15 min to 24 h), transmitter kind (vessels,
search and rescue, aids to navigation, shore stations), and minimum speed.

**The extent is clamped automatically.** The default map view is far beyond the
100 square degrees allowed, so a single click would almost always have failed.
The server **shrinks the extent around its centre** to the permitted size,
says so in the response, and the client **draws the area actually queried as a
dashed rectangle** — so the absence of vessels outside it cannot be mistaken
for an absence of vessels altogether. The `clamp=0` parameter disables the
shrinking and returns 422 with an explanation instead.

**Limits worth knowing.** Free coverage is coastal: terrestrial AIS reaches 40
to 80 km offshore, and the open ocean needs satellite AIS, which is paid
everywhere. An empty offshore area does not mean there are no vessels.
Positions coming from AISHub arrive about a minute late. Norway excludes
fishing vessels under 15 m and pleasure craft under 45 m; Finland strips class
B for privacy. Each position carries a `source` field that the licence requires
be kept: it is shown in the popup, and the attribution returned by the API
appears under the legend and in the PDF footer.

### Sun: elevation, shadows, sunshine

Two different questions, deliberately separated: **where the sun is above the
horizon** (geometry — exact and computable anywhere) and **where it is actually
visible** (weather — observed).

**Solar geometry** is computed in the browser with the NOAA solar position
algorithm: no request, no key, no date limit, and it works offline. Validated
against reference positions across seven places and seasons, from Paris to
Sydney and both poles; at the subsolar point the computation returns exactly
90.000000°.

**Elevation contours at a chosen step.** The set of points where the sun sits
*h* degrees above the horizon is **exactly the circle of radius (90° − h)
around the subsolar point**, so the contours are drawn analytically rather
than by approximate contouring — verification measures an error of 10⁻¹³
degrees.

| Setting | Values |
|---|---|
| Contour step | 1°, 2°, **5°** (default), 10° |
| Range drawn | −18° (astronomical night) to +85° |
| Terminator | The 0° line, solid amber, always drawn whatever the step |
| Below the horizon | Dashed blue lines, from civil dusk to astronomical night |
| Shading | The area below the apparent horizon (−0.833°) is darkened; can be turned off |
| Labels | Each contour's angle, placed near the centre of the view |

**Shadows — to date a photo or verify a location.** The `🕳 Shadow` button puts
the map in click mode. For the chosen point, at the section's date and time,
the panel gives the sun's elevation and azimuth, **the azimuth of the cast
shadow** and its length as a multiple of the object's height, then sunrise,
sunset, civil dusk and the day's peak elevation. The shadow line is drawn on
the map.

This is shadow-based geolocation: in a photograph, the direction of a shadow
and the solar azimuth are the same piece of information. Knowing the place, you
derive the time; knowing the time, you verify the place. Polar cases are
handled (`polar day`, `polar night` instead of a missing time), and below the
horizon no shadow is invented.

**Observed sunshine**, four Open-Meteo variables on a grid of the visible area:

| Variable | Unit | What it says |
|---|---|---|
| `sunshine_duration` | min | Minutes of sunshine in the hour, in the WMO sense — direct normal irradiance above 120 W/m². **This is the measure of the sun actually being visible** |
| `direct_normal_irradiance` | W/m² | Intensity of direct radiation, perpendicular to the sun |
| `shortwave_radiation` | W/m² | Global radiation received on the horizontal |
| `cloud_cover` | % | Cloudiness |

The source switches automatically between forecast and the ERA5 archive, which
goes back to 1940.

### Multi-criteria analysis

Pick target values across every loaded layer — depth, current speed, sediment
type, water temperature, wave height — give each a weight, and get a
probability heatmap per display tile. Uses a weighted overlay with Gaussian
membership functions, so a criterion degrades smoothly rather than cutting off
at a threshold.

## Operations

### Database maintenance

```bash
python scripts/reset_db.py            # status (deletes nothing)
python scripts/reset_db.py --all      # wipe everything (accounts and uploads included)
python scripts/reset_db.py --data     # wipe data, KEEP accounts
python scripts/reset_db.py --cache    # proxy cache only
python scripts/reset_db.py --sessions # sign everyone out
python scripts/reset_db.py --table X  # one specific table
```

Confirmation is requested; bypass it with `-y`. On Windows:
`.\.venv\Scripts\python.exe scripts\reset_db.py --all`. Works on both SQLite
and PostgreSQL (children deleted before parents, for foreign keys).

### Administration

The **first account created automatically becomes an administrator** (logged at
startup). Alternatively, set `MARINEDATA_ADMIN_USER` and
`MARINEDATA_ADMIN_PASSWORD` — the account is created or promoted at startup.

Administrators get a 🛡️ toolbar button opening **`/admin`**: a browser for the
database tables (counts, paginated contents, user list). Read-only, and secrets
never leave: password and token hashes are truncated, and blobs (projects,
cache) are summarised by their size. The matching API is
`GET /api/admin/tables`, `/api/admin/tables/{name}` and `/api/admin/stats` —
403 for non-administrators.

## Geographic coverage — what works where

| Feature | Coverage | Limit |
|---|---|---|
| ETOPO/GEBCO bathymetry, isobaths, transect, 3D view | **global** | — |
| Basemap, geocoding, ports, EEZ | **global** | — |
| USGS earthquakes | **global** | — |
| Clouds, air temperature (Open-Meteo) | **global** | ERA5 archive + 16-day forecast |
| Sunshine and irradiance (Open-Meteo) | **global** | archive back to 1940 |
| Solar geometry, shadows, contours | **global, any date** | computed locally, no network |
| Markers, measuring, heatmap, multi-criteria, PDF, projects, sharing | **global** | local computation on the loaded data |
| Currents, water temperature, vertical profile (HYCOM) | world ocean | **80°S to 90°N**; no closed seas (Caspian); 1/12° mesh (~8 km), so very small bays may contain no marine cell |
| Waves — forecast (NOAA WaveWatch III) | world ocean | **±77.5° of latitude**, roughly today to +7 days |
| Waves — archive (Open-Meteo Marine) | world ocean | any past date, on a 12×12 point grid |
| Sentinel-1 SAR | land, coasts, shipping routes | sparse acquisition in the open ocean; searches **RTC then falls back automatically to GRD** to maximise coverage |
| Vessels (AIS) | coastal | terrestrial AIS reaches 40–80 km offshore; the open ocean needs paid satellite AIS |
| All maps | up to about 85° of latitude | Web Mercator projection (a limit shared by Leaflet and the tiles) |

**Antimeridian (180°).** A view straddling the date line (Fiji, the Bering
Strait) is not supported: requests return an explicit message asking you to
move the map to one side or the other. Full support would mean splitting every
request in two and stitching the images back together. It is the highest item
on the roadmap.

**CSV format.** The bathymetry parser reads the header
(`latitude,longitude` or `longitude,latitude`) to know which column is which;
with no header it follows the `lat,lon` convention and only swaps them if the
first column cannot be a latitude. Grids in 0–360 longitudes are brought back
to −180..180.

## Security layers

| Layer | Implementation |
|---|---|
| Authentication | Every data route requires a session. Only `/api/health` and read-only share links are public |
| Anti-brute-force | Per-IP rate limiting: login 5/min, register 3/min, uploads 20/min, geocode 60/min, proxies 120/min — 429 with `Retry-After` |
| Anti account enumeration | PBKDF2 is run even for a non-existent user (dummy hash), so response time is constant and the error message identical |
| Passwords | PBKDF2-SHA256, 200k iterations, random per-user salt, compared with `hmac.compare_digest` |
| Tokens | 32 random bytes, only the SHA-256 stored, 30-day TTL, expired sessions purged at startup |
| HTTP headers | Strict CSP (CDNs allow-listed), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, COOP; HSTS opt-in via `MARINEDATA_HSTS=1` behind TLS |
| Request body | Global 250 MB limit, configurable — `Content-Length` checked *and* bytes actually received counted, because a client can lie |
| Uploads | Extension allow-list (`.asc .csv .txt .xyz`), binary files rejected (null byte), 200 MB maximum, filenames sanitised |
| Path traversal | Dataset download verifies that the resolved path stays under `data/uploads/` |
| Host-header injection | `TrustedHostMiddleware`, opt-in via `MARINEDATA_ALLOWED_HOSTS` |
| SQL injection | Fully parameterised queries through the SQLAlchemy ORM |
| Logging | Failed sign-ins logged with the source IP |
| Docker | Non-root container (uid 10001), `--proxy-headers` for the real IP behind a reverse proxy |

**In production**: put the app behind a TLS reverse proxy (Caddy does automatic
HTTPS in three lines), enable `MARINEDATA_HSTS=1` and
`MARINEDATA_ALLOWED_HOSTS`, and run uvicorn with `--forwarded-allow-ips`
pointing at the proxy's IP so that rate limiting sees real client addresses.
For multiple instances, move rate limiting to Redis — the interface is
identical.

## Testing

```bash
pip install -r requirements-dev.txt
pytest -q                     # 194 server-side tests
ruff check app tests
```

Browser simulations drive the real interface in a headless Chromium. They have
found defects no unit test could see: a layer missing from a restored project,
a function shadowed by a namesake, night shading on the wrong side of the
terminator.

```bash
cd tests/browser
npm install                   # Leaflet and three.js served locally, no CDN
playwright install chromium
python3 sim_matrix.py         # every layer, project round-trip, all 14 PDF pages
python3 sim_cross.py          # language, units, coordinates, cross-cutting clearing
```

| Script | Coverage |
|---|---|
| `sim_matrix.py` | Each layer, their coexistence, project round-trip, the 14-page PDF report, exports |
| `sim_cross.py` | Language, units, coordinates, opacities, basemaps, zoom, individual clearing — with everything loaded |
| `sim_full.py` | Baseline walkthrough |
| `sim_heavy.py` | 3D view, PNG export, report |
| `sim_mcda.py` | Multi-criteria analysis |
| `sim_new.py` | Vertical profile, drift, sharing, animation, archived files |
| `sim_ais.py` | Vessels, tracks, extent quotas |
| `sim_sun.py` | Solar positions, contours, shadows, sunshine |

External APIs are intercepted and answered with synthetic datasets, so the
tests are reproducible, fast, and consume no third-party quota. Each script
prints `RÉSULTAT: n / n` and exits non-zero if anything broke.

The interface detects the browser language, so every walkthrough can be
replayed in English:

```bash
MD_LOCALE=en-US MD_FORCE_LANG=en python3 sim_matrix.py
```

## Roadmap

Kept up to date with each release. Three ranking criteria: what **blocks or
threatens** what already exists, what **serves the most users** (the tool aims
at worldwide use), and what **costs little for what it returns**.

### ⚠ Dated deadline — before 31 December 2026

**Watch the AIS coverage.** aisstream.io shuts down on 31 December 2026. Open
Waters, the source adopted in v25, still uses it as an upstream: the positions
that only aisstream supplied will disappear on that date, and global coverage
will shrink to the AISHub snapshot. Nothing to write yet, but the loss needs
measuring in January and, if it is severe, the choice is between contributing a
receiver (an RTL-SDR dongle, around €25, which also earns an AISHub key) or
adding EuRIS for European inland waterways.

### High priority — these lift a limit we currently live with

| Topic | Why | Effort |
|---|---|---|
| **Antimeridian support** | Any area straddling 180° is refused: Fiji, Kamchatka, the Aleutians, part of New Zealand. For a tool meant to "work everywhere", this is the most visible geographic hole. Requires splitting the extent into two requests and stitching the grids | high |
| **Server-side isobaths** | The endpoint exists and nothing calls it. Past 500,000 cells the in-browser computation freezes the interface. Wiring it in is nearly free | low |
| **Interpolated messages translated** | Fixed text is 98 % translated, but **63 messages built by concatenation** remain in French ("Erreur HYCOM : …", "Composite bi-date …"). The 13 already handled, in the AIS and sun layers, show the method: compose from translated fragments rather than translating a whole sentence | medium |
| **Zone statistics** | Mean depth, slope, area per sediment type, vessel count — over a drawn polygon. It answers the question everybody asks after loading data | medium |

### Medium priority — clear value, not urgent

| Topic | Detail |
|---|---|
| **CFAR ship detection on SAR** | Bright points at sea are hulls. Adaptive thresholding extracts them; cross-referenced with AIS, the discrepancies point at vessels that are not transmitting. The single most directly usable addition for investigation work |
| **Before/after slider** | Two SAR dates side by side with a sliding divider. Change detection already exists; what is missing is reading them side by side |
| **GPX and KML import** | Tracks and waypoints from a GPS or Google Earth. The natural counterpart to the GeoJSON export already present |
| **GIS export** | GeoTIFF for grids, Shapefile or GeoPackage for vectors, to carry the work on into QGIS |
| **Georeferenced image overlay** | Pin a scanned chart or a screenshot onto the map using four control points |
| **Sun glint zone** | Where the sun reflects off the water into the sensor's line of sight — it explains the white patches that ruin an optical image. The solar geometry is already there |
| **T-S diagram** | Temperature against salinity, to identify water masses. HYCOM already supplies both |
| **Sound speed and sonar range** | Mackenzie's formula from temperature, salinity and depth. Of interest to anyone working on acoustics |
| **Rich annotations and a log** | Markers with long text, attachments and timestamps, plus an exportable log — the tool becomes an investigation notebook rather than only a viewer |
| **ZIP dossier export** | PDF report, raw data, GeoJSON and screenshots in one archive, to hand over a complete piece of work |

### Low priority — useful one day

- **SAR timelapse**: animate a series of scenes across several months.
- **ROV calculator**: endurance, range and consumption against the current.
- **Offline field mode**: a service worker and tile cache, for use at sea with
  no network.
- **Ingestion API**: push data by request rather than through the interface, to
  feed the tool from a script.

### Engineering

| Topic | State |
|---|---|
| **Schema migrations (Alembic)** | ✅ done in v23 |
| **Continuous integration** | ✅ done in v23 — ruff, pytest, and the interface tests |
| **Per-user quotas** | ✅ done in v23 |
| **Browser simulations in the repository** | ✅ done in v27 |
| **PostGIS** | Switching `DATABASE_URL` is enough for the tables; the real gain comes afterwards, migrating the grids to PostGIS rasters so they can be queried spatially (depth at a point, vessels inside a polygon) without loading everything |
| **Second factor (TOTP)** | Needed if the instance is exposed and holds investigation data |
| **Modular frontend** | `index.html` is 7,615 lines and 369 kB. Still manageable, but the limit is approaching: extract into ES modules with Vite the day a change becomes risky |
| **Real-time WebSocket** | FastAPI handles it natively. Useful for a continuous AIS stream rather than polling — worth revisiting once the AIS situation settles in January |

### What is deliberately not planned, and why

- **Paid sources** (MarineTraffic, Datalastic, VesselFinder, Kpler): their
  terms forbid exposing the data in a public-facing application, which is
  incompatible with share links.
- **Global Fishing Watch**: a remarkable dataset, but a non-commercial licence.
  Conceivable as an optional layer, never as a default source.
- **Mandatory API keys**: using only open sources is what makes this tool
  installable by anyone in five minutes. A source that requires registration
  stays optional and is never needed for it to run.

---

# Version history

## v27 — exhaustive test campaign and three fixes

A systematic campaign over every feature and their combinations: 41 routes, 107
actions triggerable from the interface, 14 report page types, all layers
together and then one at a time. It turned up three real defects, one of them a
security hole.

### 🔒 An open relay to external services

`/api/proxy/*` and `/api/geocode/*` required **no account**: only rate limits
protected them. An instance exposed on the internet therefore acted as an
anonymous relay to ETOPO, HYCOM, USGS, Open-Meteo, Marine Regions and Open
Waters AIS — at the expense of its administrator's quota, and under their
address. Open Waters' anonymous quota of 120 requests per minute per address is
shared by the whole instance: a handful of outside requests was enough to
deprive legitimate users of the vessel layer.

Both routers now require a session, as `/api/process` already did. Read-only
share links stay public, which is their whole purpose, and two tests check it
in both directions.

A side effect fixed along the way: the shared-view page used to pop up the
sign-in screen, because a 401 on a secondary layer triggered the form. In a
shared view there is no account to offer — the form no longer appears, and the
layer in question is no longer even requested.

### 📅 Dates passed straight through to remote services

`hycom-direct`, `hycom-temp-direct` and `hycom-profile` did not validate the
`time` parameter. A bad entry went off to HYCOM, which answered with a
transport error: the user read **"service unreachable"** when the problem was
their own date. All three now go through `check_instant()`, shared with the
routes that already validated by hand, and answer 400 with the expected format.
A date that is syntactically correct but does not exist
(`2026-02-30T12:00:00Z`) is refused too.

### 🧪 An authentication test that validated nothing

The test meant to verify that every route requires an account only walked
`app.routes` flat. But `include_router` wraps routers in containers: the test
saw **one route out of forty-one** and therefore passed without checking
anything — which is precisely why the open relay had gone unnoticed. The walk
is now recursive, and a guard fails if the route count collapses.

### Browser simulations ship with the repository

They used to live outside the project; they are now in `tests/browser/` with
their fixtures, a `package.json` and instructions. See
[Testing](#testing) for the list.

### What the campaign actually verifies

Beyond "it renders":

- **Coexistence** — the thirteen layers loaded together, then each cleared on
  its own, checking that no other is affected.
- **Project fidelity** — the complete state before saving is compared field by
  field with the state after restoring.
- **Display cleanliness** — no `[object Object]`, `NaN` or `undefined` in value
  labels, with thirteen layers active and in both languages.
- **Input robustness** — five invalid extents and four malformed dates against
  every geographic route; none may answer 500 or leak a Python traceback.
- **Report pages** — all fourteen types generated in a single PDF, and each
  tested with no data to check the refusal message.

Three false positives also cost time and are worth recording, because they say
something about probe quality: one text scan was reading the contents of
`<script>` tags, another mistook the help sentence "NaN values are ignored" for
a display bug, and a third called `Object.keys()` on a `Set`.

## v26 — sun, shadows, sunshine

A `☀️ Sun` layer answering two questions that need separating: **where the sun
is above the horizon** (geometry, exact and computable everywhere) and **where
it is actually visible** (weather, observed). See
[Sun: elevation, shadows, sunshine](#sun-elevation-shadows-sunshine) for what
it does.

Validated against reference positions across seven places and seasons, Paris to
Sydney and both poles, with a maximum deviation of 1.04° — which comes from the
rounding of the reference values, not from the algorithm: at the subsolar point
the computation returns 90.000000°. The contours were checked at 10⁻¹³ degrees
over 657 points spread across nine angles and four seasons.

### Two defects found by looking at a screenshot

| Symptom | Cause |
|---|---|
| The night shading covered the **day** side instead of the night | The equation `sin(φ+ψ) = sin(h)/R` has two solutions; always taking `asin` put the terminator off the globe over half the circuit. The one falling in [−90°, +90°] is now selected |
| No shading at all on equinox days | The declination passes through zero, the terminator follows the meridians and stops being a function of longitude. In that two-day window per year it is drawn at exactly zero elevation, which lifts the degeneracy for an invisible difference |

Neither showed up in any numerical test — it took looking at a rendered image
to see that the dark area was on the wrong side.

### Verification

```bash
pytest -q                     # 130 tests
python3 sim_sun.py            # 19 browser checks
```

The solar checks do not merely confirm that something renders: they compare
computed positions against reference values, verify that every point of every
contour really is at the stated elevation, that the shading outline sits on the
terminator in all seasons, that the shadow azimuth is exactly opposite the
sun's, and that sunrise and sunset at the equinox on the equator come back at
6 h and 18 h.

## v25 — vessel tracking (AIS)

A `🚢 Vessels` layer showing marine traffic in near real time, from Open Waters
AIS. See [Vessel tracking (AIS)](#vessel-tracking-ais) for the detail.

> **Why not aisstream.io** — the service closed its sign-ups and will be shut
> down on 31 December 2026. Open Waters exposes a compatible endpoint, and is
> the replacement route chosen here.

### Test isolation fix

A serious defect surfaced while writing the AIS tests: `tests/conftest.py` set
its environment variables inside a *fixture*, so any test module importing
`app.*` at the top of the file froze `app.config.DATA_DIR` on the **production
database** before the fixture ran. The suite then created its accounts in the
real database and failed on name collisions.

The environment is now set when `conftest.py` is imported, which pytest does
before the test modules, and a guard test
(`test_la_suite_ne_touche_pas_la_base_de_production`) checks on every run that
the application points at a disposable directory.

### Verification

```bash
pytest -q                     # 119 tests
python3 sim_ais.py            # 17 browser checks
```

The AIS tests run their coroutines with `asyncio.run` rather than an async
pytest plugin, and simulate the API with an `httpx.MockTransport`: no extra
test dependency, and no network call.

## v24 — going international

### 🌐 Bilingual French/English interface

See [Bilingual interface, units and coordinates](#bilingual-interface-units-and-coordinates)
for what it covers. Technically, the French text serves as the translation key,
so there is no markup to maintain in the HTML. A `WeakSet` records each node's
original text the first time it is seen, which makes it possible to move back
and forth between languages without ever losing the French.

229 translation entries, 98 % of visible text. Only proper nouns (GEBCO, OSM)
and coordinate-format examples are left as they are. Dates follow the chosen
language (`fr-FR` or `en-GB`).

### 🧭 Guided start on first launch

See [Guided start](#guided-start). The welcome card appears once
(`md_tour_done`) but stays reachable from the 🧭 button.

### 🌊 Wave height archive — any date

The wave layer used to be limited to NOAA WaveWatch III forecasts, a window of
today to +7 days. It now accepts **any past date** through automatic source
selection:

| Date requested | Source used | `X-Data-Source` header |
|---|---|---|
| Yesterday and earlier | Open-Meteo Marine (reanalysis) | `open-meteo-archive` |
| Today, forecasts | NOAA WW3 via ERDDAP PacIOOS | `noaa-ww3` |

The archive is queried on a 12×12 point grid covering the displayed extent,
then converted to the same CSV format as the other scalar layers — so legend,
opacity, temporal animation, PDF report and multi-criteria analysis all work
regardless of the source. The interface says which one answered, both in the
confirmation message and in the legend. Both services are free and key-free.

### Fixes shipped with v24

| Symptom | Cause |
|---|---|
| PNG export could be considered finished before the file was written | `canvas.toBlob` is asynchronous and `exportPNG` returned without waiting; the function now returns a promise |
| Dates stayed in French whatever the language | The `fr-FR` locale was hard-coded in three places |
| A second language switch lost the original French text | Node collection started over and memorised English as the original |
| The newly added `fmtCoord` was shadowed by a namesake | Name collision, caught by the no-redefinition test; renamed `fmtLatLon` |
| A local `var t` shadowed the translation function `t()` through hoisting | The same trap fixed in `T()` and in `fetchWaves` |

Two badly calibrated tests were fixed too: the sharing test was saving an empty
project, so it validated a link that showed nothing, and the file-reload test
picked a sediment file to verify that bathymetry had been restored.

## v23 — multi-user foundations

### Schema migrations (Alembic)

No more "delete `data/marinedata.db`". At startup the application brings the
database up to the latest schema. Three cases are handled:

- no database → full creation;
- database already tracked → missing migrations applied;
- **database created before Alembic** → adopted automatically (stamped at the
  initial revision), with no data loss.

After changing a model:

```bash
python -m alembic revision --autogenerate -m "describe the change"
python -m alembic upgrade head        # also applied at the next startup
```

A test (`tests/test_migrations.py`) fails if a model changes without a matching
migration — the guard that stops the drift from coming back.

### Per-user quotas and automatic housekeeping

| Limit | Default | Environment variable |
|---|---|---|
| File storage per account | 500 MB | `MARINEDATA_QUOTA_UPLOAD_MB` |
| Number of files per account | 200 | `MARINEDATA_QUOTA_DATASETS` |
| Combined project size | 150 MB | `MARINEDATA_QUOTA_PROJECT_MB` |
| Number of projects | 100 | `MARINEDATA_QUOTA_PROJECTS` |
| Shared cache ceiling | 1 GB | `MARINEDATA_CACHE_MAX_MB` |

Quotas are computed by SQL aggregation, so they never drift out of sync; they
are shown as bars in "My files" (`GET /api/auth/quota`), and going over returns
a message that says what to do. Overwriting an existing project only counts the
size difference.

**Housekeeping** runs at startup and then hourly: expired cache purged, oldest
entries evicted if the ceiling is exceeded, orphaned files removed from disk.

### Tests and continuous integration

63 tests at the time, covering: authentication and isolation between accounts,
projects (GeoJSON round-trip, server-side summary, sharing and revocation),
files and quotas, PDF report (all page types, degenerate cases, global
extents), pure services (NetCDF conversions, vertical profile, WW3 parser, SAR,
extent validation), migrations, and **static interface checks** that replay
regressions already encountered: duplicate identifier, redefined function,
non-existent DOM reference, `window.open` on an authenticated route, unreadable
error handling, invalid Web Worker code.

Two switches aimed at tests: `MARINEDATA_DISABLE_RATE_LIMIT=1` and
`MARINEDATA_NO_TILES=1` (no basemap downloads).

The GitHub Actions workflow (`.github/workflows/ci.yml`) runs the linter and
tests on Python 3.11 and 3.12, then the browser walkthrough in a dedicated job.

## v21 — multi-criteria analysis

The **🎯 Multi-criteria analysis** section: the tool that turns layers into an
answer to "where should I look?".

**Principle.** Every loaded dataset becomes a *criterion*: you set a target
value (or a limit, or a set of accepted classes) and a weight. Each cell of the
view gets a score from 0 to 100 % expressing how well it matches the requested
profile, and the map renders it as a heatmap. This is a weighted overlay, the
standard GIS method — the percentage measures a **match to the profile**, not a
statistical probability.

**Criteria detected automatically** from what is loaded:

| Criterion | Type | Example |
|---|---|---|
| Depth | target ± tolerance | 651 m ± 80 m |
| Seabed slope | maximum | ≤ 5° (computed from the bathymetry) |
| Sediment type | accepted classes | Clay, Silt |
| Water temperature | target ± tolerance | 2 °C ± 1.5 |
| Wave height | maximum | ≤ 1.5 m |
| Current speed | maximum | ≤ 0.3 m/s |
| Cloud cover | maximum | ≤ 30 % |
| Distance to markers | maximum | ≤ 10 km |
| Imported score (heatmap) | target | uses your own score CSV |

**Settings.** Grid resolution (40×40 to 160×160 — 25,600 cells computed in
under 20 ms, all locally), and the combination mode:

- **weighted mean** — a weak criterion is offset by the others;
- **minimum** — one missed criterion eliminates the cell (strict search);
- **product** — penalises deviations heavily without eliminating.

Cells where a dataset is missing are not penalised: the criterion is simply
neutralised locally, and a cell with no data at all stays transparent.

**Outputs.** A dedicated legend with its own opacity slider, a list of the **5
best cells** (click to fly there), a button to **drop them as markers**, a
**CSV export** of `lat,lon,score` (reloadable as a heatmap), and a **page in
the PDF report** listing the criteria and their weights in the footer.

**Reproducibility.** Criteria, weights and mode are stored in the project. On
reopening they are reapplied and the map recomputed identically — an analysis
can be replayed, shared and argued about.

## v20

### 🌡 Vertical water-column profile

The **🌡** toolbar button, then a click on a point at sea. The server queries
HYCOM `ts3z` across **every depth level** and the panel plots temperature
against depth, with a dotted marker at the main field's depth (651 m by
default) and the value interpolated there. `GET /api/process/hycom-profile` —
one point plus one date gives an immutable result, hence a 7-day cache.

### 🔀 SAR change detection (two-date)

After a scene search, two selectors **A** and **B** and a **🔀 Compare**
button. The server reads both scenes **on exactly the same grid** (COG windows
aligned on the intersection of the extents), stretches them with the same dB
scale — otherwise the composite would lie — and returns an image where **red** =
present in A only, **cyan** = present in B only, **grey** = unchanged. The
percentage of pixels that varied by more than 3 dB is displayed.
`GET /api/process/sar-change`, cached 30 days.

### 🌊 Drift simulation

In the **🧪 Analysis** section. Particles are advected hour by hour along the
loaded HYCOM currents, from your markers (or the map centre if there are none),
with a small initial spread that stands for positional uncertainty. The dashed
green box is the envelope of final positions — the probable search area.
Entirely local computation (bilinear interpolation of the current field), so
instant and with no network call.

### 🔥 Score heatmap

Import a `lat,lon,score` CSV — the output of your own analysis engine — and
each point becomes a disc whose size and colour follow the score (cool blue to
bright red), with a value tooltip, opacity slider and min/max legend. The file
is archived like the others, under type `scores`.

### ▶ Temporal animation

Choose the layer (currents / water temperature / waves) and a number of 3-hour
steps: the time advances automatically and the layer reloads at each step. The
server cache makes second passes instant. Toggle button for play/stop.

### 📁 My files

Lists the files archived on the server (type, name, size, date, extent) with
**↺ reload** — the file goes back into the right layer without leaving the page
— and **🗑 delete**. The `datasets` table finally stops being a passive
archive.

### 🔗 Read-only share link

The **🔗 Share** button on the Projects card: pick a project, and a
`/s/<token>` link is created and copied to the clipboard. The visitor opens the
full map (every layer, markers, view) **with no account**, with a "read-only"
banner. Revocable at any time (the `r` prefix in the selector): the link stops
working immediately. The token is 24 random bytes, and no account data is
exposed.

### 📉 Enriched transect

The bathymetric profile now also shows, along the same line: the **temperature
curve** (red dashes, with its own stated scale) taken from the loaded scalar
layer, and a **lithology band** in the colours of the soil types crossed.

### Fixes shipped with v20

| Defect | Effect before the fix |
|---|---|
| `haversine()` redefined by the measuring tool with a different signature | **transect distance = NaN** since v17, profile and axes wrong |
| `dlETOPO()` defined twice, the second through `window.open` | ETOPO download returned 401 (a new tab does not carry the token) |
| `dlHYCOM()` likewise | HYCOM download returned 401 |
| The transect's "sediments" label | overlapped the distance graduation |

## v19 — fixes from the first automated test campaign

This release fixed the defects found by a simulation campaign: a headless
browser driving the real interface, a sweep of every endpoint, and edge cases.

| # | Defect | Visible effect before the fix |
|---|---|---|
| 1 | PDF report capped at 8 pages server-side while the UI offered 11 | past 8 ticked layers, the whole report failed |
| 2 | Error messages showing `[object Object]` | impossible to understand why an action had failed |
| 3 | `case 'currents'` missing from project restoration | currents were **never** restored from a project |
| 4 | Duplicate HTML id `oSC` (scalar opacity / currents) | the currents opacity slider could no longer be driven |
| 5 | `validDepths` undefined in the transect profile | the end of the plot (max-depth marker, A/B markers, frame) was never drawn |
| 6 | Measuring tool not mutually exclusive with transect mode | clicks captured by the ruler, transect blocked |
| 7 | A 1-cell grid crashed the server (HTTP 500) | no report possible over a tiny area |
| 8 | Unreadable SAR image → HTTP 500 | an opaque error instead of a clear message |
| 9 | Overlapping PDF footers | unreadable text at the bottom of pages |
| 10 | Inconsistent report page order | 3D in the middle, sediments after the markers |
| 11 | `/api/history` called without a session | a 401 in the console on every load |
| 12 | CSV labels, Overpass port names and marker names inserted as raw HTML | broken rendering and possible HTML injection |
| 13 | `URL.revokeObjectURL` called immediately after the click | downloads sometimes interrupted |
| 14 | Missing favicon | a 404 on every load |
| 15 | Basemap selectors too narrow | the "Satellite" label truncated |

Limits adjusted along the way: PDF report up to **14 pages** and **12
generations per minute**, instead of 8 and 5.
