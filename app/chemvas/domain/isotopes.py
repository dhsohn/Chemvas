"""Exact isotope labels for document input and inspection."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from chemvas.domain.elements import ATOMIC_NUMBERS

if TYPE_CHECKING:
    from collections.abc import Mapping

_DIGITS = "0123456789"
_SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_TO_SUPER = str.maketrans(_DIGITS, _SUPERSCRIPTS)
_TO_ASCII = str.maketrans(_SUPERSCRIPTS, _DIGITS)
_LABEL = re.compile(r"([1-9][0-9]*|[¹²³⁴⁵⁶⁷⁸⁹][⁰¹²³⁴⁵⁶⁷⁸⁹]*)([A-Z][a-z]?)")


def parse_isotope_label(label: str) -> tuple[str, int] | None:
    """Recognize a single isotope, never a prefix of a formula or nickname."""
    if label in ("D", "T"):
        return "H", 2 if label == "D" else 3
    if label.startswith("[") and label.endswith("]"):
        label = label[1:-1]
    match = _LABEL.fullmatch(label)
    if not match or match[2] not in ATOMIC_NUMBERS:
        return None
    try:
        return match[2], int(match[1].translate(_TO_ASCII))
    except ValueError:
        # An arbitrary existing label may exceed Python's integer digit limit.
        return None


def isotope_input(
    label: str, fields: Mapping[str, object], *, update: bool = False
) -> tuple[str, bool]:
    """Return the stored label and whether it requires explicit display."""
    parsed = parse_isotope_label(label)
    symbol = parsed[0] if parsed else label
    if "isotope" in fields:
        mass = fields["isotope"]
        if type(mass) is not int or mass < 0 or (mass == 0 and not update):
            expected = "a positive integer or 0" if update else "a positive integer"
            raise ValueError(f"isotope must be {expected}")
        if symbol not in ATOMIC_NUMBERS:
            raise ValueError("isotope requires a single element symbol")
        if parsed and "element" in fields and mass != parsed[1]:
            raise ValueError("isotope conflicts with element label")
        if mass == 0:
            return symbol, False
    elif parsed:
        mass = parsed[1]
    else:
        return label, False
    return str(mass).translate(_TO_SUPER) + symbol, True
