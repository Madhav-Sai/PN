import hashlib
import io
import os
import stat
from uuid import UUID

import pytest

from packages.storage.objects import (
    IntegrityFailure,
    LocalObjectStore,
    ObjectTooLarge,
    StorageError,
)

ORG = UUID("00000000-0000-4000-8000-000000000001")


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "artifacts"
    return LocalObjectStore(root)


def test_put_hashes_and_round_trips_with_private_permissions(store):
    stored = store.put(ORG, io.BytesIO(b"synthetic evidence"), max_bytes=1024)
    assert stored.size == 18
    assert stored.sha256 == hashlib.sha256(b"synthetic evidence").hexdigest()
    assert stored.key.startswith(f"{ORG}/")
    assert (
        store.read_all_verified(stored.key, sha256=stored.sha256, size=stored.size)
        == b"synthetic evidence"
    )
    path = store.root / stored.key
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(store.root.stat().st_mode) == 0o700
    assert list(store.keys()) == [stored.key]


def test_keys_are_random_and_never_reused(store):
    first = store.put(ORG, io.BytesIO(b"same"), max_bytes=10)
    second = store.put(ORG, io.BytesIO(b"same"), max_bytes=10)
    assert first.sha256 == second.sha256
    assert first.key != second.key


def test_oversized_stream_leaves_nothing_behind(store):
    with pytest.raises(ObjectTooLarge):
        store.put(ORG, io.BytesIO(b"x" * 11), max_bytes=10)
    assert list(store.keys()) == []
    assert [p.name for p in (store.root / str(ORG)).iterdir()] == []


@pytest.mark.parametrize(
    "key",
    [
        "../etc/passwd",
        f"{ORG}/../../outside",
        f"{ORG}/" + "A" * 64,
        f"{ORG}/" + "a" * 63,
        "not-a-uuid/" + "a" * 64,
        f"{ORG}/{'a' * 64}/extra",
        "",
    ],
)
def test_untrusted_keys_are_rejected(store, key):
    with pytest.raises(StorageError):
        store.read_all_verified(key, sha256="0" * 64, size=0)
    with pytest.raises(StorageError):
        store.delete(key)


def test_tampered_truncated_extended_or_missing_objects_fail_verification(store):
    stored = store.put(ORG, io.BytesIO(b"original bytes"), max_bytes=100)
    path = store.root / stored.key
    path.write_bytes(b"originaL bytes")
    with pytest.raises(IntegrityFailure):
        store.read_all_verified(stored.key, sha256=stored.sha256, size=stored.size)
    path.write_bytes(b"original")
    with pytest.raises(IntegrityFailure):
        store.read_all_verified(stored.key, sha256=stored.sha256, size=stored.size)
    path.write_bytes(b"original bytes and more")
    with pytest.raises(IntegrityFailure):
        store.read_all_verified(stored.key, sha256=stored.sha256, size=stored.size)
    path.unlink()
    with pytest.raises(IntegrityFailure):
        store.read_all_verified(stored.key, sha256=stored.sha256, size=stored.size)


def test_symlinked_object_is_not_followed(store, tmp_path):
    stored = store.put(ORG, io.BytesIO(b"x"), max_bytes=10)
    outside = tmp_path / "outside"
    outside.write_bytes(b"x")
    path = store.root / stored.key
    path.unlink()
    path.symlink_to(outside)
    with pytest.raises((StorageError, OSError)):
        store.read_all_verified(stored.key, sha256=stored.sha256, size=stored.size)


def test_root_shared_with_other_users_is_refused(tmp_path):
    root = tmp_path / "shared"
    root.mkdir()
    os.chmod(root, 0o755)
    with pytest.raises(StorageError):
        LocalObjectStore(root)


def test_delete_removes_object(store):
    stored = store.put(ORG, io.BytesIO(b"x"), max_bytes=10)
    store.delete(stored.key)
    assert list(store.keys()) == []


# --- H-07 disk pressure -----------------------------------------------------------


def files_in(root):
    return sorted(p.name for p in root.rglob("*") if p.is_file())


def test_writes_pause_at_the_threshold_before_any_byte_is_written(store, monkeypatch):
    from collections import namedtuple

    from packages.storage import objects
    from packages.storage.objects import StorageFull

    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(objects.shutil, "disk_usage", lambda _: Usage(100, 90, 10))
    with pytest.raises(StorageFull) as paused:
        store.put(ORG, io.BytesIO(b"evidence"), max_bytes=1024)
    assert paused.value.reason == "storage_paused"
    assert files_in(store.root) == []
    monkeypatch.setattr(objects.shutil, "disk_usage", lambda _: Usage(100, 89, 11))
    assert store.put(ORG, io.BytesIO(b"evidence"), max_bytes=1024).size == 8


def test_a_disk_that_fills_mid_write_leaves_no_partial_object(store, monkeypatch):
    import errno

    from packages.storage.objects import StorageFull

    def full(_):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(StorageFull) as failed:
        store.put(ORG, io.BytesIO(b"evidence" * 100), max_bytes=10_000)
    assert failed.value.reason == "storage_full"
    assert files_in(store.root) == []  # No object and no .incoming temporary.
    assert not isinstance(failed.value, StorageError)  # Not an integrity failure.


@pytest.mark.parametrize("percent", [10, 49.9, 99.5, 120])
def test_the_pause_threshold_must_be_sane(tmp_path, percent):
    with pytest.raises(ValueError):
        LocalObjectStore(tmp_path / "a", pause_percent=percent)
