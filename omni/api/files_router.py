"""File API.

Skeleton implements:
  - GET  /api/files                 — list files visible to me
  - POST /api/files                 — register a file (storage_uri provided by caller; real upload in Phase 2)
  - GET  /api/files/{id}            — file metadata
  - PATCH /api/files/{id}/visibility — change visibility (with permission check)
  - POST /api/files/{id}/acl        — grant ACL to a user
  - DELETE /api/files/{id}          — soft-delete

In Phase 2 this module gains: upload, download, re-ingest, search.
"""
from __future__ import annotations

import uuid
from typing import List, Optional
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from omni.db import get_db
from omni.models.file import File, FileACL, Visibility
from omni.tenancy import TenantContext, get_tenant_context
from omni.permissions import (
    check,
    PermissionDenied,
    Action,
    visible_files_filter,
    can_view_file,
)
from omni.audit import log, log_denied
from omni.api.deps import get_file_or_404


router = APIRouter(prefix="/api/files", tags=["files"])


# ---------- Schemas ----------

class FileOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    team_id: Optional[uuid.UUID]
    owner_id: uuid.UUID
    visibility: str
    filename: str
    mime: str
    size_bytes: int
    sha256: str
    title: Optional[str]
    summary: Optional[str]
    created_at: datetime
    updated_at: datetime


class FileCreate(BaseModel):
    workspace_id: uuid.UUID
    team_id: Optional[uuid.UUID] = None
    visibility: str = "private"
    filename: str
    mime: str = "application/octet-stream"
    size_bytes: int = 0
    sha256: str
    storage_uri: str


class VisibilityUpdate(BaseModel):
    visibility: str


class ACLGrant(BaseModel):
    user_id: uuid.UUID
    permission: str = "view"


# ---------- Routes ----------

@router.get("", response_model=List[FileOut])
def list_files(
    workspace_id: Optional[uuid.UUID] = Query(default=None),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    q = db.query(File).filter(visible_files_filter(ctx, workspace_id))
    q = q.order_by(File.created_at.desc()).offset(offset).limit(limit)
    rows = q.all()
    return [_to_out(f) for f in rows]


@router.post("", response_model=FileOut, status_code=201)
def register_file(
    body: FileCreate,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    try:
        check(ctx, Action.FILE_UPLOAD, body.workspace_id)
    except PermissionDenied as e:
        log_denied(db, ctx, action="file.upload", resource_type="file", reason=str(e))
        raise HTTPException(403, str(e))

    try:
        vis = Visibility(body.visibility)
    except ValueError:
        raise HTTPException(400, "invalid visibility")

    if vis == Visibility.WS and not (ctx.is_org_admin() or ctx.is_ws_admin(body.workspace_id)):
        raise HTTPException(403, "ws-wide visibility requires workspace admin")

    if vis == Visibility.TEAM and body.team_id is None:
        raise HTTPException(400, "team_id required for team visibility")

    if body.team_id is not None and body.team_id not in ctx.all_team_ids() and not ctx.is_org_admin():
        raise HTTPException(403, "not a member of given team")

    f = File(
        org_id=ctx.org_id,
        workspace_id=body.workspace_id,
        team_id=body.team_id,
        owner_id=ctx.user_id,
        visibility=vis,
        filename=body.filename,
        mime=body.mime,
        size_bytes=body.size_bytes,
        sha256=body.sha256,
        storage_uri=body.storage_uri,
    )
    db.add(f); db.commit(); db.refresh(f)

    log(db, ctx, action="file.upload", resource_type="file", resource_id=f.id,
        details={"filename": body.filename, "size": body.size_bytes, "visibility": vis.value},
        workspace_id=body.workspace_id)

    return _to_out(f)


@router.get("/{file_id}", response_model=FileOut)
def get_file(f: File = Depends(get_file_or_404)):
    return _to_out(f)


@router.patch("/{file_id}/visibility", response_model=FileOut)
def set_visibility(
    body: VisibilityUpdate,
    f: File = Depends(get_file_or_404),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    try:
        target = Visibility(body.visibility)
    except ValueError:
        raise HTTPException(400, "invalid visibility")

    action = Action.FILE_SET_VISIBILITY_WS if target == Visibility.WS else Action.FILE_SET_VISIBILITY
    try:
        check(ctx, action, f)
    except PermissionDenied as e:
        log_denied(db, ctx, action=action.value, resource_type="file", resource_id=f.id, reason=str(e))
        raise HTTPException(403, str(e))

    old = f.visibility.value
    f.visibility = target
    db.commit(); db.refresh(f)
    log(db, ctx, action="file.set_visibility", resource_type="file", resource_id=f.id,
        details={"from": old, "to": target.value}, workspace_id=f.workspace_id)
    return _to_out(f)


@router.post("/{file_id}/acl", status_code=201)
def grant_acl(
    body: ACLGrant,
    f: File = Depends(get_file_or_404),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    try:
        check(ctx, Action.FILE_GRANT_ACL, f)
    except PermissionDenied as e:
        log_denied(db, ctx, action=Action.FILE_GRANT_ACL.value, resource_type="file",
                   resource_id=f.id, reason=str(e))
        raise HTTPException(403, str(e))
    if body.permission not in ("view", "comment", "edit"):
        raise HTTPException(400, "invalid permission")

    acl = FileACL(
        file_id=f.id,
        user_id=body.user_id,
        permission=body.permission,
        granted_by=ctx.user_id,
    )
    db.add(acl); db.commit()
    log(db, ctx, action="file.grant_acl", resource_type="file", resource_id=f.id,
        details={"target_user": str(body.user_id), "permission": body.permission},
        workspace_id=f.workspace_id)
    return {"ok": True, "acl_id": acl.id}


@router.delete("/{file_id}", status_code=204)
def delete_file(
    f: File = Depends(get_file_or_404),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    try:
        check(ctx, Action.FILE_DELETE, f)
    except PermissionDenied as e:
        log_denied(db, ctx, action=Action.FILE_DELETE.value, resource_type="file",
                   resource_id=f.id, reason=str(e))
        raise HTTPException(403, str(e))

    f.deleted_at = datetime.utcnow()
    db.commit()
    log(db, ctx, action="file.delete", resource_type="file", resource_id=f.id,
        details={"filename": f.filename}, workspace_id=f.workspace_id)


# ---------- helpers ----------

def _to_out(f: File) -> FileOut:
    return FileOut(
        id=f.id,
        workspace_id=f.workspace_id,
        team_id=f.team_id,
        owner_id=f.owner_id,
        visibility=f.visibility.value,
        filename=f.filename,
        mime=f.mime,
        size_bytes=f.size_bytes,
        sha256=f.sha256,
        title=f.title,
        summary=f.summary,
        created_at=f.created_at,
        updated_at=f.updated_at,
    )
