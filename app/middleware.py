"""Middlewares de sécurité.

- SecurityHeadersMiddleware : CSP et headers défensifs sur toutes les réponses.
- BodySizeLimitMiddleware : rejette les corps trop volumineux (413) avant
  qu'ils ne saturent la mémoire — vérifie Content-Length ET compte les octets
  reçus (un client malveillant peut mentir sur Content-Length ou streamer
  en chunked sans l'annoncer).
"""
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

# Le frontend charge Leaflet et les polices depuis des CDN précis : la CSP
# n'autorise que ces origines. unsafe-inline est requis par le JS/CSS inline
# du monofichier (à supprimer lors du passage à Vite + modules).
CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com; "
    "style-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; "
    "img-src 'self' data: blob: https:; "
    "connect-src 'self'; "
    "worker-src 'self' blob:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, hsts: bool = False):
        super().__init__(app)
        self.hsts = hsts

    async def dispatch(self, request: Request, call_next) -> Response:
        resp = await call_next(request)
        h = resp.headers
        h.setdefault("Content-Security-Policy", CSP)
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "same-origin")
        h.setdefault("Permissions-Policy",
                     "camera=(), microphone=(), geolocation=(self)")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if self.hsts:  # uniquement derrière HTTPS (env MARINEDATA_HSTS=1)
            h.setdefault("Strict-Transport-Security",
                         "max-age=31536000; includeSubDomains")
        return resp


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, max_bytes: int):
        super().__init__(app)
        self.max_bytes = max_bytes

    async def dispatch(self, request: Request, call_next) -> Response:
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > self.max_bytes:
            return JSONResponse({"detail": "Corps de requête trop volumineux"},
                                status_code=413)

        received = 0
        limit = self.max_bytes
        original_receive = request.receive

        async def limited_receive():
            nonlocal received
            message = await original_receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _BodyTooLarge()
            return message

        request._receive = limited_receive
        try:
            return await call_next(request)
        except _BodyTooLarge:
            return JSONResponse({"detail": "Corps de requête trop volumineux"},
                                status_code=413)


class _BodyTooLarge(Exception):
    pass
