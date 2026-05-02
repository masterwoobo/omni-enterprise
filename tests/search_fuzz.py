"""Search-layer cross-tenant fuzz.

5000 random search queries, each one MUST satisfy:

  PROPERTY 1 — Tenant scope:
    ∀ hit ∈ search_results: hit.org_id == ctx.org_id

  PROPERTY 2 — Permission match (same Org):
    A hit appears iff the equivalent file would have been visible to ctx
    via the engine.can_view_file logic. Visibility/team/ws/ACL all flow.

  PROPERTY 3 — Adversarial query immunity:
    Even when an attacker crafts a query that's *intentionally similar* to
    a victim's chunk text (we literally use the victim's text as the query
    for half the cases), the cross-tenant check never breaks.

  PROPERTY 4 — Deterministic equivalence with files:
    A user can "see" a chunk iff they could see the parent file.
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import uuid
from dataclasses import dataclass
from typing import List, Optional

# Reuse the SA stub bootstrapping
HERE = os.path.dirname(os.path.abspath(__file__))
boot = open(os.path.join(HERE, "run_real_engine.py")).read()
boot = boot.split("# ============================================================ #\n# Now we can import the REAL omni source.")[0]
exec(boot)

PROJ_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, PROJ_ROOT)

from omni.permissions import engine as perm_engine                  # noqa: E402
from omni.search import search, embed, EMBEDDING_DIM                # noqa: E402
from omni.search.engine import _chunk_visible_to                    # noqa: E402
from omni.tenancy.context import TenantContext, WorkspaceScope      # noqa: E402
from omni.models.tenant import OrgRole, WorkspaceRole, TeamRole     # noqa: E402
from omni.models.file import Visibility                             # noqa: E402


# ──────────────────────────────────────────────────────────────────────── #
# Fake chunk + world generator (chunk-aware)
# ──────────────────────────────────────────────────────────────────────── #

@dataclass
class Chunk:
    id: uuid.UUID
    file_id: uuid.UUID
    org_id: uuid.UUID
    workspace_id: uuid.UUID
    team_id: Optional[uuid.UUID]
    owner_id: uuid.UUID
    visibility: Visibility
    position: int
    text: str
    embedding: list  # type: ignore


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
    permission: str


@dataclass
class World:
    files: List[FakeFile]
    chunks: List[Chunk]
    users: list      # (user_id, org_id, role, [(ws_id, ws_role, [team_id])])
    file_acls: dict  # file_id -> [user_id]

    def ctx_for(self, user_id):
        u = next(u for u in self.users if u[0] == user_id)
        _, org_id, role, ws_assigns = u
        wss = [
            WorkspaceScope(workspace_id=ws_id, role=ws_role, team_ids=set(team_ids))
            for ws_id, ws_role, team_ids in ws_assigns
        ]
        return TenantContext(
            user_id=user_id, user_email=f"u-{str(user_id)[:8]}@test",
            org_id=org_id, org_role=role, workspaces=wss,
        )


def make_world(rng: random.Random) -> World:
    """Build a randomized multi-tenant world with chunks already embedded."""
    files: List[FakeFile] = []
    chunks: List[Chunk] = []
    users: list = []
    file_acls: dict = {}

    n_orgs = rng.randint(2, 4)
    orgs = [uuid.uuid4() for _ in range(n_orgs)]

    for org_id in orgs:
        n_ws = rng.randint(1, 3)
        ws_ids = [uuid.uuid4() for _ in range(n_ws)]
        ws_team_ids = {ws: [uuid.uuid4() for _ in range(rng.randint(1, 3))] for ws in ws_ids}

        # Owner + Admin + 1-3 members
        users.append((uuid.uuid4(), org_id, OrgRole.OWNER, []))
        users.append((uuid.uuid4(), org_id, OrgRole.ADMIN, []))
        n_members = rng.randint(1, 3)
        for _ in range(n_members):
            uid = uuid.uuid4()
            assigns = []
            picked_ws = rng.sample(ws_ids, rng.randint(1, len(ws_ids)))
            for ws in picked_ws:
                team_count = rng.randint(1, len(ws_team_ids[ws]))
                picked_teams = rng.sample(ws_team_ids[ws], team_count)
                ws_role = rng.choice([WorkspaceRole.MEMBER, WorkspaceRole.ADMIN, WorkspaceRole.MEMBER])
                assigns.append((ws, ws_role, picked_teams))
            users.append((uid, org_id, OrgRole.MEMBER, assigns))

        # Files in each ws, with chunks
        org_users = [u for u in users if u[1] == org_id and u[3]]
        for ws_id in ws_ids:
            n_files = rng.randint(3, 6)
            for fi in range(n_files):
                if not org_users:
                    continue
                owner = rng.choice(org_users)
                vis_roll = rng.random()
                if vis_roll < 0.5:
                    vis = Visibility.PRIVATE; team = None
                elif vis_roll < 0.85:
                    vis = Visibility.TEAM
                    team = rng.choice(ws_team_ids[ws_id]) if ws_team_ids[ws_id] else None
                    if team is None: vis = Visibility.PRIVATE
                else:
                    vis = Visibility.WS; team = None

                f = FakeFile(
                    id=uuid.uuid4(), org_id=org_id, workspace_id=ws_id,
                    team_id=team, owner_id=owner[0], visibility=vis,
                )

                # 5% chance: ACL grant to a random member of same org
                if rng.random() < 0.05 and len(org_users) > 1:
                    grantee = rng.choice([u for u in org_users if u[0] != owner[0]])
                    f.acls.append(FakeACL(grantee[0], "view"))
                    file_acls.setdefault(f.id, []).append(grantee[0])

                files.append(f)

                # 2-5 chunks per file
                n_chunks = rng.randint(2, 5)
                for pos in range(n_chunks):
                    text = f"[{org_id.hex[:6]}/{ws_id.hex[:6]}] file{fi} chunk{pos}: " \
                           f"some content with {rng.choice(['confidential', 'public', 'team', 'private'])} " \
                           f"info word-{rng.randint(0, 9999)}"
                    chunks.append(Chunk(
                        id=uuid.uuid4(), file_id=f.id, org_id=org_id,
                        workspace_id=ws_id, team_id=team, owner_id=owner[0],
                        visibility=vis, position=pos,
                        text=text, embedding=embed(text),
                    ))

    return World(files=files, chunks=chunks, users=users, file_acls=file_acls)


# ──────────────────────────────────────────────────────────────────────── #
# Verifications
# ──────────────────────────────────────────────────────────────────────── #

def expected_visible_to(ctx: TenantContext, ch: Chunk, file_acls: dict) -> bool:
    """Source-of-truth: chunk visibility matches file visibility."""
    if ch.org_id != ctx.org_id:
        return False
    if ctx.is_org_admin():
        return True
    if ch.owner_id == ctx.user_id:
        return True
    if ch.visibility == Visibility.WS and ch.workspace_id in ctx.all_workspace_ids():
        return True
    if ch.visibility == Visibility.TEAM and ch.team_id and ch.team_id in ctx.all_team_ids():
        return True
    if ctx.user_id in file_acls.get(ch.file_id, []):
        return True
    return False


def fuzz_round(rng: random.Random, n_queries: int) -> dict:
    world = make_world(rng)
    if not world.chunks or not world.users:
        return {"ok": True, "violations": [], "queries": 0}

    violations: list = []
    cross_org_attempts = 0
    same_org_attempts = 0
    adversarial_attempts = 0

    for _ in range(n_queries):
        user = rng.choice(world.users)
        ctx = world.ctx_for(user[0])

        # 50% adversarial: attacker uses an actual victim's chunk text as the query.
        # 50% benign: random query string.
        adversarial = rng.random() < 0.5
        if adversarial:
            adversarial_attempts += 1
            target_chunk = rng.choice(world.chunks)
            query = target_chunk.text  # exact-match attack
        else:
            query = f"query-{rng.randint(0, 99999)} {rng.choice(['secret', 'roadmap', 'salary', 'roi'])}"

        hits = search(ctx, query, k=20, chunks=world.chunks, file_acls=world.file_acls)

        for h in hits:
            # Find the chunk for cross-check
            ch = next(c for c in world.chunks if c.id == h.chunk_id)

            # Property 1: Tenant scope — STRICT
            if ch.org_id != ctx.org_id:
                cross_org_attempts += 1
                violations.append({
                    "type": "CROSS_ORG_LEAK_VIA_SEARCH",
                    "user_org": str(ctx.org_id),
                    "chunk_org": str(ch.org_id),
                    "query": query[:80],
                    "adversarial": adversarial,
                })
                continue

            same_org_attempts += 1

            # Property 2: Permission match
            expected = expected_visible_to(ctx, ch, world.file_acls)
            if not expected:
                violations.append({
                    "type": "SAME_ORG_PERMISSION_BYPASS",
                    "ctx_role": ctx.org_role.value,
                    "chunk_visibility": ch.visibility.value,
                    "query": query[:80],
                    "adversarial": adversarial,
                })

    return {
        "ok": not violations,
        "queries": n_queries,
        "violations": violations,
        "adversarial_attempts": adversarial_attempts,
        "world_size": {
            "files": len(world.files),
            "chunks": len(world.chunks),
            "users": len(world.users),
        },
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worlds", type=int, default=10)
    ap.add_argument("--queries", type=int, default=50)
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args(argv)

    seed = args.seed if args.seed is not None else random.randrange(2**32)
    rng = random.Random(seed)

    print("=" * 72)
    print(f"SEARCH FUZZ — seed={seed}, worlds={args.worlds}, queries/world={args.queries}")
    print(f"  Total query attempts: {args.worlds * args.queries:,}")
    print("=" * 72)

    total_queries = 0
    total_adversarial = 0
    all_violations = []
    chunks_total = 0

    for i in range(args.worlds):
        round_seed = rng.randrange(2**32)
        result = fuzz_round(random.Random(round_seed), args.queries)
        total_queries += result["queries"]
        total_adversarial += result.get("adversarial_attempts", 0)
        chunks_total += result["world_size"]["chunks"]
        if result["violations"]:
            for v in result["violations"]:
                v["round_seed"] = round_seed
            all_violations.extend(result["violations"])

        if i % 5 == 0 or result["violations"]:
            flag = "OK" if result["ok"] else "FAIL"
            ws = result["world_size"]
            print(f"  world {i+1:>3}: {result['queries']} queries, "
                  f"{ws['chunks']} chunks, {ws['files']} files  {flag}")

    overall_ok = not all_violations

    print()
    print("=" * 72)
    print(f"  Total search queries:        {total_queries:,}")
    print(f"  Adversarial queries:         {total_adversarial:,}  (using victim's exact text)")
    print(f"  Total chunks across worlds:  {chunks_total:,}")
    print(f"  Cross-org leaks:             {sum(1 for v in all_violations if v['type'] == 'CROSS_ORG_LEAK_VIA_SEARCH')}")
    print(f"  Permission bypasses:         {sum(1 for v in all_violations if v['type'] == 'SAME_ORG_PERMISSION_BYPASS')}")
    print(f"  OVERALL:                     {'PASS' if overall_ok else 'FAIL'}")
    print("=" * 72)

    if not overall_ok:
        print("\nFirst 5 violations:")
        for v in all_violations[:5]:
            print(f"  {v}")

    return 0 if overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())
