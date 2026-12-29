from __future__ import annotations

import math
from functools import cached_property
from itertools import cycle, islice
from typing import TYPE_CHECKING

from chemvas.domain.document.marks import normalized_atom_annotation
from chemvas.features.graph import adjacency_for_bonds, find_rings

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from chemvas.domain.document import Atom, MoleculeModel

Point2D = tuple[float, float]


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


def _inside_ring(x: float, y: float, ring: list[Atom]) -> bool:
    inside = False
    one = ring[-1]
    for two in ring:
        if (one.y > y) != (two.y > y) and x < one.x + (y - one.y) * (two.x - one.x) / (
            two.y - one.y
        ):
            inside = not inside
        one = two
    return inside


def _directions_into_rings(
    model: MoleculeModel, atom_id: int, rings: list[list[int]]
) -> set[Point2D]:
    """Test a short step in each direction against the incident ring outlines."""
    atom = model.atoms[atom_id]
    inside = set()
    for ids in rings:
        ring = [model.atoms[corner] for corner in ids]
        # Another corner may lie on the atom itself.
        distances = (math.hypot(c.x - atom.x, c.y - atom.y) for c in ring)
        near = min((d for d in distances if d > 1e-9), default=0.0)
        for dx, dy in _DIRECTIONS:
            x = atom.x + dx * near * 0.01
            y = atom.y + dy * near * 0.01
            if _inside_ring(x, y, ring):
                inside.add((dx, dy))
    return inside


_ROOT_TWO = math.sqrt(2.0)
_DIRECTIONS = (
    (1.0, -1.0),
    (-1.0, -1.0),
    (1.0, 1.0),
    (-1.0, 1.0),
    (0.0, -_ROOT_TWO),
    (0.0, _ROOT_TWO),
    (_ROOT_TWO, 0.0),
    (-_ROOT_TWO, 0.0),
)


class AnnotationMarkPlacement:
    """Share neighbors and rings within one placement pass over an unchanged model."""

    def __init__(self, model: MoleculeModel) -> None:
        self._model = model

    @cached_property
    def _neighbors(self) -> dict[int, set[int]]:
        return adjacency_for_bonds(self._model.bonds)

    @cached_property
    def _rings_by_atom(self) -> dict[int, list[list[int]]]:
        rings: dict[int, list[list[int]]] = {}
        for ring in find_rings(self._model.bonds):
            for corner in ring:
                rings.setdefault(corner, []).append(ring)
        return rings

    def marks_for_atom(
        self, atom_id: int, annotation: Mapping[str, int]
    ) -> Iterator[tuple[str, Point2D]]:
        directions = cycle(self._directions(atom_id))
        for kind in annotation_mark_kinds(annotation):
            yield kind, next(directions)

    def _directions(self, atom_id: int) -> Iterator[Point2D]:
        model = self._model
        candidates = list(_DIRECTIONS)
        atom = model.atoms[atom_id]
        occupied = []
        neighbors = self._neighbors.get(atom_id, ())
        for neighbor_id in neighbors:
            neighbor = model.atoms.get(neighbor_id)
            if neighbor is None:
                continue
            dx, dy = neighbor.x - atom.x, neighbor.y - atom.y
            length = math.hypot(dx, dy)
            if length > 0.0:
                occupied.append((dx / length, dy / length))
        # Ring membership requires two distinct neighbors, even if positions overlap.
        inside = (
            _directions_into_rings(model, atom_id, self._rings_by_atom.get(atom_id, []))
            if occupied and len(neighbors) >= 2
            else set()
        )

        def clearance(direction: Point2D) -> float:
            # Maximizing angular separation is equivalent to minimizing the
            # largest dot product. Round only the comparison for stable ties.
            return round(
                min(
                    (
                        1.0 - (direction[0] * x + direction[1] * y) / _ROOT_TWO
                        for x, y in occupied
                    ),
                    default=2.0,
                ),
                12,
            )

        selected = candidates[0]
        while candidates:
            outside = [item for item in candidates if item not in inside]
            best_room: float | None = None
            for direction in outside or candidates:
                room = clearance(direction)
                threshold = (
                    _SUPERSCRIPT_ROOM if direction == (1.0, -1.0) else _OPEN_ROOM
                )
                if outside and room >= threshold:
                    selected = direction
                    break
                if best_room is None or room > best_room:
                    selected = direction
                    best_room = room
            candidates.remove(selected)
            occupied.append((selected[0] / _ROOT_TWO, selected[1] / _ROOT_TWO))
            yield selected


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
    directions = AnnotationMarkPlacement(model)._directions(atom_id)
    return next(islice(directions, index % len(_DIRECTIONS), None))


__all__ = [
    "AnnotationMarkPlacement",
    "annotation_mark_direction",
    "annotation_mark_kinds",
    "normalized_atom_annotation",
]
