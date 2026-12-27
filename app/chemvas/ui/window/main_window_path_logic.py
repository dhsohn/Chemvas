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


def suggested_partial_import_copy_path(source_path: str) -> str:
    path = Path(source_path)
    stem = path.stem
    index = 1
    while True:
        number = "" if index == 1 else f" {index}"
        suffix = f" (Chemvas copy){number}{CANONICAL_SAVED_DOCUMENT_SUFFIX}"
        # Even probing an overlong name can fail before the dialog opens.
        # Leave room for the counter without splitting a multibyte character.
        while len(os.fsencode(stem + suffix)) > 255:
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
