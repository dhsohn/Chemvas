"""File-level helpers for working on one page of a multipage CDXML document.

The page split/replace rules live in ``chemvas.features.cdxml_pages``. This
module adds what a caller needs around them and keeps it free of Qt: bounded
reads, create-only writes that can never replace an existing file, and the
default names offered for new files. The source file is only ever read.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from chemvas.domain.document import MAX_DOCUMENT_BYTES
from chemvas.features.cdxml_pages import replace_page, split_pages

if TYPE_CHECKING:
    from collections.abc import Sequence
    from os import PathLike

PAGE_FILE_SUFFIX = ".cdxml"

# A cheap gate so ordinary single-page opens never pay for a page split.
_PAGE_START = re.compile(rb"<page[\s/>]")


def read_bounded_document(
    path: str | PathLike[str], *, max_bytes: int | None = None
) -> bytes:
    """Read ``path`` but refuse, without reading further, anything over the limit.

    The limit is ``max_bytes`` or, by default, ``MAX_DOCUMENT_BYTES``.
    """
    if max_bytes is None:
        max_bytes = MAX_DOCUMENT_BYTES
    with Path(path).open("rb") as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"input document exceeds the {max_bytes}-byte limit")
    return raw


def read_document_pages(path: str | PathLike[str]) -> tuple[bytes, list[bytes]]:
    """Read ``path`` within the byte bound and split it; invalid input raises ``ValueError``."""
    raw = read_bounded_document(path)
    return raw, split_pages(raw)


def split_multipage(raw: bytes) -> list[bytes] | None:
    """Return the pages of a readable multipage document, else ``None``.

    ``None`` covers single-page, non-CDXML and malformed input alike, so a
    caller can fall back to its ordinary open path and let that report the
    problem.
    """
    if len(_PAGE_START.findall(raw)) < 2:
        return None
    try:
        pages = split_pages(raw)
    except ValueError:
        return None
    return pages if len(pages) > 1 else None


def replace_page_checked(raw: bytes, index: int, edited: bytes) -> bytes:
    """Replace one zero-based page, refusing a result Chemvas could not reopen.

    ``replace_page`` refuses an edit extracted from another page or another
    version of ``raw`` and a result that cannot be split into pages again;
    this adds the byte limit the desktop reads documents with.
    """
    result = replace_page(raw, index, edited)
    if len(result) > MAX_DOCUMENT_BYTES:
        raise ValueError(
            f"The combined document would exceed the {MAX_DOCUMENT_BYTES}-byte limit."
        )
    return result


def write_new_document(path: str | PathLike[str], data: bytes) -> str:
    """Create ``path`` with ``data``; an existing file or symlink is never touched.

    Raises ``FileExistsError`` for any existing name and ``ValueError`` for a
    name without the ``.cdxml`` extension. A partly written file is removed.
    """
    target = Path(path)
    if target.suffix.lower() != PAGE_FILE_SUFFIX:
        raise ValueError("Chemvas documents must use the .cdxml filename extension.")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ValueError(
            f"The document would exceed the {MAX_DOCUMENT_BYTES}-byte limit."
        )
    try:
        stream = target.open("xb")
    except FileExistsError as exc:
        raise FileExistsError(
            f"{target.name} already exists. Choose a new file name; "
            "existing files are never replaced."
        ) from exc
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return str(target)


def same_file(first: str | PathLike[str], second: str | PathLike[str]) -> bool:
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def _first_unused(directory: Path, stem: str) -> str:
    candidate = directory / f"{stem}{PAGE_FILE_SUFFIX}"
    index = 2
    while candidate.exists() or candidate.is_symlink():
        candidate = directory / f"{stem} {index}{PAGE_FILE_SUFFIX}"
        index += 1
    return str(candidate)


def suggested_extracted_page_path(source_path: str, page_index: int) -> str:
    """Default name for the single-page file made from page ``page_index`` (zero-based)."""
    source = Path(source_path)
    return _first_unused(source.parent, f"{source.stem} - page {page_index + 1}")


def suggested_replaced_document_path(source_path: str) -> str:
    """Default name for the new multipage file; never the source itself."""
    source = Path(source_path)
    return _first_unused(source.parent, f"{source.stem} (edited)")


def page_choice_labels(pages: Sequence[bytes]) -> list[str]:
    total = len(pages)
    return [
        f"Page {number} of {total}  ({_size_text(len(page))})"
        for number, page in enumerate(pages, start=1)
    ]


def _size_text(size: int) -> str:
    if size < 1024:
        return f"{size} bytes"
    return f"{size / 1024:.1f} KB"


__all__ = [
    "PAGE_FILE_SUFFIX",
    "page_choice_labels",
    "read_bounded_document",
    "read_document_pages",
    "replace_page_checked",
    "same_file",
    "split_multipage",
    "suggested_extracted_page_path",
    "suggested_replaced_document_path",
    "write_new_document",
]
