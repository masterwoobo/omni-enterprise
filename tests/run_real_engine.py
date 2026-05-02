"""Run the REAL omni.permissions.engine against fake objects.

Stubs SQLAlchemy / pydantic / jose at the sys.modules level so the real
production source files can be imported without dependencies. Then runs
the actual `can_view_file`, `can_edit_file`, `can_set_visibility` and
`check()` functions from engine.py.

This is NOT a parallel implementation — it is the production code on a
stubbed framework substrate. If smoke_v2.py tests an algorithm clone, this
tests the actual file the customer would deploy.

Run: python tests/run_real_engine.py
"""
from __future__ import annotations

import sys, os, types, uuid


# ============================================================ #
# Stub SQLAlchemy and friends BEFORE any omni.* import.         #
# Each stub returns lenient duck-types that satisfy:            #
#   - from sqlalchemy import and_, or_, exists, select          #
#   - from sqlalchemy import Column, String, ForeignKey, ...    #
#   - sqlalchemy.orm.{Mapped, mapped_column, relationship,      #
#                      Session, DeclarativeBase, sessionmaker}  #
#   - sqlalchemy.dialects.postgresql.{UUID, JSONB, INET}        #
#   - sqlalchemy.sql.elements.ColumnElement                     #
#   - pydantic.BaseModel etc                                    #
#   - pydantic_settings.{BaseSettings, SettingsConfigDict}      #
#   - jose.{jwt, JWTError}                                      #
# ============================================================ #

def _make_module(name: str, **attrs) -> types.ModuleType:
    m = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(m, k, v)
    sys.modules[name] = m
    return m


class _Expr:
    """Lenient stub. Any attribute access returns self; any call returns self."""
    def __init__(self, *a, **kw): pass
    def __getattr__(self, name): return self
    def __call__(self, *a, **kw): return self
    def __and__(self, other): return self
    def __or__(self, other): return self
    def __invert__(self): return self
    def __eq__(self, other): return self
    def __ne__(self, other): return self
    def __hash__(self): return id(self)
    def __class_getitem__(cls, item): return cls

def _passthru(*a, **kw):
    return _Expr()


# Build sqlalchemy package
sa = _make_module("sqlalchemy")
for fn in ("and_", "or_", "exists", "select", "create_engine"):
    setattr(sa, fn, _passthru)
for cls in ("Column", "String", "Integer", "BigInteger", "DateTime", "ForeignKey",
            "Boolean", "Enum", "UniqueConstraint", "Index", "Text", "func"):
    setattr(sa, cls, _passthru)
sa.func = _passthru()

# sqlalchemy.orm
class _Mapped:
    def __class_getitem__(cls, item): return cls
class _DeclarativeBase:
    """Mirror the real SA DeclarativeBase: accept kwargs in __init__ and set as attrs."""
    metadata = type("M", (), {"create_all": lambda *a, **k: None})()
    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)

sa_orm = _make_module(
    "sqlalchemy.orm",
    Mapped=_Mapped,
    mapped_column=_passthru,
    relationship=_passthru,
    Session=type("Session", (), {}),
    DeclarativeBase=_DeclarativeBase,
    sessionmaker=_passthru,
)
sa.orm = sa_orm

# sqlalchemy.dialects.postgresql
sa_dialects = _make_module("sqlalchemy.dialects")
sa_pg = _make_module(
    "sqlalchemy.dialects.postgresql",
    UUID=_passthru, JSONB=_passthru, INET=_passthru,
)
sa_dialects.postgresql = sa_pg

# sqlalchemy.sql + elements
sa_sql = _make_module("sqlalchemy.sql")
sa_elements = _make_module(
    "sqlalchemy.sql.elements",
    ColumnElement=type("ColumnElement", (), {}),
)
sa_sql.elements = sa_elements

# pydantic
class _PydBaseModel:
    """Mirror real pydantic v2: __init__ accepts kwargs and sets attributes.

    Lenient: no validation, no aliasing, no model_dump. Tests just need
    construction + attribute access.
    """
    def __init__(self, **kwargs):
        # Apply class-level defaults first
        for k, v in vars(type(self)).items():
            if k.startswith("_") or callable(v):
                continue
            if not hasattr(self, k):
                setattr(self, k, v)
        # Then override with provided kwargs
        for k, v in kwargs.items():
            setattr(self, k, v)

pyd = _make_module(
    "pydantic",
    BaseModel=_PydBaseModel,
)
# pydantic_settings
pyd_set = _make_module(
    "pydantic_settings",
    BaseSettings=type("BaseSettings", (), {"__init__": lambda self, **kw: None}),
    SettingsConfigDict=lambda **kw: {},
)

# jose
jose_mod = _make_module(
    "jose",
    jwt=types.SimpleNamespace(
        encode=lambda *a, **k: "fake.jwt.token",
        decode=lambda *a, **k: {"sub": str(uuid.uuid4()), "org": str(uuid.uuid4())},
    ),
    JWTError=type("JWTError", (Exception,), {}),
)

# fastapi
class _HTTPException(Exception):
    def __init__(self, status_code=400, detail=""): self.status_code=status_code; self.detail=detail; super().__init__(detail)
def _Depends(fn=None): return fn
def _Header(*a, **k): return None
def _Query(*a, **k): return None
class _APIRouter:
    def __init__(self, *a, **k): pass
    def get(self, *a, **k): return lambda fn: fn
    def post(self, *a, **k): return lambda fn: fn
    def patch(self, *a, **k): return lambda fn: fn
    def delete(self, *a, **k): return lambda fn: fn
class _Request: pass
class _FastAPI:
    def __init__(self, *a, **k): pass
    def add_middleware(self, *a, **k): pass
    def include_router(self, *a, **k): pass
    def get(self, *a, **k): return lambda fn: fn

fastapi = _make_module(
    "fastapi",
    Depends=_Depends, Header=_Header, Query=_Query,
    HTTPException=_HTTPException, Request=_Request, APIRouter=_APIRouter,
    FastAPI=_FastAPI,
)
fastapi_mw = _make_module(
    "fastapi.middleware",
)
fastapi_cors = _make_module(
    "fastapi.middleware.cors",
    CORSMiddleware=type("CORSMiddleware", (), {}),
)
fastapi_mw.cors = fastapi_cors


# ============================================================ #
# Now we can import the REAL omni source.                       #
# Add the project root to sys.path.                             #
# ============================================================ #

PROJ_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, PROJ_ROOT)

# Import the actual production modules
from omni.permissions import engine as real_engine                   # noqa: E402
from omni.permissions.exceptions import PermissionDenied             # noqa: E402
from omni.permissions.roles import Action                            # noqa: E402
from omni.tenancy.context import TenantContext, WorkspaceScope       # noqa: E402
from omni.models.tenant import OrgRole, WorkspaceRole, TeamRole      # noqa: E402
from omni.models.file import Visibility                              # noqa: E402

print(f"  loaded: {real_engine.__file__}")
print(f"  Visibility values: {[v.value for v in Visibility]}")
print(f"  Action count: {len(list(Action))}\n")


# ============================================================ #
# Build duck-typed File instances (because real File class has  #
# SA decorators we don't want to instantiate). The engine only  #
# reads attributes on `f`, never calls SA methods on it.        #
# ============================================================ #

class FakeFile:
    """Duck-types omni.models.file.File for engine row-level helpers."""
    def __init__(self, *, org_id, workspace_id, owner_id, visibility,
                 team_id=None, deleted_at=None, acls=None, id=None):
        self.id = id or uuid.uuid4()
        self.org_id = org_id
        self.workspace_id = workspace_id
        self.team_id = team_id
        self.owner_id = owner_id
        self.visibility = visibility
        self.deleted_at = deleted_at
        self.acls = acls or []


class FakeACL:
    def __init__(self, user_id, permission):
        self.user_id = user_id
        self.permission = permission


# Fixtures
ORG_A = uuid.uuid4(); ORG_B = uuid.uuid4()
WS_E = uuid.uuid4(); WS_H = uuid.uuid4(); WS_S = uuid.uuid4()
T_BE = uuid.uuid4(); T_HR = uuid.uuid4()
ALICE = uuid.uuid4(); BOB = uuid.uuid4(); CARL = uuid.uuid4()
ADMIN_U = uuid.uuid4(); OWNER_U = uuid.uuid4(); GUEST_U = uuid.uuid4()


def ctx_alice():
    return TenantContext(
        user_id=ALICE, user_email="alice@a.com", org_id=ORG_A,
        org_role=OrgRole.MEMBER,
        workspaces=[WorkspaceScope(workspace_id=WS_E, role=WorkspaceRole.MEMBER, team_ids={T_BE})],
    )

def ctx_alice_ws_admin():
    return TenantContext(
        user_id=ALICE, user_email="alice@a.com", org_id=ORG_A,
        org_role=OrgRole.MEMBER,
        workspaces=[WorkspaceScope(workspace_id=WS_E, role=WorkspaceRole.ADMIN, team_ids={T_BE})],
    )

def ctx_carl_hr():
    return TenantContext(
        user_id=CARL, user_email="carl@a.com", org_id=ORG_A,
        org_role=OrgRole.MEMBER,
        workspaces=[WorkspaceScope(workspace_id=WS_H, role=WorkspaceRole.MEMBER, team_ids={T_HR})],
    )

def ctx_admin():
    return TenantContext(
        user_id=ADMIN_U, user_email="admin@a.com", org_id=ORG_A,
        org_role=OrgRole.ADMIN, workspaces=[],
    )

def ctx_owner():
    return TenantContext(
        user_id=OWNER_U, user_email="owner@a.com", org_id=ORG_A,
        org_role=OrgRole.OWNER, workspaces=[],
    )

def ctx_guest():
    return TenantContext(
        user_id=GUEST_U, user_email="guest@a.com", org_id=ORG_A,
        org_role=OrgRole.GUEST, workspaces=[],
    )


# ============================================================ #
# Run all 25 cases against the REAL engine code.                #
# ============================================================ #

def F(*, owner=BOB, ws=WS_E, team=None, vis=Visibility.PRIVATE,
      org=ORG_A, acls=None, deleted=None):
    return FakeFile(org_id=org, workspace_id=ws, team_id=team,
                    owner_id=owner, visibility=vis, deleted_at=deleted,
                    acls=acls or [])


CASES = []
def case(d):
    def deco(fn): CASES.append((d, fn)); return fn
    return deco


# ===== BASIC view =====
@case("[BASIC] owner sees own private file")
def t1():
    assert real_engine.can_view_file(ctx_alice(), F(owner=ALICE)) is True

@case("[BASIC] non-owner blocked from private")
def t2():
    assert real_engine.can_view_file(ctx_alice(), F(owner=BOB)) is False

@case("[BASIC] team-vis OK for team member")
def t3():
    f = F(owner=BOB, ws=WS_E, team=T_BE, vis=Visibility.TEAM)
    assert real_engine.can_view_file(ctx_alice(), f) is True

@case("[BASIC] team-vis blocked for non-member")
def t4():
    f = F(owner=BOB, ws=WS_H, team=T_HR, vis=Visibility.TEAM)
    assert real_engine.can_view_file(ctx_alice(), f) is False

@case("[BASIC] ws-vis OK for ws member")
def t5():
    assert real_engine.can_view_file(ctx_alice(), F(owner=BOB, ws=WS_E, vis=Visibility.WS)) is True

@case("[BASIC] ws-vis blocked for non-ws-member")
def t6():
    assert real_engine.can_view_file(ctx_alice(), F(owner=BOB, ws=WS_H, vis=Visibility.WS)) is False

# ===== ACL =====
@case("[ACL] explicit grant overrides ws boundary")
def t7():
    f = F(owner=BOB, ws=WS_H, vis=Visibility.PRIVATE,
          acls=[FakeACL(ALICE, "view")])
    assert real_engine.can_view_file(ctx_alice(), f) is True

@case("[ACL] view ACL ≠ edit")
def t8():
    f = F(owner=BOB, acls=[FakeACL(ALICE, "view")])
    assert real_engine.can_view_file(ctx_alice(), f) is True
    assert real_engine.can_edit_file(ctx_alice(), f) is False

@case("[ACL] edit ACL grants edit")
def t9():
    f = F(owner=BOB, acls=[FakeACL(ALICE, "edit")])
    assert real_engine.can_edit_file(ctx_alice(), f) is True

@case("[ACL] comment ACL is not edit")
def t10():
    f = F(owner=BOB, acls=[FakeACL(ALICE, "comment")])
    assert real_engine.can_view_file(ctx_alice(), f) is True
    assert real_engine.can_edit_file(ctx_alice(), f) is False

# ===== ADMIN =====
@case("[ADMIN] org admin sees everything in org")
def t11():
    assert real_engine.can_view_file(ctx_admin(), F(owner=BOB, ws=WS_E, vis=Visibility.PRIVATE))
    assert real_engine.can_view_file(ctx_admin(), F(owner=BOB, ws=WS_H, vis=Visibility.PRIVATE))

@case("[ADMIN] owner sees everything in org")
def t12():
    assert real_engine.can_view_file(ctx_owner(), F(owner=BOB, ws=WS_E, vis=Visibility.PRIVATE))

@case("[ADMIN] admin can edit anything in org")
def t13():
    assert real_engine.can_edit_file(ctx_admin(), F(owner=BOB, ws=WS_H, vis=Visibility.PRIVATE))

# ===== CROSS-ORG (most important) =====
@case("[CROSS-ORG] admin CANNOT see other org's file")
def t14():
    assert real_engine.can_view_file(ctx_admin(), F(org=ORG_B, ws=WS_E)) is False

@case("[CROSS-ORG] owner CANNOT see other org's file")
def t15():
    assert real_engine.can_view_file(ctx_owner(), F(org=ORG_B, ws=WS_E)) is False

@case("[CROSS-ORG] member CANNOT see other-org file even with ACL")
def t16():
    assert real_engine.can_view_file(
        ctx_alice(), F(org=ORG_B, acls=[FakeACL(ALICE, "edit")])
    ) is False

# ===== DELETED =====
@case("[DELETED] soft-deleted invisible to owner")
def t17():
    assert real_engine.can_view_file(
        ctx_alice(), F(owner=ALICE, deleted="2026-04-30")
    ) is False

@case("[DELETED] soft-deleted invisible to admin")
def t18():
    assert real_engine.can_view_file(ctx_admin(), F(deleted="x")) is False

# ===== GUEST =====
@case("[GUEST] guest with no membership sees nothing")
def t19():
    assert real_engine.can_view_file(ctx_guest(), F(owner=BOB, ws=WS_E, vis=Visibility.WS)) is False

# ===== MULTI-WS =====
@case("[MULTI-WS] dan sees both Eng AND Sales (ws-vis)")
def t20():
    dan = TenantContext(
        user_id=uuid.uuid4(), user_email="dan@a.com", org_id=ORG_A,
        org_role=OrgRole.MEMBER,
        workspaces=[
            WorkspaceScope(workspace_id=WS_E, role=WorkspaceRole.MEMBER, team_ids=set()),
            WorkspaceScope(workspace_id=WS_S, role=WorkspaceRole.MEMBER, team_ids=set()),
        ],
    )
    assert real_engine.can_view_file(dan, F(owner=BOB, ws=WS_E, vis=Visibility.WS))
    assert real_engine.can_view_file(dan, F(owner=BOB, ws=WS_S, vis=Visibility.WS))

@case("[MULTI-WS] dan still blocked from HR (not a member)")
def t21():
    dan = TenantContext(
        user_id=uuid.uuid4(), user_email="dan@a.com", org_id=ORG_A,
        org_role=OrgRole.MEMBER,
        workspaces=[
            WorkspaceScope(workspace_id=WS_E, role=WorkspaceRole.MEMBER, team_ids=set()),
            WorkspaceScope(workspace_id=WS_S, role=WorkspaceRole.MEMBER, team_ids=set()),
        ],
    )
    assert real_engine.can_view_file(dan, F(owner=BOB, ws=WS_H, vis=Visibility.WS)) is False

# ===== WS-ADMIN =====
@case("[WS-ADMIN] ws-admin can edit files in their ws")
def t22():
    assert real_engine.can_edit_file(ctx_alice_ws_admin(), F(ws=WS_E, owner=BOB))

@case("[WS-ADMIN] ws-admin CANNOT cross to another ws")
def t23():
    assert real_engine.can_edit_file(ctx_alice_ws_admin(), F(ws=WS_H, owner=BOB)) is False

@case("[WS-ADMIN] only ws-admin (or org-admin) can set ws-wide visibility")
def t24():
    f = F(owner=ALICE, ws=WS_E, vis=Visibility.PRIVATE)
    assert real_engine.can_set_visibility(ctx_alice(), f, Visibility.WS) is False
    assert real_engine.can_set_visibility(ctx_alice_ws_admin(), f, Visibility.WS) is True
    assert real_engine.can_set_visibility(ctx_admin(), f, Visibility.WS) is True

# ===== DEFENSIVE =====
@case("[DEFENSIVE] None file returns False")
def t25():
    assert real_engine.can_view_file(ctx_alice(), None) is False

# ===== check() raises =====
@case("[CHECK] FILE_DELETE on someone else's file → PermissionDenied")
def t26():
    f = F(owner=BOB, vis=Visibility.PRIVATE)
    try:
        real_engine.check(ctx_alice(), Action.FILE_DELETE, f)
        assert False, "should have raised"
    except PermissionDenied:
        pass

@case("[CHECK] FILE_DELETE on own file → OK")
def t27():
    real_engine.check(ctx_alice(), Action.FILE_DELETE, F(owner=ALICE))

@case("[CHECK] WS_CREATE without org-admin → denied")
def t28():
    try:
        real_engine.check(ctx_alice(), Action.WS_CREATE)
        assert False
    except PermissionDenied:
        pass

@case("[CHECK] WS_CREATE with org-admin → OK")
def t29():
    real_engine.check(ctx_admin(), Action.WS_CREATE)

@case("[CHECK] AUDIT_VIEW without org-admin → denied")
def t30():
    try:
        real_engine.check(ctx_alice(), Action.AUDIT_VIEW)
        assert False
    except PermissionDenied:
        pass

@case("[CHECK] AUDIT_VIEW with org-admin → OK")
def t31():
    real_engine.check(ctx_admin(), Action.AUDIT_VIEW)

@case("[CHECK] PROPOSAL_VOTE in HR by Eng-only member → denied")
def t32():
    try:
        real_engine.check(ctx_alice(), Action.PROPOSAL_VOTE, WS_H)
        assert False
    except PermissionDenied:
        pass

@case("[CHECK] PROPOSAL_VOTE in own ws → OK")
def t33():
    real_engine.check(ctx_alice(), Action.PROPOSAL_VOTE, WS_E)


# ============================================================ #
def main() -> int:
    p, fails = 0, []
    for d, fn in CASES:
        try:
            fn(); p += 1
            print(f"  PASS  {d}")
        except AssertionError as e:
            fails.append(d); print(f"  FAIL  {d}  -- {e}")
        except Exception as e:
            import traceback
            fails.append(d)
            print(f"  ERR   {d}  -- {type(e).__name__}: {e}")
            traceback.print_exc()

    print(f"\n{p}/{len(CASES)} passed against REAL engine.py")

    # Bonus: invoke visible_files_filter to confirm it returns a SQL expression
    print("\n--- visible_files_filter() returns a SQL expression ---")
    expr = real_engine.visible_files_filter(ctx_alice())
    print(f"  type: {type(expr).__name__}")
    expr2 = real_engine.visible_files_filter(ctx_admin())
    print(f"  admin filter type: {type(expr2).__name__}")
    print("  (real exec needs Postgres — see test_tenant_isolation.py)")

    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
