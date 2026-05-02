"""Tenancy management API.

Skeleton-level: list/create workspaces, list/create teams, list members.
SCIM and SSO endpoints land in Phase 2.
"""
from __future__ import annotations

import uuid
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from omni.db import get_db
from omni.models.tenant import Workspace, Team, User, OrgMembership, TeamMembership, OrgRole, WorkspaceRole, TeamRole
from omni.tenancy import TenantContext, get_tenant_context
from omni.permissions import check, PermissionDenied, Action
from omni.audit import log


router = APIRouter(prefix="/api/tenancy", tags=["tenancy"])


# ---------- Schemas ----------

class OrgOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    region: str
    default_visibility: str
    sso_required: bool


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    description: str | None = None


class WorkspaceCreate(BaseModel):
    slug: str
    name: str
    description: str | None = None


class TeamOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    slug: str
    name: str


class TeamCreate(BaseModel):
    workspace_id: uuid.UUID
    slug: str
    name: str


class WhoAmI(BaseModel):
    user_id: uuid.UUID
    email: str
    org_id: uuid.UUID
    org_role: str
    workspaces: list[dict]


# ---------- Routes ----------

@router.get("/whoami", response_model=WhoAmI)
def whoami(ctx: TenantContext = Depends(get_tenant_context)):
    return WhoAmI(
        user_id=ctx.user_id,
        email=ctx.user_email,
        org_id=ctx.org_id,
        org_role=ctx.org_role.value,
        workspaces=[
            {
                "workspace_id": str(ws.workspace_id),
                "role": ws.role.value,
                "team_ids": [str(t) for t in ws.team_ids],
            }
            for ws in ctx.workspaces
        ],
    )


@router.get("/workspaces", response_model=List[WorkspaceOut])
def list_workspaces(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    q = db.query(Workspace).filter(Workspace.org_id == ctx.org_id, Workspace.is_archived.is_(False))
    if not ctx.is_org_admin():
        q = q.filter(Workspace.id.in_(list(ctx.all_workspace_ids())))
    return [WorkspaceOut(id=w.id, slug=w.slug, name=w.name, description=w.description) for w in q.all()]


@router.post("/workspaces", response_model=WorkspaceOut, status_code=201)
def create_workspace(
    body: WorkspaceCreate,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    try:
        check(ctx, Action.WS_CREATE)
    except PermissionDenied as e:
        raise HTTPException(403, str(e))
    ws = Workspace(org_id=ctx.org_id, slug=body.slug, name=body.name, description=body.description)
    db.add(ws); db.commit(); db.refresh(ws)
    log(db, ctx, action="workspace.create", resource_type="workspace", resource_id=ws.id,
        details={"slug": body.slug, "name": body.name})
    return WorkspaceOut(id=ws.id, slug=ws.slug, name=ws.name, description=ws.description)


@router.get("/workspaces/{ws_id}/teams", response_model=List[TeamOut])
def list_teams(
    ws_id: uuid.UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    if not (ctx.can_see_workspace(ws_id) or ctx.is_org_admin()):
        raise HTTPException(403, "no access to workspace")
    teams = db.query(Team).filter(Team.workspace_id == ws_id).all()
    return [TeamOut(id=t.id, workspace_id=t.workspace_id, slug=t.slug, name=t.name) for t in teams]


@router.post("/teams", response_model=TeamOut, status_code=201)
def create_team(
    body: TeamCreate,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    try:
        check(ctx, Action.TEAM_CREATE, body.workspace_id)
    except PermissionDenied as e:
        raise HTTPException(403, str(e))
    ws = db.get(Workspace, body.workspace_id)
    if ws is None or ws.org_id != ctx.org_id:
        raise HTTPException(404, "workspace not found")
    t = Team(org_id=ctx.org_id, workspace_id=body.workspace_id, slug=body.slug, name=body.name)
    db.add(t); db.commit(); db.refresh(t)
    log(db, ctx, action="team.create", resource_type="team", resource_id=t.id,
        details={"slug": body.slug, "name": body.name}, workspace_id=body.workspace_id)
    return TeamOut(id=t.id, workspace_id=t.workspace_id, slug=t.slug, name=t.name)
