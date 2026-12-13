from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import ntpath
import os
import posixpath
import stat
import tempfile
from dataclasses import dataclass, field, replace
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from chemvas.core.exclusive_rename import exclusive_rename
from chemvas.domain.document import (
    MAX_DOCUMENT_BYTES,
    build_normalized_document_payload,
    extract_document_state,
    normalize_json_numbers,
)
from chemvas.domain.json_io import strict_json_loads

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

PathType = str | PathLike[str]

# Filesystems without hardlinks or an exclusive rename fail with one of these;
# the exclusive-rename fallback (ADR 0079) publishes the staged file instead.
# EOPNOTSUPP is the Linux alias of ENOTSUP and does not exist everywhere.
_UNSUPPORTED_ERRORS = frozenset(
    {
        errno.ENOTSUP,
        getattr(errno, "EOPNOTSUPP", errno.ENOTSUP),
        errno.ENOSYS,
    }
)
# Windows: ERROR_INVALID_FUNCTION and ERROR_NOT_SUPPORTED.
_UNSUPPORTED_WINERRORS = frozenset({1, 50})


def _unsupported(error: OSError) -> bool:
    return (
        error.errno in _UNSUPPORTED_ERRORS
        or getattr(error, "winerror", None) in _UNSUPPORTED_WINERRORS
    )


def _no_exclusive_create_error(error: OSError, output: Path) -> OSError:
    """Explain a volume that has neither hardlinks nor an exclusive rename."""
    return OSError(
        error.errno,
        "This filesystem cannot safely create a file without overwriting "
        "(no hard links and no exclusive rename). Choose a destination on "
        "another volume, then copy the file here afterward.",
        os.fspath(output),
    )


def _publish_new_file(staging: Path, output: Path) -> None:
    """Publish ``staging`` as ``output`` without replacing an existing path."""
    try:
        os.link(staging, output)
    except OSError as exc:
        # EPERM is a hardlink-only signal; from a rename it is a real error.
        if exc.errno != errno.EPERM and not _unsupported(exc):
            raise
    else:
        # Publication is committed; a best-effort cleanup must not turn it
        # into a failure.
        with contextlib.suppress(OSError):
            staging.unlink()
        return
    # No hardlinks here: publish by exclusive rename (ADR 0079). After a
    # rename the staging name is the output (or reused by someone else), so
    # it is never unlinked.
    try:
        exclusive_rename(staging, output)
    except OSError as exc:
        # A collision (EEXIST) and any other failure pass through.
        if not _unsupported(exc):
            raise
        raise _no_exclusive_create_error(exc, output) from exc


@dataclass(frozen=True)
class ChemvasDocument:
    payload: dict[str, Any]
    state: dict[str, Any]
    source_sha256: str | None = field(default=None, compare=False)


@dataclass(frozen=True)
class ExactDocumentRead:
    """One read of a document file: the bytes read and the document parsed from them.

    The document's ``source_sha256`` is the digest of these bytes, taken in the
    same read.
    """

    source_bytes: bytes
    document: ChemvasDocument


def create_document(state: dict[str, Any], version: int) -> ChemvasDocument:
    try:
        payload = build_normalized_document_payload(state, version)
    except ValueError as exc:
        # This is the save/export side: the state came from our own snapshot,
        # not from a file, so "Invalid Chemvas file." would mislead the user.
        raise ValueError(
            "Failed to save: the document state did not pass validation. "
            "This is a Chemvas bug — please report it."
        ) from exc
    return ChemvasDocument(payload=payload, state=payload["state"])


def parse_document(payload: object) -> ChemvasDocument:
    extract_document_state(payload)
    normalized_payload = cast("dict[str, Any]", normalize_json_numbers(payload))
    normalized_state = cast("dict[str, Any]", normalized_payload["state"])
    return ChemvasDocument(payload=normalized_payload, state=normalized_state)


def write_snapshot(
    path: PathType, state: dict[str, Any], version: int
) -> ChemvasDocument:
    document = create_document(state, version)
    source_sha256: str | None = None

    def write_payload(tmp: Path) -> None:
        nonlocal source_sha256
        _write_snapshot_payload(tmp, document.payload)
        # Bind the baseline to our exact staged bytes, never a later writer's
        # replacement of the destination after the atomic publication.
        with tmp.open("rb") as source:
            source_sha256 = hashlib.file_digest(source, "sha256").hexdigest()

    atomic_write_via_temp(path, write_payload)
    return replace(document, source_sha256=source_sha256)


def _write_snapshot_payload(path: Path, payload: dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
    if path.stat().st_size > MAX_DOCUMENT_BYTES:
        raise ValueError(f"output document exceeds the {MAX_DOCUMENT_BYTES}-byte limit")


def atomic_write_text(path: PathType, text: str, *, encoding: str = "utf-8") -> None:
    atomic_write_via_temp(
        path, lambda tmp: _write_text_payload(tmp, text, encoding=encoding)
    )


def _write_text_payload(path: Path, text: str, *, encoding: str) -> None:
    with path.open("w", encoding=encoding) as handle:
        handle.write(text)


def output_error_for(error: OSError, path: PathType) -> OSError:
    """Keep the OS reason, but report the user's destination, never staging names."""
    reason = error.strerror or str(error) or "Failed to write the output file"
    return OSError(error.errno, reason, os.fspath(path))


@contextlib.contextmanager
def _output_errors(path: PathType) -> Iterator[None]:
    try:
        yield
    except OSError as exc:
        raise output_error_for(exc, path) from exc


def _validate_output_path_text(text: str, *, windows: bool) -> str:
    """Reject raw directory leaves and components that Win32 can trim."""
    path = ntpath if windows else posixpath
    # Path.name would already have dropped trailing separators and dots.
    if path.basename(text) in {"", ".", ".."}:
        raise ValueError(
            f"Output path must name a file, not a directory: {text!r}. "
            "Remove the trailing slash or '.'/'..' component."
        )
    if windows:
        # Keep drive-relative traversal such as C:../file intact.
        parts = ntpath.splitdrive(text)[1].replace("\\", "/").split("/")
        if any(part not in (".", "..") and part.endswith((".", " ")) for part in parts):
            raise ValueError(
                f"Output path contains a Windows trailing dot or space: {text!r}. "
                "Choose a name without trailing dots or spaces."
            )
    return text


def validate_output_path_text(path: PathType) -> str:
    """Validate dialog, CLI and symlink text before Path normalizes it."""
    return _validate_output_path_text(os.fspath(path), windows=os.name == "nt")


def absolute_document_path(path: PathType) -> str:
    """Keep the chosen leaf name and let the OS interpret directory symlinks.

    Path.absolute preserves parent components. Collapsing them lexically
    before opening link/../file can select a different file on POSIX.
    """
    return str(Path(path).absolute())


def resolved_output_path(path: PathType) -> Path:
    """Non-strict lookup, including a symlinked leaf that does not exist yet.

    ``os.path.realpath(..., strict=False)`` collapses ``missing/..`` and
    ``file/..`` onto an existing file. Writers use
    :func:`strict_write_destination` instead of this lookup.
    """
    return Path(os.path.realpath(absolute_document_path(path)))


def strict_write_destination(path: PathType) -> Path:
    """Resolve the file to create or replace.

    ``..`` applies only after an existing directory, so a directory symlink is
    followed and a missing or non-directory component cannot select another
    file. A missing final component is a new file. A final symlink is followed
    to its target. A symlink loop raises.
    """
    candidate = Path(absolute_document_path(validate_output_path_text(path)))
    while True:
        try:
            # Ask the OS to traverse the uncollapsed path. This also catches
            # symlink loops and invalid non-directory components.
            candidate.stat()
        except FileNotFoundError:
            # Only the final filename may be missing. A dangling leaf link
            # may in turn point to a new file through a relative path.
            parent = candidate.parent
            parent.stat()
            parent = Path(os.path.realpath(parent, strict=True))
            try:
                mode = candidate.lstat().st_mode
            except FileNotFoundError:
                return parent / candidate.name
            if not stat.S_ISLNK(mode):
                raise
            # A link text such as "new/" or "new/." is retargeted by Path.
            # On Windows, "new.txt." and "dir./leaf" are retargeted by Win32.
            # Judge the raw text the link holds, before Path or Win32 sees it.
            candidate = parent / validate_output_path_text(os.readlink(candidate))
        else:
            return Path(os.path.realpath(candidate, strict=True))


def _output_mode(target: Path) -> int | None:
    try:
        metadata = target.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(metadata.st_mode):
        # Replacing a FIFO, socket, device or directory would swap in a
        # regular file; refuse from the metadata alone, never by opening it.
        raise OSError(
            errno.EISDIR if stat.S_ISDIR(metadata.st_mode) else errno.EINVAL,
            "The destination is not a regular file. Choose another output file.",
            os.fspath(target),
        )
    if metadata.st_nlink > 1:
        raise OSError(
            errno.EMLINK,
            "The destination has multiple hard links. "
            "Choose another output file to avoid splitting the linked copies.",
            os.fspath(target),
        )
    return stat.S_IMODE(metadata.st_mode)


# atomic_write_via_temp stages each write beside its target under this name.
# A process killed mid-write leaves the staging file behind.
ATOMIC_STAGING_PREFIX = ".chemvas-"
ATOMIC_STAGING_SUFFIX = ".tmp"


@dataclass(frozen=True)
class DiskBaseline:
    """The destination's content as last verified by the caller.

    ``sha256`` is the digest of the bytes then on disk, or ``None`` when the
    destination did not exist.
    """

    sha256: str | None
    # A desktop save passes the resolved target to the session. Preserve the
    # user's original spelling for the final link check as well.
    chosen_path: str | None = field(default=None, compare=False)


class DocumentChangedOnDiskError(Exception):
    """The destination no longer matches the caller's verified baseline."""

    def __init__(self, path: PathType) -> None:
        super().__init__(f"{os.fspath(path)} changed outside Chemvas while saving.")
        self.path = path


def _disk_sha256(target: Path) -> str | None:
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        # O_NONBLOCK keeps a FIFO swapped in after the last check from
        # blocking this open; fstat then refuses anything but a regular file.
        fd = os.open(target, flags)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise OSError(
                errno.EINVAL,
                "The destination is not a regular file. Choose another output file.",
                os.fspath(target),
            )
        return hashlib.file_digest(source, "sha256").hexdigest()


class PinnedOutputPath(str):
    """Carry a single overwrite decision through the string-based desktop APIs.

    Keep the chosen spelling for diagnostics and document claims. The atomic
    writer publishes only to the destination checked before the dialog.
    """

    destination: Path
    baseline: DiskBaseline

    @classmethod
    def pin(cls, path: str, destination: str) -> PinnedOutputPath:
        with _output_errors(path):
            if isinstance(path, cls):
                if path.destination != Path(destination):
                    raise DocumentChangedOnDiskError(path)
                return path
            result = cls(path)
            result.destination = Path(destination)
            mode = _output_mode(result.destination)
            digest = None if mode is None else _disk_sha256(result.destination)
            if mode is not None and digest is None:
                raise DocumentChangedOnDiskError(path)
            result.baseline = DiskBaseline(digest, absolute_document_path(path))
            return result

    def verify(self) -> None:
        with _output_errors(self):
            if strict_write_destination(self) != self.destination:
                raise DocumentChangedOnDiskError(self)
            _output_mode(self.destination)
            if _disk_sha256(self.destination) != self.baseline.sha256:
                raise DocumentChangedOnDiskError(self)


def atomic_write_via_temp(
    path: PathType,
    writer: Callable[[Path], None],
    *,
    baseline: DiskBaseline | None = None,
) -> None:
    """Stage ``writer``'s output beside ``path`` and atomically replace it.

    With ``baseline``, the destination is re-hashed after the staged bytes are
    durable and immediately before the replace; a mismatch raises
    :class:`DocumentChangedOnDiskError` and leaves the destination untouched.
    This closes the window in which the content is built, not the short gap
    between that final check and the rename itself, and it does not lock out
    other programs.
    """
    with _output_errors(path):
        target = strict_write_destination(path)
        if isinstance(path, PinnedOutputPath):
            if target != path.destination or (
                baseline is not None and baseline != path.baseline
            ):
                raise DocumentChangedOnDiskError(path)
            target = path.destination
            baseline = path.baseline
        target_mode = _output_mode(target)
        # A short ASCII basename avoids both NAME_MAX truncation and Qt's
        # replacement of surrogate-escaped bytes in a user-chosen basename.
        with tempfile.NamedTemporaryFile(
            prefix=ATOMIC_STAGING_PREFIX,
            suffix=ATOMIC_STAGING_SUFFIX,
            dir=target.parent,
            delete=False,
        ) as tmp_handle:
            tmp = Path(tmp_handle.name)
        try:
            writer(tmp)
            if target_mode is not None:
                tmp.chmod(target_mode)
            with tmp.open("rb+") as handle:
                os.fsync(handle.fileno())
            # Refuse a hard link introduced during staging or flushing.
            _output_mode(target)
            if baseline is not None and _disk_sha256(target) != baseline.sha256:
                raise DocumentChangedOnDiskError(path)
            if (
                baseline is not None
                and strict_write_destination(baseline.chosen_path or path) != target
            ):
                raise DocumentChangedOnDiskError(path)
            if baseline is not None and baseline.sha256 is None:
                try:
                    _publish_new_file(tmp, target)
                except FileExistsError as exc:
                    raise DocumentChangedOnDiskError(path) from exc
            else:
                tmp.replace(target)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise


def read_snapshot(path: PathType) -> ChemvasDocument:
    return read_exact_snapshot(path).document


def read_exact_snapshot(
    path: PathType, *, max_bytes: int = MAX_DOCUMENT_BYTES
) -> ExactDocumentRead:
    """Read once so callers can hash the exact bytes that were parsed.

    ``max_bytes`` bounds the read itself rather than a prior size check, so a
    file that grows past the limit while it is being read is still rejected.
    """
    with Path(path).open("rb") as stream:
        source_bytes = stream.read(max_bytes + 1)
    if len(source_bytes) > max_bytes:
        raise ValueError(f"input document exceeds the {max_bytes}-byte limit")
    try:
        payload = strict_json_loads(source_bytes)
    except (ValueError, RecursionError, UnicodeError) as exc:
        raise ValueError("Invalid Chemvas file.") from exc
    return ExactDocumentRead(
        source_bytes=source_bytes,
        document=replace(
            parse_document(payload),
            source_sha256=hashlib.sha256(source_bytes).hexdigest(),
        ),
    )


def atomic_create_bytes(path: PathType, content: bytes) -> None:
    """Atomically publish a new file without ever replacing an existing path."""
    validate_output_path_text(path)
    with _output_errors(path):
        _create_bytes(path, content)


def _create_bytes(path: PathType, content: bytes) -> None:
    output = Path(path)
    # mkstemp normalizes its directory lexically. Resolve the parent first
    # to stage on the destination volume, without following the final leaf.
    if ".." in output.parent.parts:
        output = output.parent.resolve(strict=True) / output.name
    fd, raw_staging = tempfile.mkstemp(
        prefix=".chemvas-create-",
        dir=output.parent,
    )
    staging = Path(raw_staging)
    # Handing the descriptor to os.fdopen transfers ownership: from here the
    # file object closes it on both the normal and the exceptional exit, so
    # nothing below may close it again. Only the handover itself can leave the
    # descriptor ours to close.
    try:
        handle = os.fdopen(fd, "wb")
    except BaseException:
        os.close(fd)
        with contextlib.suppress(OSError):
            staging.unlink()
        raise

    published = False
    try:
        with handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            _publish_new_file(staging, output)
        except FileExistsError as exc:
            raise ValueError(f"output path already exists: {output}") from exc
        published = True
        _fsync_directory(output.parent)
    except BaseException:
        if not published:
            with contextlib.suppress(OSError):
                staging.unlink()
        raise


def _fsync_directory(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        with contextlib.suppress(OSError):
            os.fsync(fd)
    finally:
        os.close(fd)
