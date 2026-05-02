"""LocalDiskStorage — for dev / docker-compose.

Layout:
    <root>/
      ab/
        abcdef0123...   ← file content, sha256-named (no extension on disk)

Atomicity:
  - put() writes to <root>/.tmp/<random>.partial then renames into place.
  - rename within the same FS is atomic on POSIX.
  - Concurrent puts of the same sha256 are safe: the loser's tmp file is
    cleaned up (or simply not renamed because the destination already exists).

Hash verification:
  - put() streams data through sha256 in 64KB chunks. If the computed hash
    doesn't match the claimed `sha256` parameter, the blob is rejected and
    the partial file is removed.

Presigned URLs:
  - For dev, presigned_url returns `/_storage/<sha>?exp=...&sig=...` where
    sig is HMAC-SHA256(secret, f"{sha}.{exp}"). The /storage handler
    verifies before streaming.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import BinaryIO, Optional

from omni.storage.base import StorageBackend, StorageRef
from omni.storage.exceptions import BlobNotFound, StorageError


log = logging.getLogger("omni.storage.local")

_CHUNK = 64 * 1024


class LocalDiskStorage:
    """Implements `StorageBackend` against the local filesystem."""

    def __init__(self, root: str | os.PathLike, *, hmac_secret: Optional[str] = None):
        self._root = Path(root).resolve()
        self._root.mkdir(parents=True, exist_ok=True)
        self._tmp = self._root / ".tmp"
        self._tmp.mkdir(parents=True, exist_ok=True)
        # HMAC secret for presigned URLs. Defaults to a process-local random
        # value; in prod you'd want a stable env-loaded secret so URLs survive
        # restarts. Short-lived URLs (5 min) make this rarely matter.
        self._hmac_secret = (hmac_secret or os.environ.get("OMNI_STORAGE_LOCAL_HMAC")
                             or secrets.token_hex(32))
        # Process-wide lock so concurrent put() of the same sha is sequenced
        # cheaply. (For multi-process, the rename atomicity already protects.)
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    # ──────────────────────────────────────────────────────────────────── #
    # Internal helpers
    # ──────────────────────────────────────────────────────────────────── #

    def _path_for(self, sha256: str) -> Path:
        if len(sha256) != 64:
            raise StorageError(f"sha256 must be 64 hex chars, got {len(sha256)}")
        return self._root / sha256[:2] / sha256

    def _sha_lock(self, sha256: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._locks.get(sha256)
            if lock is None:
                lock = threading.Lock()
                self._locks[sha256] = lock
            return lock

    # ──────────────────────────────────────────────────────────────────── #
    # StorageBackend protocol
    # ──────────────────────────────────────────────────────────────────── #

    def put(
        self,
        sha256: str,
        data: BinaryIO,
        *,
        content_type: Optional[str] = None,
        size_hint: Optional[int] = None,
    ) -> StorageRef:
        sha256 = sha256.lower()
        target = self._path_for(sha256)

        with self._sha_lock(sha256):
            # Dedup short-circuit
            if target.exists():
                return StorageRef(
                    sha256=sha256,
                    bytes_written=target.stat().st_size,
                    content_type=content_type,
                    backend_url=f"file://{target}",
                    dedup_hit=True,
                )

            target.parent.mkdir(parents=True, exist_ok=True)

            # Stream → tmp → hash-verify → atomic rename
            tmp_name = f"{sha256}-{secrets.token_hex(8)}.partial"
            tmp_path = self._tmp / tmp_name
            hasher = hashlib.sha256()
            bytes_written = 0
            try:
                with tmp_path.open("wb") as out:
                    while True:
                        chunk = data.read(_CHUNK)
                        if not chunk:
                            break
                        if isinstance(chunk, str):
                            chunk = chunk.encode()
                        hasher.update(chunk)
                        out.write(chunk)
                        bytes_written += len(chunk)

                computed = hasher.hexdigest()
                if computed != sha256:
                    raise StorageError(
                        f"hash mismatch: caller claimed {sha256[:12]}…, "
                        f"actual {computed[:12]}…"
                    )

                # Race: someone else may have created `target` while we were
                # streaming. Atomic-but-conditional rename via os.link first.
                try:
                    # POSIX: link is atomic and fails if dest exists
                    os.link(tmp_path, target)
                    tmp_path.unlink()
                except FileExistsError:
                    # Another writer beat us — the destination is correct, drop our tmp
                    tmp_path.unlink()
                except OSError:
                    # Cross-device link or other; fall back to rename
                    if not target.exists():
                        os.replace(tmp_path, target)
                    else:
                        tmp_path.unlink(missing_ok=True)

            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise

            return StorageRef(
                sha256=sha256,
                bytes_written=bytes_written,
                content_type=content_type,
                backend_url=f"file://{target}",
                dedup_hit=False,
            )

    def get(self, sha256: str) -> BinaryIO:
        sha256 = sha256.lower()
        p = self._path_for(sha256)
        if not p.exists():
            raise BlobNotFound(sha256)
        return p.open("rb")

    def exists(self, sha256: str) -> bool:
        try:
            return self._path_for(sha256.lower()).exists()
        except StorageError:
            return False

    def delete(self, sha256: str) -> None:
        sha256 = sha256.lower()
        p = self._path_for(sha256)
        with self._sha_lock(sha256):
            try:
                p.unlink()
            except FileNotFoundError:
                pass  # idempotent

    def presigned_url(
        self,
        sha256: str,
        *,
        expires_in: int = 300,
        download_filename: Optional[str] = None,
    ) -> str:
        sha256 = sha256.lower()
        if not self.exists(sha256):
            raise BlobNotFound(sha256)
        exp = int(time.time()) + max(1, int(expires_in))
        msg = f"{sha256}.{exp}".encode()
        sig = hmac.new(self._hmac_secret.encode(), msg, hashlib.sha256).hexdigest()
        url = f"/_storage/{sha256}?exp={exp}&sig={sig}"
        if download_filename:
            # URL-encode is keep-it-simple here; real impl would use urllib.parse
            url += f"&filename={download_filename}"
        return url

    # ──────────────────────────────────────────────────────────────────── #
    # Verification helper for the API handler
    # ──────────────────────────────────────────────────────────────────── #

    def verify_signed_url(self, sha256: str, exp: int, sig: str) -> bool:
        """Constant-time check used by the /_storage/{sha} handler."""
        if exp < int(time.time()):
            return False
        msg = f"{sha256.lower()}.{exp}".encode()
        expected = hmac.new(self._hmac_secret.encode(), msg, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig)

    # ──────────────────────────────────────────────────────────────────── #
    # Test helper
    # ──────────────────────────────────────────────────────────────────── #

    def wipe_for_tests(self) -> None:
        """Delete everything under root. Refuses if root looks like a real path."""
        if "/var/storage" not in str(self._root) and "/tmp" not in str(self._root):
            raise StorageError(f"refuse to wipe non-test path: {self._root}")
        shutil.rmtree(self._root, ignore_errors=True)
        self._root.mkdir(parents=True, exist_ok=True)
        self._tmp = self._root / ".tmp"
        self._tmp.mkdir(parents=True, exist_ok=True)
