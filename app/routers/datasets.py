"""Bibliothèque de datasets — les fichiers importés dans le frontend sont archivés côté serveur."""
import re
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import ALLOWED_UPLOAD_EXT, MAX_UPLOAD_MB, UPLOAD_DIR
from ..database import get_db
from ..models import Dataset, User
from ..schemas import DatasetOut, IsobathRequest
from ..services.isobaths import compute_isobaths
from ..services.parsers import probe_file
from ..services.quota import check_dataset_upload
from ..services.ratelimit import rate_limit
from ..services.security import current_user

router = APIRouter(prefix="/api/datasets", tags=["datasets"])

VALID_KINDS = {"bathymetry", "currents", "lithology"}


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)[:200] or "file"


@router.get("", response_model=list[DatasetOut])
def list_datasets(kind: str | None = None, db: Session = Depends(get_db),
                  user: User = Depends(current_user)):
    q = select(Dataset).where(Dataset.user_id == user.id).order_by(Dataset.created_at.desc())
    if kind:
        q = q.where(Dataset.kind == kind)
    return db.scalars(q).all()


@router.post("/upload", response_model=DatasetOut, status_code=201,
             dependencies=[Depends(rate_limit("upload", 20, 60))])
async def upload(kind: str, file: UploadFile, db: Session = Depends(get_db),
                 user: User = Depends(current_user)):
    if kind not in VALID_KINDS:
        raise HTTPException(400, f"kind ∈ {sorted(VALID_KINDS)}")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXT:
        raise HTTPException(415, f"Extension refusée — attendu : {sorted(ALLOWED_UPLOAD_EXT)}")
    raw = await file.read()
    if b"\x00" in raw[:4096]:
        raise HTTPException(415, "Fichier binaire refusé (texte ASC/CSV attendu)")
    if len(raw) > MAX_UPLOAD_MB * 1_000_000:
        raise HTTPException(413, f"Fichier > {MAX_UPLOAD_MB} Mo")
    check_dataset_upload(db, user.id, len(raw))     # quota avant écriture disque

    stored = UPLOAD_DIR / f"{int(time.time())}_{_safe_name(file.filename or 'data')}"
    stored.write_bytes(raw)

    try:
        meta = probe_file(file.filename or "", raw.decode("utf-8", errors="replace"))
    except Exception:
        meta = {"rows": 0, "cols": 0, "lat_min": None, "lat_max": None,
                "lon_min": None, "lon_max": None}

    ds = Dataset(user_id=user.id, kind=kind, filename=file.filename or stored.name,
                 stored_path=str(stored), size_bytes=len(raw), **meta)
    db.add(ds)
    db.commit()
    db.refresh(ds)
    return ds


@router.get("/{dataset_id}/download")
def download(dataset_id: int, db: Session = Depends(get_db),
             user: User = Depends(current_user)):
    ds = db.get(Dataset, dataset_id)
    if not ds or ds.user_id != user.id:
        raise HTTPException(404, "Dataset introuvable")
    p = Path(ds.stored_path).resolve()
    # Défense en profondeur : le fichier servi doit rester sous UPLOAD_DIR
    if not p.is_relative_to(UPLOAD_DIR.resolve()) or not p.exists():
        raise HTTPException(404, "Dataset introuvable")
    return FileResponse(p, filename=ds.filename)


@router.delete("/{dataset_id}", status_code=204)
def remove(dataset_id: int, db: Session = Depends(get_db),
           user: User = Depends(current_user)):
    ds = db.get(Dataset, dataset_id)
    if not ds or ds.user_id != user.id:
        raise HTTPException(404, "Dataset introuvable")
    Path(ds.stored_path).unlink(missing_ok=True)
    db.delete(ds)
    db.commit()
    return JSONResponse(status_code=204, content=None)


@router.post("/isobaths")
def isobaths(req: IsobathRequest):
    """Marching squares serveur (numpy) — pour grandes grilles ou clients mobiles."""
    if req.nr * req.nc != len(req.flat):
        raise HTTPException(400, "nr × nc ≠ len(flat)")
    if len(req.la) != req.nr or len(req.lo) != req.nc:
        raise HTTPException(400, "Dimensions la/lo incohérentes")
    if req.nr * req.nc > 4_000_000:
        raise HTTPException(413, "Grille > 4M cellules")
    return compute_isobaths(req.la, req.lo, req.flat, req.nr, req.nc, req.thresholds)
