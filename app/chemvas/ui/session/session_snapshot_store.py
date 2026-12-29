"""On-disk autosave session store: manifest + per-document snapshots.

Owns one directory per running instance under ``<app-data>/sessions/`` and, on
launch, reads back the directories left by other instances to decide what to
recover. Every write goes through the same atomic writer used for real saves;
every read tolerates a corrupt or half-written file (returns/skips rather than
raising), so a broken app-data dir can never take down the editor.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from chemvas.core.document_io import (
    ATOMIC_STAGING_PREFIX,
    ATOMIC_STAGING_SUFFIX,
    atomic_write_text,
    read_snapshot,
    write_snapshot,
)
from chemvas.domain.document import CANVAS_FILE_VERSION
from chemvas.domain.json_io import strict_json_loads
from chemvas.features.session import (
    DocDescriptor,
    DocEntry,
    RestoredDoc,
    SessionManifest,
    WithheldDoc,
    entries_after_clean_exit,
    entries_to_restore,
    is_consumable,
    is_valid_process_identity,
    manifest_from_json,
    manifest_to_json,
    needs_snapshot,
    plan_restore,
    should_persist,
)
from chemvas.ui.canvas.canvas_document_metadata_state import canonical_document_digest
from chemvas.ui.window.main_window_path_logic import is_saved_document_path

if TYPE_CHECKING:
    from collections.abc import Collection, Hashable, Mapping, Sequence

MANIFEST_NAME = "session.json"
OWNER_NAME = "owner.json"

_OWNER_SCHEMA_VERSION = 1
_MAX_PID = 4_294_967_295
_MAX_POSIX_PID = 2_147_483_647
_MAX_MANIFEST_BYTES = 1024 * 1024
_MAX_OWNER_BYTES = 4096

_DARWIN_PROC_PIDTBSDINFO = 3
_DARWIN_MAXCOMLEN = 16

# Age is necessary but no longer sufficient to reap a directory with no readable
# manifest: its owner sidecar must also prove that the process is gone. A newly
# starting instance creates its dir before atomically writing session.json, and
# that transient window must never be mistaken for an orphan and deleted.
_ORPHAN_REAP_AGE_SECONDS = 60.0


class _DarwinProcBsdInfo(ctypes.Structure):
    """ctypes mirror of Darwin's public ``struct proc_bsdinfo``."""

    _fields_ = [
        ("pbi_flags", ctypes.c_uint32),
        ("pbi_status", ctypes.c_uint32),
        ("pbi_xstatus", ctypes.c_uint32),
        ("pbi_pid", ctypes.c_uint32),
        ("pbi_ppid", ctypes.c_uint32),
        ("pbi_uid", ctypes.c_uint32),
        ("pbi_gid", ctypes.c_uint32),
        ("pbi_ruid", ctypes.c_uint32),
        ("pbi_rgid", ctypes.c_uint32),
        ("pbi_svuid", ctypes.c_uint32),
        ("pbi_svgid", ctypes.c_uint32),
        ("rfu_1", ctypes.c_uint32),
        ("pbi_comm", ctypes.c_char * _DARWIN_MAXCOMLEN),
        ("pbi_name", ctypes.c_char * (2 * _DARWIN_MAXCOMLEN)),
        ("pbi_nfiles", ctypes.c_uint32),
        ("pbi_pgid", ctypes.c_uint32),
        ("pbi_pjobc", ctypes.c_uint32),
        ("e_tdev", ctypes.c_uint32),
        ("e_tpgid", ctypes.c_uint32),
        ("pbi_nice", ctypes.c_int32),
        ("pbi_start_tvsec", ctypes.c_uint64),
        ("pbi_start_tvusec", ctypes.c_uint64),
    ]


@dataclass(frozen=True)
class _OwnerRecord:
    exists: bool
    pid: int | None = None
    process_identity: str | None = None


def _read_bounded_json(path: Path, *, max_bytes: int) -> object:
    with path.open("rb") as stream:
        payload = stream.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise ValueError(f"JSON payload exceeds the {max_bytes}-byte limit")
    return strict_json_loads(payload)


def _bounded_json_text(value: object, *, max_bytes: int) -> str:
    text = json.dumps(value, indent=2)
    if len(text.encode("utf-8")) > max_bytes:
        raise ValueError(f"JSON payload exceeds the {max_bytes}-byte limit")
    return text


def _is_old_orphan(child: Path) -> bool:
    try:
        return (time.time() - child.stat().st_mtime) > _ORPHAN_REAP_AGE_SECONDS
    except OSError:
        return False


def _referenced_snapshots(entries: Sequence[DocEntry]) -> set[str]:
    """Names still owned by a manifest, including retained recovery entries."""
    return {entry.snapshot for entry in entries if entry.snapshot is not None}


def _is_snapshot_name(name: str) -> bool:
    # The original format used a single index, later versions add a generation.
    return re.fullmatch(r"doc-[0-9]+(?:-[0-9]+)?\.json", name) is not None


def _is_session_file(path: Path, *, allow_snapshots: bool) -> bool:
    """Whether cleanup may delete ``path`` as one of the session's own files.

    Staging files of the session's own atomic writes are session files.
    """
    return (
        path.is_file()
        and not path.is_symlink()
        and (
            path.name in {MANIFEST_NAME, OWNER_NAME}
            or (
                path.name.startswith(ATOMIC_STAGING_PREFIX)
                and path.name.endswith(ATOMIC_STAGING_SUFFIX)
            )
            or (allow_snapshots and _is_snapshot_name(path.name))
        )
    )


def _contains_only_session_files(directory: Path, *, allow_snapshots: bool) -> bool:
    """Cleanup must leave unrecognized contents and symbolic links untouched."""
    try:
        return all(
            _is_session_file(path, allow_snapshots=allow_snapshots)
            for path in directory.iterdir()
        )
    except OSError:
        return False


def _remove_session_dir(directory: Path) -> None:
    """Delete a directory of session files, its manifest last.

    A file that cannot be deleted leaves the manifest readable, so the next
    release attempt still knows which entries the directory held. A failed
    final rmdir leaves a directory without a manifest, whose removal the next
    release attempt finishes. Anything that appeared after the caller checked
    the directory is not a session file and stays, so that rmdir fails.
    """
    for path in directory.iterdir():
        if path.name != MANIFEST_NAME and _is_session_file(path, allow_snapshots=True):
            path.unlink()
    (directory / MANIFEST_NAME).unlink(missing_ok=True)
    directory.rmdir()


def _finish_session_dir_removal(directory: Path) -> None:
    """Finish a removal that already deleted the manifest.

    Files that appeared after the removal checked the directory are not
    session files, so they stay, and so does the directory holding them.
    """
    for path in directory.iterdir():
        if _is_session_file(path, allow_snapshots=False):
            path.unlink()
    if not any(directory.iterdir()):
        directory.rmdir()


@dataclass
class RestoreResult:
    docs: list[RestoredDoc] = field(default_factory=list)
    recovered_unsaved: int = 0
    # Consumed session id -> snapshot names recovered from it, to release only
    # *after* the restored documents have been re-snapshotted into the new
    # session (see SessionRecoveryService).
    release: dict[str, tuple[str, ...]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _pid_alive(pid: int) -> bool:
    """Best-effort liveness. Unknown → assume alive so we never restore (and
    delete) a session another running instance still owns."""
    if type(pid) is not int or pid <= 0:
        return False
    if pid > _MAX_PID:
        return True
    if sys.platform == "win32":
        return _pid_alive_windows(pid)
    return _pid_alive_posix(pid)


def _pid_alive_posix(pid: int) -> bool:
    if type(pid) is not int or pid <= 0:
        return False
    if pid > _MAX_POSIX_PID:
        return True
    # Signal 0 is a genuine no-op existence probe on POSIX.
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists but owned by another user
    except (OverflowError, ValueError):
        return True
    except OSError:
        return True
    return True


def _pid_alive_windows(pid: int) -> bool:  # pragma: no cover - Windows-only
    # CRITICAL: os.kill(pid, 0) on Windows is not a probe — it routes to
    # TerminateProcess and would kill the target. Query existence via
    # OpenProcess instead. Access the platform-only loader through the module
    # dictionary so cross-platform type checkers do not need a stale ignore.
    if type(pid) is not int or pid <= 0:
        return False
    if pid > _MAX_PID:
        return True

    import ctypes
    from ctypes import wintypes

    kernel32 = vars(ctypes)["windll"].kernel32
    process_query_limited_information = 0x1000
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.GetLastError.argtypes = []
    kernel32.GetLastError.restype = wintypes.DWORD
    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        # ERROR_INVALID_PARAMETER is how OpenProcess reports a nonexistent PID.
        # Access denied and every other uncertain failure must remain "alive" so
        # recovery never consumes a session that another instance may own.
        return kernel32.GetLastError() != 87
    kernel32.CloseHandle(handle)
    return True


def _process_identity(pid: int) -> str | None:
    """Return a stable creation identity for the process currently at ``pid``.

    Unknown is deliberately ``None``: recovery combines this with the separate
    liveness probe and treats an unidentifiable live process as the owner.
    """
    if type(pid) is not int or not 1 <= pid <= _MAX_PID:
        return None
    if sys.platform == "win32":
        return _process_identity_windows(pid)
    if sys.platform.startswith("linux"):
        return _process_identity_linux(pid)
    if sys.platform == "darwin":
        # Do not fall back to ``ps lstart`` here. Its one-second resolution can
        # collide under pid reuse, and switching token schemes between probes
        # would turn a transient libproc failure into a false owner mismatch.
        return _process_identity_darwin(pid)
    return _process_identity_posix(pid)


def _process_identity_linux(pid: int) -> str | None:
    """Linux boot id + /proc start ticks; together they survive pid reuse."""
    if type(pid) is not int or not 1 <= pid <= _MAX_POSIX_PID:
        return None
    try:
        boot_id = (
            Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        )
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    start_ticks = _linux_start_ticks(stat)
    if not boot_id or len(boot_id) > 128 or start_ticks is None:
        return None
    return f"linux:{boot_id}:{start_ticks}"


def _linux_start_ticks(stat: str) -> str | None:
    """Extract field 22 from ``/proc/<pid>/stat`` without splitting ``comm``."""
    # Field 2 (comm) is parenthesized and may itself contain spaces or ``)``.
    # Splitting after its final close paren makes index 19 field 22 (starttime).
    head, separator, tail = stat.rpartition(")")
    fields = tail.split()
    if not separator or "(" not in head or len(fields) <= 19:
        return None
    start_ticks = fields[19]
    return start_ticks if start_ticks.isdecimal() else None


def _load_darwin_libproc():
    return ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)


def _process_identity_darwin(pid: int) -> str | None:
    """Darwin process start time with microsecond precision via libproc."""
    if type(pid) is not int or not 1 <= pid <= _MAX_POSIX_PID:
        return None
    try:
        libproc = _load_darwin_libproc()
        proc_pidinfo = libproc.proc_pidinfo
    except (AttributeError, OSError):
        return None
    proc_pidinfo.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint64,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    proc_pidinfo.restype = ctypes.c_int
    info = _DarwinProcBsdInfo()
    size = ctypes.sizeof(info)
    try:
        received = proc_pidinfo(
            pid,
            _DARWIN_PROC_PIDTBSDINFO,
            0,
            ctypes.byref(info),
            size,
        )
    except (OSError, OverflowError, ValueError):
        return None
    if (
        received != size
        or info.pbi_pid != pid
        or info.pbi_start_tvsec <= 0
        or info.pbi_start_tvusec >= 1_000_000
    ):
        return None
    return f"darwin:{info.pbi_start_tvsec}:{info.pbi_start_tvusec}"


def _process_identity_posix(pid: int) -> str | None:
    """Portable fallback for non-Linux, non-Darwin POSIX systems."""
    if type(pid) is not int or not 1 <= pid <= _MAX_POSIX_PID:
        return None
    environment = dict(os.environ)
    environment["LC_ALL"] = "C"
    # ``ps lstart`` renders in the caller's timezone. Pin it so two Chemvas
    # instances with different environments derive the same creation identity.
    environment["TZ"] = "UTC0"
    try:
        completed = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(pid)],
            check=False,
            capture_output=True,
            text=True,
            timeout=1.0,
            env=environment,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    started_at = completed.stdout.strip()
    if completed.returncode != 0 or not started_at or "\n" in started_at:
        return None
    return f"posix:{started_at}"


def _process_identity_windows(pid: int) -> str | None:  # pragma: no cover
    """Windows process creation FILETIME, queried without signalling it."""
    if type(pid) is not int or not 1 <= pid <= _MAX_PID:
        return None

    import ctypes
    from ctypes import wintypes

    kernel32 = vars(ctypes)["windll"].kernel32
    process_query_limited_information = 0x1000
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        return None
    creation = wintypes.FILETIME()
    exit_time = wintypes.FILETIME()
    kernel_time = wintypes.FILETIME()
    user_time = wintypes.FILETIME()
    try:
        ok = kernel32.GetProcessTimes(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exit_time),
            ctypes.byref(kernel_time),
            ctypes.byref(user_time),
        )
    finally:
        kernel32.CloseHandle(handle)
    if not ok:
        return None
    created_at = (creation.dwHighDateTime << 32) | creation.dwLowDateTime
    return f"windows:{created_at}"


class SnapshotRejectedError(ValueError):
    """A specific drawing could not be serialized. The batch did not commit."""

    def __init__(self, document: DocDescriptor, error: Exception) -> None:
        super().__init__(str(error).strip() or type(error).__name__)
        self.document = document


def _snapshot_digest(doc: DocDescriptor) -> str | None:
    if not doc.dirty:
        return None
    if doc.state_digest is not None:
        return doc.state_digest
    try:
        return canonical_document_digest(doc.state)
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise SnapshotRejectedError(doc, exc) from exc


class SnapshotCleanupError(OSError):
    """The manifest committed, but obsolete snapshots still need cleanup."""

    def __init__(self, error: OSError, recoverable: set[Hashable]) -> None:
        super().__init__(str(error))
        self.recoverable = recoverable


class SessionSnapshotStore:
    def __init__(
        self,
        sessions_root: Path,
        *,
        session_id: str,
        pid: int,
        process_identity: str | None = None,
    ) -> None:
        self._root = sessions_root
        self._id = session_id
        self._pid = pid
        identity = (
            process_identity if process_identity is not None else _process_identity(pid)
        )
        self._process_identity = (
            identity if is_valid_process_identity(identity) else None
        )
        self._dir = sessions_root / session_id
        self._last_signature: object = None
        self._committed_entries: dict[Hashable, DocEntry] = {}
        self._generation = 0
        self._pending_prune: set[str] | None = None

    @property
    def session_dir(self) -> Path:
        return self._dir

    def begin(self) -> None:
        # Best-effort: a read-only or broken app-data dir must not prevent the
        # editor from opening. Autosave simply becomes a no-op in that case.
        with contextlib.suppress(OSError):
            self._dir.mkdir(parents=True, exist_ok=True)
            self._write_manifest(
                SessionManifest(
                    pid=self._pid,
                    clean_exit=False,
                    process_identity=self._process_identity,
                    docs=[],
                )
            )

    def save_documents(
        self, docs: Sequence[DocDescriptor | WithheldDoc]
    ) -> set[Hashable]:
        """Rewrite the manifest + dirty-doc snapshots for the current open set.

        A withheld document keeps the entry, and its snapshot, that the last
        committed manifest recorded for its key; without one it is left out.
        Returns the keys of withheld documents whose unsaved snapshot remains.

        A signature guard makes an unchanged (idle) tick a no-op, so a document
        left open but untouched does not churn the disk every interval.
        """
        persisted: list[tuple[Hashable | None, DocDescriptor | DocEntry]] = []
        recoverable: set[Hashable] = set()
        signature: list[tuple[object, ...]] = []
        for document in docs:
            key = document.key
            if isinstance(document, WithheldDoc):
                kept = self._committed_entries.get(key)
                if kept is not None:
                    persisted.append((key, kept))
                    signature.append((key, kept))
                    if kept.snapshot is not None:
                        recoverable.add(key)
            elif should_persist(
                has_path=bool(document.file_path), dirty=document.dirty
            ):
                persisted.append((key, document))
                signature.append(
                    (
                        key,
                        document.file_path,
                        document.display_name,
                        document.dirty,
                        document.protected_import_source_path,
                        _snapshot_digest(document),
                    )
                )
        if signature == self._last_signature:
            self._retry_prune(recoverable)
            return recoverable

        # Each generation writes payloads under fresh, unique names and only
        # prunes the previous generation *after* the new manifest is committed.
        # A crash mid-write therefore always leaves the on-disk manifest pointing
        # at intact payloads — never at a name that has been overwritten with a
        # different document's state.
        self._generation += 1
        generation = self._generation
        entries: list[DocEntry] = []
        created: set[str] = set()
        intended_manifest: SessionManifest | None = None
        committed_entries: dict[Hashable, DocEntry] = {}
        try:
            for index, (key, doc) in enumerate(persisted):
                entry = (
                    doc
                    if isinstance(doc, DocEntry)
                    else self._write_entry(doc, generation, index, created)
                )
                entries.append(entry)
                if key is not None:
                    committed_entries[key] = entry
            intended_manifest = SessionManifest(
                pid=self._pid,
                clean_exit=False,
                process_identity=self._process_identity,
                docs=entries,
            )
            self._write_manifest(intended_manifest)
        except Exception:
            self._discard_uncommitted(
                created,
                intended_manifest=intended_manifest,
                committed_entries=committed_entries,
            )
            raise
        # Withheld documents keep what the committed manifest names.
        self._committed_entries = committed_entries
        self._last_signature = signature
        # Only the latest committed manifest defines the live snapshots.
        self._pending_prune = _referenced_snapshots(entries)
        self._retry_prune(recoverable)
        return recoverable

    def _write_entry(
        self, doc: DocDescriptor, generation: int, index: int, created: set[str]
    ) -> DocEntry:
        """Stage one live document and track only completed writes for rollback."""
        snapshot_name: str | None = None
        if needs_snapshot(dirty=doc.dirty):
            snapshot_name = f"doc-{generation}-{index}.json"
            try:
                self._write_snapshot(snapshot_name, doc.state)
            except (TypeError, ValueError, OverflowError, RecursionError) as exc:
                raise SnapshotRejectedError(doc, exc) from exc
            created.add(snapshot_name)
        return DocEntry(
            file_path=doc.file_path,
            display_name=doc.display_name,
            dirty=doc.dirty,
            snapshot=snapshot_name,
            protected_import_source_path=doc.protected_import_source_path,
        )

    def _discard_uncommitted(
        self,
        created: set[str],
        *,
        intended_manifest: SessionManifest | None = None,
        committed_entries: dict[Hashable, DocEntry] | None = None,
    ) -> None:
        """Undo only this attempt's successful writes, never a retained snapshot.

        Check the manifest first in case publication succeeded before a later
        error. An unreadable manifest is not permission to delete its files.
        """
        if not created and intended_manifest is None:
            return
        manifest = self._read_manifest(self._dir)
        if manifest is None:
            if not created:
                return
            # begin() can fail before creating even the initial manifest.
            # Only a definitely missing file makes every new name disposable.
            try:
                self._manifest_path(self._dir).lstat()
            except FileNotFoundError:
                keep: set[str] = set()
            except OSError:
                return
            else:
                return
        else:
            keep = _referenced_snapshots(manifest.docs)
            published_intended = (
                intended_manifest is not None
                and manifest.pid == intended_manifest.pid
                and manifest.clean_exit == intended_manifest.clean_exit
                and manifest.docs == intended_manifest.docs
            )
            if published_intended or not created.isdisjoint(keep):
                # A late failure after publication invalidated the previous
                # no-op check and any cleanup plan based on the old manifest.
                self._last_signature = None
                self._pending_prune = None
                if published_intended and committed_entries is not None:
                    self._committed_entries = committed_entries
        for name in created - keep:
            path = self._dir / name
            try:
                if _is_session_file(path, allow_snapshots=True):
                    path.unlink(missing_ok=True)
            except OSError:
                # Preserve the original write failure. If the user undoes the
                # triggering edit, even the next idle tick must retry cleanup.
                self._pending_prune = keep

    def _retry_prune(self, recoverable: set[Hashable]) -> None:
        if self._pending_prune is None:
            return
        # Deletion can fail while another process holds an old file open.
        # Keep the retry set without reporting a failed document write.
        try:
            self._prune_snapshots(self._pending_prune)
        except OSError as exc:
            raise SnapshotCleanupError(exc, recoverable) from exc
        self._pending_prune = None

    def mark_clean_exit(self) -> None:
        manifest = self._read_manifest(self._dir)
        if manifest is None:
            return
        manifest.docs = entries_after_clean_exit(manifest.docs)
        manifest.clean_exit = True
        self._write_manifest(manifest)
        self._prune_snapshots(set())

    def consume_previous_sessions(self) -> RestoreResult:
        """Read unsaved sibling snapshots and return deferred cleanup candidates.

        The service must durably snapshot opened copies before pruning their
        sources. Unreadable snapshots and live owners' sessions are retained.
        """
        sessions: dict[str, tuple[SessionManifest, float]] = {}
        result = RestoreResult()
        for child in self._sibling_dirs():
            manifest = self._read_manifest(child)
            if manifest is None:
                # A corrupt manifest is not proof that its owner is gone. Reap
                # only an old directory whose independently readable sidecar
                # proves that the recorded process exited or its pid was reused.
                if _is_old_orphan(child) and self._owner_proves_orphan(child):
                    if any(child.glob("doc-*.json")):
                        result.warnings.append(
                            f"Could not read the recovery manifest in {child}. "
                            "The saved snapshots have been kept."
                        )
                    elif _contains_only_session_files(child, allow_snapshots=False):
                        shutil.rmtree(child, ignore_errors=True)
                    else:
                        result.warnings.append(
                            f"Recovery directory contains unrecognized files: {child}. "
                            "Its contents have been kept."
                        )
                continue
            try:
                mtime = child.stat().st_mtime
            except OSError:
                # Another instance consumed this sibling between listing and now.
                continue
            sessions[child.name] = (manifest, mtime)

        identities: dict[int, str | None] = {}

        def process_identity_for(pid: int) -> str | None:
            if pid not in identities:
                identities[pid] = _process_identity(pid)
            return identities[pid]

        candidates = (
            (session_id, manifest, mtime)
            for session_id, (manifest, mtime) in sessions.items()
        )
        recoverable = plan_restore(
            candidates,
            is_alive=_pid_alive,
            process_identity_for=process_identity_for,
        )

        for session_id in recoverable:
            manifest, _ = sessions[session_id]
            recovered: list[str] = []
            failed = False
            for entry in entries_to_restore(manifest):
                restored = self._restore_entry(self._root / session_id, entry)
                if restored is None or entry.snapshot is None:
                    failed = True
                    result.warnings.append(
                        f"Could not recover unsaved edits for {entry.display_name}. "
                        f"Recovery files have been kept in {self._root / session_id}."
                    )
                    continue
                result.docs.append(
                    replace(restored, recovery_key=f"{session_id}/{entry.snapshot}")
                )
                result.recovered_unsaved += 1
                recovered.append(entry.snapshot)
            # Defer deletion: the caller releases these only after the documents
            # are safely snapshotted into the new session, so a crash mid-restore
            # cannot destroy the last on-disk copy of the recovered work.
            if recovered or not failed:
                result.release[session_id] = tuple(recovered)
        return result

    def release_sessions(self, release: Mapping[str, Collection[str]]) -> None:
        """Release recovered snapshots once their copies persist in this session.

        ``release`` maps consumed session ids to the snapshot names recovered
        from them. A session left with no unsaved entry and only its own files
        is deleted. Otherwise the recovered entries leave its manifest and the
        snapshots it no longer references are deleted, while unreadable
        snapshots and unrecognized contents stay, so no later recovery offers
        a released copy again.
        """
        for session_id, recovered in release.items():
            if Path(session_id).name != session_id or session_id in {
                "",
                ".",
                "..",
                self._id,
            }:
                raise ValueError("Invalid recovery session identifier")
            path = self._root / session_id
            if path.is_symlink():
                raise ValueError("Recovery sessions cannot be symbolic links")
            manifest = self._read_manifest(path)
            if manifest is None:
                if not path.exists():
                    continue  # Another instance released it first.
                # The manifest was read when this session was consumed and
                # only a removal deletes it, after every snapshot. A snapshot
                # beside a missing manifest means something else removed it.
                if self._manifest_path(path).exists() or any(path.glob("doc-*.json")):
                    raise ValueError(
                        f"Could not read the recovery manifest in {path}. "
                        "Its contents have been kept."
                    )
                _finish_session_dir_removal(path)
                continue
            recovered_names = frozenset(recovered)
            kept = [
                entry
                for entry in manifest.docs
                if entry.snapshot not in recovered_names
            ]
            if not any(entry.dirty for entry in kept) and _contains_only_session_files(
                path, allow_snapshots=True
            ):
                _remove_session_dir(path)
                continue
            if kept != manifest.docs:
                manifest.docs = kept
                self._commit_manifest(path, manifest)
            referenced = _referenced_snapshots(kept)
            for snapshot in path.glob("doc-*.json"):
                if (
                    snapshot.name not in referenced
                    and (
                        snapshot.name in recovered_names
                        or _is_snapshot_name(snapshot.name)
                    )
                    and not snapshot.is_symlink()
                    and snapshot.is_file()
                ):
                    snapshot.unlink(missing_ok=True)

    def prune_completed_sessions(self) -> None:
        """Remove stopped clean sessions, including explicitly discarded work."""
        for child in self._sibling_dirs():
            if child.is_symlink():
                continue
            manifest = self._read_manifest(child)
            if manifest is None or not manifest.clean_exit or _pid_alive(manifest.pid):
                continue
            # A clean exit records completed Save/Discard choices. Legacy
            # snapshots in it are discarded work; unknown contents stay intact.
            if not _contains_only_session_files(child, allow_snapshots=True):
                continue
            shutil.rmtree(child, ignore_errors=True)

    def unrestored_snapshot_directories(self) -> list[Path]:
        """Discover alternate-root crash data without consuming or deleting it.

        The regular recovery owner predicates also apply here: a live or
        uncertain owner and a clean exit never become a recovery warning.
        """
        found: list[Path] = []
        for child in self._sibling_dirs():
            manifest = self._read_manifest(child)
            if manifest is None:
                recoverable = _is_old_orphan(child) and self._owner_proves_orphan(child)
            else:
                recoverable = is_consumable(
                    manifest,
                    is_alive=_pid_alive,
                    process_identity_for=_process_identity,
                )
            if recoverable and any(child.glob("doc-*.json")):
                found.append(child)
        return found

    # --- internals --------------------------------------------------------

    def _sibling_dirs(self) -> list[Path]:
        # Best-effort: the sessions root may be missing, or (if app-data is
        # broken) be a regular file — iterdir raises NotADirectoryError then.
        # Either way there are no recoverable sessions; never block startup.
        try:
            children = list(self._root.iterdir())
        except OSError:
            return []
        return [
            child
            for child in children
            if child.is_dir() and not child.is_symlink() and child.name != self._id
        ]

    def _restore_entry(self, session_dir: Path, entry: DocEntry) -> RestoredDoc | None:
        # Recovery means the unsaved snapshot. Reopening a saved version cannot
        # recover missing edits and must not be presented as a successful copy.
        file_path = (
            entry.file_path
            if entry.file_path and is_saved_document_path(entry.file_path)
            else None
        )
        if entry.snapshot:
            snapshot = session_dir / entry.snapshot
            if (
                Path(entry.snapshot).name != entry.snapshot
                or "\\" in entry.snapshot
                or snapshot.is_symlink()
            ):
                return None
            state = self._read_state(snapshot)
            if state is not None:
                return RestoredDoc(
                    state=state,
                    file_path=file_path,
                    display_name=entry.display_name,
                    dirty=entry.dirty,
                    protected_import_source_path=entry.protected_import_source_path,
                )
        return None

    def _read_state(self, path: Path) -> dict | None:
        # Same narrowing as _read_manifest: a missing or unreadable file raises
        # OSError, a corrupt or schema-invalid payload raises ValueError, and
        # either means this entry is not recoverable. A programming error must
        # not be mistaken for a corrupt document and drop it from the restore.
        try:
            if path.suffix.lower() == ".cdxml":
                from chemvas.features.document_files import read_document as read_cdxml

                return read_cdxml(path).state
            return read_snapshot(path).state
        except (OSError, ValueError):
            return None

    def _manifest_path(self, session_dir: Path) -> Path:
        return session_dir / MANIFEST_NAME

    def _owner_path(self, session_dir: Path) -> Path:
        return session_dir / OWNER_NAME

    def _read_manifest(self, session_dir: Path) -> SessionManifest | None:
        try:
            data = _read_bounded_json(
                self._manifest_path(session_dir), max_bytes=_MAX_MANIFEST_BYTES
            )
        except (OSError, RecursionError, UnicodeError, ValueError):
            return None
        manifest = manifest_from_json(data)
        if manifest is None:
            return None
        owner_exists, process_identity = self._read_owner_identity(
            session_dir, manifest.pid
        )
        if owner_exists:
            # A malformed/unreadable sidecar makes ownership uncertain. Clear
            # even a development-v2 embedded identity so recovery fails closed.
            manifest.process_identity = process_identity
        # With no sidecar, retain an identity embedded by the short-lived v2
        # development format; legacy v1 manifests remain identity-less.
        return manifest

    def _commit_manifest(self, session_dir: Path, manifest: SessionManifest) -> None:
        atomic_write_text(
            self._manifest_path(session_dir),
            _bounded_json_text(
                manifest_to_json(manifest), max_bytes=_MAX_MANIFEST_BYTES
            ),
        )

    def _write_manifest(self, manifest: SessionManifest) -> None:
        self._commit_manifest(self._dir, manifest)
        # Commit the old-version-readable manifest first. A sidecar failure is
        # safe: new readers fall back to conservative PID-only ownership.
        with contextlib.suppress(OSError):
            self._write_owner_identity()

    def _read_owner_identity(
        self, session_dir: Path, manifest_pid: int
    ) -> tuple[bool, str | None]:
        owner = self._read_owner_record(session_dir)
        if not owner.exists:
            return False, None
        if owner.pid != manifest_pid:
            return True, None
        return True, owner.process_identity

    def _read_owner_record(self, session_dir: Path) -> _OwnerRecord:
        try:
            data = _read_bounded_json(
                self._owner_path(session_dir), max_bytes=_MAX_OWNER_BYTES
            )
        except FileNotFoundError:
            return _OwnerRecord(exists=False)
        except (OSError, RecursionError, UnicodeError, ValueError):
            return _OwnerRecord(exists=True)
        if not isinstance(data, dict) or set(data) != {
            "version",
            "pid",
            "process_identity",
        }:
            return _OwnerRecord(exists=True)
        version = data.get("version")
        pid = data.get("pid")
        process_identity = data.get("process_identity")
        if (
            type(version) is not int
            or version != _OWNER_SCHEMA_VERSION
            or type(pid) is not int
            or not 1 <= pid <= _MAX_PID
            or not is_valid_process_identity(process_identity)
        ):
            return _OwnerRecord(exists=True)
        return _OwnerRecord(
            exists=True,
            pid=pid,
            process_identity=process_identity,
        )

    def _owner_proves_orphan(self, session_dir: Path) -> bool:
        owner = self._read_owner_record(session_dir)
        if owner.pid is None or owner.process_identity is None:
            return False
        if not _pid_alive(owner.pid):
            return True
        live_identity = _process_identity(owner.pid)
        return (
            is_valid_process_identity(live_identity)
            and live_identity != owner.process_identity
        )

    def _write_owner_identity(self) -> None:
        owner_path = self._owner_path(self._dir)
        if (
            not is_valid_process_identity(self._process_identity)
            or type(self._pid) is not int
            or not 1 <= self._pid <= _MAX_PID
        ):
            owner_path.unlink(missing_ok=True)
            return
        atomic_write_text(
            owner_path,
            _bounded_json_text(
                {
                    "version": _OWNER_SCHEMA_VERSION,
                    "pid": self._pid,
                    "process_identity": self._process_identity,
                },
                max_bytes=_MAX_OWNER_BYTES,
            ),
        )

    def _write_snapshot(self, name: str, state: dict) -> None:
        path = self._dir / name
        # A new generation never owns a pre-existing entry. In particular,
        # the document writer would otherwise follow a symlink here.
        if os.path.lexists(path):
            raise FileExistsError(f"Snapshot destination already exists: {path}")
        write_snapshot(path, state, CANVAS_FILE_VERSION)

    def _prune_snapshots(self, keep: set[str]) -> None:
        for child in self._dir.glob("doc-*.json"):
            if child.name not in keep and _is_session_file(child, allow_snapshots=True):
                child.unlink(missing_ok=True)


def new_session_store(sessions_root: Path) -> SessionSnapshotStore:
    pid = os.getpid()
    session_id = f"{pid}-{uuid.uuid4().hex}"
    return SessionSnapshotStore(sessions_root, session_id=session_id, pid=pid)


__all__ = ["RestoreResult", "SessionSnapshotStore", "new_session_store"]
