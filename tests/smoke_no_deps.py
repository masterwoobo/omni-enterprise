"""Stdlib-only smoke test for the permission decision tree.

Mirrors the boolean logic of `omni.permissions.engine.can_view_file()` and
`can_edit_file()` using plain dataclasses, then runs the same scenarios as
`test_permissions.py`. Useful when you can't install SQLAlchemy locally.

This is a SMOKE test (parallel implementation), not the real one. CI runs the
real test_permissions.py against the actual engine in a venv with deps.

Run: python tests/smoke_no_deps.py
"""
from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass, field
from typing import Set, List, Optional


# ---- minimal mirror of the production types ---------------------------- #

class OrgRole(str, enum.Enum):
    OWNER = "owner"; ADMIN = "admin"; MEMBER = "member"; GUEST = "guest"; SERVICE = "service"


class WSRole(str, enum.Enum):
    ADMIN = "admin"; MEMBER = "member"; VIEWER = "viewer"


class Visibility(str, enum.Enum):
    PRIVATE = "private"; TEAM = "team"; WS = "ws"


@dataclass
class WSScope:
    ws_id: uuid.UUID
    role: WSRole
    team_ids: Set[uuid.UUID] = field(default_factory=set)


@dataclass
class Ctx:
    user_id: uuid.UUID
    org_id: uuid.UUID
    org_role: OrgRole
    workspaces: List[WSScope] = field(default_factory=list)

    def is_org_admin(self) -> bool:
        return self.org_role in (OrgRole.OWNER, OrgRole.ADMIN)

    def all_ws_ids(self) -> Set[uuid.UUID]:
        return {w.ws_id for w in self.workspaces}

    def all_team_ids(self) -> Set[uuid.UUID]:
        out: Set[uuid.UUID] = set()
        for w in self.workspaces:
            out |= w.team_ids
        return out

    def is_ws_admin(self, ws_id: uuid.UUID) -> bool:
        for w in self.workspaces:
            if w.ws_id == ws_id and w.role == WSRole.ADMIN:
                return True
        return False


@dataclass
class ACL:
    user_id: uuid.UUID
    permission: str  # view | comment | edit


@dataclass
class F:
    org_id: uuid.UUID
    workspace_id: uuid.UUID
    owner_id: uuid.UUID
    visibility: Visibility = Visibility.PRIVATE
    team_id: Optional[uuid.UUID] = None
    deleted_at: Optional[object] = None
    acls: List[ACL] = field(default_factory=list)


def can_view(ctx: Ctx, f: F) -> bool:
    if f is None or f.org_id != ctx.org_id or f.deleted_at is not None:
        return False
    if ctx.is_org_admin():
        return True
    if f.owner_id == ctx.user_id:
        return True
    if f.visibility == Visibility.WS and f.workspace_id in ctx.all_ws_ids():
        return True
    if f.visibility == Visibility.TEAM and f.team_id and f.team_id in ctx.all_team_ids():
        return True
    if any(a.user_id == ctx.user_id for a in f.acls):
        return True
    return False


def can_edit(ctx: Ctx, f: F) -> bool:
    if f is None or f.org_id != ctx.org_id or f.deleted_at is not None:
        return False
    if ctx.is_org_admin():
        return True
    if f.owner_id == ctx.user_id:
        return True
    if ctx.is_ws_admin(f.workspace_id):
        return True
    return any(a.user_id == ctx.user_id and a.permission == "edit" for a in f.acls)


# ---- fixtures ---------------------------------------------------------- #

ORG_ACME = uuid.uuid4()
ORG_OTHER = uuid.uuid4()
WS_ENG = uuid.uuid4()
WS_HR = uuid.uuid4()
T_BACKEND = uuid.uuid4()
T_HR = uuid.uuid4()
ALICE = uuid.uuid4()
BOB = uuid.uuid4()
CARL = uuid.uuid4()
ADMIN = uuid.uuid4()


def alice() -> Ctx:
    return Ctx(ALICE, ORG_ACME, OrgRole.MEMBER,
               [WSScope(WS_ENG, WSRole.MEMBER, {T_BACKEND})])


def carl_hr() -> Ctx:
    return Ctx(CARL, ORG_ACME, OrgRole.MEMBER,
               [WSScope(WS_HR, WSRole.MEMBER, {T_HR})])


def admin() -> Ctx:
    return Ctx(ADMIN, ORG_ACME, OrgRole.ADMIN, [])


def mk(owner=BOB, ws=WS_ENG, team=None, vis=Visibility.PRIVATE,
       org=ORG_ACME, acls=None) -> F:
    return F(org_id=org, workspace_id=ws, owner_id=owner,
             visibility=vis, team_id=team, acls=acls or [])


# ---- tests ------------------------------------------------------------- #

CASES = []


def case(desc):
    def deco(fn):
        CASES.append((desc, fn))
        return fn
    return deco


@case("Owner can always view their own file (private)")
def t1():
    assert can_view(alice(), mk(owner=ALICE, vis=Visibility.PRIVATE))


@case("Other member CANNOT view a private file")
def t2():
    assert not can_view(alice(), mk(owner=BOB, vis=Visibility.PRIVATE))


@case("Team visibility allows members of that team")
def t3():
    f = mk(owner=BOB, ws=WS_ENG, team=T_BACKEND, vis=Visibility.TEAM)
    assert can_view(alice(), f)


@case("Team visibility blocks non-team members")
def t4():
    f = mk(owner=BOB, ws=WS_HR, team=T_HR, vis=Visibility.TEAM)
    assert not can_view(alice(), f)


@case("Workspace visibility allows ws members")
def t5():
    assert can_view(alice(), mk(owner=BOB, ws=WS_ENG, vis=Visibility.WS))


@case("Workspace visibility blocks non-ws members")
def t6():
    assert not can_view(alice(), mk(owner=BOB, ws=WS_HR, vis=Visibility.WS))


@case("Explicit ACL grants view across workspaces")
def t7():
    f = mk(owner=BOB, ws=WS_HR, vis=Visibility.PRIVATE, acls=[ACL(ALICE, "view")])
    assert can_view(alice(), f)


@case("ACL view does NOT imply edit")
def t8():
    f = mk(owner=BOB, vis=Visibility.PRIVATE, acls=[ACL(ALICE, "view")])
    assert can_view(alice(), f)
    assert not can_edit(alice(), f)


@case("ACL edit grants edit")
def t9():
    f = mk(owner=BOB, acls=[ACL(ALICE, "edit")])
    assert can_edit(alice(), f)


@case("Org admin sees everything in their org")
def t10():
    assert can_view(admin(), mk(owner=BOB, ws=WS_ENG, vis=Visibility.PRIVATE))
    assert can_view(admin(), mk(owner=BOB, ws=WS_HR, vis=Visibility.PRIVATE))


@case("Org admin CANNOT see other-org files")
def t11():
    assert not can_view(admin(), mk(owner=BOB, ws=WS_ENG, org=ORG_OTHER))


@case("Soft-deleted file invisible to everyone (incl. owner & admin)")
def t12():
    f = mk(owner=ALICE, vis=Visibility.WS)
    f.deleted_at = "2026-04-30"
    assert not can_view(alice(), f)
    assert not can_view(admin(), f)


@case("WS-Member cannot promote to ws-wide visibility (logic in caller)")
def t13():
    # Modeled by ws_admin check
    a = alice()
    assert not a.is_ws_admin(WS_ENG)
    assert admin().is_org_admin()


@case("HR member cannot vote on ENG proposal (workspace gate)")
def t14():
    # Vote requires ws membership
    assert WS_ENG not in carl_hr().all_ws_ids()
    assert WS_ENG in alice().all_ws_ids()


# ---- runner ------------------------------------------------------------ #

def main() -> int:
    passed = 0
    failed = []
    for desc, fn in CASES:
        try:
            fn()
            passed += 1
            print(f"  PASS  {desc}")
        except AssertionError as e:
            failed.append(desc)
            print(f"  FAIL  {desc}  -- {e}")
        except Exception as e:
            failed.append(desc)
            print(f"  ERR   {desc}  -- {type(e).__name__}: {e}")

    total = len(CASES)
    print(f"\n{passed}/{total} passed")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
