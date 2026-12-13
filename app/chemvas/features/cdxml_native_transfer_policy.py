"""Which native CDXML attributes a clipboard transfer may drop, and which it must refuse.

The clipboard carries a bounded set of native records. Anything else on a copied
node or bond is rebuilt from the editor model on paste, so a non-default value
would vanish without notice, and Cut would then delete the only remaining copy.
This module decides, before anything reaches the clipboard, whether the source
holds such a value. An attribute that is absent or holds its documented default
is safe to drop. Unknown non-empty extensions are refused before the selection is removed.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import TYPE_CHECKING

from chemvas.domain.document.cdxml_stereo_descriptors import (
    ATTACHMENT_ENDPOINTS,
    BOND_QUERIES,
    BOND_STEREO_DESCRIPTORS,
    ENHANCED_STEREO,
    OUTER_ATOM_ATTRIBUTES,
)
from chemvas.domain.document.clipboard_structure import ATOM_QUERY_PROPERTIES

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Iterable, Mapping

CUT_SUFFIX = "Nothing was copied, so Cut will not delete the selection."

# Identifiers and positions are recreated. Structure, charge, stereo and
# attachment fields pass through the dedicated transfer validators below.
_REBUILT = {"id", "Z", "color", "BoundingBox", "Visible"}
_ATOM_FIELDS = _REBUILT | {
    "p",
    "AtomID",
    "NodeType",
    "Element",
    "Charge",
    "Isotope",
    "Radical",
    "GenericNickname",
    "Geometry",
    "BondOrdering",
    "LabelJustification",
    *ATOM_QUERY_PROPERTIES,
    *OUTER_ATOM_ATTRIBUTES,
    *ENHANCED_STEREO,
}
_BOND_FIELDS = _REBUILT | {
    "B",
    "E",
    "BondID",
    "Order",
    "Display",
    "Display2",
    "DoublePosition",
    "CrossingBonds",
    "BondCircularOrdering",
    *BOND_QUERIES,
    *BOND_STEREO_DESCRIPTORS,
    *(name for _, name in ATTACHMENT_ENDPOINTS),
}
# Values that state the default. A different value changes chemistry or what is shown.
_ATOM_DEFAULTS: Mapping[str, frozenset[str]] = {
    "RxnStereo": frozenset({"None"}),
    "RxnParticipation": frozenset({"Unspecified"}),
    "IsotopicAbundance": frozenset({"Unspecified"}),
    "Translation": frozenset({"Equal"}),
    "ExternalConnectionType": frozenset({"Unspecified"}),
    "HDot": frozenset({"no"}),
    "HDash": frozenset({"no"}),
    "ShowAtomNumber": frozenset({"no"}),
    "ShowAtomStereo": frozenset({"no"}),
    "ShowAtomQuery": frozenset({"yes"}),
    "ShowAtomEnhancedStereo": frozenset({"yes"}),
    "LabelDisplay": frozenset({"Auto"}),
}
_BOND_DEFAULTS: Mapping[str, frozenset[str]] = {
    "RxnParticipation": frozenset({"Unspecified"}),
    "ShowBondQuery": frozenset({"yes"}),
    "ShowBondRxn": frozenset({"yes"}),
    "ShowBondStereo": frozenset({"no"}),
}
# Resolved through every ancestor, so a hidden group hides its members. Left is
# the justification Chemvas itself gives a label that states none.
_INHERITED_DEFAULTS: Mapping[str, frozenset[str]] = {
    "Visible": frozenset({"yes"}),
    "LabelJustification": frozenset({"Auto", "Left"}),
}
_BOND_INHERITED = ("Visible",)


def _resolved(
    element: ET.Element, key: str, parents: Mapping[ET.Element, ET.Element]
) -> str | None:
    current: ET.Element | None = element
    while current is not None:
        value = current.attrib.get(key)
        if value not in (None, ""):
            return value
        current = parents.get(current)
    return None


def _refuse(kind: str, name: str) -> None:
    raise ValueError(
        f"Cannot copy this {kind}: native {name} is not supported. {CUT_SUFFIX}"
    )


def _check(
    element: ET.Element,
    kind: str,
    handled: set[str],
    defaults: Mapping[str, frozenset[str]],
    inherited: Iterable[str],
    parents: Mapping[ET.Element, ET.Element],
    scopes: Iterable[ET.Element],
) -> None:
    for name, value in element.items():
        if name not in handled and value and value not in defaults.get(name, ()):
            _refuse(kind, name)
    for name in inherited:
        allowed = _INHERITED_DEFAULTS[name]
        for scope in scopes:
            if (
                name == "LabelJustification"
                and scope.tag == "t"
                and trailing_label(scope)
            ):
                continue
            effective = _resolved(scope, name, parents)
            if effective is not None and effective not in allowed:
                _refuse(kind, name)


def trailing_label(text: ET.Element) -> bool:
    """Chemvas represents a trailing anchor by a matched pair on the text."""
    return text.get("LabelAlignment") == text.get("LabelJustification") == "Right"


def refuse_unsupported_atom(
    node: ET.Element, parents: Mapping[ET.Element, ET.Element]
) -> None:
    """Refuse chemistry or presentation the paste could not rebuild."""
    # The label text carries its own justification and visibility.
    scopes = [node, *node.findall("t")]
    for text in scopes[1:]:
        if text.get("LabelAlignment") not in (
            None,
            "Left",
            "Auto",
        ) and not trailing_label(text):
            _refuse("atom", "LabelAlignment")
    _check(
        node,
        "atom",
        _ATOM_FIELDS,
        _ATOM_DEFAULTS,
        tuple(_INHERITED_DEFAULTS),
        parents,
        scopes,
    )


def refuse_unsupported_bond(
    node: ET.Element, parents: Mapping[ET.Element, ET.Element]
) -> None:
    _check(node, "bond", _BOND_FIELDS, _BOND_DEFAULTS, _BOND_INHERITED, parents, [node])


def ring_bond_counts(pairs: Iterable[tuple[int, int]]) -> Counter[int]:
    """Number of bonds on a cycle at each atom; bridges are not ring bonds."""
    edges = list(pairs)
    adjacent: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for index, (a, b) in enumerate(edges):
        if a != b:
            adjacent[a].append((b, index))
            adjacent[b].append((a, index))
    discovered: dict[int, int] = {}
    low: dict[int, int] = {}
    bridges: set[int] = set()
    for start in adjacent:
        if start in discovered:
            continue
        discovered[start] = low[start] = len(discovered)
        stack = [(start, -1, iter(adjacent[start]))]
        while stack:
            node, via, neighbors = stack[-1]
            for other, edge in neighbors:
                if edge == via:
                    continue
                if other in discovered:
                    low[node] = min(low[node], discovered[other])
                else:
                    discovered[other] = low[other] = len(discovered)
                    stack.append((other, edge, iter(adjacent[other])))
                    break
            else:
                stack.pop()
                if stack:
                    parent = stack[-1][0]
                    low[parent] = min(low[parent], low[node])
                    if low[node] > discovered[parent]:
                        bridges.add(via)
    counts: Counter[int] = Counter()
    for index, (a, b) in enumerate(edges):
        if a != b and index not in bridges:
            counts[a] += 1
            counts[b] += 1
    return counts


def refuse_broken_as_drawn_rings(
    as_drawn_atoms: Iterable[int],
    selected_bonds: Iterable[tuple[int, int]],
    document_bonds: Iterable[tuple[int, int]],
) -> None:
    """``RingBondCount=As Drawn`` follows the rings the atom sits in.

    The atom need not touch a cut bond: breaking a ring elsewhere changes its
    count too, so compare ring membership in the document and in the selection.
    """
    atoms = list(as_drawn_atoms)
    if not atoms:
        return
    before = ring_bond_counts(document_bonds)
    after = ring_bond_counts(selected_bonds)
    if any(before[atom] != after[atom] for atom in atoms):
        raise ValueError(
            "Cannot copy this atom query (RingBondCount=As Drawn) without its "
            f"complete ring. {CUT_SUFFIX}"
        )
