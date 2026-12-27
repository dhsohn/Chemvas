from __future__ import annotations

import os
from pathlib import Path

CANONICAL_SAVED_DOCUMENT_SUFFIX = ".cdxml"
DESKTOP_DOCUMENT_SUFFIXES = frozenset((".mol", ".cdxml"))
RECENT_DOCUMENT_SUFFIXES = frozenset((".cdxml",))


def _has_suffix(path: str, suffixes: frozenset[str]) -> bool:
    return Path(path).suffix.lower() in suffixes


def is_saved_document_path(path: str) -> bool:
    return Path(path).suffix.lower() == ".cdxml"


def require_mol_extension(path: str) -> None:
    if Path(path).suffix.lower() != ".mol":
        raise ValueError("MOL export must use the .mol filename extension.")


def is_desktop_document_path(path: str) -> bool:
    return _has_suffix(path, DESKTOP_DOCUMENT_SUFFIXES)


def is_recent_document_path(path: str) -> bool:
    return _has_suffix(path, RECENT_DOCUMENT_SUFFIXES)


def resolve_save_path(current_path: str | None) -> str | None:
    return current_path or None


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


def suggested_partial_import_copy_path(source_path: str) -> str:
    path = Path(source_path)
    limit = _filename_limit(path.parent)
    index = 1
    while True:
        number = "" if index == 1 else f" {index}"
        suffix = f" (Chemvas copy){number}{CANONICAL_SAVED_DOCUMENT_SUFFIX}"
        if len(suffix) >= limit:
            suffix = f"-{index}{CANONICAL_SAVED_DOCUMENT_SUFFIX}"
            if len(suffix) > limit:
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


def resolve_save_as_path(dialog_path: str | None) -> str | None:
    if not dialog_path:
        return None
    if is_saved_document_path(dialog_path):
        return dialog_path
    return str(Path(dialog_path).with_suffix(CANONICAL_SAVED_DOCUMENT_SUFFIX))


def resolve_load_path(dialog_path: str | None) -> str | None:
    if not dialog_path:
        return None
    return dialog_path
