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
from datetime import datetime, timezone

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import ALLOWED_HOSTS, BASE_DIR, HSTS, MAX_BODY_MB
from .middleware import BodySizeLimitMiddleware, SecurityHeadersMiddleware
from .database import Base, engine
from .routers import (admin, auth, datasets, geocode, history, process,
                      projects, proxy, report)

STATIC_DIR = BASE_DIR / "app" / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    # Purge des sessions expirées au démarrage
    from sqlalchemy import delete
    from .database import SessionLocal
    from .models import AuthSession
    with SessionLocal() as db:
        n = db.execute(delete(AuthSession).where(
            AuthSession.expires_at < datetime.now(timezone.utc))).rowcount
        db.commit()
    if n:
        logging.getLogger("marinedata").info("Sessions expirées purgées : %d", n)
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
app.include_router(history.router)
app.include_router(datasets.router)
app.include_router(process.router)
app.include_router(report.router)


@app.get("/api/health", tags=["meta"])
def health():
    return {"status": "ok", "service": "marinedata", "version": "2.0.0"}


_NO_CACHE = {"Cache-Control": "no-store, must-revalidate"}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html", headers=_NO_CACHE)


@app.get("/admin", include_in_schema=False)
def admin_page():
    return FileResponse(STATIC_DIR / "admin.html", headers=_NO_CACHE)


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
