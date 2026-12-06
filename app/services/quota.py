"""Quotas par utilisateur et entretien du cache.

Sans limite, un seul compte peut saturer le disque (téléversements de 200 Mo
en boucle) et le cache partagé grossit indéfiniment. Les quotas sont calculés
à la volée par agrégation SQL : pas de compteur à maintenir, donc jamais
désynchronisé.
"""
import logging
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..config import (
    CACHE_MAX_MB,
    QUOTA_DATASETS,
    QUOTA_PROJECT_MB,
    QUOTA_PROJECTS,
    QUOTA_UPLOAD_MB,
    UPLOAD_DIR,
)
from ..models import Dataset, Project, ProxyCache

log = logging.getLogger("marinedata.quota")


def usage(db: Session, user_id: int) -> dict:
    ds_bytes = db.scalar(select(func.coalesce(func.sum(Dataset.size_bytes), 0))
                         .where(Dataset.user_id == user_id)) or 0
    ds_count = db.scalar(select(func.count(Dataset.id))
                         .where(Dataset.user_id == user_id)) or 0
    pr_bytes = db.scalar(select(func.coalesce(func.sum(Project.size_bytes), 0))
                         .where(Project.user_id == user_id)) or 0
    pr_count = db.scalar(select(func.count(Project.id))
                         .where(Project.user_id == user_id)) or 0
    return {
        "datasets": {"bytes": int(ds_bytes), "count": int(ds_count),
                     "max_bytes": QUOTA_UPLOAD_MB * 1_000_000, "max_count": QUOTA_DATASETS},
        "projects": {"bytes": int(pr_bytes), "count": int(pr_count),
                     "max_bytes": QUOTA_PROJECT_MB * 1_000_000, "max_count": QUOTA_PROJECTS},
    }


def _mb(n: int) -> str:
    return f"{n / 1_000_000:.0f} Mo"


def check_dataset_upload(db: Session, user_id: int, incoming_bytes: int) -> None:
    u = usage(db, user_id)["datasets"]
    if u["count"] >= u["max_count"]:
        raise HTTPException(
            413, f"Quota atteint : {u['max_count']} fichiers archivés maximum. "
                 "Supprimez-en depuis « Mes fichiers ».")
    if u["bytes"] + incoming_bytes > u["max_bytes"]:
        reste = max(0, u["max_bytes"] - u["bytes"])
        raise HTTPException(
            413, f"Quota de stockage atteint : {_mb(u['bytes'])} utilisés sur "
                 f"{_mb(u['max_bytes'])}, il reste {_mb(reste)}. "
                 "Supprimez des fichiers depuis « Mes fichiers ».")


def check_project_save(db: Session, user_id: int, incoming_bytes: int,
                       replacing_bytes: int = 0) -> None:
    u = usage(db, user_id)["projects"]
    if replacing_bytes == 0 and u["count"] >= u["max_count"]:
        raise HTTPException(
            413, f"Quota atteint : {u['max_count']} projets maximum. "
                 "Supprimez-en depuis la liste des projets serveur.")
    projected = u["bytes"] - replacing_bytes + incoming_bytes
    if projected > u["max_bytes"]:
        raise HTTPException(
            413, f"Quota de projets atteint : ce projet porterait le total à "
                 f"{_mb(projected)} pour {_mb(u['max_bytes'])} autorisés. "
                 "Allégez le projet (moins de couches) ou supprimez-en un autre.")


# ──────────────────────── entretien du cache ────────────────────────

def purge_expired_cache(db: Session) -> int:
    n = db.execute(delete(ProxyCache).where(
        ProxyCache.expires_at < datetime.now(UTC))).rowcount
    db.commit()
    return n or 0


def enforce_cache_cap(db: Session) -> int:
    """Si le cache dépasse le plafond, supprime les entrées qui expirent le
    plus tôt jusqu'à repasser sous la limite."""
    cap = CACHE_MAX_MB * 1_000_000
    total = db.scalar(select(func.coalesce(func.sum(func.length(ProxyCache.body)), 0))) or 0
    if total <= cap:
        return 0
    removed = 0
    rows = db.execute(select(ProxyCache.key, func.length(ProxyCache.body))
                      .order_by(ProxyCache.expires_at.asc())).all()
    for key, size in rows:
        db.execute(delete(ProxyCache).where(ProxyCache.key == key))
        total -= (size or 0)
        removed += 1
        if total <= cap * 0.9:        # on redescend sous 90 % pour éviter l'effet yo-yo
            break
    db.commit()
    return removed


def purge_orphan_uploads(db: Session) -> int:
    """Supprime les fichiers du disque qui ne sont plus référencés en base."""
    if not UPLOAD_DIR.exists():
        return 0
    known = {row[0] for row in db.execute(select(Dataset.stored_path)).all() if row[0]}
    known_names = {str(p).split("/")[-1].split("\\")[-1] for p in known}
    removed = 0
    for f in UPLOAD_DIR.iterdir():
        if f.is_file() and f.name not in known_names:
            try:
                f.unlink()
                removed += 1
            except OSError:
                pass
    return removed


def maintenance(db: Session) -> str:
    exp = purge_expired_cache(db)
    cap = enforce_cache_cap(db)
    orph = purge_orphan_uploads(db)
    return (f"cache : {exp} entrée(s) expirée(s), {cap} évincée(s) ; "
            f"{orph} fichier(s) orphelin(s) supprimé(s)")
