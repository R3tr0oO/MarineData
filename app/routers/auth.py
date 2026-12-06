"""Authentification — inscription, connexion (token Bearer), déconnexion.

Anti-brute-force : 5 ÉCHECS de connexion et 5 échecs d'inscription par minute
et par IP. Les opérations réussies ne consomment jamais le quota.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..services.ratelimit import client_ip, is_limited, record_failure
from ..services.security import (
    bearer,
    create_session,
    current_user,
    hash_password,
    revoke_session,
    verify_password,
)

log = logging.getLogger("marinedata.auth")

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=60, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=8, max_length=200)


class TokenOut(BaseModel):
    token: str
    username: str


@router.post("/register", response_model=TokenOut, status_code=201)
def register(creds: Credentials, request: Request, db: Session = Depends(get_db)):
    # Anti-abus : 5 ÉCHECS par minute et par IP. Une inscription réussie ne
    # consomme pas le quota — un nom déjà pris ne doit pas verrouiller la suite.
    ip = client_ip(request)
    if is_limited("register-fail", ip, 5, 60):
        raise HTTPException(429, "Trop de tentatives — réessayez dans une minute",
                            headers={"Retry-After": "60"})
    if db.scalar(select(User).where(User.username == creds.username)):
        record_failure("register-fail", ip)
        raise HTTPException(409, "Nom d'utilisateur déjà pris")
    # Le tout premier compte créé devient administrateur
    first = db.scalar(select(User.id)) is None
    user = User(username=creds.username, password_hash=hash_password(creds.password),
                is_admin=first)
    db.add(user)
    db.commit()
    db.refresh(user)
    return TokenOut(token=create_session(db, user), username=user.username)


@router.post("/login", response_model=TokenOut)
def login(creds: Credentials, request: Request, db: Session = Depends(get_db)):
    # Anti-brute-force : 5 ÉCHECS par minute et par IP. Les connexions
    # réussies ne consomment pas le quota — se connecter/déconnecter
    # normalement ne doit jamais bloquer un utilisateur légitime.
    ip = client_ip(request)
    if is_limited("login-fail", ip, 5, 60):
        raise HTTPException(429, "Trop de tentatives échouées — réessayez dans une minute",
                            headers={"Retry-After": "60"})
    user = db.scalar(select(User).where(User.username == creds.username))
    # verify_password s'exécute même si l'utilisateur n'existe pas (hash factice) :
    # temps de réponse constant, pas d'énumération de comptes par timing.
    ok = verify_password(creds.password,
                         user.password_hash if user else _DUMMY_HASH)
    if not user or not ok:
        record_failure("login-fail", ip)
        log.warning("Échec de connexion pour %r depuis %s", creds.username, ip)
        raise HTTPException(401, "Identifiants invalides")
    return TokenOut(token=create_session(db, user), username=user.username)


_DUMMY_HASH = hash_password("dummy-password-for-timing")


@router.post("/logout", status_code=204)
def logout(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
           db: Session = Depends(get_db)):
    if creds:
        revoke_session(db, creds.credentials)


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "username": user.username, "is_admin": user.is_admin,
            "created_at": user.created_at.isoformat()}


@router.get("/quota")
def my_quota(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Consommation et limites du compte courant."""
    from ..services.quota import usage
    return usage(db, user.id)
