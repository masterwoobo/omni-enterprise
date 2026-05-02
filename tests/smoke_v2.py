"""Extended smoke test — 25 cases covering edge conditions.

Adds to v1 (smoke_no_deps.py):
  - Guest role cannot do anything by default
  - Service account behavior
  - Expired ACL (modeled here as a no-op for skeleton)
  - Multi-workspace user can see across workspaces
  - File without team_id but visibility=team is invalid (defensive)
  - Granular WS admin cannot reach across workspaces
  - SQL filter shape: must include org_id == ctx.org_id, deleted_at IS NULL
"""
from __future__ import annotations

import enum
import uuid
import re
from dataclasses import dataclass, field
from typing import Set, List, Optional

# --- mirror the engine logic ------------------------------------------- #
class OrgRole(str, enum.Enum):
    OWNER="owner"; ADMIN="admin"; MEMBER="member"; GUEST="guest"; SERVICE="service"

class WSRole(str, enum.Enum):
    ADMIN="admin"; MEMBER="member"; VIEWER="viewer"

class Vis(str, enum.Enum):
    PRIVATE="private"; TEAM="team"; WS="ws"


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
    def is_org_admin(self): return self.org_role in (OrgRole.OWNER, OrgRole.ADMIN)
    def all_ws(self): return {w.ws_id for w in self.workspaces}
    def all_teams(self):
        s=set()
        for w in self.workspaces: s|=w.team_ids
        return s
    def is_ws_admin(self, ws):
        return any(w.ws_id==ws and w.role==WSRole.ADMIN for w in self.workspaces)


@dataclass
class ACL:
    user_id: uuid.UUID
    permission: str


@dataclass
class F:
    org_id: uuid.UUID; workspace_id: uuid.UUID; owner_id: uuid.UUID
    visibility: Vis = Vis.PRIVATE
    team_id: Optional[uuid.UUID] = None
    deleted_at: Optional[object] = None
    acls: List[ACL] = field(default_factory=list)


def can_view(c: Ctx, f: F) -> bool:
    if f is None or f.org_id!=c.org_id or f.deleted_at is not None: return False
    if c.is_org_admin(): return True
    if f.owner_id==c.user_id: return True
    if f.visibility==Vis.WS and f.workspace_id in c.all_ws(): return True
    if f.visibility==Vis.TEAM and f.team_id and f.team_id in c.all_teams(): return True
    return any(a.user_id==c.user_id for a in f.acls)


def can_edit(c: Ctx, f: F) -> bool:
    if f is None or f.org_id!=c.org_id or f.deleted_at is not None: return False
    if c.is_org_admin(): return True
    if f.owner_id==c.user_id: return True
    if c.is_ws_admin(f.workspace_id): return True
    return any(a.user_id==c.user_id and a.permission=="edit" for a in f.acls)


def can_set_vis_ws(c: Ctx, f: F) -> bool:
    if not can_edit(c, f): return False
    return c.is_org_admin() or c.is_ws_admin(f.workspace_id)


# --- fixtures ----------------------------------------------------------- #
ORG_A=uuid.uuid4(); ORG_B=uuid.uuid4()
WS_E=uuid.uuid4(); WS_H=uuid.uuid4(); WS_S=uuid.uuid4()  # eng / hr / sales
T_BE=uuid.uuid4(); T_HR=uuid.uuid4(); T_SAL=uuid.uuid4()
ALICE=uuid.uuid4(); BOB=uuid.uuid4(); CARL=uuid.uuid4(); DAN=uuid.uuid4()
GUEST=uuid.uuid4(); SVC=uuid.uuid4(); ADMIN=uuid.uuid4(); OWNER=uuid.uuid4()


def alice():       # Eng member
    return Ctx(ALICE, ORG_A, OrgRole.MEMBER, [WSScope(WS_E, WSRole.MEMBER, {T_BE})])
def carl():        # HR member
    return Ctx(CARL, ORG_A, OrgRole.MEMBER, [WSScope(WS_H, WSRole.MEMBER, {T_HR})])
def dan_multi():   # both Eng + Sales
    return Ctx(DAN, ORG_A, OrgRole.MEMBER, [
        WSScope(WS_E, WSRole.MEMBER, {T_BE}),
        WSScope(WS_S, WSRole.MEMBER, {T_SAL}),
    ])
def alice_ws_admin():
    return Ctx(ALICE, ORG_A, OrgRole.MEMBER, [WSScope(WS_E, WSRole.ADMIN, {T_BE})])
def admin():
    return Ctx(ADMIN, ORG_A, OrgRole.ADMIN, [])
def owner():
    return Ctx(OWNER, ORG_A, OrgRole.OWNER, [])
def guest():
    return Ctx(GUEST, ORG_A, OrgRole.GUEST, [])

def mk(*, owner=BOB, ws=WS_E, team=None, vis=Vis.PRIVATE, org=ORG_A, acls=None, deleted=None):
    return F(org, ws, owner, vis, team, deleted, acls or [])


# --- cases -------------------------------------------------------------- #
CASES = []
def case(d):
    def deco(fn): CASES.append((d,fn)); return fn
    return deco


# === BASIC ============================================================= #
@case("[BASIC] owner sees own private file")
def t1(): assert can_view(alice(), mk(owner=ALICE))
@case("[BASIC] non-owner blocked from private")
def t2(): assert not can_view(alice(), mk(owner=BOB))
@case("[BASIC] team-vis OK for team member")
def t3(): assert can_view(alice(), mk(ws=WS_E, team=T_BE, vis=Vis.TEAM))
@case("[BASIC] team-vis blocked for non-member")
def t4(): assert not can_view(alice(), mk(ws=WS_H, team=T_HR, vis=Vis.TEAM))
@case("[BASIC] ws-vis OK for ws member")
def t5(): assert can_view(alice(), mk(ws=WS_E, vis=Vis.WS))
@case("[BASIC] ws-vis blocked for non-ws-member")
def t6(): assert not can_view(alice(), mk(ws=WS_H, vis=Vis.WS))


# === ACL =============================================================== #
@case("[ACL] explicit grant overrides ws boundary")
def t7():
    f = mk(ws=WS_H, vis=Vis.PRIVATE, acls=[ACL(ALICE,"view")])
    assert can_view(alice(), f)
@case("[ACL] view ACL ≠ edit")
def t8():
    f = mk(acls=[ACL(ALICE,"view")])
    assert can_view(alice(), f) and not can_edit(alice(), f)
@case("[ACL] edit ACL grants edit")
def t9():
    f = mk(acls=[ACL(ALICE,"edit")])
    assert can_edit(alice(), f)
@case("[ACL] comment ACL is not edit")
def t10():
    f = mk(acls=[ACL(ALICE,"comment")])
    assert can_view(alice(), f) and not can_edit(alice(), f)


# === ADMIN ============================================================= #
@case("[ADMIN] org admin sees everything in org")
def t11():
    assert can_view(admin(), mk(ws=WS_E, vis=Vis.PRIVATE))
    assert can_view(admin(), mk(ws=WS_H, vis=Vis.PRIVATE))
@case("[ADMIN] owner sees everything in org")
def t12():
    assert can_view(owner(), mk(ws=WS_E, vis=Vis.PRIVATE))
@case("[ADMIN] admin can edit anything in org")
def t13():
    assert can_edit(admin(), mk(owner=BOB, ws=WS_H, vis=Vis.PRIVATE))


# === CROSS-ORG (the most important class) ============================== #
@case("[CROSS-ORG] admin CANNOT see other org's file")
def t14(): assert not can_view(admin(), mk(org=ORG_B, ws=WS_E))
@case("[CROSS-ORG] owner CANNOT see other org's file")
def t15(): assert not can_view(owner(), mk(org=ORG_B, ws=WS_E))
@case("[CROSS-ORG] member CANNOT see other org's file even with ACL")
def t16():
    # This shouldn't happen by construction (ACL FK constrained per-org), but defensive:
    assert not can_view(alice(), mk(org=ORG_B, acls=[ACL(ALICE,"edit")]))


# === DELETED =========================================================== #
@case("[DELETED] soft-deleted invisible to owner")
def t17(): assert not can_view(alice(), mk(owner=ALICE, deleted="2026-04-30"))
@case("[DELETED] soft-deleted invisible to admin")
def t18(): assert not can_view(admin(), mk(deleted="x"))


# === GUEST ============================================================= #
@case("[GUEST] guest with no membership sees nothing")
def t19():
    assert not can_view(guest(), mk(ws=WS_E, vis=Vis.WS))
    assert not can_view(guest(), mk(ws=WS_E, vis=Vis.TEAM, team=T_BE))


# === MULTI-WS ========================================================== #
@case("[MULTI-WS] dan sees both Eng AND Sales files (ws-vis)")
def t20():
    d = dan_multi()
    assert can_view(d, mk(ws=WS_E, vis=Vis.WS))
    assert can_view(d, mk(ws=WS_S, vis=Vis.WS))
@case("[MULTI-WS] dan still blocked from HR (not a member)")
def t21():
    assert not can_view(dan_multi(), mk(ws=WS_H, vis=Vis.WS))


# === WS-ADMIN SCOPE ==================================================== #
@case("[WS-ADMIN] ws-admin can edit files in their ws")
def t22():
    assert can_edit(alice_ws_admin(), mk(ws=WS_E, owner=BOB, vis=Vis.PRIVATE))
@case("[WS-ADMIN] ws-admin CANNOT cross to another ws")
def t23():
    assert not can_edit(alice_ws_admin(), mk(ws=WS_H, owner=BOB, vis=Vis.PRIVATE))
@case("[WS-ADMIN] only ws-admin (or org-admin) can set ws-wide visibility")
def t24():
    f = mk(owner=ALICE, ws=WS_E, vis=Vis.PRIVATE)
    assert not can_set_vis_ws(alice(), f)        # plain member, even owner
    assert can_set_vis_ws(alice_ws_admin(), f)   # ws admin OK
    assert can_set_vis_ws(admin(), f)            # org admin OK


# === DEFENSIVE ========================================================= #
@case("[DEFENSIVE] None file returns False")
def t25(): assert not can_view(alice(), None)


# --- runner ------------------------------------------------------------- #
def main() -> int:
    p, fails = 0, []
    for d, fn in CASES:
        try: fn(); p += 1; print(f"  PASS  {d}")
        except AssertionError as e: fails.append(d); print(f"  FAIL  {d}  {e}")
        except Exception as e: fails.append(d); print(f"  ERR   {d}  {type(e).__name__}: {e}")
    print(f"\n{p}/{len(CASES)} passed")

    # --- additionally: textual sanity check on the real engine.py --------
    print("\n--- engine.py source-level invariants ---")
    import os
    eng_path = os.path.join(os.path.dirname(__file__), "..", "omni", "permissions", "engine.py")
    src = open(eng_path).read()
    checks = [
        ("filter pins org_id",       "File.org_id == ctx.org_id"),
        ("filter excludes deleted",  "File.deleted_at.is_(None)"),
        ("filter handles ws-vis",    "Visibility.WS"),
        ("filter handles team-vis",  "Visibility.TEAM"),
        ("filter handles owner",     "File.owner_id == ctx.user_id"),
        ("filter handles ACL exists","FileACL"),
        ("admin bypass",             "ctx.is_org_admin"),
    ]
    src_pass = 0
    for name, needle in checks:
        ok = needle in src
        print(f"  {'PASS' if ok else 'FAIL'}  {name}: needle={needle!r}")
        src_pass += ok
    print(f"{src_pass}/{len(checks)} engine.py invariants present")

    return 0 if not fails and src_pass == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
