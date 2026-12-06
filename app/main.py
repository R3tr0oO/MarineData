"""MarineData v2 — backend FastAPI.

Architecture :
  frontend Leaflet (app/static/index.html)
    ↕ REST /api/*
  FastAPI (proxys anti-CORS + cache, persistance projets/datasets/historique,
           calculs géo côté serveur : isobathes numpy)
    ↕ SQLAlchemy
  SQLite (défaut) ou PostgreSQL/PostGIS (DATABASE_URL)
"""
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import ALLOWED_HOSTS, BASE_DIR, HSTS, MAX_BODY_MB
from .database import Base, engine
from .middleware import BodySizeLimitMiddleware, SecurityHeadersMiddleware
from .routers import admin, auth, datasets, geocode, history, process, projects, proxy, report

STATIC_DIR = BASE_DIR / "app" / "static"

# Journalisation de l'application : sans cela, les messages de démarrage
# (schéma, entretien) sont avalés — uvicorn ne configure que ses propres loggers.
_app_log = logging.getLogger("marinedata")
if not _app_log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(levelname)-5.5s [%(name)s] %(message)s"))
    _app_log.addHandler(_h)
    _app_log.setLevel(logging.INFO)
    _app_log.propagate = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Schéma : Alembic (crée, met à niveau, ou adopte une base antérieure)
    from .services.migrate import upgrade_database
    try:
        logging.getLogger("marinedata").info("Base : %s", upgrade_database())
    except Exception as exc:                     # pragma: no cover - secours
        logging.getLogger("marinedata").warning(
            "Alembic indisponible (%s) — création directe des tables", exc)
        Base.metadata.create_all(bind=engine)
    # Purge des sessions expirées au démarrage
    from sqlalchemy import delete

    from .database import SessionLocal
    from .models import AuthSession
    with SessionLocal() as db:
        n = db.execute(delete(AuthSession).where(
            AuthSession.expires_at < datetime.now(UTC))).rowcount
        db.commit()
    if n:
        logging.getLogger("marinedata").info("Sessions expirées purgées : %d", n)
    # Entretien : cache expiré, plafond du cache, fichiers orphelins
    from .services.quota import maintenance
    with SessionLocal() as db:
        logging.getLogger("marinedata").info("Entretien — %s", maintenance(db))

    import asyncio

    async def _housekeeping():
        while True:
            await asyncio.sleep(3600)
            try:
                with SessionLocal() as db2:
                    logging.getLogger("marinedata").info("Entretien horaire — %s",
                                                         maintenance(db2))
            except Exception as exc:              # pragma: no cover
                logging.getLogger("marinedata").warning("Entretien échoué : %s", exc)

    task = asyncio.create_task(_housekeeping())
    # Bootstrap/promotion d'un admin via MARINEDATA_ADMIN_USER / _PASSWORD
    import os
    admin_user = os.getenv("MARINEDATA_ADMIN_USER")
    admin_pass = os.getenv("MARINEDATA_ADMIN_PASSWORD")
    if admin_user and admin_pass and len(admin_pass) >= 8:
        from sqlalchemy import select

        from .models import User
        from .services.security import hash_password
        with SessionLocal() as db:
            u = db.scalar(select(User).where(User.username == admin_user))
            if u:
                u.is_admin = True
            else:
                db.add(User(username=admin_user,
                            password_hash=hash_password(admin_pass), is_admin=True))
            db.commit()
        logging.getLogger("marinedata").info("Admin assuré : %s", admin_user)
    yield
    task.cancel()


app = FastAPI(
    title="MarineData API",
    version="2.0.0",
    description="Backend de la plateforme MarineData — bathymétrie, courants, "
                "sédimentologie, séismes, nuages. Proxys anti-CORS, cache, "
                "persistance et calculs géospatiaux serveur.",
    lifespan=lifespan,
)

# Middlewares (le dernier ajouté s'exécute en premier)
app.add_middleware(SecurityHeadersMiddleware, hsts=HSTS)
app.add_middleware(BodySizeLimitMiddleware, max_bytes=MAX_BODY_MB * 1_000_000)
if ALLOWED_HOSTS:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(geocode.router)
app.include_router(proxy.router)
app.include_router(projects.router)
app.include_router(projects.public_router)
app.include_router(history.router)
app.include_router(datasets.router)
app.include_router(process.router)
app.include_router(report.router)


@app.get("/api/health", tags=["meta"])
def health():
    return {"status": "ok", "service": "marinedata", "version": "2.0.0"}


_NO_CACHE = {"Cache-Control": "no-store, must-revalidate"}


_FAVICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect width="32" height="32" rx="7" fill="#0a0e17"/>'
    '<path d="M3 21c3.5 0 3.5-3 7-3s3.5 3 7 3 3.5-3 7-3 3.5 3 5 3" '
    'stroke="#00e5ff" stroke-width="2.4" fill="none" stroke-linecap="round"/>'
    '<path d="M3 27c3.5 0 3.5-3 7-3s3.5 3 7 3 3.5-3 7-3 3.5 3 5 3" '
    'stroke="#1565c0" stroke-width="2.4" fill="none" stroke-linecap="round"/>'
    '<circle cx="16" cy="9" r="3.4" fill="none" stroke="#ff3d71" stroke-width="2.2"/>'
    "</svg>"
)


@app.get("/favicon.ico", include_in_schema=False)
@app.get("/favicon.svg", include_in_schema=False)
def favicon():
    return Response(_FAVICON, media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html", headers=_NO_CACHE)


@app.get("/s/{token}", include_in_schema=False)
def shared_page(token: str):
    """Page de consultation d'un projet partagé (même interface, mode lecture)."""
    return FileResponse(STATIC_DIR / "index.html", headers=_NO_CACHE)


@app.get("/admin", include_in_schema=False)
def admin_page():
    return FileResponse(STATIC_DIR / "admin.html", headers=_NO_CACHE)


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
