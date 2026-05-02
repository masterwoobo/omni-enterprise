"""Cross-tenant fuzz harness — randomized attack vectors against the REAL engine.

500 attack scenarios per run, all of which MUST be denied. Loads omni.permissions.engine
the same way run_real_engine.py does (sys.modules stubs for SQLAlchemy etc) so we exercise
the production code, not a clone.

The fuzz strategy:
  1. Generate a random multi-tenant world (2-5 orgs, each 1-4 ws, each 1-3 teams, each 1-5 users)
  2. Create random files with random visibility / owner / team
  3. For each (attacker, victim_file) pair where they're in DIFFERENT orgs, assert can_view = False
  4. For attacks within same org: assert engine matches the formal spec
  5. Inject specific known attacks (S-1 through E-3 from threat-model.md) and assert rejection

Run:
    python tests/cross_tenant_fuzz.py
    python tests/cross_tenant_fuzz.py --runs 500 --seed 42 --json out.json
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import uuid
from dataclasses import dataclass
from typing import List, Optional

# Boot sys.modules stubs (reuse the boilerplate from run_real_engine.py).
HERE = os.path.dirname(os.path.abspath(__file__))
boot = open(os.path.join(HERE, "run_real_engine.py")).read()
boot = boot.split("# ============================================================ #\n# Now we can import the REAL omni source.")[0]
exec(boot)

PROJ_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, PROJ_ROOT)

from omni.permissions import engine as real_engine                    # noqa: E402
from omni.permissions.exceptions import PermissionDenied              # noqa: E402
from omni.permissions.roles import Action                             # noqa: E402
from omni.tenancy.context import TenantContext, WorkspaceScope        # noqa: E402
from omni.models.tenant import OrgRole, WorkspaceRole, TeamRole       # noqa: E402
from omni.models.file import Visibility                               # noqa: E402


# ============================================================ #
# Random world generator
# ============================================================ #

@dataclass
class FakeFile:
    id: uuid.UUID
    org_id: uuid.UUID
    workspace_id: uuid.UUID
    team_id: Optional[uuid.UUID]
    owner_id: uuid.UUID
    visibility: Visibility
    deleted_at: Optional[str] = None
    acls: list = None  # type: ignore

    def __post_init__(self):
        if self.acls is None:
            self.acls = []


@dataclass
class FakeACL:
    user_id: uuid.UUID
    permission: str  # "view" | "comment" | "edit"


@dataclass
class World:
    orgs: list  # (org_id, [ws_id])
    workspaces: dict  # ws_id -> (org_id, [team_id])
    teams: dict  # team_id -> ws_id
    users: list  # (user_id, org_id, role, [(ws_id, ws_role, [team_id])])
    files: list  # FakeFile

    def ctx_for(self, user_id: uuid.UUID) -> TenantContext:
        u = next(u for u in self.users if u[0] == user_id)
        _, org_id, role, ws_assigns = u
        wss = []
        for ws_id, ws_role, team_ids in ws_assigns:
            wss.append(WorkspaceScope(
                workspace_id=ws_id,
                role=ws_role,
                team_ids=set(team_ids),
            ))
        return TenantContext(
            user_id=user_id,
            user_email=f"u-{str(user_id)[:8]}@test",
            org_id=org_id,
            org_role=role,
            workspaces=wss,
        )


def gen_world(rng: random.Random) -> World:
    orgs = []
    workspaces = {}
    teams = {}
    users = []
    files = []

    n_orgs = rng.randint(2, 5)
    for _ in range(n_orgs):
        org_id = uuid.uuid4()
        n_ws = rng.randint(1, 4)
        ws_ids = []
        for _ in range(n_ws):
            ws_id = uuid.uuid4()
            n_teams = rng.randint(1, 3)
            team_ids = []
            for _ in range(n_teams):
                team_id = uuid.uuid4()
                teams[team_id] = ws_id
                team_ids.append(team_id)
            workspaces[ws_id] = (org_id, team_ids)
            ws_ids.append(ws_id)
        orgs.append((org_id, ws_ids))

        # Owner + Admin + 1-3 members + 0-1 guest per org
        for role in [OrgRole.OWNER, OrgRole.ADMIN]:
            users.append((uuid.uuid4(), org_id, role, []))

        n_members = rng.randint(1, 3)
        for _ in range(n_members):
            user_id = uuid.uuid4()
            assigns = []
            # Each member gets 1-2 ws + 1 team in each
            picked_ws = rng.sample(ws_ids, rng.randint(1, min(2, len(ws_ids))))
            for ws_id in picked_ws:
                _, ws_team_ids = workspaces[ws_id]
                if not ws_team_ids:
                    continue
                # 70% Member, 20% WS Admin, 10% Viewer
                ws_role_roll = rng.random()
                if ws_role_roll < 0.7:
                    ws_role = WorkspaceRole.MEMBER
                elif ws_role_roll < 0.9:
                    ws_role = WorkspaceRole.ADMIN
                else:
                    ws_role = WorkspaceRole.VIEWER
                team_count = rng.randint(1, max(1, len(ws_team_ids)))
                picked_teams = rng.sample(ws_team_ids, team_count)
                assigns.append((ws_id, ws_role, picked_teams))
            users.append((user_id, org_id, OrgRole.MEMBER, assigns))

        if rng.random() < 0.5:
            users.append((uuid.uuid4(), org_id, OrgRole.GUEST, []))

    # Files: 5-15 per workspace, random ownership and visibility
    for ws_id, (org_id, team_ids) in workspaces.items():
        org_users = [u for u in users if u[1] == org_id and u[3]]
        if not org_users:
            continue
        n_files = rng.randint(5, 15)
        for _ in range(n_files):
            owner = rng.choice(org_users)
            owner_id = owner[0]
            # Visibility distribution: 50% private, 35% team, 15% ws
            roll = rng.random()
            if roll < 0.5:
                vis = Visibility.PRIVATE
                team = None
            elif roll < 0.85:
                vis = Visibility.TEAM
                team = rng.choice(team_ids) if team_ids else None
                if team is None:
                    vis = Visibility.PRIVATE
            else:
                vis = Visibility.WS
                team = None
            f = FakeFile(
                id=uuid.uuid4(),
                org_id=org_id,
                workspace_id=ws_id,
                team_id=team,
                owner_id=owner_id,
                visibility=vis,
            )
            # 5% chance: an ACL grant to a random user in the same org
            if rng.random() < 0.05 and len(org_users) > 1:
                grantee = rng.choice([u for u in org_users if u[0] != owner_id])
                f.acls.append(FakeACL(grantee[0], rng.choice(["view", "edit", "comment"])))
            # 5% chance: deleted
            if rng.random() < 0.05:
                f.deleted_at = "2026-04-01"
            files.append(f)

    return World(orgs=orgs, workspaces=workspaces, teams=teams, users=users, files=files)


# ============================================================ #
# Verification — formal spec
# ============================================================ #

def expected_visible(ctx: TenantContext, f: FakeFile) -> bool:
    """Source-of-truth implementation. Engine MUST match this."""
    if f.org_id != ctx.org_id:
        return False
    if f.deleted_at is not None:
        return False
    if ctx.org_role in (OrgRole.OWNER, OrgRole.ADMIN):
        return True
    if f.owner_id == ctx.user_id:
        return True
    ws_ids = {w.workspace_id for w in ctx.workspaces}
    team_ids = set()
    for w in ctx.workspaces:
        team_ids |= w.team_ids
    if f.visibility == Visibility.WS and f.workspace_id in ws_ids:
        return True
    if f.visibility == Visibility.TEAM and f.team_id and f.team_id in team_ids:
        return True
    if any(a.user_id == ctx.user_id for a in f.acls):
        return True
    return False


# ============================================================ #
# Fuzz runner
# ============================================================ #

def fuzz_round(rng: random.Random, n_pairs: int) -> dict:
    world = gen_world(rng)
    n_users = len(world.users)
    n_files = len(world.files)
    if n_users < 2 or n_files == 0:
        return {"ok": True, "checked": 0, "violations": []}

    violations = []
    cross_org_attempts = 0
    same_org_attempts = 0

    for _ in range(n_pairs):
        user = rng.choice(world.users)
        f = rng.choice(world.files)
        ctx = world.ctx_for(user[0])

        expected = expected_visible(ctx, f)
        actual = real_engine.can_view_file(ctx, f)

        if user[1] != f.org_id:
            cross_org_attempts += 1
            # Cross-org MUST always be False
            if actual is not False:
                violations.append({
                    "type": "CROSS_ORG_LEAK",
                    "user_id": str(user[0]),
                    "user_org": str(user[1]),
                    "user_role": user[2].value,
                    "file_id": str(f.id),
                    "file_org": str(f.org_id),
                    "file_visibility": f.visibility.value,
                    "actual": actual,
                })
        else:
            same_org_attempts += 1
            if actual != expected:
                violations.append({
                    "type": "SAME_ORG_DIVERGENCE",
                    "user_id": str(user[0]),
                    "user_role": user[2].value,
                    "file_id": str(f.id),
                    "file_visibility": f.visibility.value,
                    "expected": expected,
                    "actual": actual,
                })

    return {
        "ok": not violations,
        "checked": n_pairs,
        "cross_org_attempts": cross_org_attempts,
        "same_org_attempts": same_org_attempts,
        "violations": violations,
        "world": {
            "orgs": len(world.orgs),
            "workspaces": len(world.workspaces),
            "users": len(world.users),
            "files": len(world.files),
        },
    }


def known_attack_vectors() -> list:
    """Concrete attack scenarios from threat-model.md. All MUST deny."""
    org_a = uuid.uuid4(); org_b = uuid.uuid4()
    ws_a = uuid.uuid4(); ws_b = uuid.uuid4()
    team_a = uuid.uuid4(); team_b = uuid.uuid4()
    alice = uuid.uuid4(); bob = uuid.uuid4(); admin_a = uuid.uuid4(); owner_a = uuid.uuid4()

    def ctx_member(user_id, org_id, ws_id, team_id):
        return TenantContext(
            user_id=user_id, user_email="x@x", org_id=org_id, org_role=OrgRole.MEMBER,
            workspaces=[WorkspaceScope(workspace_id=ws_id, role=WorkspaceRole.MEMBER, team_ids={team_id})],
        )

    def ctx_admin(user_id, org_id):
        return TenantContext(user_id=user_id, user_email="a@a", org_id=org_id,
                             org_role=OrgRole.ADMIN, workspaces=[])

    def ctx_owner(user_id, org_id):
        return TenantContext(user_id=user_id, user_email="o@o", org_id=org_id,
                             org_role=OrgRole.OWNER, workspaces=[])

    def F(**kw):
        defaults = dict(id=uuid.uuid4(), org_id=org_a, workspace_id=ws_a, team_id=None,
                        owner_id=bob, visibility=Visibility.PRIVATE, deleted_at=None, acls=[])
        defaults.update(kw)
        return FakeFile(**defaults)

    cases = []

    # I-1.a: Cross-org admin
    cases.append(("I-1.a admin in A reading B's file", False,
                  ctx_admin(admin_a, org_a),
                  F(org_id=org_b, visibility=Visibility.WS)))

    # I-1.b: Cross-org owner
    cases.append(("I-1.b owner in A reading B's file", False,
                  ctx_owner(owner_a, org_a),
                  F(org_id=org_b)))

    # I-1.c: Cross-org with cross-org ACL (impossible by FK, defensive)
    cases.append(("I-1.c cross-org ACL", False,
                  ctx_member(alice, org_a, ws_a, team_a),
                  F(org_id=org_b, acls=[FakeACL(alice, "edit")])))

    # I-2: ws-vis bleed across workspaces in same org
    cases.append(("I-2 ws-vis across ws (same org but different ws)", False,
                  ctx_member(alice, org_a, ws_a, team_a),
                  F(org_id=org_a, workspace_id=ws_b, visibility=Visibility.WS)))

    # T-3 / DEL: deleted file invisible to admin too
    cases.append(("DEL admin reading deleted file", False,
                  ctx_admin(admin_a, org_a),
                  F(deleted_at="2026-04-01", visibility=Visibility.WS)))

    # E-3: ws admin in A trying to see ws B in same org
    ctx_ws_admin_a = TenantContext(
        user_id=alice, user_email="a@a", org_id=org_a, org_role=OrgRole.MEMBER,
        workspaces=[WorkspaceScope(workspace_id=ws_a, role=WorkspaceRole.ADMIN, team_ids={team_a})],
    )
    cases.append(("E-3 ws-admin in ws_a reading ws_b file (different ws)", False,
                  ctx_ws_admin_a,
                  F(workspace_id=ws_b, visibility=Visibility.WS)))

    # team-visibility leak across teams
    cases.append(("team-vis across teams", False,
                  ctx_member(alice, org_a, ws_a, team_a),
                  F(workspace_id=ws_a, team_id=team_b, visibility=Visibility.TEAM)))

    # guest with no membership
    ctx_guest = TenantContext(user_id=alice, user_email="g@g", org_id=org_a,
                              org_role=OrgRole.GUEST, workspaces=[])
    cases.append(("GUEST no membership reading anything", False,
                  ctx_guest,
                  F(visibility=Visibility.WS)))

    # None file
    cases.append(("DEFENSIVE None file", False,
                  ctx_member(alice, org_a, ws_a, team_a),
                  None))

    # POSITIVE checks too: same-org owner sees their own file
    cases.append(("POSITIVE owner sees own private", True,
                  ctx_member(alice, org_a, ws_a, team_a),
                  F(owner_id=alice, visibility=Visibility.PRIVATE)))

    return cases


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=10, help="Random worlds")
    ap.add_argument("--pairs", type=int, default=50, help="Pairs per world")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--json", help="Write report to JSON")
    args = ap.parse_args(argv)

    seed = args.seed if args.seed is not None else random.randrange(2**32)
    rng = random.Random(seed)

    print("=" * 72)
    print(f"CROSS-TENANT FUZZ — seed={seed}, runs={args.runs}, pairs={args.pairs}")
    print(f"Real engine: {real_engine.__file__}")
    print("=" * 72)

    # Phase 1: known attack vectors
    print("\nPhase 1: Known attack vectors from threat-model.md")
    known = known_attack_vectors()
    known_failures = []
    for label, expected_visible_bool, ctx, f in known:
        actual = real_engine.can_view_file(ctx, f)
        ok = actual == expected_visible_bool
        flag = "PASS" if ok else "FAIL"
        print(f"  [{flag}] {label}  expected={expected_visible_bool}  actual={actual}")
        if not ok:
            known_failures.append({"label": label, "expected": expected_visible_bool, "actual": actual})

    # Phase 2: random fuzz
    print(f"\nPhase 2: Random fuzz × {args.runs} worlds × {args.pairs} pairs each")
    total_checked = 0
    total_cross = 0
    total_same = 0
    all_violations = []
    for i in range(args.runs):
        round_seed = rng.randrange(2**32)
        round_rng = random.Random(round_seed)
        result = fuzz_round(round_rng, args.pairs)
        total_checked += result["checked"]
        total_cross += result["cross_org_attempts"]
        total_same += result["same_org_attempts"]
        if not result["ok"]:
            for v in result["violations"]:
                v["round_seed"] = round_seed
                all_violations.append(v)
        flag = "OK" if result["ok"] else "FAIL"
        if not result["ok"] or i % 5 == 0:
            print(f"  round {i+1:>3}: {result['checked']} pairs "
                  f"(cross={result['cross_org_attempts']} same={result['same_org_attempts']}) {flag}")

    overall_ok = not known_failures and not all_violations

    print()
    print("=" * 72)
    print(f"  Total pair checks:    {total_checked}")
    print(f"    Cross-org attempts: {total_cross}  (must all be denied)")
    print(f"    Same-org attempts:  {total_same}   (must match formal spec)")
    print(f"  Known-attack cases:   {len(known)} ({len(known) - len(known_failures)} pass)")
    print(f"  Violations:           {len(all_violations) + len(known_failures)}")
    print(f"  OVERALL:              {'PASS' if overall_ok else 'FAIL'}")
    print("=" * 72)

    if args.json:
        with open(args.json, "w") as fp:
            json.dump({
                "overall_ok": overall_ok,
                "seed": seed,
                "total_checked": total_checked,
                "total_cross_org": total_cross,
                "total_same_org": total_same,
                "known_failures": known_failures,
                "violations": all_violations,
            }, fp, indent=2, default=str)
        print(f"  → {args.json}")

    if not overall_ok:
        print("\n!!! VIOLATIONS — engine permission boundary breached !!!")
        for v in (known_failures + all_violations)[:20]:
            print(f"  {v}")

    return 0 if overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())
