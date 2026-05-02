"""FastAPI dependency that builds a TenantContext from a request.

Resolution sequence:
1. Validate Authorization: Bearer <jwt> header.
2. Decode JWT → user_id.
3. Load user + org membership.
4. Load all workspace + team memberships in that org.
5. Construct TenantContext.
6. (Optional) If request includes X-Workspace-Id, pin active_workspace_id
   AFTER verifying the user has access to it.

Any failure throws 401 / 403 — never silently downgrades scope.
"""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session
from jose import jwt, JWTError

from omni.config import settings
from omni.db import get_db
from omni.models.tenant import (
    User,
    OrgMembership,
    TeamMembership,
)
from omni.tenancy.context import TenantContext, WorkspaceScope


def _decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except JWTError as e:
        raise HTTPException(status_code=401, detail=f"invalid token: {e}")


def _load_workspaces(db: Session, user_id: uuid.UUID, org_id: uuid.UUID) -> list[WorkspaceScope]:
    rows: list[TeamMembership] = (
        db.query(TeamMembership)
        .filter(
            TeamMembership.user_id == user_id,
            TeamMembership.org_id == org_id,
        )
        .all()
    )

    by_ws: dict[uuid.UUID, WorkspaceScope] = {}
    for r in rows:
        ws = by_ws.get(r.workspace_id)
        if ws is None:
            ws = WorkspaceScope(workspace_id=r.workspace_id, role=r.ws_role)
            by_ws[r.workspace_id] = ws
        else:
            # Promote workspace role if a higher one is found
            if r.ws_role.value == "admin":
                ws.role = r.ws_role
        ws.team_ids.add(r.team_id)
        ws.team_roles[r.team_id] = r.role

    return list(by_ws.values())


def get_tenant_context(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_workspace_id: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> TenantContext:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")

    payload = _decode_token(authorization.removeprefix("Bearer ").strip())
    try:
        user_id = uuid.UUID(payload["sub"])
        org_id = uuid.UUID(payload["org"])
    except (KeyError, ValueError):
        raise HTTPException(status_code=401, detail="malformed token claims")

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="user not found or inactive")

    if user.primary_org_id != org_id:
        raise HTTPException(status_code=403, detail="org mismatch")

    membership = (
        db.query(OrgMembership)
        .filter(OrgMembership.user_id == user_id, OrgMembership.org_id == org_id)
        .one_or_none()
    )
    if membership is None:
        raise HTTPException(status_code=403, detail="not a member of this org")

    workspaces = _load_workspaces(db, user_id, org_id)

    ctx = TenantContext(
        user_id=user_id,
        user_email=user.email,
        org_id=org_id,
        org_role=membership.role,
        workspaces=workspaces,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )

    if x_workspace_id:
        try:
            ws_id = uuid.UUID(x_workspace_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="invalid X-Workspace-Id")
        if not ctx.can_see_workspace(ws_id) and not ctx.is_org_admin():
            raise HTTPException(status_code=403, detail="no access to workspace")
        ctx.active_workspace_id = ws_id

    return ctx
