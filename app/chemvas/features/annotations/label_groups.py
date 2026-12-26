"""Reading a multi-part atom label as atom groups, and which end is bonded.

Typographic knowledge only. A label keeps the text its author typed, and
nothing here gives it a structure, a formula or a charge.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from chemvas.domain.atom_aliases import ATOM_ALIAS_DEFINITIONS
from chemvas.domain.elements import ATOMIC_NUMBERS
from chemvas.domain.isotopes import parse_isotope_label

_BRANCHED = r"(?:[nist]|sec|tert)-?(?:Bu|Pr|Am)"
# Longer names first, so that "TBDPS" is not read as a shorter one.
_ABBREVIATIONS = (
    "TBDPS",
    "TBDMS",
    "Alloc",
    "Allyl",
    "Fmoc",
    "Phth",
    "TIPS",
    "Troc",
    "Boc",
    "Cbz",
    "DMB",
    "MEM",
    "MOM",
    "Mes",
    "PMB",
    "Piv",
    "SEM",
    "TBS",
    "TES",
    "THP",
    "TMS",
    "Tol",
    "Trt",
)
_COUNT = r"[\d₀-₉]*"
_SYMBOL = "|".join(
    (
        # "OtBu" is O and tBu, not "Ot" and "Bu". Where the first two letters
        # are a metal too, only a label that ends there is read so: "NiPr2" is
        # N(iPr)2, but "NiPrCl" keeps its nickel.
        rf"(?!Ni|Pt|Os)[NOP](?={_BRANCHED})",
        rf"[NOP](?={_BRANCHED}{_COUNT}$)",
        r"S(?=t(?:ert)?-?Bu)",
        r"B(?=pin|cat)",
        _BRANCHED,
        *_ABBREVIATIONS,
        r"pin|cat",
        r"[A-Z][a-z]?",
    )
)
_SYMBOL_GROUP_RE = re.compile(rf"(?:{_SYMBOL}){_COUNT}")
_BRACKET_GROUP_RE = re.compile(rf"\(([^()]+)\)({_COUNT})")

_SHORT_NAMES = frozenset(
    {
        *("Me", "Et", "Pr", "Bu", "Ph", "Ar", "Bn", "Bz", "Cy", "Ac", "Ad"),
        *("Ts", "Ms", "Tf", "Ns", "Nf", "Tr", "Bt", "Su", "Cp", "Fc"),
        *("pin", "cat"),
    }
)
_KNOWN_SYMBOLS = frozenset(
    {*ATOMIC_NUMBERS, *_ABBREVIATIONS, *_SHORT_NAMES, "D", "T", "L", "R", "X"}
)
# These carbene names would pass as sulfur or iodine with substituents.
_WORDS = frozenset({"IPr", "SIPr", "IMes", "SIMes"})
# Capitals without a count are a name ("DBU", "NFSI", "COD") unless they are
# spelled with the letters of everyday groups, or are one of these.
_GROUP_CAPITALS = frozenset("CHNOSR")
_CAPITAL_GROUPS = frozenset({"COF", "COX", "OD", "DO", "ND", "DN", "OT", "TO"})

# Groups with one bond to give. At one end of a label whose other end is not
# one of them, such a group closes the label and the bond is at the other end.
_CLOSING_SYMBOLS = frozenset(
    {
        *_ABBREVIATIONS,
        *_SHORT_NAMES,
        *("H", "D", "T", "F", "Cl", "Br", "I", "R", "X", "Li", "Na", "K"),
    }
)
# Written from the bonded atom, although their other end could hold a bond too.
_BONDED_FIRST = frozenset({"CHO", "CN", "CO", "NO", "NCO"})
_BONDED_LAST = frozenset({"OHC", "OC"})
# Each is also a group of its own with the bond at the other end, or a formyl.
_AMBIGUOUS = frozenset({"NC", "OCN", "SCN", "NCS", "HCO"})
_HYDROGENS = frozenset({"H", "D", "T"})
_OXIDES = frozenset({"O", "O2", "(O)", "(O)2"})
_HALOGENS = frozenset({"F", "Cl", "Br", "I"})
_PLAIN_DIGITS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


@dataclass(frozen=True)
class _Unit:
    """An atom with the hydrogens, halogens, oxides and branches it carries."""

    # Atom first: "NH2" for both "NH2" and "H2N".
    text: str
    # Whether the unit has no bond left for a second neighbor.
    closed: bool
    # Whether the unit ends with its atom as typed ("H2N", not "NH2").
    atom_last: bool

    @property
    def fills_next(self) -> bool:
        """Several substituents or oxides ("Ph3", "O2") that fill the next atom."""
        first = (_label_groups(self.text) or [self.text])[0]
        return _plain_count(first) > 1 and (
            _closes_label(first) or _symbol(first) == "O"
        )


def split_symbols(text: str) -> list[str] | None:
    """``text`` as known symbols with their counts, or ``None``."""
    groups = []
    position = 0
    while position < len(text):
        match = _SYMBOL_GROUP_RE.match(text, position)
        if match is None or not _is_known(_symbol(match.group(0))):
            return None
        groups.append(match.group(0))
        position = match.end()
    return groups or None


def _label_groups(text: str) -> list[str] | None:
    """The label as atom groups, or ``None`` if it has other content."""
    source = text or ""
    if not source or source in _WORDS or _is_capital_name(source):
        return None
    groups: list[str] = []
    position = 0
    for bracket in _BRACKET_GROUP_RE.finditer(source):
        if _label_groups(bracket.group(1)) is None:
            return None
        if bracket.start() > position:
            before = split_symbols(source[position : bracket.start()])
            if before is None:
                return None
            groups.extend(before)
        groups.append(bracket.group(0))
        position = bracket.end()
    if position < len(source):
        rest = split_symbols(source[position:])
        if rest is None:
            return None
        groups.extend(rest)
    return groups


def _is_capital_name(text: str) -> bool:
    return (
        text.isascii()
        and text.isalpha()
        and text.isupper()
        and len(text) > 1
        and not (len(text) == 2 and not set(text) & {"D", "T"})
        and not set(text) <= _GROUP_CAPITALS
        and text not in _CAPITAL_GROUPS
        and not any(name in text for name in _ABBREVIATIONS)
    )


def _symbol(group: str) -> str:
    return group.rstrip("0123456789₀₁₂₃₄₅₆₇₈₉")


def _is_known(symbol: str) -> bool:
    return symbol in _KNOWN_SYMBOLS or _is_branched(symbol)


def _is_branched(symbol: str) -> bool:
    return re.fullmatch(_BRANCHED, symbol) is not None


def _plain(group: str) -> str:
    return group.translate(_PLAIN_DIGITS)


def _plain_count(group: str) -> int:
    count = _plain(group[len(_symbol(group)) :])
    return int(count) if count else 1


def _is_hydrogen_group(group: str) -> bool:
    return _symbol(group) in _HYDROGENS


def _closes_label(group: str) -> bool:
    bracket = _BRACKET_GROUP_RE.fullmatch(group)
    if bracket is not None:
        # "(CH2)3" goes on to the next group; "(OH)2" and "(CH3)2" do not.
        return _plain(bracket.group(1)) != "CH2"
    symbol = _symbol(group)
    return symbol in _CLOSING_SYMBOLS or _is_branched(symbol)


def _label_units(groups: list[str]) -> list[_Unit]:
    """The groups gathered into units, read from left to right.

    Hydrogens belong to the atom before them ("CH2") unless it already has some
    typed in front or cannot hold any: in "PhH2CO" they belong to the next atom.
    """
    units: list[_Unit] = []
    position = 0
    if groups[:3] == ["O", "H", "C"] or (
        len(groups) > 3 and groups[:3] == ["H", "C", "O"]
    ):
        units.append(_Unit("CHO", closed=True, atom_last=True))
        position = 3
    elif len(groups) > 2 and _plain(groups[0]) == "O2" and groups[1] == "N":
        units.append(_Unit("N" + groups[0], closed=True, atom_last=True))
        position = 2
    while position < len(groups):
        atom = groups[position]
        before = ""
        if (
            _is_hydrogen_group(atom)
            and position + 1 < len(groups)
            and not groups[position + 1].startswith("(")
            and not _closes_label(groups[position + 1])
        ):
            before, atom = atom, groups[position + 1]
            position += 1
        position += 1
        if atom.startswith("(") or _closes_label(atom):
            units.append(_Unit(atom, _closes_label(atom), atom_last=True))
            continue
        after: list[str] = []
        if not before:
            # The oxygen of "Ph3CO" and the last one of "TolO2SO" lead on to the
            # bond: their carbon and sulfur are full.
            full = atom in {"C", "S"} and bool(units) and units[-1].fills_next
            while (
                position < len(groups)
                and _belongs_to(atom, after, groups[position])
                and not (full and _plain(groups[position]) in _OXIDES)
            ):
                after.append(groups[position])
                position += 1
        ligands = [before] if before else after
        units.append(
            _Unit(atom + "".join(ligands), _is_complete(atom, ligands), not after)
        )
    return units


def _belongs_to(atom: str, ligands: list[str], group: str) -> bool:
    symbol = _symbol(group)
    if symbol in _HYDROGENS:
        return _plain(atom) != "N3" and all(
            _symbol(ligand) in _HALOGENS for ligand in ligands
        )
    if symbol in _HALOGENS:
        # "CF3" and "CH2Cl" are units; "COCl" ends with a chloride of its own.
        return _symbol(atom) == "C" and all(
            _symbol(ligand) in _HYDROGENS | _HALOGENS for ligand in ligands
        )
    if group.startswith("(") and _plain(group) not in _OXIDES:
        # A branch, as in "CH(OH)", but "(CH2)3" goes on along the chain.
        return _closes_label(group)
    if ligands:
        return False
    return _plain(group) in {
        "C": ("O", "(O)"),
        "S": ("O", "O2", "(O)", "(O)2"),
        "N": ("O2",),
        "P": ("(O)",),
    }.get(atom, ())


def _is_complete(atom: str, ligands: list[str]) -> bool:
    symbol, count = _symbol(atom), _plain_count(atom)
    if symbol == "N" and count == 3:
        return True
    if any(_plain(ligand) in _OXIDES for ligand in ligands):
        ligands = [ligand for ligand in ligands if _plain(ligand) not in _OXIDES]
        # A nitro group, or a phosphoryl group with both of its branches.
        if not ligands or symbol != "P":
            return symbol == "N"
    held = sum(_plain_count(ligand) for ligand in ligands)
    if symbol == "C":
        # Alkyl and perhalogenated alkyl groups, and phenyl written "C6H5".
        return held == 2 * count + 1 or (count, held) == (6, 5)
    if symbol in {"N", "P", "B"}:
        return held == 2
    if symbol in {"Si", "Ge", "Sn"}:
        return held == 3
    return symbol in {"O", "S", "Se"} and held > 0


def attachment_anchor_token(
    text: str, *, at_end: bool, counted: bool = False
) -> str | None:
    """The anchorable token at the start or end of a multi-part label.

    ``"CF3"`` -> ``"C"`` from the start, ``"Ph3P"`` -> ``"P"`` from the end.
    Returns ``None`` when that extreme is not a plain token (``"CF3"`` from the
    end stops at the subscript digit) or when the token is the whole label (a
    bare element keeps its centred layout). ``counted`` accepts the count of an
    end known to hold the bond: ``"H5C6"`` -> ``"C"``.
    """
    source = text or ""
    if parse_isotope_label(source) is not None:
        return None
    groups = _label_groups(source)
    if groups is not None and len(groups) > 1:
        group = groups[-1 if at_end else 0]
        if group.startswith("("):
            # "(CH2)3OH" meets its bond at the bracket.
            return None if at_end else "("
        token = _symbol(group)
        if at_end and token != group and not counted:
            return None
    else:
        match = re.search(r"[A-Z][a-z]?$" if at_end else r"^[A-Z][a-z]?", source)
        if match is None:
            return None
        token = match.group(0)
    return None if token == source else token


def is_abbreviation(text: str) -> bool:
    """A label that is one group name with nothing to turn, such as "Boc"."""
    return text in _ABBREVIATIONS or _is_branched(text)


def attachment_group_at_end(text: str) -> bool | None:
    """Which end of a cleanly tokenized label holds its attachment group.

    The end that has a bond to give, when the other end has none: "OTBS" and
    "TBSO" both attach at O, "HOCH2" at C. Of two open ends, hydrogens and a
    subscripted group are never the attachment. Returns ``None`` when both ends
    are closed ("MeOH", "iPr2NEt"), when no signal applies, or when the label is
    not made of groups.
    """
    groups = _label_groups(text)
    if groups is None or text in _AMBIGUOUS:
        return None
    units = _label_units(groups)
    first, last = groups[0], groups[-1]
    if len(units) == 1:
        if len(groups) == 1:
            return None
        return units[0].atom_last
    # The carbon of "Me2CHO" has no room for the oxygen of an aldehyde.
    aldehyde = groups[-3:] == ["C", "H", "O"] and not (
        len(units) > 2 and units[-3].closed and units[-3].fills_next
    )
    closed = units[0].closed, units[-1].closed or aldehyde
    if closed == (False, False):
        # A cyano group ends a label, but as a ligand ("NCMe") it is bonded.
        closed = groups[:2] == ["N", "C"], groups[-2:] == ["C", "N"]
    if closed[0] != closed[1]:
        return closed[0]
    if closed[0]:
        return None
    if _is_hydrogen_group(first) != _is_hydrogen_group(last):
        return _is_hydrogen_group(first)
    if first[-1].isdigit() != last[-1].isdigit():
        return first[-1].isdigit()
    return None


def attachment_at_end(text: str) -> bool | None:
    """The bonded end of a label: known labels first, then their spelling.

    Alias keys are typed attachment-first, so a label matching a key attaches
    at the start and a label whose group reversal matches a key ("Ph3P" ->
    "PPh3", "MeO" -> "OMe") attaches at the end.
    """
    if text in ATOM_ALIAS_DEFINITIONS or text in _BONDED_FIRST:
        return False
    if text in _BONDED_LAST:
        return True
    flipped = reversed_display_text(text)
    if flipped is not None and flipped in ATOM_ALIAS_DEFINITIONS:
        return True
    return attachment_group_at_end(text)


def facing_display_text(text: str, *, at_end: bool) -> str:
    """How a label reads with its bond at the start or at the end.

    A label with an unknown or ambiguous bonded end stays as typed.
    """
    bonded_at_end = attachment_at_end(text)
    groups = _label_groups(text)
    if bonded_at_end is None or groups is None:
        return text
    units = _label_units(groups)
    if bonded_at_end:
        if at_end and units[-1].atom_last:
            return text
        # Units turn as a whole: "CF3SO2" reads "SO2CF3" from its sulfur.
        text = "".join(_atom_first_bracket(unit.text) for unit in reversed(units))
    elif _is_hydrogen_group(groups[0]):
        text = "".join(unit.text for unit in units)
    return (reversed_display_text(text) or text) if at_end else text


def reversed_display_text(text: str) -> str | None:
    """The label with its atom groups in reverse order: ``"CF3"`` -> ``"F3C"``.

    Lets a label face bonds arriving from the side its typed order cannot
    serve, ChemDraw-style (``"PPh3"`` on the left of a bond renders
    ``"Ph3P"``). Abbreviations stay whole (``"NHBoc"`` -> ``"BocHN"``) and a
    bracket turns with its content (``"B(OH)2"`` -> ``"(HO)2B"``). Charge signs
    and words return ``None``, as does a label whose reversal would not change
    anything. Display-only: callers never store the reversed text.
    """
    groups = _label_groups(text)
    if groups is None:
        return None
    flipped = "".join(_reversed_bracket(group) for group in reversed(groups))
    return None if flipped == text else flipped


def _atom_first_bracket(group: str) -> str:
    bracket = _BRACKET_GROUP_RE.fullmatch(group)
    if bracket is None:
        return group
    inner = facing_display_text(bracket.group(1), at_end=False)
    return f"({inner}){bracket.group(2)}"


def _reversed_bracket(group: str) -> str:
    bracket = _BRACKET_GROUP_RE.fullmatch(group)
    if bracket is None:
        return group
    inner = _label_groups(bracket.group(1)) or [bracket.group(1)]
    return f"({''.join(reversed(inner))}){bracket.group(2)}"


__all__ = [
    "attachment_anchor_token",
    "attachment_at_end",
    "attachment_group_at_end",
    "facing_display_text",
    "is_abbreviation",
    "reversed_display_text",
    "split_symbols",
]
