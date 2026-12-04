"""CRUD des projets — persistance serveur du GeoJSON v2 généré par le frontend."""
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Project, User
from ..schemas import ProjectCreate, ProjectMeta
from ..services.project_summary import summarize
from ..services.security import current_user

router = APIRouter(prefix="/api/projects", tags=["projects"])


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
        existing.location = payload.location
        existing.depth = payload.depth
        existing.data = data
        existing.size_bytes = len(data)
        existing.layers, existing.bbox, existing.schema_version = layers, bbox, version
        db.commit()
        db.refresh(existing)
        return existing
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
