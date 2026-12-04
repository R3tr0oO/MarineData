"""Sécurité — hachage de mots de passe (PBKDF2, stdlib) et sessions par token Bearer.

Choix de conception :
- PBKDF2-HMAC-SHA256 à 200 000 itérations, salt aléatoire par utilisateur
  (aucune dépendance externe ; remplaçable par argon2 si besoin).
- Le token API est un secret aléatoire de 32 octets remis une seule fois au client ;
  la base ne stocke que son SHA-256 : une fuite de la base ne compromet aucune session.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AuthSession, User

PBKDF2_ITERATIONS = 200_000
TOKEN_TTL_DAYS = 30

bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt),
                             PBKDF2_ITERATIONS)
    return f"pbkdf2${PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt, expected = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt),
                                 int(iters))
        return hmac.compare_digest(dk.hex(), expected)
    except (ValueError, TypeError):
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(
        token_hash=_hash_token(token), user_id=user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=TOKEN_TTL_DAYS),
    ))
    db.commit()
    return token


def revoke_session(db: Session, token: str) -> None:
    row = db.get(AuthSession, _hash_token(token))
    if row:
        db.delete(row)
        db.commit()


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                 db: Session = Depends(get_db)) -> User:
    """Dépendance FastAPI : résout le Bearer token en utilisateur, sinon 401."""
    if not creds:
        raise HTTPException(401, "Authentification requise",
                            headers={"WWW-Authenticate": "Bearer"})
    sess = db.get(AuthSession, _hash_token(creds.credentials))
    if not sess:
        raise HTTPException(401, "Token invalide")
    expires = sess.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        db.delete(sess)
        db.commit()
        raise HTTPException(401, "Session expirée")
    user = db.get(User, sess.user_id)
    if not user:
        raise HTTPException(401, "Utilisateur supprimé")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    """Dépendance : réservé aux administrateurs (403 sinon)."""
    if not user.is_admin:
        raise HTTPException(403, "Réservé aux administrateurs")
    return user
