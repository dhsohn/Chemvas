"""Suggested output names for extracted, edited and partially imported CDXML."""

from __future__ import annotations

import os
from pathlib import Path

CANONICAL_SAVED_DOCUMENT_SUFFIX = ".cdxml"


def _filename_limit(directory: Path) -> int:
    if os.name == "posix" and hasattr(os, "pathconf"):
        try:
            limit = os.pathconf(directory, "PC_NAME_MAX")
            if limit > 0:
                return limit
        except (OSError, ValueError):
            # An unavailable limit must not prevent opening the save dialog.
            pass
    return 255


def _filename_units(name: str) -> int:
    if os.name == "nt":
        return len(name.encode("utf-16-le", "surrogatepass")) // 2
    return len(os.fsencode(name))


def suggested_cdxml_copy_path(source_path: str, label: str) -> str:
    """Keep the label and copy number when shortening a suggested file name."""
    path = Path(source_path)
    limit = _filename_limit(path.parent)
    index = 1
    while True:
        number = "" if index == 1 else f" {index}"
        suffix = f" {label}{number}{CANONICAL_SAVED_DOCUMENT_SUFFIX}"
        if _filename_units(suffix) >= limit:
            suffix = f"-{index}{CANONICAL_SAVED_DOCUMENT_SUFFIX}"
            if _filename_units(suffix) > limit:
                return str(path.parent)
        # Even probing an overlong name can fail before the dialog opens.
        # Leave room for the counter without splitting a character.
        stem = path.stem
        while stem and _filename_units(stem + suffix) > limit:
            stem = stem[:-1]
        candidate = path.with_name(stem + suffix)
        if not candidate.exists() and not candidate.is_symlink():
            return str(candidate)
        index += 1
