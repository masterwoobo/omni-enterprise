"""Budget tracker — enforces Org-level monthly LLM cost cap.

Two implementations:

  - InMemoryBudget   — process-local. Tests + single-instance dev.
  - RedisBudget      — Phase 2; backed by Redis INCRBY + EXPIRE on month rollover.
                       Required for multi-instance prod.

Both implement `BudgetTracker`. Caps stored in `org.monthly_llm_budget_usd`
(NULL = unlimited). Charges are denominated in float USD; underlying ledger
uses integer micro-cents to avoid rounding drift.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Optional, Protocol, Dict

from omni.llm.base import BudgetExceeded


def _current_month_key(now: Optional[float] = None) -> str:
    t = datetime.fromtimestamp(now or time.time(), tz=timezone.utc)
    return t.strftime("%Y-%m")


class BudgetTracker(Protocol):
    """Contract for budget enforcement."""

    def cap_for(self, org_id) -> Optional[float]:
        """USD cap. None = unlimited."""
        ...

    def used(self, org_id) -> float:
        """USD spent in current month."""
        ...

    def check(self, org_id) -> None:
        """Raise BudgetExceeded if used >= cap. No-op if unlimited."""
        ...

    def charge(self, org_id, usd: float) -> None:
        """Atomically add usd to current month's tally."""
        ...


# ──────────────────────────────────────────────────────────────────────── #
# In-memory implementation
# ──────────────────────────────────────────────────────────────────────── #

class InMemoryBudget:
    """Process-local budget tracker. Tests + single-instance dev only.

    Caps configured at construction time. Used buckets keyed by (org_id, month_str)
    so month rollover is automatic and historical months remain queryable.

    Thread-safe.
    """
    name = "InMemoryBudget"

    def __init__(self, caps: Optional[Dict[str, float]] = None):
        self._caps: Dict[str, Optional[float]] = {str(k): v for k, v in (caps or {}).items()}
        # (org_id_str, month_str) -> micro-cents (int) so addition is exact
        self._used_uc: Dict[tuple, int] = {}
        self._lock = threading.Lock()
        self._now_fn = time.time  # injectable for tests

    # ----- configuration ------------------------------------------------- #
    def set_cap(self, org_id, usd: Optional[float]) -> None:
        with self._lock:
            self._caps[str(org_id)] = usd

    def cap_for(self, org_id) -> Optional[float]:
        return self._caps.get(str(org_id))

    # ----- accounting ---------------------------------------------------- #
    def _key(self, org_id) -> tuple:
        return (str(org_id), _current_month_key(self._now_fn()))

    def used(self, org_id) -> float:
        with self._lock:
            return self._used_uc.get(self._key(org_id), 0) / 1_000_000.0

    def check(self, org_id) -> None:
        cap = self.cap_for(org_id)
        if cap is None:
            return
        used = self.used(org_id)
        if used >= cap:
            raise BudgetExceeded(org_id, used, cap)

    def charge(self, org_id, usd: float) -> None:
        if usd <= 0:
            return
        delta = int(round(usd * 1_000_000))
        with self._lock:
            self._used_uc[self._key(org_id)] = self._used_uc.get(self._key(org_id), 0) + delta

    # ----- test helpers -------------------------------------------------- #
    def reset(self) -> None:
        with self._lock:
            self._used_uc.clear()

    def set_now(self, ts: float) -> None:
        """Test hook to simulate month rollover."""
        self._now_fn = lambda: ts


# ──────────────────────────────────────────────────────────────────────── #
# Redis-backed implementation (Phase 2 stub)
# ──────────────────────────────────────────────────────────────────────── #

class RedisBudget:
    """Production Redis-backed budget tracker.

    Phase 2 implementation — left as stub here. Behaviour mirrors InMemoryBudget
    but uses INCRBYFLOAT keyed by `omni:budget:{org_id}:{YYYY-MM}` with a
    trailing EXPIRE on the next month's first day.
    """

    name = "RedisBudget"

    def __init__(self, *args, **kwargs):
        raise NotImplementedError("RedisBudget lands in Phase 2 M4")
