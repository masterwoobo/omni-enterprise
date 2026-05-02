"""Common API dependencies."""
from __future__ import annotations

import uuid
from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from omni.db import get_db
from omni.tenancy.middleware import get_tenant_context
from omni.tenancy.context import TenantContext
from omni.permissions import check, PermissionDenied, Action, can_view_file, visible_files_filter
from omni.models.file import File


def require_workspace(ctx: TenantContext = Depends(get_tenant_context)) -> TenantContext:
    if ctx.active_workspace_id is None:
        raise HTTPException(status_code=400, detail="X-Workspace-Id header required")
    return ctx


def get_file_or_404(
    file_id: uuid.UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> File:
    """Load a file scoped by visibility rules. 404 if not visible."""
    f = (
        db.query(File)
        .filter(File.id == file_id)
        .filter(visible_files_filter(ctx))
        .one_or_none()
    )
    if f is None:
        raise HTTPException(status_code=404, detail="file not found")
    return f


def enforce(action: Action, resource=None):
    """Decorator-like helper used in route bodies."""
    def _enforce(ctx: TenantContext, res=None):
        try:
            check(ctx, action, res if res is not None else resource)
        except PermissionDenied as e:
            raise HTTPException(status_code=403, detail=str(e))
    return _enforce
