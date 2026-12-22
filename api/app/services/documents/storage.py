"""The `Storage` interface: raw document bytes are never stored in
Postgres (`documents.storage_path` only ever holds a key into this
interface). `LocalDiskStorage` is the only implementation for now, on a
Docker volume shared between the api and worker services (see
docker-compose.yml's "Phase 1" additions and docs/DECISIONS.md) -- an
S3-backed implementation can be added later behind the same interface
without touching callers.
"""

import asyncio
import uuid
from abc import ABC, abstractmethod
from pathlib import Path, PurePosixPath


class Storage(ABC):
    @abstractmethod
    async def save(
        self, *, tenant_id: uuid.UUID, document_id: uuid.UUID, filename: str, data: bytes
    ) -> str:
        """Persists `data` and returns a storage key (stored as
        `documents.storage_path`); callers never interpret this key
        themselves, only pass it back to `read`/`delete`."""
        raise NotImplementedError

    @abstractmethod
    async def read(self, storage_path: str) -> bytes:
        raise NotImplementedError

    @abstractmethod
    async def delete(self, storage_path: str) -> None:
        """Must not raise if the file is already gone (idempotent)."""
        raise NotImplementedError


def _safe_filename(filename: str) -> str:
    """Strips any path components a client could smuggle in (multipart
    filenames are client-controlled); keeps just the final path segment.
    """
    name = PurePosixPath(filename).name
    return name or "file"


class LocalDiskStorage(Storage):
    def __init__(self, base_dir: str) -> None:
        self._base_dir = Path(base_dir)

    def _path_for(self, storage_path: str) -> Path:
        base = self._base_dir.resolve()
        resolved = (self._base_dir / storage_path).resolve()
        if base not in resolved.parents and resolved != base:
            raise ValueError(f"storage_path escapes base_dir: {storage_path!r}")
        return resolved

    async def save(
        self, *, tenant_id: uuid.UUID, document_id: uuid.UUID, filename: str, data: bytes
    ) -> str:
        storage_path = f"{tenant_id}/{document_id}-{_safe_filename(filename)}"
        target = self._path_for(storage_path)

        def _write() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        await asyncio.to_thread(_write)
        return storage_path

    async def read(self, storage_path: str) -> bytes:
        target = self._path_for(storage_path)
        return await asyncio.to_thread(target.read_bytes)

    async def delete(self, storage_path: str) -> None:
        target = self._path_for(storage_path)

        def _delete() -> None:
            target.unlink(missing_ok=True)

        await asyncio.to_thread(_delete)
