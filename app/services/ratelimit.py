"""Rate limiting — fenêtre glissante en mémoire, par (bucket, IP).

Sans dépendance externe ni Redis : suffisant pour une instance unique.
Pour du multi-instance derrière un load balancer, remplacer le stockage
par Redis (même interface).

Usage :
    @router.post("/login", dependencies=[Depends(rate_limit("login", 5, 60))])
"""
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_lock = threading.Lock()
_MAX_KEYS = 50_000  # garde-fou mémoire contre la pollution par IP spoofées
# Désactivation explicite (suite de tests, développement local) :
#   MARINEDATA_DISABLE_RATE_LIMIT=1
DISABLED = os.getenv("MARINEDATA_DISABLE_RATE_LIMIT", "") == "1"


def client_ip(request: Request) -> str:
    """IP client. Derrière un reverse proxy, lancer uvicorn avec --proxy-headers
    et --forwarded-allow-ips pour que request.client reflète la vraie IP."""
    return request.client.host if request.client else "unknown"


def rate_limit(bucket: str, max_calls: int, window_s: int):
    """Fabrique une dépendance FastAPI : max_calls par fenêtre de window_s secondes."""

    def _dep(request: Request) -> None:
        if DISABLED:
            return
        key = (bucket, client_ip(request))
        now = time.monotonic()
        with _lock:
            if len(_hits) > _MAX_KEYS:
                _hits.clear()
            q = _hits[key]
            while q and q[0] <= now - window_s:
                q.popleft()
            if len(q) >= max_calls:
                retry = int(q[0] + window_s - now) + 1
                raise HTTPException(
                    429, "Trop de requêtes — réessayez plus tard",
                    headers={"Retry-After": str(retry)},
                )
            q.append(now)

    return _dep


def is_limited(bucket: str, ip: str, max_calls: int, window_s: int) -> bool:
    if DISABLED:
        return False
    """Vérifie le quota SANS consommer — pour les buckets où seul l'échec compte."""
    key = (bucket, ip)
    now = time.monotonic()
    with _lock:
        q = _hits[key]
        while q and q[0] <= now - window_s:
            q.popleft()
        return len(q) >= max_calls


def record_failure(bucket: str, ip: str) -> None:
    """Enregistre un échec dans le bucket (à appeler uniquement en cas d'échec)."""
    with _lock:
        if len(_hits) > _MAX_KEYS:
            _hits.clear()
        _hits[(bucket, ip)].append(time.monotonic())
