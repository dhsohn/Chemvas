from __future__ import annotations

from PyQt6 import sip
from PyQt6.QtCore import QObject, QPointF, Qt

from chemvas.domain.document import VALID_ARROW_KINDS
from chemvas.features.selection import (
    build_selection_snapshot,
    independent_selection_items,
)
from chemvas.ui.canvas.canvas_mark_registry import mark_registry_for
from chemvas.ui.scene.scene_item_access import item_is_in_scene

TRANSFORM_SELECTION_EXCLUDED_KINDS = {
    "handle",
    "note_box",
    "note_select",
    "selection_outline",
}
COPY_SELECTION_EXCLUDED_KINDS = {"handle", "note_select", "selection_outline"}
STATUS_SELECTION_EXCLUDED_KINDS = {
    "handle",
    "note_box",
    "note_select",
    "selection_outline",
}
# The items a rotation turns together with the selected atoms. The selection
# frame encloses the same ones, so what is inside it is what the knob turns.
ROTATION_ITEM_KINDS = VALID_ARROW_KINDS | {
    "orbital",
    "mark",
    "note",
    "image",
    "ts_bracket",
    "shape",
}


def append_ring_selection_atom_ids(canvas, atom_ids: set[int], ring_atom_ids) -> None:
    if not isinstance(ring_atom_ids, list):
        return
    for atom_id in ring_atom_ids:
        if isinstance(atom_id, int) and canvas.model.atom_for_id(atom_id) is not None:
            atom_ids.add(atom_id)


def append_polygon_selection_atom_ids(canvas, atom_ids: set[int], polygon) -> None:
    for atom_id, atom in canvas.model.atoms.items():
        if polygon.containsPoint(QPointF(atom.x, atom.y), Qt.FillRule.WindingFill):
            atom_ids.add(atom_id)


def append_selected_item_ids(
    canvas, atom_ids: set[int], bond_ids: set[int], item
) -> None:
    data = getattr(item, "data", None)
    if not callable(data):
        return
    kind = item.data(0)
    if kind == "atom":
        atom_id = item.data(1)
        if isinstance(atom_id, int):
            atom_ids.add(atom_id)
        return
    if kind == "bond":
        bond_id = item.data(1)
        if isinstance(bond_id, int):
            bond_ids.add(bond_id)
        return
    if kind != "ring":
        return
    ring_atom_ids = item.data(2)
    if isinstance(ring_atom_ids, list):
        append_ring_selection_atom_ids(canvas, atom_ids, ring_atom_ids)
        return
    if hasattr(item, "polygon"):
        append_polygon_selection_atom_ids(canvas, atom_ids, item.polygon())


def selected_ids_for(canvas) -> tuple[set[int], set[int]]:
    return selected_ids_from_items_for(canvas, scene_selected_items_for(canvas))


def selected_ids_from_items_for(
    canvas,
    selected_items,
) -> tuple[set[int], set[int]]:
    """Derive structure ids from one already-captured selection generation."""

    atom_ids: set[int] = set()
    bond_ids: set[int] = set()
    for item in selected_items:
        append_selected_item_ids(canvas, atom_ids, bond_ids, item)
    return atom_ids, bond_ids


def selected_mark_atom_ids_for(canvas) -> set[int]:
    return mark_atom_ids_from_items(canvas, scene_selected_items_for(canvas))


def mark_atom_ids_from_items(canvas, items) -> set[int]:
    try:
        model_atoms = canvas.model.atoms
    except AttributeError:
        model_atoms = {}
    atom_ids: set[int] = set()
    for item in items:
        data = getattr(item, "data", None)
        if not callable(data) or item.data(0) != "mark":
            continue
        mark_data = item.data(1) or {}
        atom_id = mark_data.get("atom_id") if isinstance(mark_data, dict) else None
        if isinstance(atom_id, int) and atom_id in model_atoms:
            atom_ids.add(atom_id)
    return atom_ids


def selected_chemical_ids_for(canvas) -> tuple[set[int], set[int]]:
    selected = scene_selected_items_for(canvas)
    atom_ids, bond_ids = selected_ids_from_items_for(canvas, selected)
    if atom_ids or bond_ids:
        return atom_ids, bond_ids
    # Scene-only items such as arrows, notes, and bracket annotations should not
    # suppress a real atom-bound annotation selection from the 3D/export path.
    return mark_atom_ids_from_items(canvas, selected), bond_ids


def selected_structure_ids_for(
    canvas, *, require_non_empty: bool = False
) -> tuple[set[int], set[int]]:
    atom_ids, bond_ids = selected_chemical_ids_for(canvas)
    if require_non_empty and not atom_ids and not bond_ids:
        raise ValueError("Select a molecular structure on the canvas first.")
    return atom_ids, bond_ids


def selection_target_item(item) -> bool:
    return item.data(0) not in {
        "selection_outline",
        "note_box",
        "note_select",
        "handle",
    }


def selected_bond_atom_ids_for(
    canvas, bond_ids: set[int]
) -> tuple[tuple[int, int], ...]:
    atom_pairs: list[tuple[int, int]] = []
    for bond_id in bond_ids:
        bond = canvas.model.bond_for_id(bond_id)
        if bond is None:
            continue
        atom_pairs.append((bond.a, bond.b))
    return tuple(atom_pairs)


def selection_snapshot_for(canvas):
    selected = tuple(scene_selected_items_for(canvas))
    # Notes carry their own selection state rather than QGraphicsScene selection,
    # so they must be folded in explicitly or a grouped note would be left behind
    # when the rest of the selection is dragged.
    notes = tuple(selected_scene_notes_for(canvas))
    if not selected and not notes:
        return None
    # Do not query QGraphicsScene.selectedItems() a second time. A selection
    # observer or custom scene can publish a new generation between reads;
    # mixing the first generation's items with the second generation's ids
    # would let one drag command move targets that were never selected
    # together.
    atom_ids, bond_ids = selected_ids_from_items_for(canvas, selected)
    selection_items = [item for item in selected if selection_target_item(item)]
    selection_items.extend(notes)
    return build_selection_snapshot(
        selected_atom_ids=atom_ids,
        selected_bond_ids=bond_ids,
        selected_bond_atom_ids=selected_bond_atom_ids_for(canvas, bond_ids),
        selection_items=tuple(selection_items),
    )


def append_unique_scene_item(
    items: list, seen: set, item, *, excluded_kinds: set[str]
) -> bool:
    if item in seen:
        return False
    if item.data(0) in excluded_kinds:
        return False
    seen.add(item)
    items.append(item)
    return True


def selected_scene_items_for(canvas, *, excluded_kinds: set[str]) -> list:
    items: list = []
    seen: set = set()
    for item in scene_selected_items_for(canvas):
        append_unique_scene_item(items, seen, item, excluded_kinds=excluded_kinds)
    for note in selected_scene_notes_for(canvas):
        append_unique_scene_item(items, seen, note, excluded_kinds=excluded_kinds)
    return items


def selection_status_item_identity(item) -> tuple[str, object]:
    kind = item.data(0)
    item_id = item.data(1)
    if kind in {"atom", "bond"} and isinstance(item_id, int):
        return str(kind), item_id
    ring_ids = item.data(2) if kind == "ring" else None
    if isinstance(ring_ids, list):
        return "ring", tuple(ring_ids)
    return "item", id(item)


def selection_status_count_for(canvas) -> int:
    identities: set[tuple[str, object]] = set()
    for item in scene_selected_items_for(canvas):
        kind = item.data(0)
        if kind in STATUS_SELECTION_EXCLUDED_KINDS:
            continue
        identities.add(selection_status_item_identity(item))
    for note in selected_scene_notes_for(canvas):
        identities.add(selection_status_item_identity(note))
    return len(identities)


def selected_items_for_transform_for(canvas) -> list:
    return selected_scene_items_for(
        canvas, excluded_kinds=TRANSFORM_SELECTION_EXCLUDED_KINDS
    )


def selection_items_for_copy_for(canvas) -> list:
    selected = selected_scene_items_for(
        canvas, excluded_kinds=COPY_SELECTION_EXCLUDED_KINDS
    )
    if not selected:
        return []
    atom_ids, _ = selected_ids_from_items_for(canvas, selected)
    items: list = []
    seen: set = set()

    def add_with_children(item) -> None:
        if not append_unique_scene_item(
            items, seen, item, excluded_kinds=COPY_SELECTION_EXCLUDED_KINDS
        ):
            return
        # The orbital measures all its lobes. The export scope expands them
        # for painting, so their rotated hit rectangles need not be copied.
        if item.data(0) == "orbital":
            return
        child_items = getattr(item, "childItems", None)
        if not callable(child_items):
            return
        for child in child_items():
            add_with_children(child)

    def add_atom_graphics(atom_id: int) -> None:
        atom_item = canvas.runtime_state.atom_graphics_state.atom_items.get(atom_id)
        if atom_item is not None:
            add_with_children(atom_item)
        atom_dot = canvas.runtime_state.atom_graphics_state.atom_dots.get(atom_id)
        if atom_dot is not None:
            add_with_children(atom_dot)

    for item in selected:
        kind = item.data(0)
        if kind == "bond":
            bond_id = item.data(1)
            if isinstance(bond_id, int):
                bond = canvas.model.bond_for_id(bond_id)
                for (
                    bond_item
                ) in canvas.runtime_state.bond_graphics_state.bond_items.get(
                    bond_id, []
                ):
                    add_with_children(bond_item)
                if bond is not None:
                    atom_ids.update((bond.a, bond.b))
                    add_atom_graphics(bond.a)
                    add_atom_graphics(bond.b)
                continue
        add_with_children(item)
    # Match the native selection payload: endpoints, induced bonds, complete
    # ring fills, and atom-bound marks. Do not expand to the whole component;
    # an explicitly selected mark alone must remain a standalone decoration.
    if atom_ids:
        for atom_id in sorted(atom_ids):
            add_atom_graphics(atom_id)
        for bond_id, bond in enumerate(canvas.model.bonds):
            if bond is not None and bond.a in atom_ids and bond.b in atom_ids:
                for (
                    bond_item
                ) in canvas.runtime_state.bond_graphics_state.bond_items.get(
                    bond_id, []
                ):
                    add_with_children(bond_item)
        for ring in canvas.runtime_state.ring_items():
            if not item_is_in_scene(canvas.scene(), ring):
                continue
            ring_ids = ring.data(2)
            if (
                isinstance(ring_ids, list)
                and ring_ids
                and all(
                    isinstance(atom_id, int) and atom_id in atom_ids
                    for atom_id in ring_ids
                )
            ):
                add_with_children(ring)
        marks = mark_registry_for(canvas)
        for atom_id in sorted(atom_ids):
            for mark in marks.get_for_atom(atom_id) or ():
                if item_is_in_scene(canvas.scene(), mark):
                    add_with_children(mark)
    return items


def selected_atom_ids_for_transform_for(canvas) -> set[int]:
    return transform_atom_ids_from_items(canvas, scene_selected_items_for(canvas))


def transform_atom_ids_from_items(canvas, items) -> set[int]:
    atom_ids, bond_ids = selected_ids_from_items_for(canvas, items)
    for bond_id in bond_ids:
        bond = canvas.model.bond_for_id(bond_id)
        if bond is None:
            continue
        atom_ids.add(bond.a)
        atom_ids.add(bond.b)
    return atom_ids


def atom_bound_marks_for(canvas, atom_ids: set[int]) -> list:
    marks = mark_registry_for(canvas)
    return list(
        dict.fromkeys(
            mark
            for atom_id in atom_ids
            for mark in marks.get_for_atom(atom_id) or ()
            if mark is not None
        )
    )


def rotation_targets_for(canvas) -> tuple[set[int], list, list]:
    """What a rotation turns: atoms, the marks bound to them, and other items."""
    selected = selected_items_for_transform_for(canvas)
    atom_ids = transform_atom_ids_from_items(canvas, selected)
    items = [
        item
        for item in independent_selection_items(selected, atom_ids)
        if item.data(0) in ROTATION_ITEM_KINDS
    ]
    return atom_ids, atom_bound_marks_for(canvas, atom_ids), items


__all__ = [
    "COPY_SELECTION_EXCLUDED_KINDS",
    "ROTATION_ITEM_KINDS",
    "STATUS_SELECTION_EXCLUDED_KINDS",
    "TRANSFORM_SELECTION_EXCLUDED_KINDS",
    "append_polygon_selection_atom_ids",
    "append_ring_selection_atom_ids",
    "append_selected_item_ids",
    "append_unique_scene_item",
    "atom_bound_marks_for",
    "independent_selection_items",
    "mark_atom_ids_from_items",
    "rotation_targets_for",
    "selected_atom_ids_for_transform_for",
    "selected_bond_atom_ids_for",
    "selected_chemical_ids_for",
    "selected_ids_for",
    "selected_ids_from_items_for",
    "selected_items_for_transform_for",
    "selected_mark_atom_ids_for",
    "selected_scene_items_for",
    "selected_structure_ids_for",
    "selection_items_for_copy_for",
    "selection_snapshot_for",
    "selection_status_count_for",
    "selection_status_item_identity",
    "selection_target_item",
    "transform_atom_ids_from_items",
]


def selection_scene_for(canvas, *, strict: bool = False):
    try:
        scene = canvas.scene
    except AttributeError:
        return None
    if not callable(scene):
        return None
    try:
        scene_obj = scene()
    except RuntimeError:
        # Reads treat a failing scene port as "no scene"; mutations only
        # swallow the deleted-wrapper teardown case and propagate live errors.
        if isinstance(canvas, QObject) and sip.isdeleted(canvas):
            return None
        if strict:
            raise
        return None
    if isinstance(scene_obj, QObject) and sip.isdeleted(scene_obj):
        return None
    return scene_obj


def scene_selected_items_for(canvas) -> list:
    scene_obj = selection_scene_for(canvas)
    if scene_obj is None:
        return []
    return list(scene_obj.selectedItems())


def selected_scene_notes_for(canvas):
    scene_obj = selection_scene_for(canvas)
    if scene_obj is None:
        return []
    notes = []
    for note in canvas.runtime_state.selection_state.selected_notes:
        try:
            attached_scene = note.scene()
        except RuntimeError:
            continue
        if attached_scene is scene_obj:
            notes.append(note)
    return notes
