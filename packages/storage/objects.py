"""Private, integrity-checked object storage.

Object keys are generated here, never taken from user input, and carry no meaning
an attacker could guess or steer. Knowing a key grants nothing: callers must first
find the key through a tenant-authorized metadata row.
"""

import hashlib
import os
import re
import secrets
import stat
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol
from uuid import UUID

CHUNK = 1024 * 1024
KEY = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/[0-9a-f]{64}"
)


class StorageError(Exception):
    """The object store could not complete the operation safely."""


class ObjectTooLarge(StorageError):
    """The stream exceeded the caller's byte limit; nothing was kept."""


class IntegrityFailure(StorageError):
    """Stored bytes no longer match the recorded hash or size."""


@dataclass(frozen=True)
class StoredObject:
    key: str
    sha256: str
    size: int


class ObjectStore(Protocol):
    def put(
        self, org_id: UUID, source: BinaryIO, *, max_bytes: int
    ) -> StoredObject: ...

    def read_verified(self, key: str, *, sha256: str, size: int) -> Iterator[bytes]: ...

    def delete(self, key: str) -> None: ...

    def keys(self) -> Iterable[str]: ...


def new_key(org_id: UUID) -> str:
    return f"{org_id}/{secrets.token_hex(32)}"


def checked_key(key: str) -> str:
    if not KEY.fullmatch(key):
        raise StorageError("invalid object key")
    return key


class LocalObjectStore:
    """Files under a private root, written atomically and readable only by this process user."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        mode = stat.S_IMODE(self.root.stat().st_mode)
        if mode & 0o077:
            raise StorageError("artifact root must not be accessible to other users")

    def _path(self, key: str) -> Path:
        path = (self.root / checked_key(key)).resolve()
        if path.parent.parent != self.root:
            raise StorageError("object key escapes the artifact root")
        return path

    def put(self, org_id: UUID, source: BinaryIO, *, max_bytes: int) -> StoredObject:
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")
        key = new_key(org_id)
        path = self._path(key)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        temporary = path.with_name(f".incoming-{secrets.token_hex(16)}")
        digest = hashlib.sha256()
        size = 0
        try:
            descriptor = os.open(
                temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
            )
            with os.fdopen(descriptor, "wb") as output:
                while chunk := source.read(CHUNK):
                    size += len(chunk)
                    if size > max_bytes:
                        raise ObjectTooLarge(f"object exceeds {max_bytes} bytes")
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            os.link(temporary, path)  # Fails rather than overwrite an existing object.
            self._sync_directory(path.parent)
        finally:
            temporary.unlink(missing_ok=True)
        return StoredObject(key, digest.hexdigest(), size)

    def read_verified(self, key: str, *, sha256: str, size: int) -> Iterator[bytes]:
        """Yield the object's bytes, raising IntegrityFailure at the end if they changed.

        Callers that must not act on unverified bytes should buffer or spool the
        stream and use it only after the iterator finishes without error.
        """
        path = self._path(key)
        digest = hashlib.sha256()
        seen = 0
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            raise IntegrityFailure("stored object is missing") from None
        with os.fdopen(descriptor, "rb") as source:
            while chunk := source.read(CHUNK):
                seen += len(chunk)
                if seen > size:
                    raise IntegrityFailure("stored object is larger than recorded")
                digest.update(chunk)
                yield chunk
        if seen != size or not secrets.compare_digest(digest.hexdigest(), sha256):
            raise IntegrityFailure("stored object does not match its recorded hash")

    def read_all_verified(self, key: str, *, sha256: str, size: int) -> bytes:
        return b"".join(self.read_verified(key, sha256=sha256, size=size))

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def keys(self) -> Iterable[str]:
        for tenant in sorted(self.root.iterdir()):
            if tenant.is_dir() and not tenant.is_symlink():
                for item in sorted(tenant.iterdir()):
                    key = f"{tenant.name}/{item.name}"
                    if KEY.fullmatch(key):
                        yield key

    @staticmethod
    def _sync_directory(directory: Path) -> None:
        descriptor = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def artifact_store_from_environment() -> LocalObjectStore:
    root = os.environ.get("ARTIFACT_ROOT")
    if not root:
        raise RuntimeError("set ARTIFACT_ROOT to a private directory")
    return LocalObjectStore(Path(root))
