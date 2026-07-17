"""Object storage seam: binary blobs addressed by content hash (spec 02 §2).

The filesystem implementation stores blobs under ``<data-dir>/blobs`` sharded by the first
bytes of their SHA-256 digest. The Azure Blob Storage implementation (post-v1.0.0) satisfies
the same :class:`BlobStore` protocol; call sites never learn which is in play.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class BlobStore(Protocol):
    """Content-addressed binary blob storage."""

    def put(self, data: bytes) -> str:
        """Store ``data``, returning its content-hash digest (the address)."""
        ...

    def get(self, digest: str) -> bytes:
        """Return the bytes stored under ``digest``. Raises ``KeyError`` if absent."""
        ...

    def exists(self, digest: str) -> bool:
        """True iff a blob with ``digest`` is present."""
        ...


def content_digest(data: bytes) -> str:
    """The canonical content address for a blob: its lowercase hex SHA-256."""
    return hashlib.sha256(data).hexdigest()


class FilesystemBlobStore:
    """A :class:`BlobStore` backed by files under one directory (local stand-in for Blob)."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _path_for(self, digest: str) -> Path:
        # Shard by the first two hex chars to keep directories from growing unbounded.
        return self.root / digest[:2] / digest

    def put(self, data: bytes) -> str:
        digest = content_digest(data)
        path = self._path_for(digest)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            # Content-addressed: identical bytes dedupe to the same path.
            path.write_bytes(data)
        return digest

    def get(self, digest: str) -> bytes:
        path = self._path_for(digest)
        try:
            return path.read_bytes()
        except FileNotFoundError as exc:
            raise KeyError(digest) from exc

    def exists(self, digest: str) -> bool:
        return self._path_for(digest).exists()
