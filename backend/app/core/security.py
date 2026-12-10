"""HTTP hardening shared by every route: security headers, a request-size cap and a per-client rate limit on the
public intake endpoints (the only routes anyone can reach without a role)."""
import logging
import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

log = logging.getLogger("relay.security")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(self), geolocation=(self)",
    "Cross-Origin-Opener-Policy": "same-origin",
}
# The API serves JSON and audio only, so it may forbid everything else. /docs is left alone (it loads Swagger UI).
API_CSP = "default-src 'none'; media-src 'self'; frame-ancestors 'none'"

MAX_BODY_BYTES = 10 * 1024 * 1024          # voice uploads are the largest legitimate bodies


class RateLimiter:
    """Sliding-window limit per (client, bucket). In memory: enough for one instance; use a shared store behind a
    load balancer. A limit of 0 turns it off."""

    def __init__(self, limit: int, window_s: float = 60.0):
        self.limit = limit
        self.window_s = window_s
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def allow(self, client: str, bucket: str, now: float | None = None) -> tuple[bool, int]:
        """Record one hit; return (allowed, seconds until the oldest hit expires)."""
        if self.limit <= 0:
            return True, 0
        now = time.monotonic() if now is None else now
        q = self._hits[(client, bucket)]
        while q and now - q[0] >= self.window_s:
            q.popleft()
        if len(q) >= self.limit:
            return False, max(1, int(self.window_s - (now - q[0])) + 1)
        q.append(now)
        return True, 0

    def reset(self) -> None:
        self._hits.clear()


def client_ip(request: Request) -> str:
    # Behind Netlify/Render the first X-Forwarded-For entry is the caller.
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class SecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, limiter: RateLimiter, limited_prefixes: tuple[str, ...] = ("/api/intake/",)):
        super().__init__(app)
        self.limiter = limiter
        self.limited_prefixes = limited_prefixes

    async def dispatch(self, request: Request, call_next) -> Response:
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BODY_BYTES:
            return self._secure(JSONResponse({"detail": "request body too large"}, status_code=413), request)
        if request.method == "POST" and request.url.path.startswith(self.limited_prefixes):
            ok, retry = self.limiter.allow(client_ip(request), "intake")
            if not ok:
                log.warning("intake rate limit hit by %s", client_ip(request))
                resp = JSONResponse({"detail": "too many reports from this client, try again shortly"}, status_code=429)
                resp.headers["Retry-After"] = str(retry)
                return self._secure(resp, request)
        return self._secure(await call_next(request), request)

    @staticmethod
    def _secure(resp: Response, request: Request) -> Response:
        for k, v in SECURITY_HEADERS.items():
            resp.headers.setdefault(k, v)
        path = request.url.path
        if not path.startswith(("/docs", "/redoc", "/openapi.json")):
            resp.headers.setdefault("Content-Security-Policy", API_CSP)
        if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return resp
