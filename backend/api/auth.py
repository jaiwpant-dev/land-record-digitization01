"""API-key role-based access control.

Configure with LAND_RECORD_API_KEYS as comma-separated ``key:role`` or
``key:role:actor`` entries, e.g.::

    LAND_RECORD_API_KEYS=viewkey:viewer,offkey:officer:asha,admkey:admin

Roles: viewer (read) < officer (upload/review) < admin (delete).
When no keys are configured the API runs in open demo mode (documented in
the README) so local evaluation works without setup; set keys before any
real deployment. This is an interim control until Supabase Auth is wired.
"""

import os
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

ROLE_LEVELS = {"viewer": 1, "officer": 2, "admin": 3}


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
            return Actor(name="demo", role="admin")  # open demo mode
        actor = keys.get(request.headers.get("x-api-key", ""))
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
