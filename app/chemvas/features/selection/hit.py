from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from chemvas.domain.document import Atom, Bond

StructureKind = Literal["atom", "bond", "ring", "other"]
Point2D = tuple[float, float]

# Input tolerance only: neither document strokes nor export bounds grow.
ARROW_PICK_SCREEN_PX = 6.0


@dataclass(frozen=True)
class AtomHitCandidate:
    atom_id: int
    distance: float


@dataclass(frozen=True)
class BondHitCandidate:
    bond_id: int
    distance: float


@dataclass(frozen=True)
class StructureHit:
    kind: StructureKind
    id: int | None = None


@dataclass(frozen=True)
class SelectionRect:
    left: float
    top: float
    right: float
    bottom: float


@dataclass(frozen=True)
class SelectionSnapshot:
    selected_atom_ids: frozenset[int]
    selected_bond_ids: frozenset[int]
    selection_items: tuple[object, ...]


@dataclass(frozen=True, kw_only=True)
class SelectionHitRequest:
    point: Point2D
    outline_hit: bool
    rects: tuple[SelectionRect, ...]
    pad: float
    hit: StructureHit | None
    selected_atom_ids: frozenset[int]
    selected_bond_ids: frozenset[int]
    bond_atom_ids: tuple[int, int] | None = None
    ring_atom_ids: tuple[int, ...] = ()
    item_is_selected: bool = False


def selected_atom_ids_with_bond_endpoints(
    atom_ids: Iterable[int],
    bond_ids: Iterable[int],
    *,
    bonds: Sequence[Bond | None],
) -> set[int]:
    expanded = set(atom_ids)
    for bond_id in bond_ids:
        if not (0 <= bond_id < len(bonds)):
            continue
        bond = bonds[bond_id]
        if bond is None:
            continue
        expanded.add(bond.a)
        expanded.add(bond.b)
    return expanded


def build_selection_snapshot(
    *,
    selected_atom_ids: Iterable[int],
    selected_bond_ids: Iterable[int],
    selection_items: Sequence[object],
    selected_bond_atom_ids: Sequence[tuple[int, int]] = (),
) -> SelectionSnapshot:
    atom_ids = set(selected_atom_ids)
    for atom_a, atom_b in selected_bond_atom_ids:
        atom_ids.add(atom_a)
        atom_ids.add(atom_b)
    return SelectionSnapshot(
        selected_atom_ids=frozenset(atom_ids),
        selected_bond_ids=frozenset(selected_bond_ids),
        selection_items=tuple(selection_items),
    )


def choose_preferred_structure_hit(
    atom_hit: AtomHitCandidate | None,
    bond_hit: BondHitCandidate | None,
    *,
    atom_pick_radius: float,
    bond_pick_radius: float,
    atom_hard_pick_ratio: float = 0.45,
    bond_tie_factor: float = 1.15,
) -> StructureHit | None:
    atom_score = None
    bond_score = None

    if atom_hit is not None:
        atom_radius = max(atom_pick_radius, 1e-6)
        atom_score = atom_hit.distance / atom_radius
        if atom_hit.distance <= atom_radius * atom_hard_pick_ratio:
            return StructureHit(kind="atom", id=atom_hit.atom_id)

    if bond_hit is not None:
        bond_score = bond_hit.distance / max(bond_pick_radius, 1e-6)

    if (
        atom_hit is not None
        and bond_hit is not None
        and atom_score is not None
        and bond_score is not None
    ):
        if bond_score <= atom_score * bond_tie_factor:
            return StructureHit(kind="bond", id=bond_hit.bond_id)
        return StructureHit(kind="atom", id=atom_hit.atom_id)
    if bond_hit is not None:
        return StructureHit(kind="bond", id=bond_hit.bond_id)
    if atom_hit is not None:
        return StructureHit(kind="atom", id=atom_hit.atom_id)
    return None


def nearest_atom_id(
    atoms: Mapping[int, Atom],
    candidates: Iterable[int],
    *,
    x: float,
    y: float,
    max_dist: float,
) -> int | None:
    """The canvas pick rule; distance ties belong to the lowest atom ID."""
    nearest_id = None
    nearest_dist_sq = max_dist * max_dist
    for atom_id in candidates:
        atom = atoms.get(atom_id)
        if atom is None:
            continue
        dx = atom.x - x
        dy = atom.y - y
        dist_sq = dx * dx + dy * dy
        # Lowest atom id breaks exact-distance ties so the pick
        # does not depend on set iteration order.
        if dist_sq < nearest_dist_sq or (
            dist_sq == nearest_dist_sq and (nearest_id is None or atom_id < nearest_id)
        ):
            nearest_id = atom_id
            nearest_dist_sq = dist_sq
    return nearest_id


def nearest_ring_atom_id(
    atom_distances: Iterable[tuple[int, float]],
    *,
    max_distance: float,
) -> int | None:
    nearest_atom_id = None
    nearest_distance = max_distance
    for atom_id, distance in atom_distances:
        if distance <= nearest_distance:
            nearest_atom_id = atom_id
            nearest_distance = distance
    return nearest_atom_id


def structure_hit_is_selected(
    hit: StructureHit | None,
    *,
    selected_atom_ids: set[int],
    selected_bond_ids: set[int],
    bond_atom_ids: tuple[int, int] | None = None,
    ring_atom_ids: Sequence[int] | None = None,
    item_is_selected: bool = False,
) -> bool:
    if hit is None:
        return False
    if hit.kind == "atom":
        return hit.id in selected_atom_ids
    if hit.kind == "bond":
        if hit.id in selected_bond_ids:
            return True
        if bond_atom_ids is None:
            return False
        atom_a, atom_b = bond_atom_ids
        return atom_a in selected_atom_ids or atom_b in selected_atom_ids
    if hit.kind == "ring":
        if ring_atom_ids is None:
            return False
        return any(atom_id in selected_atom_ids for atom_id in ring_atom_ids)
    return item_is_selected


def padded_rect_contains_point(
    rect: SelectionRect,
    point: Point2D,
    *,
    pad: float,
) -> bool:
    x, y = point
    return (
        rect.left - pad <= x <= rect.right + pad
        and rect.top - pad <= y <= rect.bottom + pad
    )


def selection_hit_matches(request: SelectionHitRequest) -> bool:
    if request.outline_hit:
        return True
    if any(
        padded_rect_contains_point(rect, request.point, pad=request.pad)
        for rect in request.rects
    ):
        return True
    return structure_hit_is_selected(
        request.hit,
        selected_atom_ids=set(request.selected_atom_ids),
        selected_bond_ids=set(request.selected_bond_ids),
        bond_atom_ids=request.bond_atom_ids,
        ring_atom_ids=request.ring_atom_ids,
        item_is_selected=request.item_is_selected,
    )


def distance_point_to_segment(p: Any, a: Any, b: Any) -> float:
    return _segment_distance(p.x(), p.y(), a.x(), a.y(), b.x(), b.y())


def _segment_distance(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    abx, aby = bx - ax, by - ay
    apx, apy = px - ax, py - ay
    ab_len_sq = abx * abx + aby * aby
    if ab_len_sq == 0:
        return math.hypot(apx, apy)
    t = max(0.0, min(1.0, (apx * abx + apy * aby) / ab_len_sq))
    cx, cy = ax + abx * t, ay + aby * t
    return math.hypot(px - cx, py - cy)


def _pick_bounds(
    x: float, y: float, max_dist: float, cell_size: float
) -> tuple[int, int, int, int]:
    radius = math.ceil(max_dist / cell_size)
    ix, iy = math.floor(x / cell_size), math.floor(y / cell_size)
    return ix - radius, iy - radius, ix + radius, iy + radius


def _grid_candidates(grid: Any, bounds: tuple[int, int, int, int]) -> Iterable[int]:
    left, top, right, bottom = bounds
    return (
        item_id
        for cx in range(left, right + 1)
        for cy in range(top, bottom + 1)
        for item_id in grid.get((cx, cy), ())
    )


class BondPickCache:
    """Retain one local candidate list for a single spatial index generation."""

    def __init__(self, atom_cells: Mapping[int, tuple[int, int]]) -> None:
        self._atom_cells = atom_cells
        self._bounds: tuple[int, int, int, int] | None = None
        self._ids: tuple[int, ...] = ()

    def candidates(
        self,
        bonds: Sequence[Bond | None],
        x: float,
        y: float,
        max_dist: float,
        cell_size: float,
    ) -> Iterable[int]:
        bounds = _pick_bounds(x, y, max_dist, cell_size)
        if bounds != self._bounds:
            grid: dict[tuple[int, int], set[int]] = {}
            _fill_bond_grid(grid, bonds, self._atom_cells.get, bounds=bounds)
            # Match nearest_bond_id's first visit order, including ties.
            self._ids = tuple(dict.fromkeys(_grid_candidates(grid, bounds)))
            self._bounds = bounds
        return self._ids


def bond_pick_candidates(
    model: Any, x: float, y: float, max_dist: float, cell_size: float
) -> Iterable[int]:
    """Keep native grid traversal order, including equal-distance bond ties."""
    bounds = _pick_bounds(x, y, max_dist, cell_size)
    grid = build_bond_grid(model, cell_size, bounds=bounds)
    return _grid_candidates(grid, bounds)


def build_bond_grid(
    model: Any,
    cell_size: float,
    *,
    bounds: tuple[int, int, int, int] | None = None,
) -> dict[tuple[int, int], set[int]]:
    """Build bond cells for a single pick window or the whole model."""

    def atom_cell(atom_id: int) -> tuple[int, int] | None:
        atom = model.atom_for_id(atom_id)
        if atom is None:
            return None
        return math.floor(atom.x / cell_size), math.floor(atom.y / cell_size)

    grid: dict[tuple[int, int], set[int]] = {}
    _fill_bond_grid(grid, model.bonds, atom_cell, bounds=bounds)
    return grid


def build_cached_bond_grid(
    bonds: Sequence[Bond | None], atom_cells: Mapping[int, tuple[int, int]]
) -> dict[tuple[int, int], set[int]] | BondPickCache:
    """Reuse indexed atom cells, falling back to local picks for long diagonals."""
    # A standard bond spans at most four cells. Allow overhead for longer
    # bonds while keeping storage linear in the number of bond slots.
    grid: dict[tuple[int, int], set[int]] = {}
    if _fill_bond_grid(
        grid, bonds, atom_cells.get, entry_limit=max(4096, 8 * len(bonds))
    ):
        return grid
    return BondPickCache(atom_cells)


def _fill_bond_grid(
    grid: dict[tuple[int, int], set[int]],
    bonds: Sequence[Bond | None],
    atom_cell: Callable[[int], tuple[int, int] | None],
    *,
    bounds: tuple[int, int, int, int] | None = None,
    entry_limit: int | None = None,
) -> bool:
    """Return False before the next bond would exceed the cell entry budget."""
    for bond_id, bond in enumerate(bonds):
        if bond is None:
            continue
        a, b = atom_cell(bond.a), atom_cell(bond.b)
        if a is None or b is None:
            continue
        min_ix, max_ix = (a[0], b[0]) if a[0] <= b[0] else (b[0], a[0])
        min_iy, max_iy = (a[1], b[1]) if a[1] <= b[1] else (b[1], a[1])
        if bounds is not None:
            min_ix, min_iy = max(min_ix, bounds[0]), max(min_iy, bounds[1])
            max_ix, max_iy = min(max_ix, bounds[2]), min(max_iy, bounds[3])
            if min_ix > max_ix or min_iy > max_iy:
                continue
        if entry_limit is not None:
            entry_limit -= (max_ix - min_ix + 1) * (max_iy - min_iy + 1)
            if entry_limit < 0:
                return False
        for ix in range(min_ix, max_ix + 1):
            for iy in range(min_iy, max_iy + 1):
                grid.setdefault((ix, iy), set()).add(bond_id)
    return True


def grid_candidates(
    grid: Any, x: float, y: float, max_dist: float, cell_size: float
) -> Iterable[int]:
    """Visit nearby atom or bond IDs in native cell and bucket order."""
    return _grid_candidates(grid, _pick_bounds(x, y, max_dist, cell_size))


bond_grid_candidates = grid_candidates


def nearest_bond_id(
    model: Any,
    candidates: Iterable[int],
    pos: Any,
    max_dist: float,
    *,
    point_factory: Any = None,
) -> int | None:
    """Pick against model coordinates unless a point conversion is requested."""
    px, py = pos.x(), pos.y()
    nearest = None
    nearest_dist = max_dist
    seen: set[int] = set()
    for bond_id in candidates:
        if bond_id in seen:
            continue
        seen.add(bond_id)
        bond = model.bond_for_id(bond_id)
        if bond is None:
            continue
        a = model.atom_for_id(bond.a)
        b = model.atom_for_id(bond.b)
        if a is None or b is None:
            continue
        if point_factory is None:
            dist = _segment_distance(
                px, py, float(a.x), float(a.y), float(b.x), float(b.y)
            )
        else:
            start, end = point_factory(a.x, a.y), point_factory(b.x, b.y)
            dist = _segment_distance(px, py, start.x(), start.y(), end.x(), end.y())
        if dist <= nearest_dist:
            nearest = bond_id
            nearest_dist = dist
    return nearest


def independent_selection_items(
    selection_items: list[Any], atom_ids: set[int]
) -> list[Any]:
    items: list[Any] = []
    seen = set()
    for item in selection_items:
        if item is None or item in seen:
            continue
        seen.add(item)
        kind = item.data(0)
        if kind in {"atom", "bond", "ring"}:
            continue
        if kind == "mark":
            data = item.data(1) or {}
            atom_id = data.get("atom_id")
            if isinstance(atom_id, int) and atom_id in atom_ids:
                continue
        items.append(item)
    return items


def choose_mark_atom(
    candidates: Iterable[tuple[int, float, bool, float]],
    *,
    base_radius: float,
    tolerance: float,
) -> int | None:
    """Label hits precede nearby atoms inside their native mark-placement corridor."""
    eligible = [
        (not on_label, distance, atom_id)
        for atom_id, distance, on_label, offset_length in candidates
        if on_label or distance <= max(base_radius, offset_length + tolerance)
    ]
    return min(eligible)[2] if eligible else None


def mark_precedes_atom(
    point: Point2D, mark_center: Point2D, atom: Point2D | None
) -> bool:
    """A directly hit mark wins unless the hit atom is at least as close."""
    if atom is None:
        return True
    return math.hypot(
        mark_center[0] - point[0], mark_center[1] - point[1]
    ) < math.hypot(atom[0] - point[0], atom[1] - point[1])


__all__ = [
    "AtomHitCandidate",
    "BondHitCandidate",
    "BondPickCache",
    "SelectionHitRequest",
    "SelectionRect",
    "SelectionSnapshot",
    "StructureHit",
    "bond_grid_candidates",
    "bond_pick_candidates",
    "build_bond_grid",
    "build_cached_bond_grid",
    "build_selection_snapshot",
    "choose_mark_atom",
    "choose_preferred_structure_hit",
    "distance_point_to_segment",
    "grid_candidates",
    "independent_selection_items",
    "mark_precedes_atom",
    "nearest_bond_id",
    "nearest_ring_atom_id",
    "padded_rect_contains_point",
    "selected_atom_ids_with_bond_endpoints",
    "selection_hit_matches",
    "structure_hit_is_selected",
]
