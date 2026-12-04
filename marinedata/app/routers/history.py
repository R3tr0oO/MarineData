"""Historique de recherche persistant (synchronisé avec le frontend)."""
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import SearchHistory, User
from ..services.security import current_user
from ..schemas import HistoryCreate, HistoryOut

router = APIRouter(prefix="/api/history", tags=["history"])

MAX_ENTRIES = 50


@router.get("", response_model=list[HistoryOut])
def list_history(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return db.scalars(
        select(SearchHistory).where(SearchHistory.user_id == user.id)
        .order_by(SearchHistory.created_at.desc()).limit(20)
    ).all()


@router.post("", response_model=HistoryOut, status_code=201)
def add_history(payload: HistoryCreate, db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    entry = SearchHistory(
        user_id=user.id,
        location=payload.location, depth=payload.depth,
        lat=payload.lat, lon=payload.lon,
        bbox=",".join(f"{v:.6f}" for v in payload.bbox) if payload.bbox else "",
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)

    # Rotation : garde les MAX_ENTRIES plus récentes
    ids = db.scalars(
        select(SearchHistory.id).where(SearchHistory.user_id == user.id)
        .order_by(SearchHistory.created_at.desc()).offset(MAX_ENTRIES)
    ).all()
    if ids:
        db.execute(delete(SearchHistory).where(SearchHistory.id.in_(ids)))
        db.commit()
    return entry


@router.delete("", status_code=204)
def clear_history(db: Session = Depends(get_db), user: User = Depends(current_user)):
    db.execute(delete(SearchHistory).where(SearchHistory.user_id == user.id))
    db.commit()
    return JSONResponse(status_code=204, content=None)
