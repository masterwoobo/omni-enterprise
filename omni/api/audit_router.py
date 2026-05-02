"""Audit log read API.

Org admins only. Filterable by user, resource, time window, action.
Phase 2 adds CSV export, retention controls, evidence packaging.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from omni.db import get_db
from omni.models.audit import AuditLog
from omni.tenancy import TenantContext, get_tenant_context
from omni.permissions import check, PermissionDenied, Action


router = APIRouter(prefix="/api/audit", tags=["audit"])


class AuditOut(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    workspace_id: Optional[uuid.UUID]
    actor_id: Optional[uuid.UUID]
    actor_email: Optional[str]
    action: str
    resource_type: str
    resource_id: Optional[uuid.UUID]
    result: str
    details: dict
    created_at: datetime


@router.get("", response_model=List[AuditOut])
def list_audit(
    actor: Optional[uuid.UUID] = None,
    action: Optional[str] = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[uuid.UUID] = None,
    days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=100, le=1000),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    try:
        check(ctx, Action.AUDIT_VIEW)
    except PermissionDenied as e:
        raise HTTPException(403, str(e))

    since = datetime.utcnow() - timedelta(days=days)
    q = db.query(AuditLog).filter(AuditLog.org_id == ctx.org_id, AuditLog.created_at >= since)
    if actor:
        q = q.filter(AuditLog.actor_id == actor)
    if action:
        q = q.filter(AuditLog.action == action)
    if resource_type:
        q = q.filter(AuditLog.resource_type == resource_type)
    if resource_id:
        q = q.filter(AuditLog.resource_id == resource_id)

    rows = q.order_by(AuditLog.created_at.desc()).offset(offset).limit(limit).all()
    return [
        AuditOut(
            id=r.id, org_id=r.org_id, workspace_id=r.workspace_id,
            actor_id=r.actor_id, actor_email=r.actor_email,
            action=r.action, resource_type=r.resource_type, resource_id=r.resource_id,
            result=r.result, details=r.details, created_at=r.created_at,
        )
        for r in rows
    ]
