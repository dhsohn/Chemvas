from __future__ import annotations

import errno
import json
import os
import time
from unittest.mock import Mock

import pytest

from chemvas.core import document_io
from chemvas.domain.document import CANVAS_FILE_VERSION, serialize_settings
from chemvas.features.session import DocDescriptor, WithheldDoc
from chemvas.ui.session import session_snapshot_store
from chemvas.ui.session.session_snapshot_store import SessionSnapshotStore
from tests.document_file_helpers import read_payload, write_document, write_payload_text


def _valid_state(marker: str | None = None) -> dict:
    return {
        "model": {"atoms": {}, "bonds": [], "next_atom_id": 0},
        "ring_fills": [],
        "notes": [{"text": marker or "", "x": 0.0, "y": 0.0}],
        "marks": [],
        "arrows": [],
        "ts_brackets": [],
        "shapes": [],
        "orbitals": [],
        "settings": serialize_settings(
            bond_length_px=18.0,
            arrow_line_width=1.5,
            arrow_head_scale=0.4,
            orbital_phase_enabled=True,
            text_font_size=13,
            text_font_weight=600,
            text_italic=False,
            sheet_size="A4",
            sheet_orientation="portrait",
        ),
        "last_smiles_input": None,
    }


def _store(root, name, *, pid=4242, process_identity="test-owner"):
    return SessionSnapshotStore(
        root,
        session_id=name,
        pid=pid,
        process_identity=process_identity,
    )


def _dead_pids(monkeypatch):
    monkeypatch.setattr(session_snapshot_store, "_pid_alive", lambda pid: False)


def test_oversized_snapshot_preserves_recovery_and_can_be_retried(
    tmp_path, monkeypatch
):
    root = tmp_path / "sessions"
    store = _store(root, "previous")
    store.begin()
    original = DocDescriptor(_valid_state("original"), None, "Draft", True)
    store.save_documents([original])
    manifest = store.session_dir / "session.json"
    before = manifest.read_bytes()
    snapshot = store.session_dir / json.loads(before)["docs"][0]["snapshot"]
    snapshot_bytes = snapshot.read_bytes()
    changed = DocDescriptor(_valid_state("한" * 1024), None, "Draft", True)
    monkeypatch.setattr(document_io, "MAX_DOCUMENT_BYTES", len(snapshot_bytes))

    with pytest.raises(ValueError, match="output document exceeds"):
        store.save_documents([changed])

    assert manifest.read_bytes() == before
    assert snapshot.read_bytes() == snapshot_bytes
    assert list(store.session_dir.glob("doc-*.json")) == [snapshot]
    _dead_pids(monkeypatch)
    recovered = _store(root, "reader").consume_previous_sessions()
    assert recovered.docs[0].state["notes"][0]["text"] == "original"

    # The rejected generation must not mark the changed document as committed.
    monkeypatch.setattr(document_io, "MAX_DOCUMENT_BYTES", 32 * 1024)
    store.save_documents([changed])
    current = (
        store.session_dir / read_payload(manifest.read_bytes())["docs"][0]["snapshot"]
    )
    assert document_io.read_snapshot(current).state["notes"][0]["text"] == "한" * 1024
    assert not snapshot.exists()


@pytest.mark.parametrize("phase", ["second_snapshot", "manifest"])
def test_failed_generation_removes_only_its_new_files(tmp_path, monkeypatch, phase):
    store = _store(tmp_path, "current")
    store.begin()
    docs = [
        DocDescriptor(_valid_state(name), None, name, True, key=name) for name in "AB"
    ]
    store.save_documents(docs)
    directory = store.session_dir
    # Only files this attempt successfully created belong to its rollback.
    (directory / "doc-77-0.json").write_bytes(b"unrelated")
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    for doc in docs:
        doc.state["notes"][0]["text"] += " edited"
    write = store._write_snapshot

    def fail_second(name, state):
        if state is docs[1].state:
            raise OSError("write failed")
        write(name, state)

    if phase == "second_snapshot":
        monkeypatch.setattr(store, "_write_snapshot", fail_second)
    else:
        monkeypatch.setattr(
            store, "_write_manifest", Mock(side_effect=OSError("write failed"))
        )
    for _ in range(3):
        with pytest.raises(OSError, match="write failed"):
            store.save_documents(docs)
        assert {p.name: p.read_bytes() for p in directory.iterdir()} == before


def test_first_manifest_failure_leaves_no_unreferenced_snapshots(tmp_path, monkeypatch):
    store = _store(tmp_path, "current")
    monkeypatch.setattr(
        store, "_write_manifest", Mock(side_effect=OSError("disk full"))
    )
    store.begin()
    for _ in range(3):
        with pytest.raises(OSError, match="disk full"):
            store.save_documents([DocDescriptor(_valid_state(), None, "Draft", True)])
        assert not list(store.session_dir.glob("doc-*.json"))


def test_late_failure_preserves_the_published_generation_and_retries_after_undo(
    tmp_path, monkeypatch
):
    store = _store(tmp_path, "current")
    store.begin()
    original = DocDescriptor(_valid_state("old"), None, "A", True)
    store.save_documents([original])
    publish = store._write_manifest

    def fail_after_publish(manifest):
        publish(manifest)
        raise OSError("late failure")

    with monkeypatch.context() as failure:
        failure.setattr(store, "_write_manifest", fail_after_publish)
        with pytest.raises(OSError, match="late failure"):
            store.save_documents([DocDescriptor(_valid_state("new"), None, "A", True)])
    _dead_pids(monkeypatch)
    reader = _store(tmp_path, "reader")
    assert reader.consume_previous_sessions().docs[0].state["notes"][0]["text"] == "new"
    store.save_documents([original])
    assert reader.consume_previous_sessions().docs[0].state["notes"][0]["text"] == "old"
    assert len(list(store.session_dir.glob("doc-*.json"))) == 1


def test_failed_generation_retries_locked_cleanup_even_after_undo(
    tmp_path, monkeypatch
):
    store = _store(tmp_path, "current")
    store.begin()
    original = DocDescriptor(_valid_state("old"), None, "A", True)
    store.save_documents([original])
    directory = store.session_dir
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    with monkeypatch.context() as failure:
        failure.setattr(
            store, "_write_manifest", Mock(side_effect=OSError("disk full"))
        )
        failure.setattr(
            type(directory), "unlink", Mock(side_effect=PermissionError("locked"))
        )
        with pytest.raises(OSError, match="disk full"):
            store.save_documents([DocDescriptor(_valid_state("new"), None, "A", True)])
    assert len(list(directory.glob("doc-*.json"))) == 2
    store.save_documents([original])
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == before


@pytest.mark.parametrize(
    "alive,clean,identity,expected",
    [
        (False, False, "test-owner", True),
        (True, False, "test-owner", False),
        (False, True, "test-owner", False),
        (True, False, None, False),
        (True, False, "reused-pid", True),
    ],
)
def test_alternate_snapshot_discovery_is_read_only_and_respects_owners(
    tmp_path, monkeypatch, alive, clean, identity, expected
):
    previous = _store(tmp_path, "previous")
    previous.begin()
    previous.save_documents([DocDescriptor(_valid_state(), None, "Unsaved", True)])
    if clean:
        previous.mark_clean_exit()
    monkeypatch.setattr(session_snapshot_store, "_pid_alive", lambda pid: alive)
    monkeypatch.setattr(
        session_snapshot_store, "_process_identity", lambda pid: identity
    )
    before = {path.name: path.read_bytes() for path in previous.session_dir.iterdir()}

    found = _store(tmp_path, "next").unrestored_snapshot_directories()

    assert found == ([previous.session_dir] if expected else [])
    assert {
        path.name: path.read_bytes() for path in previous.session_dir.iterdir()
    } == before


def test_alternate_snapshot_discovery_keeps_a_proved_orphan_manifest(
    tmp_path, monkeypatch
):
    _dead_pids(monkeypatch)
    previous = _store(tmp_path, "previous")
    previous.begin()
    previous.save_documents([DocDescriptor(_valid_state(), None, "Unsaved", True)])
    (previous.session_dir / "session.json").write_text("{")
    old = time.time() - 3600
    os.utime(previous.session_dir, (old, old))

    assert _store(tmp_path, "next").unrestored_snapshot_directories() == [
        previous.session_dir
    ]
    assert (previous.session_dir / "session.json").read_text() == "{"


def test_unreadable_dirty_snapshot_is_reported_and_not_pruned(tmp_path, monkeypatch):
    _dead_pids(monkeypatch)
    previous = _store(tmp_path, "previous")
    previous.begin()
    previous.save_documents([DocDescriptor(_valid_state(), None, "Unsaved", True)])
    snapshot = next(previous.session_dir.glob("doc-*.json"))
    snapshot.write_text("{")
    result = _store(tmp_path, "next").consume_previous_sessions()
    assert result.docs == []
    assert result.release == {}
    assert result.warnings and "Unsaved" in result.warnings[0]
    assert snapshot.exists()


def test_corrupt_manifest_does_not_delete_remaining_snapshots(tmp_path, monkeypatch):
    _dead_pids(monkeypatch)
    previous = _store(tmp_path, "previous")
    previous.begin()
    previous.save_documents([DocDescriptor(_valid_state(), None, "Unsaved", True)])
    (previous.session_dir / "session.json").write_text("{")
    old = time.time() - 3600
    os.utime(previous.session_dir, (old, old))
    result = _store(tmp_path, "next").consume_previous_sessions()
    assert list(previous.session_dir.glob("doc-*.json"))
    assert result.warnings


@pytest.mark.parametrize("state", ["clean", "crashed", "corrupt"])
def test_explicit_recovery_cleanup_preserves_unrecognized_contents(
    tmp_path, monkeypatch, state
):
    _dead_pids(monkeypatch)
    previous = _store(tmp_path, "previous")
    previous.begin()
    if state == "crashed":
        previous.save_documents([DocDescriptor(_valid_state(), None, "Draft", True)])
    elif state == "clean":
        previous.mark_clean_exit()
    else:
        (previous.session_dir / "session.json").write_text("broken")
    extra = previous.session_dir / "unrecognized.txt"
    extra.write_bytes(b"preserve")
    old = time.time() - 3600
    os.utime(previous.session_dir, (old, old))
    current = _store(tmp_path, "next")
    result = current.consume_previous_sessions()
    if state == "corrupt":
        assert result.warnings
    if state != "crashed":
        assert not result.release
    current.release_sessions(result.release)
    assert extra.read_bytes() == b"preserve"
    if state == "crashed":
        # The recovered entry leaves; the unrecognized file keeps the directory.
        assert not list(previous.session_dir.glob("doc-*.json"))
        assert current.consume_previous_sessions().docs == []


def test_multiple_recovered_versions_keep_every_snapshot_of_one_file(
    tmp_path, monkeypatch
):
    _dead_pids(monkeypatch)
    path = tmp_path / "shared.cdxml"
    write_document(path, _valid_state(), CANVAS_FILE_VERSION)
    root = tmp_path / "sessions"
    for name in ("one", "two"):
        previous = _store(root, name)
        previous.begin()
        previous.save_documents(
            [DocDescriptor(_valid_state(name), str(path), "shared.cdxml", True)]
        )
    result = _store(root, "next").consume_previous_sessions()
    assert len(result.docs) == 2
    assert all(doc.file_path == str(path) for doc in result.docs)
    assert {doc.state["notes"][0]["text"] for doc in result.docs} == {"one", "two"}
    assert all(doc.dirty for doc in result.docs)


class _FakeFunction:
    def __init__(self, callback):
        self._callback = callback
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._callback(*args)


class _FakeKernel32:
    def __init__(self, *, handle=0, last_error=0, process_times_ok=True):
        self.closed = []
        self.OpenProcess = _FakeFunction(lambda *_args: handle)
        self.GetLastError = _FakeFunction(lambda: last_error)
        self.CloseHandle = _FakeFunction(self._close_handle)
        self.GetProcessTimes = _FakeFunction(
            lambda opened, creation, exited, kernel, user: self._get_process_times(
                opened,
                creation,
                exited,
                kernel,
                user,
                process_times_ok=process_times_ok,
            )
        )

    def _close_handle(self, handle):
        self.closed.append(handle)
        return 1

    def _get_process_times(
        self,
        _opened,
        creation,
        _exited,
        _kernel,
        _user,
        *,
        process_times_ok,
    ):
        if not process_times_ok:
            return 0
        creation._obj.dwHighDateTime = 0x01234567
        creation._obj.dwLowDateTime = 0x89ABCDEF
        return 1


class _FakeWindll:
    def __init__(self, kernel32):
        self.kernel32 = kernel32


class _FakeLibproc:
    def __init__(
        self,
        *,
        started_sec=1_725_000_000,
        started_usec=123_456,
        returned_size=None,
    ):
        self.started_sec = started_sec
        self.started_usec = started_usec
        self.returned_size = returned_size
        self.calls = []
        self.proc_pidinfo = _FakeFunction(self._proc_pidinfo)

    def _proc_pidinfo(self, pid, flavor, arg, buffer, buffer_size):
        self.calls.append((pid, flavor, arg, buffer_size))
        info = buffer._obj
        info.pbi_pid = pid
        info.pbi_start_tvsec = self.started_sec
        info.pbi_start_tvusec = self.started_usec
        return buffer_size if self.returned_size is None else self.returned_size


def _install_fake_kernel32(monkeypatch, kernel32):
    import ctypes

    monkeypatch.setattr(ctypes, "windll", _FakeWindll(kernel32), raising=False)


def test_crash_restore_round_trips_unsaved_work(tmp_path, monkeypatch):
    root = tmp_path / "sessions"
    prev = _store(root, "prev", pid=111)
    prev.begin()
    prev.save_documents(
        [
            DocDescriptor(
                state=_valid_state("scratch"),
                file_path=None,
                display_name="Canvas 1",
                dirty=True,
            )
        ]
    )

    _dead_pids(monkeypatch)  # the previous instance is gone → a crash
    result = _store(root, "cur").consume_previous_sessions()

    assert result.recovered_unsaved == 1
    assert len(result.docs) == 1
    restored = result.docs[0]
    assert restored.dirty is True
    assert restored.file_path is None
    assert restored.state is not None
    assert restored.state["notes"][0]["text"] == "scratch"
    # Deferred release: the source dir is only scheduled, not yet gone (the
    # caller releases it after re-snapshotting the recovered work).
    assert list(result.release) == ["prev"]
    assert restored.recovery_key == f"prev/{result.release['prev'][0]}"
    assert (root / "prev").exists()


def test_legacy_v1_dirty_snapshot_is_recovered_without_an_owner_sidecar(
    tmp_path, monkeypatch
):
    root = tmp_path / "sessions"
    previous = root / "legacy"
    previous.mkdir(parents=True)
    write_document(
        previous / "doc-legacy.json",
        _valid_state("legacy-dirty"),
        CANVAS_FILE_VERSION,
    )
    write_payload_text(
        previous / "session.json",
        json.dumps(
            {
                "version": 1,
                "pid": 111,
                "clean_exit": False,
                "docs": [
                    {
                        "file_path": None,
                        "display_name": "Legacy Canvas",
                        "dirty": True,
                        "snapshot": "doc-legacy.json",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.recovered_unsaved == 1
    assert result.release == {"legacy": ("doc-legacy.json",)}
    assert len(result.docs) == 1
    assert result.docs[0].recovery_key == "legacy/doc-legacy.json"
    assert result.docs[0].display_name == "Legacy Canvas"
    assert result.docs[0].state is not None
    assert result.docs[0].state["notes"][0]["text"] == "legacy-dirty"
    _store(root, "cur").release_sessions(result.release)
    assert not (previous / "doc-legacy.json").exists()


def test_clean_exit_retires_saved_references_without_reopening(tmp_path, monkeypatch):
    root = tmp_path / "sessions"
    saved = tmp_path / "molecule.cdxml"
    write_document(saved, _valid_state("on-disk"), CANVAS_FILE_VERSION)

    prev = _store(root, "prev", pid=222)
    prev.begin()
    prev.save_documents(
        [
            DocDescriptor(
                state=_valid_state("on-disk"),
                file_path=str(saved),
                display_name="molecule.cdxml",
                dirty=False,
            )
        ]
    )
    prev.mark_clean_exit()

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.recovered_unsaved == 0
    assert result.docs == []


def test_crash_snapshot_with_legacy_path_recovers_unbound(tmp_path, monkeypatch):
    root = tmp_path / "sessions"
    legacy = tmp_path / "molecule.json"
    write_document(legacy, _valid_state("on-disk"), CANVAS_FILE_VERSION)

    prev = _store(root, "prev", pid=222)
    prev.begin()
    prev.save_documents(
        [
            DocDescriptor(
                state=_valid_state("unsaved"),
                file_path=str(legacy),
                display_name="molecule.json",
                dirty=True,
            )
        ]
    )

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.recovered_unsaved == 1
    assert len(result.docs) == 1
    restored = result.docs[0]
    assert restored.file_path is None
    assert restored.dirty is True
    assert restored.state is not None
    assert restored.state["notes"][0]["text"] == "unsaved"


@pytest.mark.parametrize("extension", ["json", "chemvas"])
def test_missing_crash_snapshot_does_not_fall_back_to_disk_path(
    tmp_path, monkeypatch, extension
):
    root = tmp_path / "sessions"
    legacy = tmp_path / f"molecule.{extension}"
    write_document(legacy, _valid_state("on-disk"), CANVAS_FILE_VERSION)

    prev = _store(root, "prev", pid=222)
    prev.begin()
    prev.save_documents(
        [
            DocDescriptor(
                state=_valid_state("unsaved"),
                file_path=str(legacy),
                display_name=legacy.name,
                dirty=True,
            )
        ]
    )
    manifest = read_payload((root / "prev" / "session.json").read_text())
    (root / "prev" / manifest["docs"][0]["snapshot"]).unlink()

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.recovered_unsaved == 0
    assert result.docs == []


def test_clean_exit_drops_unsaved_untitled_docs(tmp_path, monkeypatch):
    # An untitled dirty doc present at a clean exit was already resolved by the
    # close prompt (saved or discarded), so it must NOT come back.
    root = tmp_path / "sessions"
    prev = _store(root, "prev", pid=333)
    prev.begin()
    prev.save_documents(
        [
            DocDescriptor(
                state=_valid_state(),
                file_path=None,
                display_name="Canvas 1",
                dirty=True,
            )
        ]
    )
    prev.mark_clean_exit()

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.docs == []


def test_crash_recovers_and_clean_session_is_left_alone(tmp_path, monkeypatch):
    # Explicit recovery offers crashed unsaved work and schedules only that
    # session for deferred pruning; startup cleanup owns clean sessions.
    root = tmp_path / "sessions"
    saved = tmp_path / "kept.cdxml"
    write_document(saved, _valid_state("disk"), CANVAS_FILE_VERSION)

    clean = _store(root, "clean-session", pid=10)
    clean.begin()
    clean.save_documents(
        [
            DocDescriptor(
                state=_valid_state("disk"),
                file_path=str(saved),
                display_name="kept.cdxml",
                dirty=False,
            )
        ]
    )
    clean.mark_clean_exit()

    crash = _store(root, "crash-session", pid=11)
    crash.begin()
    crash.save_documents(
        [
            DocDescriptor(
                state=_valid_state("unsaved"),
                file_path=None,
                display_name="Canvas 1",
                dirty=True,
            )
        ]
    )

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.recovered_unsaved == 1
    assert [doc.dirty for doc in result.docs] == [True]
    # Only the crash is scheduled for release (deferred), not yet deleted.
    assert list(result.release) == ["crash-session"]
    assert (root / "clean-session").exists()
    assert (root / "crash-session").exists()


def test_explicit_recovery_leaves_clean_sessions_to_startup_cleanup(
    tmp_path, monkeypatch
):
    root = tmp_path / "sessions"
    clean = _store(root, "clean", pid=4242, process_identity="clean-owner")
    clean.begin()
    clean.mark_clean_exit()
    monkeypatch.setattr(session_snapshot_store, "_pid_alive", lambda pid: True)
    monkeypatch.setattr(
        session_snapshot_store, "_process_identity", lambda pid: "clean-owner"
    )
    current = _store(root, "cur", pid=5000)

    # The clean session's process is still exiting.
    current.prune_completed_sessions()
    result = current.consume_previous_sessions()
    current.release_sessions(result.release)

    assert result.release == {}
    assert clean.session_dir.exists()


def test_unreadable_snapshot_does_not_inflate_recovered_count(tmp_path, monkeypatch):
    # A dirty entry whose payload is missing/truncated must not be counted as a
    # recovered document nor claimed in the "Recovered N unsaved" message.
    root = tmp_path / "sessions"
    prev = _store(root, "prev", pid=55)
    prev.begin()
    prev.save_documents(
        [
            DocDescriptor(
                state=_valid_state("good"),
                file_path=None,
                display_name="Good",
                dirty=True,
            ),
            DocDescriptor(
                state=_valid_state("lost"),
                file_path=None,
                display_name="Lost",
                dirty=True,
            ),
        ]
    )
    manifest = read_payload(
        (root / "prev" / "session.json").read_text(encoding="utf-8")
    )
    lost_snapshot = next(
        entry["snapshot"]
        for entry in manifest["docs"]
        if entry["display_name"] == "Lost"
    )
    (root / "prev" / lost_snapshot).unlink()  # simulate a truncated/missing payload

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.recovered_unsaved == 1
    assert [doc.display_name for doc in result.docs] == ["Good"]


def test_release_sessions_deletes_fully_recovered_sessions(tmp_path, monkeypatch):
    root = tmp_path / "sessions"
    for name in ("a", "b"):
        previous = _store(root, name)
        previous.begin()
        previous.save_documents([DocDescriptor(_valid_state(name), None, name, True)])
    _dead_pids(monkeypatch)
    current = _store(root, "cur")
    result = current.consume_previous_sessions()

    current.release_sessions(result.release)

    assert set(result.release) == {"a", "b"}
    assert not (root / "a").exists()
    assert not (root / "b").exists()
    current.release_sessions(result.release)  # a repeated release is a no-op


def test_release_keeps_a_readable_manifest_until_the_directory_is_gone(
    tmp_path, monkeypatch
):
    root = tmp_path / "sessions"
    previous = _store(root, "prev")
    previous.begin()
    previous.save_documents([DocDescriptor(_valid_state(), None, "Draft", True)])
    _dead_pids(monkeypatch)
    current = _store(root, "cur")
    result = current.consume_previous_sessions()
    unlink = session_snapshot_store.Path.unlink

    def locked_owner(path, *args, **kwargs):
        if path.name == session_snapshot_store.OWNER_NAME:
            raise PermissionError("locked")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(session_snapshot_store.Path, "unlink", locked_owner)
    with pytest.raises(PermissionError):
        current.release_sessions(result.release)
    assert (previous.session_dir / "session.json").exists()
    monkeypatch.setattr(session_snapshot_store.Path, "unlink", unlink)

    current.release_sessions(result.release)

    assert not previous.session_dir.exists()


@pytest.mark.parametrize("unrecognized", [False, True])
def test_release_finishes_a_directory_whose_removal_stopped_at_rmdir(
    tmp_path, monkeypatch, unrecognized
):
    root = tmp_path / "sessions"
    previous = _store(root, "prev")
    previous.begin()
    previous.save_documents([DocDescriptor(_valid_state(), None, "Draft", True)])
    _dead_pids(monkeypatch)
    current = _store(root, "cur")
    result = current.consume_previous_sessions()
    rmdir = session_snapshot_store.Path.rmdir

    def busy(path):
        # Windows reports a directory with a delete-pending file as not empty.
        raise OSError(errno.ENOTEMPTY, "Directory not empty", str(path))

    monkeypatch.setattr(session_snapshot_store.Path, "rmdir", busy)
    with pytest.raises(OSError):
        current.release_sessions(result.release)
    assert list(previous.session_dir.iterdir()) == []
    monkeypatch.setattr(session_snapshot_store.Path, "rmdir", rmdir)
    # A concurrent release can leave its staging file; anyone can add a file.
    (previous.session_dir / ".chemvas-abc123.tmp").write_text("{partial")
    notes = previous.session_dir / "notes.txt"
    if unrecognized:
        notes.write_text("preserve")

    current.release_sessions(result.release)

    if unrecognized:
        assert list(previous.session_dir.iterdir()) == [notes]
        assert notes.read_text() == "preserve"
    else:
        assert not previous.session_dir.exists()
    current.release_sessions(result.release)  # a repeated release is a no-op


def test_release_leaves_a_file_that_appeared_after_its_check(tmp_path, monkeypatch):
    root = tmp_path / "sessions"
    previous = _store(root, "prev")
    previous.begin()
    previous.save_documents([DocDescriptor(_valid_state(), None, "Draft", True)])
    _dead_pids(monkeypatch)
    current = _store(root, "cur")
    result = current.consume_previous_sessions()
    # A file written between the contents check and the removal loop.
    notes = previous.session_dir / "notes.txt"
    notes.write_text("preserve")
    with monkeypatch.context() as patch, pytest.raises(OSError):
        patch.setattr(
            session_snapshot_store,
            "_contains_only_session_files",
            lambda *_args, **_kwargs: True,
        )
        current.release_sessions(result.release)

    assert notes.read_text() == "preserve"
    current.release_sessions(result.release)
    assert list(previous.session_dir.iterdir()) == [notes]


@pytest.mark.parametrize("manifest", ["corrupt", "missing"])
def test_release_keeps_a_session_whose_manifest_it_cannot_trust(
    tmp_path, monkeypatch, manifest
):
    root = tmp_path / "sessions"
    previous = _store(root, "prev")
    previous.begin()
    previous.save_documents(
        [
            DocDescriptor(_valid_state("a"), None, "A", True),
            DocDescriptor(_valid_state("b"), None, "B", True),
        ]
    )
    _dead_pids(monkeypatch)
    current = _store(root, "cur")
    result = current.consume_previous_sessions()
    session_file = previous.session_dir / "session.json"
    if manifest == "corrupt":
        session_file.write_text("{corrupt", encoding="utf-8")
    else:
        session_file.unlink()
    before = sorted(path.name for path in previous.session_dir.iterdir())

    with pytest.raises(ValueError, match="recovery manifest"):
        current.release_sessions(result.release)

    assert sorted(path.name for path in previous.session_dir.iterdir()) == before
    assert session_snapshot_store.OWNER_NAME in before
    assert len([name for name in before if name.startswith("doc-")]) == 2


def test_consume_tolerates_a_sibling_vanishing_mid_scan(tmp_path, monkeypatch):
    import shutil

    # Another instance can delete a sibling between _read_manifest and stat().
    root = tmp_path / "sessions"
    prev = _store(root, "prev", pid=77)
    prev.begin()
    prev.save_documents(
        [
            DocDescriptor(
                state=_valid_state("x"), file_path=None, display_name="X", dirty=True
            )
        ]
    )

    cur = _store(root, "cur")
    original_read = cur._read_manifest

    def read_then_vanish(session_dir):
        manifest = original_read(session_dir)
        shutil.rmtree(
            session_dir, ignore_errors=True
        )  # concurrent prune after the read
        return manifest

    monkeypatch.setattr(cur, "_read_manifest", read_then_vanish)
    _dead_pids(monkeypatch)

    result = cur.consume_previous_sessions()  # must not raise FileNotFoundError

    assert result.docs == []


def test_live_instance_session_is_left_untouched(tmp_path, monkeypatch):
    root = tmp_path / "sessions"
    prev = _store(root, "prev", pid=444)
    prev.begin()
    prev.save_documents(
        [
            DocDescriptor(
                state=_valid_state("live"),
                file_path=None,
                display_name="Canvas 1",
                dirty=True,
            )
        ]
    )

    monkeypatch.setattr(
        session_snapshot_store, "_pid_alive", lambda pid: True
    )  # still running
    monkeypatch.setattr(
        session_snapshot_store,
        "_process_identity",
        lambda pid: "test-owner",
    )
    result = _store(root, "cur").consume_previous_sessions()

    assert result.docs == []
    assert (root / "prev").exists()  # not pruned


def test_identityless_legacy_live_session_fails_closed_on_pid_reuse(
    tmp_path, monkeypatch
):
    root = tmp_path / "sessions"
    monkeypatch.setattr(session_snapshot_store, "_process_identity", lambda _pid: None)
    prev = _store(root, "prev", pid=444, process_identity=None)
    prev.begin()

    monkeypatch.setattr(session_snapshot_store, "_pid_alive", lambda _pid: True)
    monkeypatch.setattr(
        session_snapshot_store,
        "_process_identity",
        lambda _pid: "replacement-process",
    )
    result = _store(root, "cur").consume_previous_sessions()

    assert result.docs == []
    assert result.release == {}
    assert (root / "prev").exists()


def test_reused_pid_recovers_the_crashed_owner_session(tmp_path, monkeypatch):
    root = tmp_path / "sessions"
    prev = _store(root, "prev", pid=444, process_identity="original-owner")
    prev.begin()
    prev.save_documents(
        [
            DocDescriptor(
                state=_valid_state("recovered"),
                file_path=None,
                display_name="Canvas 1",
                dirty=True,
            )
        ]
    )

    monkeypatch.setattr(session_snapshot_store, "_pid_alive", lambda pid: True)
    monkeypatch.setattr(
        session_snapshot_store,
        "_process_identity",
        lambda pid: "replacement-process",
    )
    result = _store(root, "cur").consume_previous_sessions()

    assert result.recovered_unsaved == 1
    assert [doc.display_name for doc in result.docs] == ["Canvas 1"]
    assert list(result.release) == ["prev"]


def test_process_identity_probe_is_cached_per_pid_during_restore(tmp_path, monkeypatch):
    root = tmp_path / "sessions"
    for name in ("first", "second"):
        previous = _store(root, name, pid=444, process_identity="same-owner")
        previous.begin()

    monkeypatch.setattr(session_snapshot_store, "_pid_alive", lambda _pid: True)
    calls = []

    def identity(pid):
        calls.append(pid)
        return "same-owner"

    monkeypatch.setattr(session_snapshot_store, "_process_identity", identity)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.docs == []
    assert result.release == {}
    assert calls == [444]


def test_malformed_owner_sidecar_discards_identity_and_fails_closed(
    tmp_path, monkeypatch
):
    root = tmp_path / "sessions"
    previous = _store(root, "prev", pid=444, process_identity="original-owner")
    previous.begin()
    owner_path = previous.session_dir / session_snapshot_store.OWNER_NAME
    owner = read_payload(owner_path.read_text(encoding="utf-8"))
    owner["unexpected"] = True
    write_payload_text(owner_path, json.dumps(owner), encoding="utf-8")

    monkeypatch.setattr(session_snapshot_store, "_pid_alive", lambda _pid: True)
    monkeypatch.setattr(
        session_snapshot_store,
        "_process_identity",
        lambda _pid: "replacement-process",
    )
    result = _store(root, "cur").consume_previous_sessions()

    assert result.docs == []
    assert result.release == {}
    assert previous.session_dir.exists()


def test_whitespace_owner_identity_is_rejected_at_store_and_reader_boundaries(tmp_path):
    root = tmp_path / "sessions"
    for index, malformed_identity in enumerate(("   ", " owner", "owner ")):
        whitespace = _store(
            root,
            f"whitespace-{index}",
            process_identity=malformed_identity,
        )
        whitespace.begin()

        owner_path = whitespace.session_dir / session_snapshot_store.OWNER_NAME
        assert not owner_path.exists()

    valid = _store(root, "valid", process_identity="original-owner")
    valid.begin()
    owner_path = valid.session_dir / session_snapshot_store.OWNER_NAME
    owner = read_payload(owner_path.read_text(encoding="utf-8"))
    owner["process_identity"] = " original-owner "
    write_payload_text(owner_path, json.dumps(owner), encoding="utf-8")

    parsed = _store(root, "cur")._read_manifest(valid.session_dir)
    assert parsed is not None
    assert parsed.process_identity is None


def test_bounded_json_reads_tolerate_deep_and_oversized_session_metadata(
    tmp_path, monkeypatch
):
    root = tmp_path / "sessions"
    previous = _store(root, "previous", pid=444, process_identity="original-owner")
    previous.begin()
    current = _store(root, "current")

    owner_path = previous.session_dir / session_snapshot_store.OWNER_NAME
    monkeypatch.setattr(session_snapshot_store, "_MAX_OWNER_BYTES", 30_000)
    owner_path.write_text("[" * 10_000 + "0" + "]" * 10_000, encoding="utf-8")
    parsed = current._read_manifest(previous.session_dir)
    assert parsed is not None
    assert parsed.process_identity is None

    monkeypatch.setattr(session_snapshot_store, "_MAX_MANIFEST_BYTES", 32)
    manifest_path = previous.session_dir / session_snapshot_store.MANIFEST_NAME
    manifest_path.write_text(" " * 33, encoding="utf-8")
    assert current._read_manifest(previous.session_dir) is None


def test_duplicate_keys_in_session_metadata_fail_closed(tmp_path):
    root = tmp_path / "sessions"
    previous = _store(root, "previous", pid=444, process_identity="original-owner")
    previous.begin()
    current = _store(root, "current")

    owner_path = previous.session_dir / session_snapshot_store.OWNER_NAME
    owner_path.write_text(
        '{"version":1,"version":1,"pid":444,"process_identity":"original-owner"}',
        encoding="utf-8",
    )
    parsed = current._read_manifest(previous.session_dir)
    assert parsed is not None
    assert parsed.process_identity is None

    manifest_path = previous.session_dir / session_snapshot_store.MANIFEST_NAME
    manifest_path.write_text(
        '{"version":1,"version":1,"pid":444,"clean_exit":false,"docs":[]}',
        encoding="utf-8",
    )
    assert current._read_manifest(previous.session_dir) is None


def test_manifest_writer_never_publishes_more_than_its_read_limit(
    tmp_path, monkeypatch
):
    root = tmp_path / "sessions"
    store = _store(root, "current")
    store.begin()
    manifest_path = store.session_dir / session_snapshot_store.MANIFEST_NAME
    before = manifest_path.read_bytes()
    monkeypatch.setattr(
        session_snapshot_store,
        "_MAX_MANIFEST_BYTES",
        len(before) + 8,
    )

    with pytest.raises(ValueError, match="JSON payload exceeds"):
        store.save_documents(
            [
                DocDescriptor(
                    state=_valid_state(),
                    file_path="/tmp/saved.cdxml",
                    display_name="x" * 100,
                    dirty=False,
                )
            ]
        )

    assert manifest_path.read_bytes() == before
    assert store._read_manifest(store.session_dir) is not None


def test_owner_sidecar_pid_must_match_its_manifest(tmp_path):
    root = tmp_path / "sessions"
    previous = _store(root, "prev", pid=444, process_identity="original-owner")
    previous.begin()
    owner_path = previous.session_dir / session_snapshot_store.OWNER_NAME
    owner = read_payload(owner_path.read_text(encoding="utf-8"))
    owner["pid"] = 445
    write_payload_text(owner_path, json.dumps(owner), encoding="utf-8")

    parsed = _store(root, "cur")._read_manifest(previous.session_dir)

    assert parsed is not None
    assert parsed.process_identity is None


@pytest.mark.parametrize(
    ("owner", "expected"),
    [
        (None, "embedded-owner"),
        ({}, None),
        ({"version": 1, "pid": 445, "process_identity": "other"}, None),
        ({"version": 1, "pid": 444, "process_identity": "current"}, "current"),
    ],
)
def test_development_v2_identity_falls_back_to_manifest_only_without_sidecar(
    tmp_path, owner, expected
):
    root = tmp_path / "sessions"
    previous = root / "development-v2"
    previous.mkdir(parents=True)
    write_payload_text(
        previous / "session.json",
        json.dumps(
            {
                "version": 2,
                "pid": 444,
                "process_identity": "embedded-owner",
                "clean_exit": False,
                "docs": [],
            }
        ),
        encoding="utf-8",
    )

    if owner is not None:
        write_payload_text(
            previous / session_snapshot_store.OWNER_NAME,
            json.dumps(owner),
            encoding="utf-8",
        )

    parsed = _store(root, "cur")._read_manifest(previous)

    assert parsed is not None
    assert parsed.process_identity == expected


def test_clean_saved_doc_is_recorded_without_a_snapshot(tmp_path):
    root = tmp_path / "sessions"
    saved = tmp_path / "x.cdxml"
    write_document(saved, _valid_state(), CANVAS_FILE_VERSION)
    store = _store(root, "cur")
    store.begin()

    store.save_documents(
        [
            DocDescriptor(
                state=_valid_state(),
                file_path=str(saved),
                display_name="x.cdxml",
                dirty=False,
            )
        ]
    )

    assert list((root / "cur").glob("doc-*.json")) == []
    manifest = read_payload((root / "cur" / "session.json").read_text(encoding="utf-8"))
    assert set(manifest) == {"version", "pid", "clean_exit", "docs"}
    assert manifest["version"] == 1
    assert manifest["docs"][0]["snapshot"] is None
    assert manifest["docs"][0]["file_path"] == str(saved)
    owner = read_payload(
        (root / "cur" / session_snapshot_store.OWNER_NAME).read_text(encoding="utf-8")
    )
    assert owner == {
        "version": 1,
        "pid": 4242,
        "process_identity": "test-owner",
    }


def test_pristine_untitled_canvas_is_not_persisted(tmp_path):
    root = tmp_path / "sessions"
    store = _store(root, "cur")
    store.begin()

    store.save_documents(
        [
            DocDescriptor(
                state=_valid_state(),
                file_path=None,
                display_name="Canvas 1",
                dirty=False,
            )
        ]
    )

    manifest = read_payload((root / "cur" / "session.json").read_text(encoding="utf-8"))
    assert manifest["docs"] == []


def test_snapshot_names_are_generation_unique_and_pruned_after_commit(tmp_path):
    # A new generation must never overwrite the previous generation's payloads
    # (a crash mid-save would otherwise leave the old manifest pointing at
    # foreign content). Old files are pruned only after the new manifest lands.
    root = tmp_path / "sessions"
    store = _store(root, "cur")
    store.begin()
    session = store.session_dir

    store.save_documents(
        [
            DocDescriptor(
                state=_valid_state("A"), file_path=None, display_name="A", dirty=True
            ),
            DocDescriptor(
                state=_valid_state("B"), file_path=None, display_name="B", dirty=True
            ),
        ]
    )
    assert sorted(p.name for p in session.glob("doc-*.json")) == [
        "doc-1-0.json",
        "doc-1-1.json",
    ]

    # Close the first doc: only B persists now, under a fresh generation name.
    store.save_documents(
        [
            DocDescriptor(
                state=_valid_state("B"), file_path=None, display_name="B", dirty=True
            )
        ]
    )

    assert sorted(p.name for p in session.glob("doc-*.json")) == [
        "doc-2-0.json"
    ]  # gen 1 pruned
    manifest = read_payload((session / "session.json").read_text(encoding="utf-8"))
    assert [entry["snapshot"] for entry in manifest["docs"]] == ["doc-2-0.json"]


@pytest.mark.parametrize("clean_b", [False, True])
@pytest.mark.parametrize("undo", [False, True])
def test_prune_failure_retries_against_latest_manifest(
    tmp_path, monkeypatch, clean_b, undo
):
    store = _store(tmp_path, "cur")
    store.begin()
    session = store.session_dir
    path = str(tmp_path / "drawing.cdxml")
    a = DocDescriptor(_valid_state("A"), path, "Draft", True, key="canvas")
    b = DocDescriptor(_valid_state("B"), path, "Draft", not clean_b, key="canvas")
    store.save_documents([a])
    old = next(session.glob("doc-*.json"))
    unlink = type(old).unlink

    def locked(file, **kwargs):
        if file == old:
            raise PermissionError("snapshot locked")
        return unlink(file, **kwargs)

    with monkeypatch.context() as lock:
        lock.setattr(type(old), "unlink", locked)
        with pytest.raises(session_snapshot_store.SnapshotCleanupError):
            store.save_documents([b])
        assert old.exists()
        committed = (session / "session.json").read_bytes()
        with pytest.raises(session_snapshot_store.SnapshotCleanupError):
            store.save_documents([b])  # Still locked on the first idle tick.
        assert (session / "session.json").read_bytes() == committed

    store.save_documents([a if undo else b])
    assert not old.exists()
    if not undo:
        assert (session / "session.json").read_bytes() == committed
        if clean_b:
            assert not list(session.glob("doc-*.json"))
            return
    monkeypatch.setattr(session_snapshot_store, "_pid_alive", lambda pid: False)
    result = _store(tmp_path, "reader").consume_previous_sessions()
    assert [doc.state["notes"][0]["text"] for doc in result.docs] == [
        "A" if undo else "B"
    ]


def test_unchanged_tick_is_a_no_op(tmp_path, monkeypatch):
    root = tmp_path / "sessions"
    store = _store(root, "cur")
    store.begin()
    docs = [
        DocDescriptor(
            state=_valid_state("same"),
            file_path=None,
            display_name="Canvas 1",
            dirty=True,
        )
    ]
    store.save_documents(docs)

    writes: list[str] = []
    original = store._write_manifest
    monkeypatch.setattr(
        store,
        "_write_manifest",
        lambda manifest: (writes.append("w"), original(manifest))[1],
    )

    store.save_documents(
        [
            DocDescriptor(
                state=_valid_state("same"),
                file_path=None,
                display_name="Canvas 1",
                dirty=True,
            )
        ]
    )

    assert writes == []  # identical open set → nothing rewritten


def test_clean_saved_documents_never_hash_or_store_a_payload(tmp_path, monkeypatch):
    store = _store(tmp_path / "sessions", "cur")
    store.begin()
    digest = Mock(wraps=session_snapshot_store.canonical_document_digest)
    monkeypatch.setattr(session_snapshot_store, "canonical_document_digest", digest)
    descriptor = DocDescriptor(
        _valid_state("saved"), str(tmp_path / "saved.cdxml"), "Saved", False
    )
    store.save_documents([descriptor])
    before = (store.session_dir / "session.json").read_bytes()
    # A clean descriptor only represents a path. Its payload is not persisted;
    # ordinary collection, not this store, establishes that the canvas is clean.
    descriptor.state["notes"][0]["text"] = "irrelevant clean payload"
    store.save_documents([descriptor])

    assert digest.call_count == 0
    assert (store.session_dir / "session.json").read_bytes() == before
    assert list(store.session_dir.glob("doc-*.json")) == []
    manifest = json.loads(before)
    assert manifest["docs"] == [
        {
            "file_path": descriptor.file_path,
            "display_name": "Saved",
            "dirty": False,
            "snapshot": None,
        }
    ]


def test_clean_signature_still_tracks_open_paths_names_and_order(tmp_path, monkeypatch):
    store = _store(tmp_path / "sessions", "cur")
    store.begin()
    digest = Mock(wraps=session_snapshot_store.canonical_document_digest)
    monkeypatch.setattr(session_snapshot_store, "canonical_document_digest", digest)
    first = DocDescriptor({}, str(tmp_path / "first.cdxml"), "First", False)
    second = DocDescriptor({}, str(tmp_path / "second.cdxml"), "Second", False)
    store.save_documents([first, second])
    store.save_documents([second, first])
    manifest_path = store.session_dir / "session.json"
    assert [
        entry["file_path"] for entry in read_payload(manifest_path.read_bytes())["docs"]
    ] == [
        second.file_path,
        first.file_path,
    ]
    saved_as = DocDescriptor({}, str(tmp_path / "renamed.cdxml"), "Renamed", False)
    store.save_documents([saved_as])
    assert read_payload(manifest_path.read_bytes())["docs"] == [
        {
            "file_path": saved_as.file_path,
            "display_name": "Renamed",
            "dirty": False,
            "snapshot": None,
        }
    ]
    digest.assert_not_called()


def test_dirty_signature_still_hashes_each_tick_and_detects_in_place_edits(
    tmp_path, monkeypatch
):
    store = _store(tmp_path / "sessions", "cur")
    store.begin()
    digest = Mock(wraps=session_snapshot_store.canonical_document_digest)
    monkeypatch.setattr(session_snapshot_store, "canonical_document_digest", digest)
    state = _valid_state("first")
    descriptor = DocDescriptor(state, None, "Unsaved", True)
    store.save_documents([descriptor])
    before = (store.session_dir / "session.json").read_bytes()
    store.save_documents([descriptor])
    assert digest.call_count == 2
    assert (store.session_dir / "session.json").read_bytes() == before

    state["notes"][0]["text"] = "changed without history"
    store.save_documents([descriptor])
    assert digest.call_count == 3
    manifest = read_payload((store.session_dir / "session.json").read_bytes())
    snapshot = store.session_dir / manifest["docs"][0]["snapshot"]
    assert (
        read_payload(snapshot.read_bytes())["state"]["notes"][0]["text"]
        == state["notes"][0]["text"]
    )


def test_clean_dirty_save_transitions_retry_failed_manifest_without_losing_payload(
    tmp_path, monkeypatch
):
    store = _store(tmp_path / "sessions", "cur")
    store.begin()
    path = str(tmp_path / "saved.cdxml")
    clean = DocDescriptor(_valid_state("saved"), path, "Saved", False)
    dirty = DocDescriptor(_valid_state("edited"), path, "Saved", True)
    store.save_documents([clean])
    clean_manifest = (store.session_dir / "session.json").read_bytes()

    def fail_manifest(_manifest):
        raise OSError("injected manifest write failure")

    with monkeypatch.context() as failure:
        failure.setattr(store, "_write_manifest", fail_manifest)
        with pytest.raises(OSError, match="injected manifest"):
            store.save_documents([dirty])
    assert (store.session_dir / "session.json").read_bytes() == clean_manifest
    store.save_documents([dirty])
    dirty_manifest = (store.session_dir / "session.json").read_bytes()
    entry = json.loads(dirty_manifest)["docs"][0]
    snapshot = store.session_dir / entry["snapshot"]
    snapshot_bytes = snapshot.read_bytes()
    assert json.loads(snapshot_bytes)["state"]["notes"][0]["text"] == "edited"

    # A failed post-save transition cannot prune the last recoverable draft.
    saved_again = DocDescriptor(dirty.state, path, "Saved", False)
    with monkeypatch.context() as failure:
        failure.setattr(store, "_write_manifest", fail_manifest)
        with pytest.raises(OSError, match="injected manifest"):
            store.save_documents([saved_again])
    assert (store.session_dir / "session.json").read_bytes() == dirty_manifest
    assert snapshot.read_bytes() == snapshot_bytes
    store.save_documents([saved_again])
    assert (store.session_dir / "session.json").read_bytes() == clean_manifest
    assert list(store.session_dir.glob("doc-*.json")) == []


def test_withheld_document_keeps_its_committed_entry_until_it_closes(
    tmp_path, monkeypatch
):
    store = _store(tmp_path / "sessions", "cur")
    store.begin()
    path = str(tmp_path / "saved.cdxml")
    store.save_documents(
        [
            DocDescriptor(_valid_state("draft"), None, "Draft", True, key="draft"),
            DocDescriptor(_valid_state(), path, "Saved", False, key="saved"),
        ]
    )
    manifest_path = store.session_dir / "session.json"
    committed = read_payload(manifest_path.read_bytes())["docs"]
    snapshot = store.session_dir / committed[0]["snapshot"]
    payload = snapshot.read_bytes()
    withheld = [
        WithheldDoc("draft", "Draft", "stale plan"),
        WithheldDoc("saved", "Saved", "stale plan"),
        WithheldDoc("new", "New", "stale plan"),
    ]

    # A failed commit leaves the entries a later tick keeps unchanged.
    with monkeypatch.context() as failure:
        failure.setattr(store, "_write_manifest", Mock(side_effect=OSError("full")))
        with pytest.raises(OSError, match="full"):
            store.save_documents(
                [DocDescriptor(_valid_state("edit"), None, "Draft", True, key="draft")]
            )
    assert store.save_documents(withheld) == {"draft"}
    assert read_payload(manifest_path.read_bytes())["docs"] == committed
    assert snapshot.read_bytes() == payload
    files = {file.name: file.stat().st_mtime_ns for file in store.session_dir.iterdir()}
    assert store.save_documents(withheld) == {"draft"}
    assert {
        file.name: file.stat().st_mtime_ns for file in store.session_dir.iterdir()
    } == files

    # Closing the draft drops its entry and snapshot with the next commit.
    assert store.save_documents(withheld[1:]) == set()
    assert read_payload(manifest_path.read_bytes())["docs"] == committed[1:]
    assert not snapshot.exists()


def test_late_failure_retains_latest_withheld_snapshot_when_saving_another_doc(
    tmp_path, monkeypatch
):
    store = _store(tmp_path, "current")
    store.begin()
    store.save_documents([DocDescriptor(_valid_state("v1"), None, "A", True, key="A")])
    manifest_path = store.session_dir / "session.json"
    older_name = read_payload(manifest_path.read_bytes())["docs"][0]["snapshot"]
    older = store.session_dir / older_name
    publish = store._write_manifest

    def fail_after_publish(manifest):
        publish(manifest)
        raise OSError("late failure")

    with monkeypatch.context() as failure:
        failure.setattr(store, "_write_manifest", fail_after_publish)
        with pytest.raises(OSError, match="late failure"):
            store.save_documents(
                [DocDescriptor(_valid_state("v2"), None, "A", True, key="A")]
            )

    latest_name = read_payload(manifest_path.read_bytes())["docs"][0]["snapshot"]
    latest = store.session_dir / latest_name
    assert latest != older
    latest_bytes = latest.read_bytes()

    recoverable = store.save_documents(
        [
            WithheldDoc("A", "A", "serialization failed"),
            DocDescriptor(_valid_state("B"), None, "B", True, key="B"),
        ]
    )

    assert recoverable == {"A"}
    assert not older.exists()
    assert latest.read_bytes() == latest_bytes
    docs = read_payload(manifest_path.read_bytes())["docs"]
    assert [entry["snapshot"] for entry in docs[:1]] == [latest_name]
    assert len(docs) == 2
    _dead_pids(monkeypatch)
    recovered = _store(tmp_path, "reader").consume_previous_sessions()
    assert {
        doc.display_name: doc.state["notes"][0]["text"] for doc in recovered.docs
    } == {"A": "v2", "B": "B"}


def test_late_failure_without_new_dirty_snapshot_reconciles_entries(
    tmp_path, monkeypatch
):
    store = _store(tmp_path, "current")
    store.begin()
    path = str(tmp_path / "saved.cdxml")
    dirty_a = DocDescriptor(_valid_state("A1"), path, "A", True, key="A")
    dirty_b = DocDescriptor(_valid_state("B1"), None, "B", True, key="B")
    clean_a = DocDescriptor(_valid_state("A1"), path, "A", False, key="A")
    withheld_a = WithheldDoc("A", "A", "stale plan")
    withheld_b = WithheldDoc("B", "B", "stale plan")
    store.save_documents([dirty_a, dirty_b])
    manifest_path = store.session_dir / "session.json"
    initial_docs = read_payload(manifest_path.read_bytes())["docs"]
    snapshot_a = store.session_dir / initial_docs[0]["snapshot"]
    snapshot_b = store.session_dir / initial_docs[1]["snapshot"]
    payload_b = snapshot_b.read_bytes()

    # Pre-publication failure without new snapshots must not advance the cache.
    with monkeypatch.context() as failure:
        failure.setattr(store, "_write_manifest", Mock(side_effect=OSError("full")))
        with pytest.raises(OSError, match="full"):
            store.save_documents([withheld_b, clean_a])
    assert store.save_documents([withheld_a, withheld_b]) == {"A", "B"}
    assert read_payload(manifest_path.read_bytes())["docs"] == initial_docs

    publish = store._write_manifest

    def fail_after_publish(manifest):
        publish(manifest)
        raise OSError("late failure")

    with monkeypatch.context() as failure:
        failure.setattr(store, "_write_manifest", fail_after_publish)
        with pytest.raises(OSError, match="late failure"):
            store.save_documents([withheld_b, clean_a])

    published_docs = read_payload(manifest_path.read_bytes())["docs"]
    assert store.save_documents([withheld_a, withheld_b]) == {"B"}
    assert read_payload(manifest_path.read_bytes())["docs"] == [
        published_docs[1],
        published_docs[0],
    ]
    assert not snapshot_a.exists()
    assert snapshot_b.read_bytes() == payload_b
    _dead_pids(monkeypatch)
    recovered = _store(tmp_path, "reader").consume_previous_sessions()
    assert [
        (doc.display_name, doc.state["notes"][0]["text"]) for doc in recovered.docs
    ] == [("B", "B1")]


def test_consume_tolerates_a_non_directory_sessions_root(tmp_path, monkeypatch):
    # A broken profile can leave <app-data>/sessions as a regular file; consuming
    # must not raise NotADirectoryError before the editor opens.
    root = tmp_path / "sessions"
    root.write_text("not a directory")

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.docs == []


def test_pid_liveness_rejects_nonpositive_pids():
    assert session_snapshot_store._pid_alive(0) is False
    assert session_snapshot_store._pid_alive(-1) is False


def test_pid_liveness_reports_the_current_process_alive():
    assert session_snapshot_store._pid_alive(os.getpid()) is True


def test_current_process_identity_is_nonempty_and_stable():
    first = session_snapshot_store._process_identity(os.getpid())
    second = session_snapshot_store._process_identity(os.getpid())

    assert first
    assert second == first


def test_process_identity_rejects_nonpositive_pids():
    assert session_snapshot_store._process_identity(0) is None
    assert session_snapshot_store._process_identity(-1) is None


def test_huge_pid_probes_are_exception_free_and_fail_closed():
    huge_pid = 10**100

    assert session_snapshot_store._pid_alive(huge_pid) is True
    assert session_snapshot_store._pid_alive_posix(huge_pid) is True
    assert session_snapshot_store._pid_alive_windows(huge_pid) is True
    assert session_snapshot_store._process_identity(huge_pid) is None
    assert session_snapshot_store._process_identity_linux(huge_pid) is None
    assert session_snapshot_store._process_identity_posix(huge_pid) is None
    assert session_snapshot_store._process_identity_windows(huge_pid) is None


def test_windows_dword_pid_range_is_persisted_while_posix_overflow_fails_closed(
    tmp_path, monkeypatch
):
    high_pid = 4_294_967_295
    root = tmp_path / "sessions"
    store = _store(
        root,
        "high-pid",
        pid=high_pid,
        process_identity="windows:123456",
    )
    store.begin()

    parsed = _store(root, "current")._read_manifest(store.session_dir)
    assert parsed is not None
    assert parsed.pid == high_pid
    assert parsed.process_identity == "windows:123456"

    monkeypatch.setattr(
        session_snapshot_store.os,
        "kill",
        lambda *_args: (_ for _ in ()).throw(
            AssertionError("out-of-range POSIX pid must not reach os.kill")
        ),
    )
    assert session_snapshot_store._pid_alive_posix(high_pid) is True
    assert session_snapshot_store._process_identity_posix(high_pid) is None


def test_linux_start_ticks_handles_spaces_and_close_parens_in_comm():
    fields_3_through_22 = ["S", *(str(value) for value in range(4, 23))]
    stat = f"123 (worker ) name with spaces) {' '.join(fields_3_through_22)}"

    assert session_snapshot_store._linux_start_ticks(stat) == "22"
    assert session_snapshot_store._linux_start_ticks("123 malformed") is None


@pytest.mark.skipif(os.name != "posix", reason="Requires the native POSIX ps command")
def test_posix_process_identity_is_independent_of_caller_timezone(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Seoul")
    first = session_snapshot_store._process_identity_posix(os.getpid())
    monkeypatch.setenv("TZ", "America/New_York")
    second = session_snapshot_store._process_identity_posix(os.getpid())

    assert first
    assert second == first


def test_process_identity_dispatches_to_windows_creation_time(monkeypatch):
    seen: list[int] = []
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr(
        session_snapshot_store,
        "_process_identity_windows",
        lambda pid: (seen.append(pid), "windows:1234")[1],
    )

    assert session_snapshot_store._process_identity(4321) == "windows:1234"
    assert seen == [4321]


def test_process_identity_dispatches_to_portable_posix_fallback(monkeypatch):
    seen: list[int] = []
    monkeypatch.setattr("sys.platform", "freebsd14")
    monkeypatch.setattr(
        session_snapshot_store,
        "_process_identity_posix",
        lambda pid: (seen.append(pid), "posix:start-time")[1],
    )

    assert session_snapshot_store._process_identity(4321) == "posix:start-time"
    assert seen == [4321]


def test_darwin_libproc_failure_is_unknown_without_ps_scheme_fallback(monkeypatch):
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(
        session_snapshot_store,
        "_process_identity_darwin",
        lambda _pid: None,
    )
    monkeypatch.setattr(
        session_snapshot_store,
        "_process_identity_posix",
        lambda _pid: (_ for _ in ()).throw(
            AssertionError("Darwin must not switch to a second-resolution ps token")
        ),
    )

    assert session_snapshot_store._process_identity(4321) is None


def test_process_identity_prefers_darwin_libproc_over_posix_fallback(monkeypatch):
    seen: list[int] = []
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(
        session_snapshot_store,
        "_process_identity_darwin",
        lambda pid: (seen.append(pid), "darwin:1725000000:123456")[1],
    )
    monkeypatch.setattr(
        session_snapshot_store,
        "_process_identity_posix",
        lambda _pid: (_ for _ in ()).throw(
            AssertionError("ps fallback must not run after a libproc success")
        ),
    )

    assert session_snapshot_store._process_identity(4321) == "darwin:1725000000:123456"
    assert seen == [4321]


def test_darwin_libproc_identity_uses_microsecond_start_token(monkeypatch):
    libproc = _FakeLibproc(started_sec=1_725_000_000, started_usec=123_456)
    monkeypatch.setattr(
        session_snapshot_store,
        "_load_darwin_libproc",
        lambda: libproc,
    )

    assert (
        session_snapshot_store.ctypes.sizeof(session_snapshot_store._DarwinProcBsdInfo)
        == 136
    )
    assert (
        session_snapshot_store._process_identity_darwin(4321)
        == "darwin:1725000000:123456"
    )
    assert libproc.calls == [
        (
            4321,
            session_snapshot_store._DARWIN_PROC_PIDTBSDINFO,
            0,
            session_snapshot_store.ctypes.sizeof(
                session_snapshot_store._DarwinProcBsdInfo
            ),
        )
    ]
    assert libproc.proc_pidinfo.argtypes is not None
    assert libproc.proc_pidinfo.restype is session_snapshot_store.ctypes.c_int

    libproc.started_usec = 123_457
    assert (
        session_snapshot_store._process_identity_darwin(4321)
        == "darwin:1725000000:123457"
    )


def test_darwin_libproc_partial_or_invalid_result_falls_back_to_unknown(monkeypatch):
    partial = _FakeLibproc(returned_size=1)
    monkeypatch.setattr(
        session_snapshot_store,
        "_load_darwin_libproc",
        lambda: partial,
    )
    assert session_snapshot_store._process_identity_darwin(4321) is None

    invalid_usec = _FakeLibproc(started_usec=1_000_000)
    monkeypatch.setattr(
        session_snapshot_store,
        "_load_darwin_libproc",
        lambda: invalid_usec,
    )
    assert session_snapshot_store._process_identity_darwin(4321) is None


def test_pid_liveness_uses_a_safe_probe_on_windows_never_os_kill(monkeypatch):
    seen: dict = {}

    def _fake_windows(pid):
        seen["pid"] = pid
        return True

    def _forbidden_kill(*_args, **_kwargs):
        raise AssertionError(
            "os.kill must never be used on Windows (it terminates the target)"
        )

    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr(session_snapshot_store, "_pid_alive_windows", _fake_windows)
    monkeypatch.setattr(session_snapshot_store.os, "kill", _forbidden_kill)

    assert session_snapshot_store._pid_alive(4321) is True
    assert seen["pid"] == 4321


def test_windows_liveness_distinguishes_access_denied_from_missing(monkeypatch):
    access_denied = _FakeKernel32(handle=0, last_error=5)
    _install_fake_kernel32(monkeypatch, access_denied)

    assert session_snapshot_store._pid_alive_windows(4321) is True
    assert access_denied.closed == []
    assert access_denied.OpenProcess.argtypes is not None
    assert access_denied.OpenProcess.restype is not None
    assert access_denied.CloseHandle.argtypes is not None
    assert access_denied.CloseHandle.restype is not None

    missing = _FakeKernel32(handle=0, last_error=87)
    _install_fake_kernel32(monkeypatch, missing)

    assert session_snapshot_store._pid_alive_windows(4321) is False
    assert missing.closed == []


def test_windows_process_identity_closes_handle_on_query_failure(monkeypatch):
    kernel32 = _FakeKernel32(handle=123, process_times_ok=False)
    _install_fake_kernel32(monkeypatch, kernel32)

    assert session_snapshot_store._process_identity_windows(4321) is None
    assert kernel32.closed == [123]
    assert kernel32.GetProcessTimes.argtypes is not None
    assert kernel32.GetProcessTimes.restype is not None


def test_windows_process_identity_uses_creation_filetime_and_closes(monkeypatch):
    kernel32 = _FakeKernel32(handle=456, process_times_ok=True)
    _install_fake_kernel32(monkeypatch, kernel32)

    expected = (0x01234567 << 32) | 0x89ABCDEF
    assert (
        session_snapshot_store._process_identity_windows(4321) == f"windows:{expected}"
    )
    assert kernel32.closed == [456]


def test_old_corrupt_sibling_without_owner_proof_is_preserved(tmp_path, monkeypatch):
    root = tmp_path / "sessions"
    root.mkdir()
    junk = root / "garbage"
    junk.mkdir()
    (junk / "session.json").write_text("{ not json")
    old = time.time() - 3600
    os.utime(junk, (old, old))  # clearly old → a real orphan

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.docs == []
    assert junk.exists()


def test_old_corrupt_sibling_is_pruned_only_when_owner_is_proven_gone(
    tmp_path, monkeypatch
):
    root = tmp_path / "sessions"
    previous = _store(root, "gone", pid=111, process_identity="original-owner")
    previous.begin()
    (previous.session_dir / session_snapshot_store.MANIFEST_NAME).write_text(
        "{ not json",
        encoding="utf-8",
    )
    old = time.time() - 3600
    os.utime(previous.session_dir, (old, old))

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.docs == []
    assert not previous.session_dir.exists()


def test_old_corrupt_live_owner_and_malformed_owner_are_preserved(
    tmp_path, monkeypatch
):
    root = tmp_path / "sessions"
    live = _store(root, "live", pid=444, process_identity="same-owner")
    live.begin()
    malformed = _store(root, "malformed", pid=445, process_identity="owner")
    malformed.begin()

    for store in (live, malformed):
        (store.session_dir / session_snapshot_store.MANIFEST_NAME).write_text(
            "{ not json",
            encoding="utf-8",
        )
        old = time.time() - 3600
        os.utime(store.session_dir, (old, old))
    (malformed.session_dir / session_snapshot_store.OWNER_NAME).write_text(
        "{ malformed",
        encoding="utf-8",
    )

    monkeypatch.setattr(session_snapshot_store, "_pid_alive", lambda _pid: True)
    monkeypatch.setattr(
        session_snapshot_store,
        "_process_identity",
        lambda pid: "same-owner" if pid == 444 else None,
    )
    result = _store(root, "cur").consume_previous_sessions()

    assert result.docs == []
    assert live.session_dir.exists()
    assert malformed.session_dir.exists()


def test_recently_created_unreadable_sibling_is_left_alone(tmp_path, monkeypatch):
    # A sibling that just made its dir but has not written session.json yet
    # (another instance mid-begin) must not be reaped as if it were an orphan.
    root = tmp_path / "sessions"
    root.mkdir()
    starting = root / "starting-up"
    starting.mkdir()  # freshly created, no manifest

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.docs == []
    assert starting.exists()


def test_snapshot_with_an_uncomparable_number_is_skipped_not_fatal(
    tmp_path, monkeypatch
):
    # A number past the arithmetic context's limit constructs fine and only
    # fails when the range check takes its absolute value. Recovery runs before
    # the event loop starts, and a recorded session is not pruned until a
    # recovery finishes, so an arithmetic error escaping here aborts every
    # launch.
    root = tmp_path / "sessions"
    prev = _store(root, "prev", pid=55)
    prev.begin()
    prev.save_documents(
        [
            DocDescriptor(
                state=_valid_state("good"),
                file_path=None,
                display_name="Good",
                dirty=True,
            ),
            DocDescriptor(
                state=_valid_state("huge"),
                file_path=None,
                display_name="Huge",
                dirty=True,
            ),
        ]
    )
    manifest = read_payload(
        (root / "prev" / "session.json").read_text(encoding="utf-8")
    )
    huge_snapshot = next(
        entry["snapshot"]
        for entry in manifest["docs"]
        if entry["display_name"] == "Huge"
    )
    snapshot_path = root / "prev" / huge_snapshot
    text = snapshot_path.read_text(encoding="utf-8")
    assert "18.0" in text
    snapshot_path.write_text(text.replace("18.0", "1e999999999", 1), encoding="utf-8")

    _dead_pids(monkeypatch)
    result = _store(root, "cur").consume_previous_sessions()

    assert result.recovered_unsaved == 1
    assert [doc.display_name for doc in result.docs] == ["Good"]


@pytest.mark.parametrize(
    "case",
    [
        "clean",
        "live",
        "uncertain",
        "crash",
        "dirty",
        "orphan",
        "staging",
        "malformed",
        "unknown",
    ],
)
def test_completed_cleanup_retains_every_recovery_or_uncertain_case(
    tmp_path, monkeypatch, case
):
    previous = _store(tmp_path, "previous")
    previous.begin()
    dirty = case == "dirty"
    previous.save_documents(
        [DocDescriptor(_valid_state(), "/saved.cdxml", "Saved", dirty)]
    )
    if case != "crash":
        previous.mark_clean_exit()
    if case == "orphan":
        # An interrupted generation leaves an unreferenced numbered snapshot.
        (previous.session_dir / "doc-8-0.json").write_text("unique work")
    if case == "staging":
        (previous.session_dir / ".chemvas-abc123.tmp").write_text("{partial")
    if case == "unknown":
        (previous.session_dir / "other.txt").write_text("preserve")
    if case == "malformed":
        (previous.session_dir / "session.json").write_text("broken")
    monkeypatch.setattr(
        session_snapshot_store, "_pid_alive", lambda pid: case in {"live", "uncertain"}
    )
    monkeypatch.setattr(session_snapshot_store, "_process_identity", lambda pid: None)
    before = {p.name: p.read_bytes() for p in previous.session_dir.iterdir()}
    current = _store(tmp_path, "current")
    current.begin()
    current.prune_completed_sessions()
    if case in {"dirty", "orphan", "staging"}:
        assert not previous.session_dir.exists()
        return

    assert current.session_dir.exists()
    if case == "clean":
        assert not previous.session_dir.exists()
    else:
        assert {
            p.name: p.read_bytes() for p in previous.session_dir.iterdir()
        } == before


def test_completed_cleanup_preserves_nested_or_symlinked_metadata(
    tmp_path, monkeypatch
):
    _dead_pids(monkeypatch)
    for kind in ("directory", "symlink"):
        previous = _store(tmp_path, kind)
        previous.begin()
        previous.mark_clean_exit()
        owner = previous.session_dir / "owner.json"
        owner.unlink(missing_ok=True)
        if kind == "directory":
            owner.mkdir()
            payload = owner / "snapshot.json"
            payload.write_text("unique work")
        else:
            payload = tmp_path / "outside.json"
            payload.write_text("unique work")
            owner.symlink_to(payload)
        _store(tmp_path, "current").prune_completed_sessions()
        assert previous.session_dir.exists()
        assert payload.read_text() == "unique work"
        assert owner.exists()


@pytest.mark.parametrize(
    "initial,final",
    [(None, "source.cdxml"), ("a.cdxml", "b.cdxml"), ("source.cdxml", None)],
)
def test_recovery_tracks_protected_source_without_content_change(
    tmp_path, monkeypatch, initial, final
):
    store = _store(tmp_path, "writer")
    store.begin()
    for source in (initial, final):
        store.save_documents(
            [
                DocDescriptor(
                    _valid_state("unchanged"),
                    None,
                    "Copy",
                    True,
                    key="canvas",
                    protected_import_source_path=str(tmp_path / source)
                    if source
                    else None,
                )
            ]
        )
    monkeypatch.setattr(session_snapshot_store, "_pid_alive", lambda pid: False)
    restored = _store(tmp_path, "reader").consume_previous_sessions()
    assert len(restored.docs) == 1
    expected = str(tmp_path / final) if final else None
    assert restored.docs[0].protected_import_source_path == expected


def test_protected_dirty_named_clean_exit_stays_readable_and_prunes(
    tmp_path, monkeypatch
):
    saved = tmp_path / "molecule.cdxml"
    previous = _store(tmp_path, "previous")
    previous.begin()
    previous.save_documents(
        [
            DocDescriptor(
                state=_valid_state("edited"),
                file_path=str(saved),
                display_name="molecule.cdxml",
                dirty=True,
                protected_import_source_path=str(tmp_path / "source.cdxml"),
            )
        ]
    )

    previous.mark_clean_exit()

    manifest = read_payload(
        (previous.session_dir / "session.json").read_text(encoding="utf-8")
    )
    assert manifest["clean_exit"] is True
    assert manifest["docs"] == [
        {
            "file_path": str(saved),
            "display_name": "molecule.cdxml",
            "dirty": False,
            "snapshot": None,
        }
    ]
    assert previous._read_manifest(previous.session_dir) is not None

    _dead_pids(monkeypatch)
    _store(tmp_path, "current").prune_completed_sessions()
    assert not previous.session_dir.exists()


def test_active_pruning_leaves_non_snapshot_entries(tmp_path):
    store = _store(tmp_path, "writer")
    store.begin()
    foreign = store.session_dir / "doc-notes.json"
    foreign.write_text("keep")
    directory = store.session_dir / "doc-4-0.json"
    directory.mkdir()
    store.save_documents([DocDescriptor(_valid_state(), None, "Draft", True)])
    store.mark_clean_exit()
    assert foreign.read_text() == "keep"
    assert directory.is_dir()


@pytest.mark.parametrize("clean", [True, False])
def test_cleanup_keeps_unrecognized_json_next_to_snapshots(
    tmp_path, monkeypatch, clean
):
    _dead_pids(monkeypatch)
    store = _store(tmp_path, "previous")
    store.begin()
    store.save_documents([DocDescriptor(_valid_state(), None, "Draft", True)])
    if clean:
        store.mark_clean_exit()
    other = store.session_dir / "doc-orphan.json"
    other.write_bytes(b"keep")
    reader = _store(tmp_path, "reader")
    reader.prune_completed_sessions()
    reader.release_sessions(reader.consume_previous_sessions().release)
    assert other.read_bytes() == b"keep"
    assert not list(store.session_dir.glob("doc-1-*.json"))


def test_active_snapshot_never_writes_through_or_prunes_a_link(tmp_path):
    store = _store(tmp_path, "writer")
    store.begin()
    other = tmp_path / "other.json"
    other.write_bytes(b"keep")
    alias = store.session_dir / "doc-1-0.json"
    try:
        alias.symlink_to(other)
    except OSError as exc:
        pytest.skip(str(exc))
    doc = DocDescriptor(_valid_state(), None, "Draft", True)
    with pytest.raises(OSError):
        store.save_documents([doc])
    assert other.read_bytes() == b"keep"
    store.save_documents([doc])
    store.mark_clean_exit()
    assert alias.is_symlink()
