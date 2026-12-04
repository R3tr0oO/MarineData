"""Cache des réponses proxy, stocké en base (survit aux redémarrages)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from ..models import ProxyCache


def cache_get(db: Session, key: str) -> tuple[bytes, str] | None:
    row = db.get(ProxyCache, key)
    if not row:
        return None
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        db.delete(row)
        db.commit()
        return None
    return row.body, row.content_type


def cache_set(db: Session, key: str, body: bytes, content_type: str, ttl: int) -> None:
    row = db.get(ProxyCache, key)
    expires = datetime.now(timezone.utc) + timedelta(seconds=ttl)
    if row:
        row.body, row.content_type, row.expires_at = body, content_type, expires
    else:
        db.add(ProxyCache(key=key, body=body, content_type=content_type, expires_at=expires))
    db.commit()
