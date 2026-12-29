"""Refuse a deletion that would leave native ordering references unsavable.

Cut, Delete and the eraser all remove the same atoms and bonds, including bonds
incident to a deleted atom and atoms a bond removal leaves bare. The native
writer still validates the saved file, and both read one reference policy: a
surviving structure reference, such as fragment ordering, a bracket member or a
reaction atom map, means the deletion must not start.

Ordering that an earlier edit already made obsolete does not count. The writer
drops BondOrdering on an ordinary elemental atom that lost a bond, rebuilds a
retyped atom without its old definition and ordering, and drops circular order
from a rewritten bond.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from chemvas.domain.document.cdxml_source import parse_native_xml
from chemvas.domain.document.cdxml_stereo_descriptors import (
    bond_edit_keeps_stereo,
    has_elemental_coordination,
)
from chemvas.domain.document.state import bond_to_state
from chemvas.features.cdxml_live_membership import current_live_native_membership
from chemvas.features.cdxml_reference_policy import STRUCTURE_REFERENCE_KEYS
from chemvas.ui.canvas.canvas_mark_registry import mark_registry_for
from chemvas.ui.canvas.canvas_window_access import notify_error_for
from chemvas.ui.molecule.atom_label_access import atom_has_visible_label_for
from chemvas.ui.scene.scene_delete_plan import structure_removal_ids

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Iterator, Mapping, Sequence

    from chemvas.domain.document import Bond, MoleculeModel
    from chemvas.features.cdxml_live_membership import LiveNativeMembership

_KEY_ORDER = {key: index for index, key in enumerate(STRUCTURE_REFERENCE_KEYS)}


class NativeDeletionError(ValueError):
    """The deletion would leave a native ordering reference the writer rejects."""

    def __init__(self, labels: tuple[str, ...]):
        self.labels = labels
        super().__init__(
            "Deleting this object would break native "
            + ", ".join(labels)
            + " references."
        )


def guard_native_deletion(
    canvas,
    atom_ids: set[int],
    bond_ids: set[int],
    *,
    expanded: bool = False,
) -> bool:
    """Return True when the deletion was refused and must not start.

    ``expanded`` means the ids are already the whole removal, including
    incident bonds and atoms a bond removal leaves bare. A selection passes
    that set so one refused member cannot be applied before the rest.
    """
    try:
        if expanded:
            require_exact_native_deletion(canvas, atom_ids, bond_ids)
        else:
            require_native_deletion(canvas, atom_ids, bond_ids)
    except NativeDeletionError as error:
        notify_error_for(canvas, str(error))
        return True
    return False


def require_native_deletion(canvas, atom_ids: set[int], bond_ids: set[int]) -> None:
    """Raise when deleting these atoms and bonds would break native ordering."""
    if not _native_source(canvas):
        return
    removed_atoms, removed_bonds = _planned_removal(canvas, atom_ids, bond_ids)
    require_exact_native_deletion(canvas, removed_atoms, removed_bonds)


def require_exact_native_deletion(
    canvas, removed_atoms: set[int], removed_bonds: set[int]
) -> None:
    """Raise when this exact removal would break native ordering."""
    source = _native_source(canvas)
    if not source or (not removed_atoms and not removed_bonds):
        return
    labels = _broken_labels(source, canvas.model, removed_atoms, removed_bonds)
    if labels:
        raise NativeDeletionError(labels)


def _native_source(canvas) -> Mapping[str, object] | None:
    metadata = getattr(
        getattr(canvas, "runtime_state", None), "document_metadata_state", None
    )
    source = getattr(metadata, "cdxml_source", None) if metadata is not None else None
    if not source:
        return None
    return source


def _planned_removal(
    canvas, atom_ids: set[int], bond_ids: set[int]
) -> tuple[set[int], set[int]]:
    marks = mark_registry_for(canvas).by_atom
    return structure_removal_ids(
        atom_ids,
        bond_ids,
        bonds=canvas.model.bonds,
        keeps_visible=lambda atom_id: (
            atom_has_visible_label_for(canvas, atom_id) or bool(marks.get(atom_id))
        ),
    )


def _broken_labels(
    source: Mapping[str, object],
    model: MoleculeModel,
    removed_atoms: set[int],
    removed_bonds: set[int],
) -> tuple[str, ...]:
    xml = source.get("xml")
    if not isinstance(xml, str):
        return ()
    root = parse_native_xml(xml)
    by_id = {
        element.attrib["id"]: element
        for element in root.iter()
        if "id" in element.attrib and element.tag not in {"font", "objecttag"}
    }
    removed, bond_natives = _removed_native_ids(
        source, model.bonds, by_id, removed_atoms, removed_bonds
    )
    if not removed:
        return ()
    # A previous edit can leave obsolete data in the original XML until Undo.
    # Only surviving owners and ordering can make the proposed deletion unsafe.
    membership = current_live_native_membership(source, model)
    excluded = removed | membership.absent
    stale_ordering: set[str] | None = None
    stale_circular: set[str] | None = None
    replaced = _replaced_children(by_id, membership)
    found: set[str] = set()
    for element in _surviving_elements(root, excluded, replaced):
        identity = element.get("id")
        for key, value in element.items():
            if key not in _KEY_ORDER or removed.isdisjoint(value.split()):
                continue
            if key == "BondOrdering":
                if identity in membership.retyped_atoms:
                    continue
                if stale_ordering is None:
                    earlier_bonds = [
                        native
                        for native in _bond_natives(source)
                        if native in membership.absent
                    ]
                    stale_ordering = _disposable_elemental_endpoints(
                        by_id, excluded, bond_natives + earlier_bonds
                    )
                if identity in stale_ordering:
                    continue
            if key == "BondCircularOrdering":
                if stale_circular is None:
                    stale_circular = _rewritten_bonds(source, model.bonds, membership)
                if identity in stale_circular:
                    continue
            found.add(f"{element.tag}.{key}")
    return tuple(sorted(found, key=_label_order))


def _removed_native_ids(
    source: Mapping[str, object],
    bonds: Sequence[Bond | None],
    by_id: dict[str, ET.Element],
    removed_atoms: set[int],
    removed_bonds: set[int],
) -> tuple[set[str], list[str]]:
    removed: set[str] = set()
    bond_natives: list[str] = []
    raw_bonds = source.get("bonds")
    raw_atoms = source.get("atoms")
    bond_map = raw_bonds if isinstance(raw_bonds, dict) else {}
    atom_map = raw_atoms if isinstance(raw_atoms, dict) else {}
    for bond_id in removed_bonds:
        if not isinstance(bond_id, int) or not (0 <= bond_id < len(bonds)):
            continue
        bond = bonds[bond_id]
        if bond is None:
            continue
        native = _mapped_native(
            bond_map, f"{min(bond.a, bond.b)}:{max(bond.a, bond.b)}"
        )
        if native is not None:
            bond_natives.append(native)
            _take_native(native, removed, by_id)
    for atom_id in removed_atoms:
        native = _mapped_native(atom_map, str(atom_id))
        if native is None:
            native = _mapped_native(atom_map, atom_id)
        if native is not None:
            _take_native(native, removed, by_id)
    return removed, bond_natives


def _mapped_native(mapping: dict, key: object) -> str | None:
    native = mapping.get(key)
    return native if isinstance(native, str) else None


def _take_native(native: str, removed: set[str], by_id: dict[str, ET.Element]) -> None:
    element = by_id.get(native)
    if element is None:
        removed.add(native)
        return
    for node in element.iter():
        identity = node.get("id")
        if identity:
            removed.add(identity)


def _disposable_elemental_endpoints(
    by_id: dict[str, ET.Element], removed: set[str], bond_natives: list[str]
) -> set[str]:
    """Endpoints whose coordination the writer drops with the deleted bond."""
    disposable: set[str] = set()
    for native in bond_natives:
        bond = by_id.get(native)
        if bond is None or bond.tag != "b":
            continue
        for end in ("B", "E"):
            identity = bond.get(end)
            if not identity or identity in removed:
                continue
            node = by_id.get(identity)
            if (
                node is not None
                and node.tag == "n"
                and has_elemental_coordination(node)
            ):
                disposable.add(identity)
    return disposable


def _bond_natives(source: Mapping[str, object]) -> list[str]:
    bonds = source.get("bonds")
    return list(bonds.values()) if isinstance(bonds, dict) else []


def _rewritten_bonds(
    source: Mapping[str, object],
    bonds: Sequence[Bond | None],
    membership: LiveNativeMembership,
) -> set[str]:
    """Bonds edited enough that the writer drops their old circular order."""
    raw_bonds = source.get("bonds")
    baseline = source.get("baseline")
    if not isinstance(raw_bonds, dict) or not isinstance(baseline, dict):
        return set()
    before = {
        f"{min(b['a'], b['b'])}:{max(b['a'], b['b'])}": b
        for b in baseline["model"]["bonds"]
        if b is not None
    }
    rewritten: set[str] = set()
    for bond in bonds:
        if bond is None:
            continue
        pair = f"{min(bond.a, bond.b)}:{max(bond.a, bond.b)}"
        native = raw_bonds.get(pair)
        if native not in membership.live_bonds:
            continue
        after = bond_to_state(bond)
        assert after is not None
        if after != before[pair] and not bond_edit_keeps_stereo(before[pair], after):
            rewritten.add(native)
    return rewritten


def _replaced_children(
    by_id: dict[str, ET.Element], membership: LiveNativeMembership
) -> set[ET.Element]:
    """Definitions and labels the writer discards from retyped atoms."""
    return {
        child
        for native in membership.retyped_atoms
        if native in by_id
        for child in by_id[native]
        if child.tag in {"fragment", "t"}
    }


def _surviving_elements(
    root: ET.Element,
    excluded: set[str],
    replaced: set[ET.Element],
) -> Iterator[ET.Element]:
    """Walk in document order, skipping entire deleted or replaced subtrees."""
    pending = [root]
    while pending:
        element = pending.pop()
        identity = element.get("id")
        if element in replaced or (identity and identity in excluded):
            continue
        yield element
        pending.extend(reversed(element))


def _label_order(label: str) -> tuple[int, int, str]:
    tag, _, key = label.partition(".")
    return (_KEY_ORDER[key], 0 if tag == "n" else 1, label)


__all__ = [
    "NativeDeletionError",
    "guard_native_deletion",
    "require_exact_native_deletion",
    "require_native_deletion",
]
