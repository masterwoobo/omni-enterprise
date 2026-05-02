"""Storage abstraction.

Two backends in Phase 2:
  - LocalDiskStorage  — dev / docker-compose
  - S3Storage         — prod (Phase 2 OMNI-003)

Selection driven by `OMNI_STORAGE_BACKEND` env var (default `local`).

Usage:
    from omni.storage import get_storage
    s = get_storage()
    ref = s.put(sha256, file_obj, content_type="application/pdf")
    blob = s.get(sha256)
    url = s.presigned_url(sha256, download_filename="report.pdf")
"""
from __future__ import annotations

import os
from typing import Optional

from omni.storage.base import StorageBackend, StorageRef
from omni.storage.exceptions import (
    BlobNotFound,
    StorageError,
    RegionMismatch,
    QuotaExceeded,
)
from omni.storage.local import LocalDiskStorage


__all__ = [
    "StorageBackend",
    "StorageRef",
    "BlobNotFound",
    "StorageError",
    "RegionMismatch",
    "QuotaExceeded",
    "LocalDiskStorage",
    "get_storage",
]


_storage_instance: Optional[StorageBackend] = None


def get_storage() -> StorageBackend:
    """Process-wide storage backend selected by env."""
    global _storage_instance
    if _storage_instance is not None:
        return _storage_instance

    backend = os.environ.get("OMNI_STORAGE_BACKEND", "local").lower()
    if backend == "local":
        root = os.environ.get("OMNI_STORAGE_LOCAL_ROOT", "./var/storage")
        _storage_instance = LocalDiskStorage(root=root)
    elif backend == "s3":
        # Lazy import — boto3 only required if S3 is selected.
        from omni.storage.s3 import S3Storage  # noqa: F401  Phase 2 OMNI-003
        raise StorageError("S3Storage not yet implemented (Phase 2 OMNI-003)")
    else:
        raise StorageError(f"unknown OMNI_STORAGE_BACKEND={backend!r}")

    return _storage_instance


def reset_storage_for_tests() -> None:
    """Test-only: drop the cached instance so env changes take effect."""
    global _storage_instance
    _storage_instance = None
