"""Consumer graph, attachment, hydrogen and bond semantics."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .cdxml_consumer_scene import (
    COORDINATE_TOLERANCE_PT,
    _compare_points,
    _Scene,
    numbers,
)

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET


def _witnessed_exceptional_hydrogen_context(
    scene: _Scene, node: ET.Element, bonds: list[ET.Element]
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
        or len(fragment.findall("n")) != degree + 1
        or any(
            b.get("B") != node.get("id")
            or b.get("Order", "1") != "1"
            or b.get("Display", "Solid") != "Solid"
            or b.get("Display2", "Solid") != "Solid"
            for b in bonds
        )
    ):
        return False
    ports = fragment.get("ConnectionOrder", "").split()
    external = [
        n.get("id")
        for n in fragment.findall("n")
        if n.get("NodeType") == "ExternalConnectionPoint"
    ]
    ordered = owner.get("BondOrdering", "").split()
    outer = [
        b
        for b in scene.parents[owner].findall("b")
        if owner.get("id") in (b.get("B"), b.get("E"))
    ]
    if (
        len(ports) != degree
        or len(set(ports)) != degree
        or set(ports) != set(external)
        or set(ports) != {b.get("E") for b in bonds}
        or len(ordered) != degree
        or len(set(ordered)) != degree
        or len(outer) != degree
        or set(ordered) != {b.get("id") for b in outer}
    ):
        return False
    signature = sorted(
        (
            b.get("Order", "1"),
            b.get("Display", "Solid"),
            b.get("Display2", "Solid"),
            "B" if b.get("B") == owner.get("id") else "E",
        )
        for b in outer
    )
    expected = (
        [
            ("Dash", "B"),
            ("Solid", "B"),
            ("Solid", "B"),
            ("WedgeBegin", "B"),
            ("WedgedHashBegin", "B"),
        ]
        if degree == 5
        else [("Dash", "E"), ("Solid", "B")]
    )
    return signature == sorted(
        ("1", display, "Solid", end) for display, end in expected
    )


def _native_hydrogen_default(scene: _Scene, node: ET.Element) -> str | None:
    """Recognize only the native-witnessed omission/explicit-count forms."""
    allowed = {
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
    if set(node.attrib) - allowed:
        return None
    kind = node.get("NodeType", "Element")
    text = node.find("t")
    spelling = "" if text is None else "".join(s.text or "" for s in text.findall("s"))
    if kind == "GenericNickname":
        return (
            "0" if node.get("GenericNickname") == "ARY" and spelling == "ARY" else None
        )
    if kind != "Element" or scene.parents[node].tag != "fragment":
        return None
    identity = node.get("id")
    bonds = [
        b
        for b in scene.parents[node].findall("b")
        if identity in (b.get("B"), b.get("E"))
    ]
    if not bonds or any(b.get("Order", "1") not in {"1", "2"} for b in bonds):
        return None
    total = sum(int(b.get("Order", "1")) for b in bonds)
    element, charge = node.get("Element", "6"), node.get("Charge", "0")
    if element == "6" and charge == "0" and text is None and total in {1, 4}:
        return str(4 - total)
    # These labels contain no attached H count. Even in a TS graph that causes
    # a valence warning, native zero records the unchanged label's meaning;
    # it does not authorize repairing that graph or guessing implicit H.
    witnessed = {
        ("15", "0"): ("P", {5}),
        ("8", "0"): ("O", {2}),
        ("1", "0"): ("H", {1, 2}),
        ("15", "1"): ("P+", {4, 5}),
        ("8", "-1"): ("O-", {1, 2}),
    }
    expected = witnessed.get((element, charge))
    exceptional = (element, charge, total) in {
        ("1", "0", 2),
        ("15", "1", 5),
        ("8", "-1", 2),
    }
    if (
        expected is not None
        and spelling == expected[0]
        and total in expected[1]
        and text is not None
        and text.get("InterpretChemically", "yes") == "yes"
        and (
            not exceptional
            or _witnessed_exceptional_hydrogen_context(scene, node, bonds)
        )
    ):
        return "0"
    return None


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
            a, b = numbers(old, 1)[0], numbers(new, 1)[0]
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


def validate_chemistry(
    source: _Scene, x: ET.Element, measured: _Scene, y: ET.Element
) -> None:
    defaults = _DEFAULTS[x.tag]
    fields = (x.attrib.keys() | y.attrib.keys()) - _SEPARATE
    if x.tag == "n":
        fields.discard("NumHydrogens")
        if not _same_hydrogens(source, x, measured, y):
            raise ValueError("CDXML consumer reference changed hydrogen count")
        if "p" in x.attrib or "p" in y.attrib:
            _compare_points(x.get("p", ""), y.get("p", ""), 2, "n geometry")
        for key, count in (
            ("BoundingBox", 4),
            ("Center3D", 3),
            ("MajorAxisEnd3D", 3),
            ("MinorAxisEnd3D", 3),
        ):
            fields.discard(key)
            if key in x.attrib:
                _compare_points(x.attrib[key], y.get(key, ""), count, "n geometry")
    if x.tag in {"fragment", "b"}:
        # Both forms are compared at each bond after inheritance.
        fields -= {"BondSpacing", "BondSpacingAbs"}
    if x.tag == "b":
        _validate_bond_spacing(source, x, measured, y)
    for key in fields:
        default = defaults.get(key)
        if x.get(key, default) != y.get(key, default):
            raise ValueError(
                f"CDXML consumer reference changed {x.tag} semantics or topology ({key})"
            )
