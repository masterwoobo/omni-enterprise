"""Cost log — every LLM call is recorded for cost reporting + audit.

Phase 1 ships an in-memory log so tests can assert on entries. Phase 2 swaps
to Postgres `llm_calls` table for durability + customer dashboards.
"""
from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional, Protocol

from omni.llm.base import LLMUsage


@dataclass(frozen=True)
class CostEntry:
    id: uuid.UUID
    org_id: uuid.UUID
    workspace_id: Optional[uuid.UUID]
    user_id: uuid.UUID
    provider: str
    model: str
    purpose: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    created_at: datetime


class CostLog(Protocol):
    def record(
        self,
        *,
        org_id: uuid.UUID,
        workspace_id: Optional[uuid.UUID],
        user_id: uuid.UUID,
        provider: str,
        model: str,
        purpose: str,
        usage: LLMUsage,
    ) -> CostEntry: ...

    def total_for(self, org_id: uuid.UUID, *, since: Optional[datetime] = None) -> float: ...

    def entries(
        self,
        *,
        org_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
        purpose: Optional[str] = None,
        limit: int = 100,
    ) -> List[CostEntry]: ...


class InMemoryCostLog:
    """Test-only cost log."""

    name = "InMemoryCostLog"

    def __init__(self):
        self._rows: List[CostEntry] = []
        self._lock = threading.Lock()

    def record(self, **kwargs) -> CostEntry:
        usage: LLMUsage = kwargs.pop("usage")
        entry = CostEntry(
            id=uuid.uuid4(),
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=usage.total_cost_usd,
            created_at=datetime.now(timezone.utc),
            **kwargs,
        )
        with self._lock:
            self._rows.append(entry)
        return entry

    def total_for(self, org_id: uuid.UUID, *, since: Optional[datetime] = None) -> float:
        with self._lock:
            return sum(
                r.cost_usd for r in self._rows
                if r.org_id == org_id and (since is None or r.created_at >= since)
            )

    def entries(
        self,
        *,
        org_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
        purpose: Optional[str] = None,
        limit: int = 100,
    ) -> List[CostEntry]:
        with self._lock:
            out = list(self._rows)
        if org_id:
            out = [r for r in out if r.org_id == org_id]
        if user_id:
            out = [r for r in out if r.user_id == user_id]
        if purpose:
            out = [r for r in out if r.purpose == purpose]
        out.sort(key=lambda r: r.created_at, reverse=True)
        return out[:limit]

    def reset(self) -> None:
        with self._lock:
            self._rows.clear()
