"""Which digits of a typed line are the counts of a chemical formula."""

from __future__ import annotations

import re

from chemvas.domain.elements import ATOMIC_NUMBERS

from .label_groups import split_symbols

_LIGANDS = "acac|bpy|cod|coe|dba|dppe|dppf|dppp|nbd|phen|py|Pin"
_COUNT_RE = re.compile(
    r"(?:(?<![A-Za-z])(?P<letters>[A-Za-z]+)|(?P<bracket>[)\]]))"
    r"(?P<count>[0-9]+)(?P<sign>[+\-−–]?)"
)
_BRANCH_PREFIX_RE = re.compile(r"(?<![A-Za-z])(?:[nist]|sec|tert)-(?=Bu|Pr|Am)")
_DIATOMIC = frozenset({"H", "D", "N", "O", "F", "Cl", "Br", "I"})
# Longer than any ligand list, and a bound on reading nested brackets again.
_LONGEST_BRACKET = 200
_LIGAND_RE = re.compile(rf"(?P<before>[A-Za-z]*?)(?:{_LIGANDS})")


def formula_count_spans(text: str) -> list[tuple[int, int]]:
    """The ``(start, end)`` of every count in the formulas of ``text``.

    A count follows letters that are all chemical symbols, or a bracket that is
    part of a formula: both numbers of ``"H2SO4"``, but none of ``"Step2"``,
    ``"pH7"``, ``"1)2 equiv"`` or ``"80 °C"``. The charges of ``"Fe3+"``,
    ``"SO42-"`` and ``"[Fe(CN)6]3-"`` are not counts.
    """
    spans: list[tuple[int, int]] = []
    openings = _bracket_openings(text)
    for match in _COUNT_RE.finditer(text):
        letters, sign = match["letters"], match["sign"]
        start, end = match.span("count")
        # A Latin word or formula can follow a separator ("K2CO3-treated",
        # "H2+O2"). A particle next to an ion ("Fe3+와") leaves its charge.
        following = text[match.end() : match.end() + 1]
        charged = bool(sign) and not (following.isascii() and following.isalnum())
        if letters is not None and letters != "d":
            if not _are_symbols(letters):
                continue
            # "Fe3+" is an ion, but "H2+ Pd/C" is hydrogen and a catalyst.
            gas = letters in _DIATOMIC and match["count"] == "2"
            if (
                charged
                and sign == "+"
                and letters in ATOMIC_NUMBERS
                and not gas
                and _starts_formula(text, match.start())
            ):
                continue
        elif letters == "d" and text[max(0, match.start() - 1) : match.start()] != "-":
            continue
        if match["bracket"] is not None:
            opening = openings.get(match.start())
            if opening is None or not _holds_formula(text, opening, match.start()):
                continue
            if charged and match["bracket"] == "]":
                continue
        if charged and end - start == 2 and (sign != "+" or letters is None):
            end -= 1
        spans.append((start, end))
    return spans


def _starts_formula(text: str, start: int) -> bool:
    # Skip a leading coefficient in "2Fe3+" but keep the preceding atom or
    # group in "C2H5+" and "(CH3)2NH2+" attached to the formula.
    while start and text[start - 1].isdecimal():
        start -= 1
    if not start:
        return True
    previous = text[start - 1]
    return previous not in ")]" and not (previous.isascii() and previous.isalpha())


def _are_symbols(letters: str) -> bool:
    # One "L1" or "T2" is the name of a ligand or a temperature.
    if len(letters) == 1:
        return letters in ATOMIC_NUMBERS or letters == "D"
    ligand = _LIGAND_RE.fullmatch(letters)
    if ligand is not None:
        letters = ligand["before"]
        if not letters:
            return True
    # Transition states and time points ("TS1", "T2") are not tritium.
    return "T" not in (split_symbols(letters) or ["T"])


def _bracket_openings(text: str) -> dict[int, int]:
    """The position of the opening bracket for each closing one."""
    openings: dict[int, int] = {}
    waiting: list[int] = []
    for position, char in enumerate(text):
        if char in "([":
            waiting.append(position)
        elif char in ")]" and waiting:
            opening = waiting.pop()
            if text[opening] + char in {"()", "[]"}:
                openings[position] = opening
    return openings


def _holds_formula(text: str, opening: int, closing: int) -> bool:
    if closing - opening > _LONGEST_BRACKET:
        return False
    content = text[opening + 1 : closing]
    if any(char.isspace() for char in content):
        return False
    words = re.findall(r"[A-Za-z]+", _BRANCH_PREFIX_RE.sub("", content))
    if not words or re.fullmatch(r"[IVX]+", content):
        # "(II)" numbers a step or an oxidation state.
        return False
    # A ligand of any name counts behind its metal, as in "Ir(ppy)3".
    behind_atom = opening > 0 and text[opening - 1].isalnum()
    return (
        behind_atom or text[closing] == "]" or all(_are_symbols(word) for word in words)
    )


__all__ = ["formula_count_spans"]
