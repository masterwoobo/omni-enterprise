"""StorageBackend Protocol.

This is the contract every backend must satisfy. Callers in API + ingest
should hold a `StorageBackend`, never a concrete implementation.

The interface is deliberately small (5 methods) so swapping backends in
Phase 2 (S3 / MinIO / Azure Blob) is a one-class change.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import BinaryIO, Optional, Protocol


@dataclass(frozen=True)
class StorageRef:
    """Result of a successful put().

    Carries enough info to:
      - locate the blob later (sha256 + backend_url)
      - record bytes_written for quota / billing accounting
      - replay content_type to the next layer
      - signal `dedup_hit=True` when the blob already existed
    """
    sha256: str
    bytes_written: int
    content_type: str | None
    backend_url: str
    dedup_hit: bool = False


class StorageBackend(Protocol):
    """Storage contract.

    Every method either succeeds or raises a `StorageError` subclass.
    Implementations MUST be thread-safe (FastAPI may call them from a
    threadpool worker).
    """

    def put(
        self,
        sha256: str,
        data: BinaryIO,
        *,
        content_type: Optional[str] = None,
        size_hint: Optional[int] = None,
    ) -> StorageRef:
        """Store `data` under `sha256`.

        Idempotent: putting the same sha256 twice is a no-op on the second
        call (returns the original StorageRef with `dedup_hit=True`).

        The implementation SHOULD verify that the bytes hashed match
        `sha256`; mismatched data raises StorageError.
        """
        ...

    def get(self, sha256: str) -> BinaryIO:
        """Return a readable stream for the blob.

        Caller is responsible for closing. Raises `BlobNotFound` if absent.
        """
        ...

    def exists(self, sha256: str) -> bool:
        """True iff the blob is reachable. Never raises BlobNotFound."""
        ...

    def delete(self, sha256: str) -> None:
        """Remove the blob. Idempotent — deleting an absent blob is OK.

        Raises StorageError on backend errors but not on missing blobs.
        """
        ...

    def presigned_url(
        self,
        sha256: str,
        *,
        expires_in: int = 300,
        download_filename: Optional[str] = None,
    ) -> str:
        """Return a short-lived URL the client can fetch directly.

        For local dev, this returns a HMAC-signed `/_storage/<sha>?...` URL
        that the API serves. For S3, it's a presigned GET.

        Raises `BlobNotFound` if the blob doesn't exist.
        """
        ...
