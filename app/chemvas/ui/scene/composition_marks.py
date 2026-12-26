"""Space charge and radical marks on freshly composed structures."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from chemvas.domain.isotopes import parse_isotope_label

if TYPE_CHECKING:
    from chemvas.ui.scene.scene_render_context import SceneRenderContext


def mark_candidates(state: dict[str, Any]) -> list[tuple[int, bool]]:
    """Return each candidate index and whether it is its atom's only mark."""
    atoms = state["model"]["atoms"]
    marks = state["marks"]
    counts = Counter(mark["atom_id"] for mark in marks)
    candidates = []
    for index, mark in enumerate(marks):
        atom_id = mark["atom_id"]
        only_mark = counts[atom_id] == 1
        if len(atoms[atom_id]["element"]) > 1 or (
            mark["kind"] == "minus" and only_mark
        ):
            candidates.append((index, only_mark))
    return candidates


def space_marks(
    state: dict[str, Any],
    context: SceneRenderContext,
    candidates: list[tuple[int, bool]],
) -> None:
    """Move candidate marks clear of labels in document and scene order."""
    if not candidates:
        return

    from chemvas.ui.scene.scene_geometry import (
        mark_clearance_shift,
        mark_is_clear_at,
        superscript_shift,
    )

    atoms = state["model"]["atoms"]
    marks = state["marks"]
    labels = context.state.atom_graphics_state.atom_items
    items = context.state.scene_items("mark_items")
    for index, only_mark in candidates:
        mark = marks[index]
        atom_id = mark["atom_id"]
        atom = atoms[atom_id]
        label = labels.get(atom_id)
        if label is None:
            continue
        item = items[index]
        ink = label.export_scene_bounding_rect()
        symbol = item.export_scene_bounding_rect()
        if ink.isEmpty() or symbol.isEmpty():
            continue

        dx, dy = mark["dx"], mark["dy"]
        single_letter = len(atom["element"]) == 1
        above_mass = (
            dy < 0
            and only_mark
            and mark["kind"] in {"plus", "minus"}
            and parse_isotope_label(atom["element"]) is not None
        )
        gap = 2.5 if above_mass else 1.0
        box = ink.adjusted(-gap, -gap, gap, gap)
        if (
            not single_letter
            and not (above_mass and dx == 0)
            and not box.intersects(symbol)
        ):
            continue

        shifts = []
        if above_mass:
            # Prefer a flank of the base letter to stacking signs on digits.
            vertical = atom["y"] - symbol.center().y()
            shifts.extend(
                [
                    (ink.right() + 1.5 - symbol.left(), vertical),
                    (ink.left() - 1.5 - symbol.right(), vertical),
                ]
            )
        elif single_letter and dx != 0 and dy < 0:
            shifts.append(superscript_shift(box, ink, symbol, dx))
        radial = mark_clearance_shift(box, symbol, dx, dy)
        shifts.append(radial)
        if above_mass:
            # When both flanks and the original ray are occupied, try
            # the other open axis before falling back to owner clearance.
            shifts.append(
                (atom["x"] - symbol.center().x(), box.bottom() - symbol.top())
            )
        elif single_letter:
            # Another sign or bond may hold that place: try the other corners.
            for side in (-dx or -1.0, dx or 1.0):
                flank, top = superscript_shift(box, ink, symbol, side)
                shifts.extend([(flank, top), (flank, top + ink.height())])
        for sx, sy in shifts:
            if (single_letter or above_mass) and not mark_is_clear_at(
                item, label, (sx, sy)
            ):
                continue
            break
        else:
            if not above_mass or not ink.intersects(symbol):
                continue
            sx, sy = radial
        mark.update(
            dx=dx + sx,
            dy=dy + sy,
            x=atom["x"] + (dx + sx),
            y=atom["y"] + (dy + sy),
        )
        # Keep subsequent scene collision queries current.
        item.moveBy(sx, sy)
