"""CRUD des projets — persistance serveur du GeoJSON v2 généré par le frontend."""
import json
from datetime import UTC

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Project, User
from ..schemas import ProjectCreate, ProjectMeta
from ..services.project_summary import summarize
from ..services.quota import check_project_save
from ..services.security import current_user

router = APIRouter(prefix="/api/projects", tags=["projects"])

# Routeur public : lecture seule d'un projet partagé, sans authentification
public_router = APIRouter(prefix="/api/shared", tags=["projects"])


@router.get("", response_model=list[ProjectMeta])
def list_projects(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return db.scalars(
        select(Project).where(Project.user_id == user.id)
        .order_by(Project.updated_at.desc())
    ).all()


@router.post("", response_model=ProjectMeta, status_code=201)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    data = json.dumps(payload.data, separators=(",", ":"))
    layers, bbox, version = summarize(payload.data)
    # Même nom → on écrase (comportement "sauvegarder")
    existing = db.scalar(select(Project).where(Project.user_id == user.id,
                                               Project.name == payload.name))
    if existing:
        check_project_save(db, user.id, len(data), replacing_bytes=existing.size_bytes)
        existing.location = payload.location
        existing.depth = payload.depth
        existing.data = data
        existing.size_bytes = len(data)
        existing.layers, existing.bbox, existing.schema_version = layers, bbox, version
        db.commit()
        db.refresh(existing)
        return existing
    check_project_save(db, user.id, len(data))
    proj = Project(user_id=user.id, name=payload.name, location=payload.location,
                   depth=payload.depth, data=data, size_bytes=len(data),
                   layers=layers, bbox=bbox, schema_version=version)
    db.add(proj)
    db.commit()
    db.refresh(proj)
    return proj


@router.get("/{project_id}")
def get_project(project_id: int, db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    proj = db.get(Project, project_id)
    if not proj or proj.user_id != user.id:
        raise HTTPException(404, "Projet introuvable")
    return Response(content=proj.data, media_type="application/json")


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: int, db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    proj = db.get(Project, project_id)
    if not proj or proj.user_id != user.id:
        raise HTTPException(404, "Projet introuvable")
    db.delete(proj)
    db.commit()
    return JSONResponse(status_code=204, content=None)


@router.post("/{project_id}/share")
def share_project(project_id: int, db: Session = Depends(get_db),
                  user: User = Depends(current_user)):
    """Crée (ou renvoie) un lien de consultation en lecture seule."""
    import secrets
    from datetime import datetime

    proj = db.scalar(select(Project).where(Project.id == project_id,
                                           Project.user_id == user.id))
    if not proj:
        raise HTTPException(404, "Projet introuvable")
    if not proj.share_token:
        proj.share_token = secrets.token_urlsafe(24)
        proj.shared_at = datetime.now(UTC)
        db.commit()
    return {"token": proj.share_token, "url": f"/s/{proj.share_token}",
            "name": proj.name}


@router.delete("/{project_id}/share", status_code=204)
def unshare_project(project_id: int, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    """Révoque le lien : il cesse immédiatement de fonctionner."""
    proj = db.scalar(select(Project).where(Project.id == project_id,
                                           Project.user_id == user.id))
    if not proj:
        raise HTTPException(404, "Projet introuvable")
    proj.share_token = None
    proj.shared_at = None
    db.commit()


@public_router.get("/{token}")
def read_shared(token: str, db: Session = Depends(get_db)):
    """Lecture publique d'un projet partagé (aucune donnée de compte exposée)."""
    if not (16 <= len(token) <= 64):
        raise HTTPException(404, "Lien invalide")
    proj = db.scalar(select(Project).where(Project.share_token == token))
    if not proj:
        raise HTTPException(404, "Lien invalide ou révoqué")
    return JSONResponse({
        "name": proj.name, "location": proj.location, "depth": proj.depth,
        "layers": proj.layers, "bbox": proj.bbox,
        "updated_at": proj.updated_at.isoformat() if proj.updated_at else None,
        "data": json.loads(proj.data),
    })
