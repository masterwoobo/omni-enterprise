"""Structured audit logging.

Writes to the AuditLog table. Best-effort fire-and-forget at the API layer.
Never blocks the calling request — failure to write a row is logged but does
not raise.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

from sqlalchemy.orm import Session

from omni.models.audit import AuditLog
from omni.tenancy.context import TenantContext

log_ = logging.getLogger("omni.audit")


_REDACT_KEYS = {"password", "password_hash", "token", "secret", "api_key"}


def _redact(d: dict) -> dict:
    """Strip sensitive values from details before persisting."""
    out = {}
    for k, v in d.items():
        if k.lower() in _REDACT_KEYS:
            out[k] = "***redacted***"
        elif isinstance(v, dict):
            out[k] = _redact(v)
        else:
            out[k] = v
    return out


def log(
    db: Session,
    ctx: TenantContext,
    *,
    action: str,
    resource_type: str,
    resource_id: Optional[uuid.UUID] = None,
    details: Optional[dict] = None,
    workspace_id: Optional[uuid.UUID] = None,
    result: str = "ok",
    error: Optional[str] = None,
) -> None:
    """Persist an audit row. Never raises; logs internally on failure."""
    row = AuditLog(
        org_id=ctx.org_id,
        workspace_id=workspace_id or ctx.active_workspace_id,
        actor_id=ctx.user_id,
        actor_email=ctx.user_email,
        actor_ip=ctx.ip,
        actor_user_agent=ctx.user_agent,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        result=result,
        details=_redact(details or {}),
        error=error,
    )
    try:
        db.add(row)
        db.commit()
    except Exception as e:  # pragma: no cover
        db.rollback()
        log_.exception("audit log write failed: %s", e)


def log_denied(
    db: Session,
    ctx: TenantContext,
    *,
    action: str,
    resource_type: str,
    resource_id: Optional[uuid.UUID] = None,
    reason: str = "permission denied",
) -> None:
    log(
        db, ctx,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        result="denied",
        error=reason,
    )
