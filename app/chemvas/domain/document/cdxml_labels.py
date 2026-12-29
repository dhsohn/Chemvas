"""CDXML atom label rules shared by document validation, transfer and saving."""

from __future__ import annotations

import re

_GENERIC_NICKNAME = re.compile(r"R[0-9]*|X|A|Q")
NEUTRAL_HYDROGEN_LABELS = {"OH": ("O", 1), "NH2": ("N", 2)}


def native_generic_nickname(symbol: str) -> str | None:
    """Return the native generic identity shared by writing and copy validation."""
    if not _GENERIC_NICKNAME.fullmatch(symbol):
        return None
    return "R" if symbol.startswith("R") else symbol


def native_hydrogen_count(value: str) -> int:
    """Decode a native NumHydrogens token without accepting signs or fractions."""
    if not value.isascii() or not value.isdecimal() or len(value) > 3:
        raise ValueError("Invalid native NumHydrogens.")
    return int(value)
