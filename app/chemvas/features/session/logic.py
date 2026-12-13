"""Pure model + policy for autosave sessions.

A *session* is the set of documents a running Chemvas instance has open. Every
few seconds the recovery service snapshots that set to disk (manifest + per-doc
payloads). On explicit recovery the store reads sibling sessions and this
module decides whose unsaved work to recover.

Policy summary (see :func:`should_persist` / :func:`entries_to_restore`):

* Only *dirty* docs get a payload snapshot. Clean saved docs retain their path
  in the manifest for compatibility; blank untitled canvases are ignored.
* A **clean exit** means close prompts resolved every unsaved doc. It offers
  no recovery, so discarded work never resurrects; startup cleanup retires it
  once its process is gone. Named entries stay as path references, with dirty
  state, snapshots, and protected import sources cleared together.
* An **unclean exit** offers its dirty snapshots as new unsaved copies through
  the explicit recovery action. Startup opens no previous documents.

No Qt and no filesystem here — the store injects ``pid`` liveness and process
identity predicates and does all IO, which keeps every rule below unit-testable.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable, Iterable

SESSION_SCHEMA_VERSION = 1
_DEVELOPMENT_SESSION_SCHEMA_VERSION = 2
_MAX_PID = 4_294_967_295
_MAX_PROCESS_IDENTITY_LENGTH = 256
JsonObject = dict[str, Any]


@dataclass(frozen=True)
class DocDescriptor:
    """A live document the service hands to the store each autosave tick.

    ``state_digest`` may accompany a freshly collected, unmodified snapshot. It
    is only an in-memory handoff, not a cache across collection or an on-disk
    field. Callers retaining a mutable state omit it so the store hashes afresh.

    ``key`` identifies the live document across ticks, so that a later tick
    withholding it keeps the entry written for it. The path-only descriptors of
    a confirmed Quit carry none: no later tick withholds them.
    """

    state: JsonObject
    file_path: str | None
    display_name: str
    dirty: bool
    state_digest: str | None = None
    key: Hashable | None = None
    protected_import_source_path: str | None = None


@dataclass(frozen=True)
class WithheldDoc:
    """A live document with unsaved edits whose snapshot would adjust or omit data.

    The store writes nothing for it and keeps the entry, if any, that it last
    committed for ``key``; ``reason`` says what the snapshot would lose.
    """

    key: Hashable
    display_name: str
    reason: str


@dataclass
class DocEntry:
    """One document as recorded in a session manifest on disk."""

    file_path: str | None
    display_name: str
    dirty: bool
    snapshot: str | None  # payload filename, or None for a clean saved doc
    protected_import_source_path: str | None = None


@dataclass
class SessionManifest:
    pid: int
    clean_exit: bool
    docs: list[DocEntry] = field(default_factory=list)
    process_identity: str | None = None


@dataclass(frozen=True)
class RestoredDoc:
    """A document reconstructed from a previous session, ready to reopen."""

    state: JsonObject
    file_path: str | None  # Source context only; recovered copies are unbound.
    display_name: str
    dirty: bool
    recovery_key: str | None = None
    protected_import_source_path: str | None = None


def should_persist(*, has_path: bool, dirty: bool) -> bool:
    """Retain saved-path metadata or protect unsaved changes; ignore blanks."""
    return has_path or dirty


def needs_snapshot(*, dirty: bool) -> bool:
    """Only dirty docs need a recovery payload."""
    return dirty


def _unknown_process_identity(_pid: int) -> str | None:
    return None


def is_valid_process_identity(value: object) -> bool:
    """Whether ``value`` is safe to use as an ownership comparison token."""
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and value.isprintable()
        and len(value) <= _MAX_PROCESS_IDENTITY_LENGTH
    )


def is_consumable(
    manifest: SessionManifest,
    *,
    is_alive: Callable[[int], bool],
    process_identity_for: Callable[[int], str | None] = _unknown_process_identity,
) -> bool:
    """Whether an interrupted previous session may be recovered and released.

    True when its process is gone (a crash), or when the live process at its
    pid has a different creation identity (pid reuse). A clean exit is never
    consumable. An identity-less legacy manifest or an identity lookup failure
    is treated as still owned while the pid is live, so uncertainty never
    consumes another instance's work.
    """
    if manifest.clean_exit:
        return False
    if not is_alive(manifest.pid):
        return True
    if not is_valid_process_identity(manifest.process_identity):
        return False
    live_identity = process_identity_for(manifest.pid)
    return (
        is_valid_process_identity(live_identity)
        and live_identity != manifest.process_identity
    )


def plan_restore(
    candidates: Iterable[tuple[str, SessionManifest, float]],
    *,
    is_alive: Callable[[int], bool],
    process_identity_for: Callable[[int], str | None] = _unknown_process_identity,
) -> list[str]:
    """Return the ids of the previous sessions to recover, newest first.

    ``candidates`` is an iterable of ``(session_id, manifest, order_key)`` for
    sessions other than our own (``order_key`` sorts most-recent-last).

    Every consumable session is considered for explicit recovery. Releasing
    its files is conditional on successful reading and durable recovery; the
    store/service enforce those steps. Clean sessions and live or uncertain
    owners' sessions are untouched.
    """
    consumable = [
        (sid, key)
        for (sid, manifest, key) in candidates
        if is_consumable(
            manifest,
            is_alive=is_alive,
            process_identity_for=process_identity_for,
        )
    ]
    consumable.sort(key=lambda item: item[1], reverse=True)
    return [sid for (sid, _key) in consumable]


def entries_to_restore(manifest: SessionManifest) -> list[DocEntry]:
    """Offer only the unsaved work of a consumable session."""
    return [entry for entry in manifest.docs if entry.dirty]


def entries_after_clean_exit(entries: Iterable[DocEntry]) -> list[DocEntry]:
    """Keep saved paths after close prompts have resolved every document.

    Untitled entries are dropped. Each remaining entry clears dirty state, its
    snapshot, and any protected import source together, leaving a readable
    path-only manifest that later cleanup can retire.
    """
    return [
        replace(
            entry,
            dirty=False,
            snapshot=None,
            protected_import_source_path=None,
        )
        for entry in entries
        if entry.file_path
    ]


def manifest_to_json(manifest: SessionManifest) -> JsonObject:
    """Serialize the session and the protected source of each partial draft.

    Ordinary entries retain the v1 shape. Older builds with an exact field
    check leave a session containing a partial draft on disk for this version.
    """
    return {
        "version": SESSION_SCHEMA_VERSION,
        "pid": manifest.pid,
        "clean_exit": manifest.clean_exit,
        "docs": [
            {
                "file_path": entry.file_path,
                "display_name": entry.display_name,
                "dirty": entry.dirty,
                "snapshot": entry.snapshot,
                **(
                    {"protected_import_source_path": entry.protected_import_source_path}
                    if entry.protected_import_source_path
                    else {}
                ),
            }
            for entry in manifest.docs
        ],
    }


def manifest_from_json(data: object) -> SessionManifest | None:
    if not isinstance(data, dict) or type(data.get("version")) is not int:
        return None
    version = data.get("version")
    if version == SESSION_SCHEMA_VERSION:
        if set(data) != {"version", "pid", "clean_exit", "docs"}:
            return None
        process_identity = None
    elif version == _DEVELOPMENT_SESSION_SCHEMA_VERSION:
        if set(data) != {
            "version",
            "pid",
            "process_identity",
            "clean_exit",
            "docs",
        }:
            return None
        process_identity = data.get("process_identity")
        if process_identity is not None and not is_valid_process_identity(
            process_identity
        ):
            return None
    else:
        return None
    pid = data.get("pid")
    clean_exit = data.get("clean_exit")
    raw_docs = data.get("docs")
    if (
        type(pid) is not int
        or not 1 <= pid <= _MAX_PID
        or type(clean_exit) is not bool
        or not isinstance(raw_docs, list)
    ):
        return None
    docs: list[DocEntry] = []
    for raw in raw_docs:
        allowed = {
            "file_path",
            "display_name",
            "dirty",
            "snapshot",
            "protected_import_source_path",
        }
        if not isinstance(raw, dict) or set(raw) not in (
            allowed,
            allowed - {"protected_import_source_path"},
        ):
            return None
        display_name = raw.get("display_name")
        file_path = raw.get("file_path")
        dirty = raw.get("dirty")
        snapshot = raw.get("snapshot")
        protected = raw.get("protected_import_source_path")
        if (
            not isinstance(display_name, str)
            or (file_path is not None and not isinstance(file_path, str))
            or type(dirty) is not bool
            or (snapshot is not None and not isinstance(snapshot, str))
            or (
                protected is not None
                and (
                    not isinstance(protected, str)
                    or not protected
                    or not dirty
                    or snapshot is None
                )
            )
        ):
            return None
        docs.append(
            DocEntry(
                file_path=file_path,
                display_name=display_name,
                dirty=dirty,
                snapshot=snapshot,
                protected_import_source_path=protected,
            )
        )
    return SessionManifest(
        pid=pid,
        clean_exit=clean_exit,
        process_identity=process_identity,
        docs=docs,
    )


__all__ = [
    "SESSION_SCHEMA_VERSION",
    "DocDescriptor",
    "DocEntry",
    "RestoredDoc",
    "SessionManifest",
    "WithheldDoc",
    "entries_after_clean_exit",
    "entries_to_restore",
    "is_consumable",
    "is_valid_process_identity",
    "manifest_from_json",
    "manifest_to_json",
    "needs_snapshot",
    "plan_restore",
    "should_persist",
]
