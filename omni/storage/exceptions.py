"""Storage exceptions."""
from __future__ import annotations


class StorageError(Exception):
    """Base class for any storage failure."""


class BlobNotFound(StorageError):
    """Requested sha256 doesn't exist in this backend."""

    def __init__(self, sha256: str):
        self.sha256 = sha256
        super().__init__(f"blob not found: {sha256[:12]}…")


class RegionMismatch(StorageError):
    """Bucket region differs from the Org's locked region. Hard fail."""


class QuotaExceeded(StorageError):
    """Org's monthly upload quota exceeded.

    The HTTP layer translates this to 429 with `retry_after_seconds`.
    """

    def __init__(self, used_bytes: int, limit_bytes: int, retry_after_seconds: int):
        self.used_bytes = used_bytes
        self.limit_bytes = limit_bytes
        self.retry_after_seconds = retry_after_seconds
        super().__init__(
            f"quota exceeded: {used_bytes:,}/{limit_bytes:,} bytes; "
            f"retry after {retry_after_seconds}s"
        )
