from __future__ import annotations

import math
from typing import TYPE_CHECKING

from chemvas.features.graph import find_rings

if TYPE_CHECKING:
    from collections.abc import Mapping

    from chemvas.domain.document import Atom, MoleculeModel

Point2D = tuple[float, float]


def normalized_atom_annotation(annotation: Mapping[str, int]) -> dict[str, int]:
    values: dict[str, int] = {}
    formal_charge = annotation.get("formal_charge", 0)
    if type(formal_charge) is int and formal_charge:
        values["formal_charge"] = formal_charge
    radical_electrons = annotation.get("radical_electrons", 0)
    if type(radical_electrons) is int and radical_electrons > 0:
        values["radical_electrons"] = radical_electrons
    return values


def annotation_mark_kinds(annotation: Mapping[str, int]) -> tuple[str, ...]:
    kinds: list[str] = []
    formal_charge = int(annotation.get("formal_charge", 0))
    radical_electrons = int(annotation.get("radical_electrons", 0))
    if formal_charge > 0:
        kinds.extend("plus" for _ in range(formal_charge))
    elif formal_charge < 0:
        kinds.extend("minus" for _ in range(abs(formal_charge)))
    if radical_electrons > 0:
        kinds.extend("radical" for _ in range(radical_electrons))
    return tuple(kinds)


# One minus the cosine of 45 and of 60 degrees, each just below it so that an
# exact angle passes.
_SUPERSCRIPT_ROOM = 0.2928
_OPEN_ROOM = 0.4999


def _points_into_ring(direction: Point2D, atom: Atom, rings: list[list[Atom]]) -> bool:
    """Whether a short step in this direction enters one of the ring outlines."""
    for ring in rings:
        distances = [
            math.hypot(corner.x - atom.x, corner.y - atom.y) for corner in ring
        ]
        # Another corner may lie on the atom itself.
        near = min((d for d in distances if d > 1e-9), default=0.0)
        x = atom.x + direction[0] * near * 0.01
        y = atom.y + direction[1] * near * 0.01
        inside = False
        for one, two in zip(ring, ring[1:] + ring[:1], strict=True):
            if (one.y > y) != (two.y > y) and x < one.x + (y - one.y) * (
                two.x - one.x
            ) / (two.y - one.y):
                inside = not inside
        if inside:
            return True
    return False


def annotation_mark_direction(
    index: int, *, model: MoleculeModel, atom_id: int
) -> Point2D:
    """Choose a new annotation's compass direction away from incident bonds.

    A charge is read as a superscript, so the upper right is used whenever no
    bond comes within 45 degrees of it. The other directions, corners first,
    need 60 degrees. Around a crowded atom the one with the most room is used.
    The inside of a ring holds its double bonds, so it is only a last resort.

    This is a deterministic initial-placement heuristic, not a layout repair:
    saved offsets and manually positioned marks are never passed through it.
    All directions retain the old diagonal's length so headless composition
    and label-aware desktop placement use the same angular choice.
    """
    root_two = math.sqrt(2.0)
    candidates = [
        (1.0, -1.0),
        (-1.0, -1.0),
        (1.0, 1.0),
        (-1.0, 1.0),
        (0.0, -root_two),
        (0.0, root_two),
        (root_two, 0.0),
        (-root_two, 0.0),
    ]
    atom = model.atoms[atom_id]
    occupied = []
    for bond in model.bonds:
        if bond is None or atom_id not in (bond.a, bond.b):
            continue
        neighbor = model.atoms.get(bond.b if bond.a == atom_id else bond.a)
        if neighbor is None:
            continue
        dx, dy = neighbor.x - atom.x, neighbor.y - atom.y
        length = math.hypot(dx, dy)
        if length > 0.0:
            occupied.append((dx / length, dy / length))
    rings = (
        [
            [model.atoms[corner] for corner in ring]
            for ring in find_rings(model.bonds)
            if atom_id in ring
        ]
        if occupied
        else []
    )
    inside = {
        direction
        for direction in candidates
        if _points_into_ring(direction, atom, rings)
    }

    def clearance(direction: Point2D) -> float:
        # Maximizing angular separation is equivalent to minimizing the
        # largest dot product. Round only the comparison for stable ties.
        return round(
            min(
                (
                    1.0 - (direction[0] * x + direction[1] * y) / root_two
                    for x, y in occupied
                ),
                default=2.0,
            ),
            12,
        )

    selected = candidates[0]
    for _ in range(index % len(candidates) + 1):
        outside = [item for item in candidates if item not in inside]
        selected = next(
            (
                direction
                for direction in outside
                if clearance(direction)
                >= (_SUPERSCRIPT_ROOM if direction == (1.0, -1.0) else _OPEN_ROOM)
            ),
            max(outside or candidates, key=clearance),
        )
        candidates.remove(selected)
        occupied.append((selected[0] / root_two, selected[1] / root_two))
    return selected


__all__ = [
    "annotation_mark_direction",
    "annotation_mark_kinds",
    "normalized_atom_annotation",
]
