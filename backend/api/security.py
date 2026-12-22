"""HTTP security middleware: headers and per-IP rate limiting.

Rate limits are in-memory sliding windows, sized for a single-instance
deployment (the demo/default topology). Behind multiple replicas each
instance limits independently; put a real gateway limit in front for
production scale. Configure with:

    LAND_RECORD_RATE_LIMIT_PER_MINUTE=300   # general API traffic
    LAND_RECORD_UPLOAD_RATE_LIMIT_PER_MINUTE=30  # OCR uploads (expensive)

Set either to 0 to disable that bucket.
"""

import os
import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse


def _limit_from_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            # Records contain personal land-ownership data; never cache.
            response.headers.setdefault("Cache-Control", "no-store")
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window per-IP limiter; uploads get a stricter bucket."""

    def __init__(self, app) -> None:
        super().__init__(app)
        self.general_limit = _limit_from_env("LAND_RECORD_RATE_LIMIT_PER_MINUTE", 300)
        self.upload_limit = _limit_from_env(
            "LAND_RECORD_UPLOAD_RATE_LIMIT_PER_MINUTE", 30
        )
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next):
        is_upload = request.method == "POST" and request.url.path.endswith(
            "/records/process"
        )
        limit = self.upload_limit if is_upload else self.general_limit
        if limit > 0 and request.url.path.startswith("/api/"):
            client = request.client.host if request.client else "unknown"
            bucket = f"{'upload' if is_upload else 'general'}:{client}"
            now = time.monotonic()
            hits = self._hits[bucket]
            while hits and hits[0] <= now - 60:
                hits.popleft()
            if len(hits) >= limit:
                return JSONResponse(
                    {"detail": "Rate limit exceeded; try again in a minute"},
                    status_code=429,
                    headers={"Retry-After": "60"},
                )
            hits.append(now)
        return await call_next(request)
