# Omni Phase 2 Sprint 1 — Tickets

> M1 模块（文件存储）的 sprint-1 工单。10 张票，5 工作日 × 2 后端 = 10 人日，目标 W2 末完成。
>
> 每张票均可直接粘到 Jira / Linear / GitHub Issues。复制 `## OMNI-001` 块即可。

---

## Sprint 总览

| 字段 | 值 |
|---|---|
| Sprint | Phase 2 / Sprint 1 |
| Module | M1 — File Storage |
| Goal | 真实文件可上传/下载，对象存储抽象支持本地 + S3 |
| Capacity | 10 人日（2× backend × 5 days）|
| Definition of Done | 跨租户上传/下载有审计、p95 上传 200MB 文件 < 10s、单元测试覆盖关键路径 |
| Demo | Sprint 末尾给 PM/CTO 演示：Alice 上传 → Bob 看不到 → Alice 改 visibility=team → Bob 看到 |

依赖关系：

```
OMNI-001 (storage abstraction) ──┬─→ OMNI-002 (local impl)  ──┐
                                 └─→ OMNI-003 (S3 impl) ──────┤
                                                              ├─→ OMNI-005 (upload route)
                                 OMNI-004 (sha256 dedup) ─────┘         │
                                                                        ├─→ OMNI-006 (download route)
                                                                        ├─→ OMNI-007 (presigned URL)
                                                                        ├─→ OMNI-008 (audit hooks)
                                                                        ├─→ OMNI-009 (tests)
                                                                        └─→ OMNI-010 (docs + demo)
```

---

## OMNI-001 — Storage abstraction interface

**Type:** Task
**Estimate:** 4h
**Owner:** Backend Lead
**Labels:** `phase-2`, `m1`, `architecture`

### Description
Define the abstract `StorageBackend` interface so local-disk and S3 share the same calling convention. All callers will hit `StorageBackend`, never the concrete impl.

### Files
- `omni/storage/__init__.py` (new)
- `omni/storage/base.py` (new — Protocol class)
- `omni/storage/exceptions.py` (new — `BlobNotFound`, `StorageError`)

### Methods to define
```python
class StorageBackend(Protocol):
    def put(self, sha256: str, data: BinaryIO, *, content_type: str | None = None) -> StorageRef
    def get(self, sha256: str) -> BinaryIO
    def exists(self, sha256: str) -> bool
    def delete(self, sha256: str) -> None
    def presigned_url(self, sha256: str, *, expires_in: int = 3600, download_filename: str | None = None) -> str
```

### Acceptance criteria
- [ ] `from omni.storage import StorageBackend` imports
- [ ] All five methods type-annotated and documented
- [ ] `StorageRef` dataclass returned by `put()` carries `sha256`, `bytes_written`, `content_type`, `backend_url`
- [ ] `BlobNotFound` raised by `get/delete/presigned_url` when sha256 doesn't exist
- [ ] Selection driven by `OMNI_STORAGE_BACKEND` env var (default `local`)

---

## OMNI-002 — LocalDiskStorage implementation

**Type:** Task
**Estimate:** 6h
**Depends on:** OMNI-001
**Labels:** `phase-2`, `m1`, `dev-only`

### Description
Implement `StorageBackend` on the local filesystem. Used in dev / docker-compose. Storage layout `/<root>/<sha256[:2]>/<sha256>`.

### Files
- `omni/storage/local.py` (new)

### Acceptance criteria
- [ ] `put()` is atomic (write-to-tmp-then-rename within the same FS)
- [ ] `put()` re-uploading the same sha256 returns success without rewrite
- [ ] `presigned_url()` returns a `file://` URL for dev (or short-lived HMAC signed `/storage/<sha>?sig=...&exp=...` if served via API)
- [ ] `delete()` is idempotent
- [ ] Storage root configurable via `OMNI_STORAGE_LOCAL_ROOT` env (default `./var/storage`)
- [ ] Unit tests: 6 cases covering all 5 methods + concurrent put

---

## OMNI-003 — S3Storage implementation

**Type:** Task
**Estimate:** 8h
**Depends on:** OMNI-001
**Labels:** `phase-2`, `m1`, `prod`

### Description
Implement `StorageBackend` against S3 (or any S3-compatible: MinIO, R2, GCS via interop, OSS).

### Files
- `omni/storage/s3.py` (new)

### Acceptance criteria
- [ ] Uses boto3 with environment-pinned credentials (no hardcode)
- [ ] Bucket selectable via `OMNI_STORAGE_S3_BUCKET`; region via `OMNI_STORAGE_S3_REGION`
- [ ] Object key layout: `<org_id>/<sha256[:2]>/<sha256>` (org-scoped → simplifies bucket policies)
- [ ] Server-side encryption: SSE-KMS using `OMNI_STORAGE_S3_KMS_KEY_ARN` (required if env=prod)
- [ ] `presigned_url()` returns 7-day max signed GET; download filename via `response-content-disposition`
- [ ] Bucket region MUST match Org's `region` field — code asserts before put; mismatch raises `RegionMismatch`
- [ ] Integration test runs against MinIO in CI

### Out of scope (deferred)
- Multi-bucket per Org (Phase 3 if customer requests)
- Cross-region replication

---

## OMNI-004 — SHA256 streaming computation + deduplication

**Type:** Task
**Estimate:** 4h
**Depends on:** OMNI-001
**Labels:** `phase-2`, `m1`

### Description
Compute SHA256 while streaming uploads, without buffering the entire file in memory. On hit, skip storage write but still create a new `File` record (a different File can point to the same blob).

### Files
- `omni/storage/sha_stream.py` (new helper)
- `omni/api/files_router.py` (modify upload handler — see OMNI-005)

### Acceptance criteria
- [ ] 1GB file ingested with peak RSS < 50 MB above baseline
- [ ] Dedup hit recorded as `dedup=true` in audit log details
- [ ] Tests: stream + hash matches `hashlib.sha256(b"...").hexdigest()`
- [ ] Tests: 100 concurrent uploads of same file create 100 File records but 1 blob

---

## OMNI-005 — POST /files/upload endpoint

**Type:** Story
**Estimate:** 8h
**Depends on:** OMNI-002, OMNI-003, OMNI-004
**Labels:** `phase-2`, `m1`, `api`

### Description
Real multipart upload endpoint. Replaces the Phase 1 placeholder that just registers metadata.

### Files
- `omni/api/files_router.py` (replace `register_file` with multipart upload)
- `omni/api/deps.py` (add `get_storage` dependency)

### Request
```
POST /api/files/upload
Headers: Authorization: Bearer <jwt>
        X-Workspace-Id: <uuid>
Form fields:
  - file:        binary
  - team_id:     uuid (optional)
  - visibility:  private | team | ws  (default = org.default_visibility)
  - tags:        json array (optional)
```

### Acceptance criteria
- [ ] Permission check: `Action.FILE_UPLOAD` against target workspace
- [ ] visibility=team requires team_id and user is member of that team
- [ ] visibility=ws requires WS Admin or Org Admin (uses existing `permissions.check`)
- [ ] Stream-to-storage: never buffers full body in memory
- [ ] On success returns `FileOut` with new file's id and presigned download URL
- [ ] Empty file (size=0) → 400
- [ ] File > 1GB → 413
- [ ] Mime sniff via libmagic (fallback to client-provided header)
- [ ] Audit row written with `action="file.upload"`, details include sha256, size, visibility, dedup flag

---

## OMNI-006 — GET /files/{id}/download endpoint

**Type:** Story
**Estimate:** 5h
**Depends on:** OMNI-005
**Labels:** `phase-2`, `m1`, `api`

### Description
Download requires `FILE_DOWNLOAD` permission. Returns a 302 redirect to a short-lived presigned URL (S3) or streams directly (local).

### Files
- `omni/api/files_router.py`

### Acceptance criteria
- [ ] Uses `get_file_or_404` dep — caller must already pass visible_files_filter (no permission bypass)
- [ ] `permissions.check(ctx, Action.FILE_DOWNLOAD, file)` invoked explicitly (not just view)
- [ ] Presigned URL TTL configurable, default 5 minutes
- [ ] Audit row written **before** redirect (otherwise lost on bounce)
- [ ] Range request support for resumable downloads (S3 native; local backend issues 206)
- [ ] HEAD method also supported (returns size + mime, no audit)
- [ ] Soft-deleted file returns 404 (not 403; don't leak existence)

---

## OMNI-007 — Per-org KMS key wiring + region lock

**Type:** Task
**Estimate:** 6h
**Depends on:** OMNI-003
**Labels:** `phase-2`, `m1`, `security`

### Description
Each Org pins to a region at first upload. After that, region cannot be silently changed. SSE-KMS uses an Org-scoped DEK so cross-org decryption is impossible even with full bucket access.

### Files
- `omni/models/tenant.py` (already has region + region_locked_at; populate on first upload)
- `omni/storage/s3.py` (verify region match)
- `omni/storage/kms.py` (new — DEK provisioning per Org)

### Acceptance criteria
- [ ] First successful upload sets `org.region_locked_at = now()` if NULL
- [ ] Subsequent uploads to a different bucket region → `RegionMismatch`
- [ ] Each Org has a distinct DEK (KMS key alias `omni/<org_id>`)
- [ ] BYOK: if Org config has `kms_key_arn_override`, use customer's key
- [ ] Test: write file, then attempt to fetch with another Org's KMS context → fails

---

## OMNI-008 — Audit + budget hooks for upload/download

**Type:** Task
**Estimate:** 4h
**Depends on:** OMNI-005, OMNI-006
**Labels:** `phase-2`, `m1`, `governance`

### Description
Centralize audit + budget enforcement around blob operations. Per-Org monthly upload quota optional.

### Files
- `omni/audit/logger.py` (extend with `log_blob_op` helper)
- `omni/storage/quota.py` (new — `check_quota()` raises `QuotaExceeded`)

### Acceptance criteria
- [ ] Every PUT and successful download writes audit
- [ ] `org.upload_quota_bytes_per_month` (nullable; None = unlimited) enforced before put
- [ ] Quota exceedance returns 429 with `retry_after_seconds`
- [ ] Audit details redact: filename if marked sensitive, no body content
- [ ] Test: 11th upload over a 10-byte quota → 429

---

## OMNI-009 — Test suite for M1

**Type:** Task
**Estimate:** 8h
**Depends on:** OMNI-005, OMNI-006, OMNI-007, OMNI-008
**Labels:** `phase-2`, `m1`, `tests`

### Description
Layered tests covering happy paths and the 8 ways things can go wrong.

### Files
- `tests/test_storage_local.py` (new)
- `tests/test_storage_s3.py` (new — uses MinIO in CI)
- `tests/test_upload_route.py` (new — FastAPI TestClient)
- `tests/test_cross_tenant_blob.py` (new — KEY TEST)

### Acceptance criteria — `test_cross_tenant_blob.py` (must include)
- [ ] User A in Org A uploads file with sha=X
- [ ] User B in Org B knows sha=X (e.g. they hashed the same file)
- [ ] Direct GET /files/{id} for Org A's file ID using B's token → 404 (not 403)
- [ ] B uploading the same content creates a separate File record
- [ ] B's download returns B's blob, not A's (verify by reading bytes)
- [ ] Even if storage layout collides physically (S3 key includes org_id, so it shouldn't), verify decryption fails on cross-org

### Other coverage
- [ ] 100 concurrent uploads — no FK violation, dedup works
- [ ] Upload of 0 bytes → 400
- [ ] Upload > 1GB → 413
- [ ] Resumable download via Range header
- [ ] Quota exceeded → 429

---

## OMNI-010 — Documentation + Sprint demo

**Type:** Task
**Estimate:** 3h
**Depends on:** OMNI-009
**Labels:** `phase-2`, `m1`, `docs`

### Description
Write the API doc page for upload/download, update README with new env vars, prepare a 10-minute Sprint demo.

### Files
- `docs/api/files.md` (new)
- `README.md` (update env vars section)
- `docs/demos/sprint1-storage.md` (new — demo script)

### Acceptance criteria
- [ ] `docs/api/files.md` covers POST upload + GET download with curl examples
- [ ] README documents new env vars: `OMNI_STORAGE_BACKEND`, `OMNI_STORAGE_LOCAL_ROOT`, `OMNI_STORAGE_S3_*`
- [ ] Demo script: walk-through that PM/CTO can read along with — Alice uploads, Bob can't see, Alice changes visibility, Bob now sees, Bob downloads, audit log shows everything
- [ ] Demo recorded as 5-min asciinema if possible

---

## Sprint capacity

```
Backend Lead (1.0 FTE × 5d = 40h):
  OMNI-001 (4h)  OMNI-003 (8h)  OMNI-007 (6h)  OMNI-009 (8h)  OMNI-010 (3h) = 29h
  buffer: 11h for code review + interruption

Backend SWE (1.0 FTE × 5d = 40h):
  OMNI-002 (6h)  OMNI-004 (4h)  OMNI-005 (8h)  OMNI-006 (5h)  OMNI-008 (4h) = 27h
  buffer: 13h for spillover from peer's tickets
```

**Realistic delivery confidence: 75%** (10 tickets in 5 days is tight; OMNI-003 and OMNI-007 are biggest risks.)

---

## Sprint Definition of Done

- [ ] All 10 tickets `Done`
- [ ] CI green on `main` (smoke + unit + integration + guardrails + new M1 jobs)
- [ ] Cross-tenant blob test (OMNI-009) passes both with local and S3 backends
- [ ] PM/CTO has watched the demo and signed off
- [ ] Sprint retrospective scheduled: what surprised us, what we'd cut, what to bring forward

---

## Out of scope for Sprint 1 (Sprint 2+)

- Image previews / thumbnails
- Antivirus scanning hook
- Server-side compression
- Webhook on upload completion
- Bulk upload UI

---

> **Sprint 1 给 Phase 2 装上心跳。把"文件能进去、能出来、且只能被对的人看到"做扎实，
> 后面所有摄入/搜索/LLM 才有意义。**
