"""API-key role-based access control.

Configure with LAND_RECORD_API_KEYS as comma-separated ``key:role`` or
``key:role:actor`` entries, e.g.::

    LAND_RECORD_API_KEYS=viewkey:viewer,offkey:officer:asha,admkey:admin

Roles: viewer (read) < officer (upload/review) < admin (delete).
When no keys are configured the API runs in open demo mode (documented in
the README) so local evaluation works without setup; set keys before any
real deployment. Set LAND_RECORD_REQUIRE_AUTH=1 to fail closed instead:
with no keys configured every request is rejected, so a production deploy
that forgets its keys is locked rather than open. This is an interim
control until Supabase Auth is wired.
"""

import hmac
import logging
import os
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

ROLE_LEVELS = {"viewer": 1, "officer": 2, "admin": 3}
logger = logging.getLogger(__name__)
_demo_mode_warned = False


class Actor:
    def __init__(self, name: str, role: str) -> None:
        self.name = name
        self.role = role

    @property
    def level(self) -> int:
        return ROLE_LEVELS.get(self.role, 0)


def _configured_keys() -> dict[str, Actor]:
    raw = os.getenv("LAND_RECORD_API_KEYS", "").strip()
    keys: dict[str, Actor] = {}
    for entry in raw.split(","):
        parts = [part.strip() for part in entry.split(":")]
        if len(parts) >= 2 and parts[0] and parts[1] in ROLE_LEVELS:
            keys[parts[0]] = Actor(name=parts[2] if len(parts) > 2 else parts[1], role=parts[1])
    return keys


def require_role(minimum: str):
    """Dependency factory enforcing a minimum role when keys are configured."""

    async def dependency(request: Request) -> Actor:
        keys = _configured_keys()
        if not keys:
            if os.getenv("LAND_RECORD_REQUIRE_AUTH", "").strip() in {"1", "true", "yes"}:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authentication is required but no API keys are configured",
                )
            global _demo_mode_warned
            if not _demo_mode_warned:
                _demo_mode_warned = True
                logger.warning(
                    "LAND_RECORD_API_KEYS is not set: API is in OPEN DEMO MODE "
                    "with admin access for everyone. Set keys (and "
                    "LAND_RECORD_REQUIRE_AUTH=1) before any real deployment."
                )
            return Actor(name="demo", role="admin")  # open demo mode
        supplied = request.headers.get("x-api-key", "")
        actor = next(
            (candidate for key, candidate in keys.items() if hmac.compare_digest(key, supplied)),
            None,
        )
        if actor is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="A valid X-API-Key header is required",
            )
        if actor.level < ROLE_LEVELS[minimum]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This action requires the {minimum} role",
            )
        return actor

    return dependency


Viewer = Annotated[Actor, Depends(require_role("viewer"))]
Officer = Annotated[Actor, Depends(require_role("officer"))]
Admin = Annotated[Actor, Depends(require_role("admin"))]
