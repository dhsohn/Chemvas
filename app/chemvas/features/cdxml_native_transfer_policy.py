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
from typing import TYPE_CHECKING, Any, NoReturn

from chemvas.domain.document.cdxml_stereo_descriptors import (
    ATTACHMENT_ENDPOINTS,
    BOND_QUERIES,
    BOND_STEREO_DESCRIPTORS,
    ENHANCED_STEREO,
    OUTER_ATOM_ATTRIBUTES,
)
from chemvas.domain.document.clipboard_structure import (
    ATOM_QUERY_PROPERTIES,
    BOND_METRICS,
    LABEL_ATTRIBUTES,
)
from chemvas.domain.elements import element_symbol
from chemvas.features.cdxml_bond_metrics import inherited_transfer_bond_metrics
from chemvas.features.cdxml_label_presentation import (
    label_alignment,
    label_fonts,
    label_offset,
    label_run,
)
from chemvas.features.cdxml_native_writer import (
    NATIVE_BOND_DISPLAYS,
    is_native_pure_element_label,
)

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
    *BOND_METRICS,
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


def _refuse(kind: str, name: str) -> NoReturn:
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


# Trailing signs a plain element may carry. Other charge-like characters make
# the label ambiguous; they are never stripped into a second mark.
TRAILING_SIGN = {
    "+": 1,
    "＋": 1,
    "⁺": 1,
    "-": -1,
    "−": -1,
    "－": -1,
    "⁻": -1,
}
# Circled signs are a different mark kind from the plain ones. They are
# recognised so they are never left behind in an element label next to a mark.
CIRCLED_SIGN = {"⊕": 1, "⨁": 1, "⊖": -1}


def _native_symbol(node: ET.Element) -> str:
    raw = node.get("Element", "6")
    if type(raw) is not str or not raw.isdigit():
        return ""
    return element_symbol(int(raw)) or ""


def is_signed_element_label(label: str, node: ET.Element) -> bool:
    """The node's own element plus one sign. Charge transfer checks the sign."""
    symbol = label[:-1]
    return (
        (label[-1:] in TRAILING_SIGN or label[-1:] in CIRCLED_SIGN)
        and node.get("NodeType", "Element") == "Element"
        and node.find("fragment") is None
        and symbol == _native_symbol(node)
        and is_native_pure_element_label(symbol)
    )


_ALIGNMENTS = ("Justification", "LabelAlignment")


def set_label_alignment(text: ET.Element, alignment: str, *, native: bool) -> None:
    """Figure export and native restore use different paired anchor spellings."""
    text.set("LabelAlignment" if native else "Justification", alignment)
    text.set("LabelJustification", alignment)


def trailing_label(text: ET.Element) -> bool:
    """Chemvas represents a trailing anchor by a matched pair on the text."""
    return text.get("LabelJustification") == "Right" and {
        text.get(key) for key in _ALIGNMENTS if key in text.attrib
    } == {"Right"}


def _check_label(
    text: ET.Element, parents: Mapping[ET.Element, ET.Element]
) -> dict[str, Any]:
    _check(
        text,
        "atom",
        _REBUILT | {"p", "LabelJustification", *_ALIGNMENTS},
        {
            "InterpretChemically": frozenset({"yes", "no"}),
            "CaptionLineHeight": frozenset({"1"}),
        },
        (),
        parents,
        (),
    )
    if not trailing_label(text):
        for key in _ALIGNMENTS:
            if text.get(key) not in (None, "Left", "Auto"):
                _refuse("atom", key)
    node = parents[text]
    color = _resolved(node, "color", parents) or "3"
    if text.get("color", color) != color:
        _refuse("atom", "color")
    root = node
    while root in parents:
        root = parents[root]
    fonts = label_fonts(root)
    sizes: set[float] = set()
    faces: set[int] = set()
    families: set[str] = set()
    for run in text:
        if run.tag != "s" or len(run):
            _refuse("atom", run.tag)
        _check(
            run,
            "atom",
            {"size", "font"},
            {
                "color": frozenset({color}),
                "Visible": frozenset({"yes"}),
                "face": frozenset({"0", "96"}),
            },
            (),
            parents,
            (),
        )
        font = run.get("font", root.get("LabelFont", "3"))
        if font not in fonts and (font != "3" or root.get("LabelFont", "3") != "3"):
            _refuse("atom", "font")
        try:
            _, family, size, face = label_run(root, fonts, run)
        except ValueError:
            _refuse("atom", "size")
        sizes.add(size)
        faces.add(face)
        families.add(family)
    if len(sizes) > 1:
        _refuse("atom", "mixed label sizes")
    if len(faces) > 1:
        _refuse("atom", "mixed label faces")
    if len(families) > 1:
        _refuse("atom", "mixed label fonts")
    attrs: dict[str, Any] = {}
    if "p" in text.attrib:
        try:
            offset = label_offset(node, text)
        except ValueError:
            _refuse("atom", "p")
        # An explicit zero offset still selects native baseline placement.
        attrs["label_offset"] = list(offset)
    if sizes and sizes != {10.0}:
        attrs["label_size"] = next(iter(sizes))
    if families and families != {"Arial"}:
        attrs["label_font"] = next(iter(families))
    # A bare, unpositioned <t><s> is model text, with no native layout.
    if faces == {0} and (
        set(text.keys()) - {"id", "Z"}
        or any(run.attrib or len(run.text or "") > 1 for run in text)
        or attrs
    ):
        attrs["plain_label"] = True
    if trailing_label(text):
        attrs["trailing_label"] = True
        # Chemvas figure exports use the legacy paired anchor on plain text.
        exported_plain = root.get("CreationProgram") == "Chemvas" and faces == {0}
        if label_alignment(text) != "Right" and not exported_plain:
            attrs["justification_only"] = True
    return attrs


def transferable_label(
    node: ET.Element, parents: Mapping[ET.Element, ET.Element], *, retyped: bool = False
) -> dict[str, Any]:
    """Refuse chemistry or presentation the paste could not rebuild."""
    # The label text carries its own justification and visibility.
    scopes = [node] if retyped else [node, *node.findall("t")]
    if len(scopes) > 2:
        _refuse("atom", "multiple labels")
    attrs: dict[str, Any] = {}
    for text in scopes[1:]:
        attrs.update(_check_label(text, parents))
    _check(
        node,
        "atom",
        _ATOM_FIELDS,
        _ATOM_DEFAULTS,
        tuple(_INHERITED_DEFAULTS),
        parents,
        scopes,
    )
    return attrs


def restore_atom_attributes(node: ET.Element, attrs: Mapping[str, Any]) -> None:
    """Route presentation fields to the label and chemistry to its node."""
    if attrs.keys() & LABEL_ATTRIBUTES:
        attrs = dict(attrs)
        text = node.find("t")
        if text is None or (run := text.find("s")) is None:
            raise ValueError("A formatted label needs visible text.")
        if attrs.pop("trailing_label", False):
            just = attrs.pop("justification_only", False)
            set_label_alignment(text, "Right", native=not just)
        if "label_offset" in attrs:
            x, y = map(float, node.attrib["p"].split())
            dx, dy = attrs.pop("label_offset")
            text.set("p", f"{x + dx:.12g} {y + dy:.12g}")
        # Font ids are allocated with document defaults by the paste writer.
        attrs.pop("label_font", None)
        if attrs.pop("plain_label", False):
            run.set("face", "0")
        if "label_size" in attrs:
            run.set("size", str(attrs.pop("label_size")))
    node.attrib.update({k: str(v) for k, v in attrs.items()})


def transferable_bond_metrics(
    node: ET.Element,
    parents: Mapping[ET.Element, ET.Element],
    *,
    style: str,
    order: int,
) -> dict[str, float]:
    """Select dimensions by live style, using values inherited from the source."""
    _check(node, "bond", _BOND_FIELDS, _BOND_DEFAULTS, _BOND_INHERITED, parents, [node])
    try:
        return inherited_transfer_bond_metrics(
            node, parents, display=NATIVE_BOND_DISPLAYS[style], order=order
        )
    except ValueError as exc:
        raise ValueError(f"Cannot copy this bond. {exc} {CUT_SUFFIX}") from exc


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
