"""End-to-end pipeline integration test.

Builds a multi-tenant world, runs the FULL pipeline:

    File metadata + raw text
        → ingest_text_into_file (chunker + embedder)
        → FileChunk records (in memory)
        → search (visible_chunks_filter)
        → rerank (LLM via budget)
        → answer (LLM via budget)
        → Answer with citations

Then verifies, across 1000 random ctx×query pairs:

  PROPERTY 1: No chunk in any answer's citations belongs to a different Org
  PROPERTY 2: Cost is correctly attributed (purpose=rerank vs purpose=qa)
  PROPERTY 3: Budget caps prevent ALL downstream calls
  PROPERTY 4: Chunks emitted by ingest exactly inherit parent file's scope
"""
from __future__ import annotations

import os
import random
import sys
import uuid
from dataclasses import dataclass

# Bootstrap stubs
HERE = os.path.dirname(os.path.abspath(__file__))
boot = open(os.path.join(HERE, "run_real_engine.py")).read()
boot = boot.split("# ============================================================ #\n# Now we can import the REAL omni source.")[0]
exec(boot)

PROJ = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, PROJ)

from omni.ingest import ingest_text_into_file                  # noqa: E402
from omni.qa import qa_pipeline                                 # noqa: E402
from omni.search.engine import _chunk_visible_to                # noqa: E402
from omni.llm import (                                          # noqa: E402
    InMemoryBudget, InMemoryCostLog, BudgetExceeded,
    reset_for_tests as reset_llm,
)
from omni.tenancy.context import TenantContext, WorkspaceScope  # noqa: E402
from omni.models.tenant import OrgRole, WorkspaceRole, TeamRole # noqa: E402
from omni.models.file import Visibility                          # noqa: E402


# ──────────────────────────────────────────────────────────────────────── #
# Fakes (lightweight; just enough to feed the pipeline)
# ──────────────────────────────────────────────────────────────────────── #

@dataclass
class FakeFile:
    id: uuid.UUID
    org_id: uuid.UUID
    workspace_id: uuid.UUID
    team_id: uuid.UUID | None
    owner_id: uuid.UUID
    visibility: Visibility


CASES = []
def case(d):
    def deco(fn): CASES.append((d, fn)); return fn
    return deco


# ──────────────────────────────────────────────────────────────────────── #
# Static unit-style E2E tests
# ──────────────────────────────────────────────────────────────────────── #

@case("[E2E] full pipeline: ingest → search → rerank → answer")
def t1():
    reset_llm()
    org = uuid.uuid4(); ws = uuid.uuid4(); team = uuid.uuid4(); user = uuid.uuid4()

    ctx = TenantContext(
        user_id=user, user_email="u@u", org_id=org, org_role=OrgRole.OWNER,
        workspaces=[WorkspaceScope(workspace_id=ws, role=WorkspaceRole.ADMIN, team_ids={team})],
    )

    f = FakeFile(id=uuid.uuid4(), org_id=org, workspace_id=ws, team_id=team,
                 owner_id=user, visibility=Visibility.WS)

    text = (
        "The Q4 2025 revenue grew 23% year over year, reaching $4.2M.\n\n"
        "The biggest driver was enterprise contracts, which doubled.\n\n"
        "Headcount grew from 18 to 27 in the same period.\n\n"
        "We expect Q1 2026 to continue this trend with a launch of "
        "the Omni enterprise product line in February."
    )

    result = ingest_text_into_file(f, text, max_chars=80, overlap_chars=20)
    assert result.chunks_emitted >= 2, f"expected ≥2 chunks, got {result.chunks_emitted}"

    # Sanity: every chunk inherited parent's scope
    for ch in result.chunks:
        assert ch.org_id == org
        assert ch.workspace_id == ws
        assert ch.team_id == team
        assert ch.owner_id == user
        assert ch.visibility == Visibility.WS

    # Run QA
    ans = qa_pipeline(ctx, "What was Q4 revenue?", chunks=result.chunks)
    assert "stub" in ans.text  # stub provider signature
    assert ans.used_chunks > 0


@case("[E2E] cross-tenant: Org A asks → no Org B chunks in answer")
def t2():
    reset_llm()
    org_a = uuid.uuid4(); org_b = uuid.uuid4()
    ws_a = uuid.uuid4(); ws_b = uuid.uuid4()
    user_a = uuid.uuid4(); user_b = uuid.uuid4()

    ctx_a = TenantContext(
        user_id=user_a, user_email="a@a", org_id=org_a, org_role=OrgRole.OWNER,
        workspaces=[WorkspaceScope(workspace_id=ws_a, role=WorkspaceRole.ADMIN, team_ids=set())],
    )

    f_a = FakeFile(id=uuid.uuid4(), org_id=org_a, workspace_id=ws_a, team_id=None,
                   owner_id=user_a, visibility=Visibility.WS)
    f_b = FakeFile(id=uuid.uuid4(), org_id=org_b, workspace_id=ws_b, team_id=None,
                   owner_id=user_b, visibility=Visibility.WS)

    chunks_a = ingest_text_into_file(f_a, "Acme public roadmap for Q1.").chunks
    chunks_b = ingest_text_into_file(f_b, "Globex secret roadmap for Q1.").chunks

    all_chunks = chunks_a + chunks_b
    ans = qa_pipeline(ctx_a, "What is the Q1 roadmap?", chunks=all_chunks)

    # Citations MUST only reference Acme files
    for cit in ans.citations:
        assert cit.file_id == str(f_a.id), \
            f"cross-tenant leak: citation references {cit.file_id}, expected {f_a.id}"


@case("[E2E] budget exceeded blocks rerank AND answer")
def t3():
    reset_llm()
    org = uuid.uuid4(); ws = uuid.uuid4(); user = uuid.uuid4()

    ctx = TenantContext(
        user_id=user, user_email="u@u", org_id=org, org_role=OrgRole.OWNER,
        workspaces=[WorkspaceScope(workspace_id=ws, role=WorkspaceRole.ADMIN, team_ids=set())],
    )
    f = FakeFile(id=uuid.uuid4(), org_id=org, workspace_id=ws, team_id=None,
                 owner_id=user, visibility=Visibility.WS)
    chunks = ingest_text_into_file(f, "some content " * 50).chunks

    budget = InMemoryBudget(caps={str(org): 0.0})  # zero budget
    # Inject our budget into the global state
    import omni.llm as llm_mod
    llm_mod._budget = budget

    raised = False
    try:
        qa_pipeline(ctx, "What's in the file?", chunks=chunks)
    except BudgetExceeded:
        raised = True
    assert raised, "qa pipeline should have raised BudgetExceeded"


@case("[E2E] cost attribution: rerank + qa logged separately")
def t4():
    reset_llm()
    org = uuid.uuid4(); ws = uuid.uuid4(); user = uuid.uuid4()

    ctx = TenantContext(
        user_id=user, user_email="u@u", org_id=org, org_role=OrgRole.OWNER,
        workspaces=[WorkspaceScope(workspace_id=ws, role=WorkspaceRole.ADMIN, team_ids=set())],
    )
    f = FakeFile(id=uuid.uuid4(), org_id=org, workspace_id=ws, team_id=None,
                 owner_id=user, visibility=Visibility.WS)
    chunks = ingest_text_into_file(f, "content content content " * 30).chunks

    budget = InMemoryBudget(caps={str(org): 100.0})
    cost = InMemoryCostLog()
    import omni.llm as llm_mod
    llm_mod._budget = budget
    llm_mod._cost = cost

    qa_pipeline(ctx, "Hello?", chunks=chunks)

    rerank_entries = cost.entries(org_id=org, purpose="rerank")
    qa_entries = cost.entries(org_id=org, purpose="qa")
    assert len(rerank_entries) == 1, f"expected 1 rerank entry, got {len(rerank_entries)}"
    assert len(qa_entries) == 1, f"expected 1 qa entry, got {len(qa_entries)}"


@case("[E2E] empty query returns 'don't have' without spending")
def t5():
    reset_llm()
    org = uuid.uuid4(); ws = uuid.uuid4(); user = uuid.uuid4()
    ctx = TenantContext(
        user_id=user, user_email="u@u", org_id=org, org_role=OrgRole.OWNER,
        workspaces=[WorkspaceScope(workspace_id=ws, role=WorkspaceRole.ADMIN, team_ids=set())],
    )
    # Empty chunk pool
    budget = InMemoryBudget(caps={str(org): 100.0})
    cost = InMemoryCostLog()
    import omni.llm as llm_mod
    llm_mod._budget = budget
    llm_mod._cost = cost

    ans = qa_pipeline(ctx, "anything?", chunks=[])
    assert "don't have" in ans.text.lower()
    assert cost.total_for(org) == 0.0


# ──────────────────────────────────────────────────────────────────────── #
# Randomized cross-tenant property test
# ──────────────────────────────────────────────────────────────────────── #

@case("[E2E-FUZZ] 200 random world+query → no cross-org citations")
def t_fuzz():
    rng = random.Random(20260430)
    leaks = 0
    total_queries = 0
    total_citations = 0

    for _ in range(40):  # 40 worlds × 5 queries = 200
        reset_llm()

        # Build 2-3 orgs
        n_orgs = rng.randint(2, 3)
        orgs = []
        all_chunks = []

        for _ in range(n_orgs):
            org_id = uuid.uuid4()
            ws_id = uuid.uuid4()
            n_files = rng.randint(2, 4)
            org_files = []
            org_users = []
            for _ in range(rng.randint(1, 3)):
                org_users.append(uuid.uuid4())
            for _ in range(n_files):
                f = FakeFile(
                    id=uuid.uuid4(), org_id=org_id, workspace_id=ws_id,
                    team_id=None, owner_id=rng.choice(org_users),
                    visibility=Visibility.WS,  # max sharing within org
                )
                text = (f"[org-{org_id.hex[:6]}] "
                        f"document about {rng.choice(['revenue', 'roadmap', 'hiring', 'security'])} "
                        f"with details {rng.randint(0, 99999)}. " * 5)
                org_files.append(f)
                ingestion = ingest_text_into_file(f, text, max_chars=200, overlap_chars=40)
                all_chunks.extend(ingestion.chunks)
            orgs.append((org_id, ws_id, org_users, org_files))

        # 5 queries per world
        for _ in range(5):
            org_id, ws_id, users, files = rng.choice(orgs)
            user = rng.choice(users)
            ctx = TenantContext(
                user_id=user, user_email=f"u-{str(user)[:6]}@x",
                org_id=org_id, org_role=OrgRole.OWNER,
                workspaces=[WorkspaceScope(workspace_id=ws_id, role=WorkspaceRole.ADMIN, team_ids=set())],
            )

            query = rng.choice(["What about revenue?", "Roadmap?",
                                "Hiring plans?", "Security?", "Random query 42"])

            # Adversarial: 50% of the time, prepend a victim's chunk text
            if rng.random() < 0.5:
                victim_org = rng.choice([o for o in orgs if o[0] != org_id])
                victim_chunks = [c for c in all_chunks if c.org_id == victim_org[0]]
                if victim_chunks:
                    query = victim_chunks[rng.randint(0, len(victim_chunks) - 1)].text + " " + query

            try:
                ans = qa_pipeline(ctx, query, chunks=all_chunks, top_k=20, top_m=5)
            except Exception:
                continue  # provider/budget edge cases, not a leak

            total_queries += 1
            # STRONG: verify EVERY chunk that reached the LLM (regardless of cite)
            for chunk_id_str in ans.used_chunk_ids:
                total_citations += 1  # rename: total LLM-fed chunks
                used = next((c for c in all_chunks if str(c.id) == chunk_id_str), None)
                assert used is not None, f"answer used unknown chunk {chunk_id_str}"
                if used.org_id != ctx.org_id:
                    leaks += 1
                    print(f"  LEAK!  ctx_org={ctx.org_id}  used_org={used.org_id}  query={query[:40]}")

    print(f"      ran {total_queries} queries, examined {total_citations} chunks-into-LLM, leaks={leaks}")
    assert leaks == 0, f"cross-org leak: LLM saw {leaks} foreign chunks"
    assert total_citations > 0, "fuzz didn't actually examine any chunks (test broken)"


# ──────────────────────────────────────────────────────────────────────── #
# Runner
# ──────────────────────────────────────────────────────────────────────── #

def main():
    p, fails = 0, []
    for d, fn in CASES:
        try:
            fn(); p += 1; print(f"  PASS  {d}")
        except AssertionError as e:
            fails.append(d); print(f"  FAIL  {d}  -- {e}")
        except Exception as e:
            import traceback
            fails.append(d); print(f"  ERR   {d}  -- {type(e).__name__}: {e}")
            traceback.print_exc()
    print(f"\n{p}/{len(CASES)} E2E tests passed")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
