"""Administration — consultation des tables de la base depuis l'interface web.

Réservé aux administrateurs (is_admin). Lecture seule, avec masquage
systématique des colonnes sensibles : les hashs de mots de passe et de tokens
ne sortent jamais entiers, les blobs (projets, cache) sont résumés par leur taille.
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import Base, get_db
from ..models import User
from ..services.security import require_admin

router = APIRouter(prefix="/api/admin", tags=["admin"],
                   dependencies=[Depends(require_admin)])

# Colonnes tronquées/masquées à l'affichage
_MASKED = {
    ("users", "password_hash"),
    ("auth_sessions", "token_hash"),
}
_BLOB_SUMMARY = {
    ("projects", "data"),
    ("proxy_cache", "body"),
}
MAX_LIMIT = 200


def _tables() -> dict:
    return {t.name: t for t in Base.metadata.sorted_tables}


def _render(table: str, col: str, value):
    if value is None:
        return None
    if (table, col) in _MASKED:
        s = str(value)
        return s[:10] + "…(masqué)"
    if (table, col) in _BLOB_SUMMARY:
        try:
            size = len(value)
        except TypeError:
            size = 0
        return f"<{size:,} octets>".replace(",", " ")
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, bytes):
        return f"<{len(value)} octets>"
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + "…"
    return value


@router.get("/tables")
def list_tables(db: Session = Depends(get_db)):
    """Nom, colonnes et nombre de lignes de chaque table."""
    out = []
    for name, table in _tables().items():
        count = db.scalar(select(func.count()).select_from(table))
        out.append({
            "name": name,
            "rows": count,
            "columns": [c.name for c in table.columns],
        })
    return out


@router.get("/tables/{name}")
def read_table(name: str,
               limit: int = Query(50, ge=1, le=MAX_LIMIT),
               offset: int = Query(0, ge=0),
               db: Session = Depends(get_db)):
    """Lignes d'une table (lecture seule, secrets masqués), triées id/clé desc."""
    table = _tables().get(name)
    if table is None:
        raise HTTPException(404, "Table inconnue")
    order_col = table.columns.get("id")
    if order_col is None:
        order_col = list(table.primary_key.columns)[0]
    rows = db.execute(
        select(table).order_by(order_col.desc()).limit(limit).offset(offset)
    ).mappings().all()
    total = db.scalar(select(func.count()).select_from(table))
    return {
        "table": name,
        "total": total,
        "offset": offset,
        "columns": [c.name for c in table.columns],
        "rows": [
            {col: _render(name, col, row[col]) for col in row.keys()}
            for row in rows
        ],
    }


@router.get("/stats")
def stats(db: Session = Depends(get_db)):
    """Vue d'ensemble : compteurs par table + utilisateurs."""
    counts = {name: db.scalar(select(func.count()).select_from(t))
              for name, t in _tables().items()}
    users = db.scalars(select(User).order_by(User.created_at)).all()
    return {
        "counts": counts,
        "users": [{"id": u.id, "username": u.username, "is_admin": u.is_admin,
                   "created_at": u.created_at.isoformat(sep=" ", timespec="seconds")}
                  for u in users],
    }
