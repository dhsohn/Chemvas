"""When native CDXML hydrogen counts and stereo descriptors remain valid.

ChemDraw stores computed stereo results in the document: node ``AS`` (atom CIP
descriptor) and bond ``BS`` (bond CIP descriptor), plus ``CIP`` copies on both.
Chemvas never recomputes them. CIP ranking explores the whole connected
structure, so any change to constitution or to the drawn configuration can
change a descriptor anywhere in the fragment. Presentation changes and uniform translations
keep descriptors. Explicit hydrogen counts depend only on local chemistry.
Fields not listed here invalidate, so a newly added record field stays
conservative until it is classified.

``BondOrdering`` and ``Geometry`` describe one node's own coordination and are
handled by the writer on the nodes whose bonds or label change.
"""

from __future__ import annotations

from math import isclose
from typing import TYPE_CHECKING, Any

from .marks import CHARGE_MARK_POLARITY

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Mapping

ENHANCED_STEREO = ("EnhancedStereoType", "EnhancedStereoGroup")
BOND_QUERIES = ("Topology", "Rxn", "BondQuery")
ATTACHMENT_ENDPOINTS = (("B", "BeginAttach"), ("E", "EndAttach"))


def added_bond_sites(old: Mapping[str, Any], new: Mapping[str, Any]) -> set[int]:
    """Only additions invalidate circular order without a reference check."""
    return {int(site) for pair in new.keys() - old.keys() for site in pair.split(":")}


def live_attachments(bond: ET.Element, retyped: set[str]) -> dict[str, str]:
    """Character offsets follow native endpoint identities, even on reversed wedges."""
    return {
        bond.attrib[end]: bond.attrib[name]
        for end, name in ATTACHMENT_ENDPOINTS
        if name in bond.attrib and bond.attrib[end] not in retyped
    }


ATOM_STEREO_DESCRIPTORS = ("AS", "CIP")
OUTER_ATOM_ATTRIBUTES = (*ATOM_STEREO_DESCRIPTORS, "NumHydrogens")
BOND_STEREO_DESCRIPTORS = ("BS", "CIP")

# Colour is ink; ``explicit_label`` only shows or hides a carbon's symbol.
_ATOM_PRESENTATION_FIELDS = frozenset({"color", "explicit_label"})
_BOND_PRESENTATION_FIELDS = frozenset({"color"})
# Native ``DoublePosition`` only chooses the side the second line is drawn on.
# Each family shares one Display, so a side change stays presentation.
_DOUBLE_POSITION_FAMILIES = (
    frozenset({"double", "double_left", "double_center", "double_outer"}),
    frozenset({"bold_in", "bold_center", "bold_out"}),
    frozenset({"dotted_double", "dotted_double_center", "dotted_double_outer"}),
)


def has_native_radical(node: ET.Element) -> bool:
    """An absent, empty or zero ``Radical`` attribute states no radical."""
    return node.get("Radical") not in (None, "", "0")


def requires_annotation_handling(node: ET.Element) -> bool:
    """A relabel must not silently discard native charge or radical data."""
    return int(node.get("Charge", "0")) != 0 or has_native_radical(node)


def has_elemental_coordination(node: ET.Element) -> bool:
    """Only ordinary elements have disposable coordination-only BondOrdering.

    A retained fragment defines attachment points even with an absent or
    misleading NodeType. Special nodes can also map bonds without a fragment.
    """
    return (
        node.get("NodeType", "Element") == "Element" and node.find("fragment") is None
    )


def _changed_fields(before: Mapping[str, Any], after: Mapping[str, Any]) -> set[str]:
    return {
        key for key in before.keys() | after.keys() if before.get(key) != after.get(key)
    }


def atom_edit_keeps_stereo(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    """True when an atom record changed only in presentation fields."""
    return _changed_fields(before, after) <= _ATOM_PRESENTATION_FIELDS


def stereo_edit_seeds(
    model: Mapping[str, Any], current: Mapping[str, dict[str, Any]]
) -> set[str]:
    """Seed component invalidation when any original bond changes its vector."""
    changed = set()
    shifts = {}
    for key, before in model["atoms"].items():
        key = str(key)
        after = current.get(key)
        if after is None:
            changed.add(key)
            continue
        shifts[key] = (after["x"] - before["x"], after["y"] - before["y"])
        if not atom_edit_keeps_stereo(
            before, {**after, "x": before["x"], "y": before["y"]}
        ):
            changed.add(key)

    for bond in model["bonds"]:
        a, b = str(bond["a"]), str(bond["b"])
        if a not in shifts or b not in shifts:
            continue
        if not all(
            isclose(x, y, rel_tol=0, abs_tol=1e-10)
            for x, y in zip(shifts[a], shifts[b], strict=True)
        ):
            changed.update((a, b))
    return changed


def _same_double_position_family(before: object, after: object) -> bool:
    styles = {before, after}
    return any(styles <= family for family in _DOUBLE_POSITION_FAMILIES)


def bond_edit_keeps_stereo(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    """True when a bond record changed only in presentation fields.

    A style change between double-bond line positions is presentation as long
    as the order and the ``a``/``b`` direction stay the same. Bold and dotted
    doubles use the same rule inside their own family, so the native order
    text — including an external fraction — is left untouched.
    """
    changed = _changed_fields(before, after) - _BOND_PRESENTATION_FIELDS
    if (
        "style" in changed
        and before.get("order") == 2
        and after.get("order") == 2
        and _same_double_position_family(before.get("style"), after.get("style"))
    ):
        changed.discard("style")
    return not changed


def bond_edit_invalidates_hydrogens(
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
    native_order: str | None,
) -> bool:
    """A rewritten fractional order can change even when projected orders match."""
    return (
        before is None
        or after is None
        or before["order"] != after["order"]
        or (
            native_order in ("1.5", "2.5") and not bond_edit_keeps_stereo(before, after)
        )
    )


def baseline_mark_charges(source: Mapping[str, Any]) -> dict[str, int]:
    """Pasted charges are editable marks, absent from the retained XML."""
    return {
        str(mark["atom_id"]): CHARGE_MARK_POLARITY[mark["kind"]]
        for mark in source["baseline"].get("marks", [])
        if mark.get("atom_id") is not None and mark["kind"] in CHARGE_MARK_POLARITY
    }


def discard_stale_attributes(fragment: ET.Element) -> None:
    """Remove only computed descriptors, including those in nested definitions."""
    for node in fragment.iter("n"):
        for key in ATOM_STEREO_DESCRIPTORS:
            node.attrib.pop(key, None)
    for bond in fragment.iter("b"):
        for key in BOND_STEREO_DESCRIPTORS:
            bond.attrib.pop(key, None)
