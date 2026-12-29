"""Consumer graph, attachment, hydrogen and bond semantics."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .cdxml_consumer_scene import (
    COORDINATE_TOLERANCE_PT,
    _compare_points,
    _Scene,
)
from .cdxml_consumer_text import _text_content

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Sequence


def _witnessed_exceptional_hydrogen_context(
    scene: _Scene, node: ET.Element, bonds: Sequence[ET.Element]
) -> bool:
    """Limit the seven TS exceptions to the witnessed topology and display."""
    fragment = scene.parents[node]
    owner = scene.parents[fragment]
    if node.get("Element") == "1":
        return (
            owner.tag == "page"
            and len(bonds) == 2
            and all(
                b.get("Order", "1") == "1"
                and b.get("Display", "Solid") == "Dash"
                and b.get("Display2", "Solid") == "Solid"
                for b in bonds
            )
        )
    degree = 5 if node.get("Element") == "15" else 2
    if (
        owner.tag != "n"
        or owner.get("NodeType") != "Fragment"
        or owner.findall("fragment") != [fragment]
        or len(bonds) != degree
        or len(fragment.findall("b")) != degree
        or any(
            b.get("B") != node.get("id")
            or b.get("Order", "1") != "1"
            or b.get("Display", "Solid") != "Solid"
            or b.get("Display2", "Solid") != "Solid"
            for b in bonds
        )
    ):
        return False
    ports = fragment.get("ConnectionOrder", "").split(None, degree)
    ordered = owner.get("BondOrdering", "").split(None, degree)
    if len(ports) != degree or len(ordered) != degree:
        return False
    nodes = fragment.findall("n")
    if len(nodes) != degree + 1:
        return False
    port_ids = set(ports)
    external = {
        n.get("id") for n in nodes if n.get("NodeType") == "ExternalConnectionPoint"
    }
    if (
        len(port_ids) != degree
        or port_ids != external
        or port_ids != {b.get("E") for b in bonds}
    ):
        return False
    ordered_ids = set(ordered)
    outer = scene.incident_bonds(owner)
    if (
        len(ordered_ids) != degree
        or len(outer) != degree
        or ordered_ids != {b.get("id") for b in outer}
    ):
        return False
    owner_id = owner.get("id")
    signature = []
    for bond in outer:
        if bond.get("Order", "1") != "1" or bond.get("Display2", "Solid") != "Solid":
            return False
        end = "B" if bond.get("B") == owner_id else "E"
        signature.append((bond.get("Display", "Solid"), end))
    return sorted(signature) == _OUTER_SIGNATURES[degree]


# Sorted (display, owner endpoint) pairs. Multiplicity is significant.
_OUTER_SIGNATURES = {
    5: [
        ("Dash", "B"),
        ("Solid", "B"),
        ("Solid", "B"),
        ("WedgeBegin", "B"),
        ("WedgedHashBegin", "B"),
    ],
    2: [("Dash", "E"), ("Solid", "B")],
}


_HYDROGEN_ATTRIBUTES = {
    "id",
    "p",
    "Z",
    "color",
    "NodeType",
    "Element",
    "Charge",
    "NumHydrogens",
    "GenericNickname",
    "AtomID",
    "NeedsClean",
    "Warning",
}

# These labels contain no attached H count. Even in a TS graph that causes
# a valence warning, native zero records the unchanged label's meaning;
# it does not authorize repairing that graph or guessing implicit H.
_WITNESSED_LABELS = {
    ("15", "0"): ("P", {5}),
    ("8", "0"): ("O", {2}),
    ("1", "0"): ("H", {1, 2}),
    ("15", "1"): ("P+", {4, 5}),
    ("8", "-1"): ("O-", {1, 2}),
}


def _native_hydrogen_default(scene: _Scene, node: ET.Element) -> str | None:
    """Recognize only the native-witnessed omission/explicit-count forms."""
    if not node.attrib.keys() <= _HYDROGEN_ATTRIBUTES:
        return None
    kind = node.get("NodeType", "Element")
    text = node.find("t")
    if kind == "GenericNickname":
        if (
            node.get("GenericNickname") == "ARY"
            and text is not None
            and _text_content(text) == "ARY"
        ):
            return "0"
        return None
    if kind != "Element" or scene.parents[node].tag != "fragment":
        return None
    element, charge = node.get("Element", "6"), node.get("Charge", "0")
    expected = _WITNESSED_LABELS.get((element, charge))
    if expected is None:
        if element != "6" or charge != "0" or text is not None:
            return None
    elif (
        text is None
        or text.get("InterpretChemically", "yes") != "yes"
        or _text_content(text) != expected[0]
    ):
        return None

    bonds = scene.incident_bonds(node)
    if not bonds:
        return None
    total = 0
    for bond in bonds:
        order = bond.get("Order", "1")
        if order not in {"1", "2"}:
            return None
        total += int(order)
    if expected is None:
        return str(4 - total) if total in {1, 4} else None
    if total not in expected[1]:
        return None
    exceptional = (element, charge, total) in {
        ("1", "0", 2),
        ("15", "1", 5),
        ("8", "-1", 2),
    }
    if exceptional and not _witnessed_exceptional_hydrogen_context(scene, node, bonds):
        return None
    return "0"


def _same_hydrogens(a: _Scene, x: ET.Element, b: _Scene, y: ET.Element) -> bool:
    old, new = x.get("NumHydrogens"), y.get("NumHydrogens")
    if old == new:
        return True
    if old is not None and new is not None:
        return False
    explicit = new if old is None else old
    return (
        explicit is not None
        and explicit == _native_hydrogen_default(a, x)
        and explicit == _native_hydrogen_default(b, y)
    )


def _validate_bond_spacing(
    source: _Scene, x: ET.Element, measured: _Scene, y: ET.Element
) -> None:
    """Compare both effective spacing forms, including newly added overrides.

    BondSpacing is a percentage, not a point coordinate. Native rounding of
    that percentage is not evidence of identical spacing and must fail closed.
    """
    for key in ("BondSpacing", "BondSpacingAbs"):
        old = source.inherited(x, key, "")
        new = measured.inherited(y, key, "")
        if not old and not new:
            continue
        try:
            a = source.scalar(old)
            b = a if old == new else measured.scalar(new)
        except ValueError as exc:
            raise ValueError(
                "CDXML consumer reference has invalid bond spacing"
            ) from exc
        tolerance = 1e-8 if key == "BondSpacing" else COORDINATE_TOLERANCE_PT
        if min(a, b) < 0 or abs(a - b) > tolerance:
            raise ValueError("CDXML consumer reference changed bond spacing")


_DEFAULTS = {
    "n": {
        "NodeType": "Element",
        "Element": "6",
        "Charge": "0",
        "Isotope": "0",
        "Radical": "0",
        "GenericNickname": "",
        "BondOrdering": "",
    },
    "b": {
        "B": "",
        "E": "",
        "Order": "1",
        "Display": "Solid",
        "Display2": "Solid",
        "DoublePosition": "",
        "BeginAttach": "0",
        "EndAttach": "0",
    },
    "fragment": {"ConnectionOrder": ""},
}

# Compare every extension by default, including query, reaction and stereo
# records. Only fields checked separately or native bookkeeping are exempt.
_SEPARATE = {
    "id",
    "Z",
    "color",
    "p",
    "BoundingBox",
    "LineWidth",
    "BoldWidth",
    "MarginWidth",
    "Visible",
    "AtomID",
    "BondID",
    "NeedsClean",
    "Warning",
}


_NODE_GEOMETRY = (
    ("BoundingBox", 4),
    ("Center3D", 3),
    ("MajorAxisEnd3D", 3),
    ("MinorAxisEnd3D", 3),
)


def validate_chemistry(
    source: _Scene, x: ET.Element, measured: _Scene, y: ET.Element
) -> None:
    defaults = _DEFAULTS[x.tag]
    if x.tag == "n":
        if not _same_hydrogens(source, x, measured, y):
            raise ValueError("CDXML consumer reference changed hydrogen count")
        if "p" in x.attrib or "p" in y.attrib:
            _compare_points(x.get("p", ""), y.get("p", ""), 2, "n geometry")
        for key, count in _NODE_GEOMETRY:
            if key in x.attrib:
                _compare_points(x.attrib[key], y.get(key, ""), count, "n geometry")
    elif x.tag == "b":
        _validate_bond_spacing(source, x, measured, y)

    # Identical records still require numeric and inherited spacing checks.
    if x.attrib == y.attrib:
        return
    fields = (x.attrib.keys() | y.attrib.keys()) - _SEPARATE
    if x.tag == "n":
        fields.discard("NumHydrogens")
        for key, _ in _NODE_GEOMETRY:
            fields.discard(key)
    else:
        # Both forms are compared at each bond after inheritance.
        fields -= {"BondSpacing", "BondSpacingAbs"}
    for key in fields:
        default = defaults.get(key)
        if x.get(key, default) != y.get(key, default):
            raise ValueError(
                f"CDXML consumer reference changed {x.tag} semantics or topology ({key})"
            )
