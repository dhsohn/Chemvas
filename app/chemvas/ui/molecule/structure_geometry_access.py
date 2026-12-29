from __future__ import annotations

import math
from typing import TYPE_CHECKING, overload

from chemvas.features.graph import connected_atom_unit_vectors
from chemvas.ui.insert.ring_occupancy import (
    graph_ring_polygons_for_bond,
    ring_polygon_points_for_bond,
)
from chemvas.ui.molecule.structure_geometry_logic import (
    BOND_ENDPOINT_TOLERANCE_RATIO,
    compute_regular_ring_points_for_atom,
    compute_regular_ring_points_for_bond,
    compute_sprout_bond_endpoint,
    compute_template_points_for_bond,
    unoccupied_bond_angle,
)
from chemvas.ui.molecule.template_geometry import (
    bond_side_is_occupied,
    cyclohexane_boat_points,
    cyclohexane_chair_flipped_points,
    cyclohexane_chair_points,
    regular_ring_radius,
    ring_points,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from PyQt6.QtCore import QPointF

    from chemvas.domain.points import PointLike


def bond_endpoint_tolerance(canvas) -> float:
    """Hit radius after snapping, shared by drag feedback and the final edit."""
    return canvas.renderer.style.bond_length_px * BOND_ENDPOINT_TOLERANCE_RATIO


def qpoints_from_pairs(
    points: list[tuple[float, float]], *, point_factory=None
) -> list[QPointF]:
    if point_factory is None:
        from PyQt6.QtCore import QPointF

        point_factory = QPointF
    return [point_factory(x, y) for x, y in points]


def point_pairs(points: list[QPointF]) -> list[tuple[float, float]]:
    return [(point.x(), point.y()) for point in points]


def point_pair(point: QPointF | None) -> tuple[float, float] | None:
    if point is None:
        return None
    return point.x(), point.y()


def template_geometry_result(
    result: tuple[list[tuple[float, float]], list[tuple[int, float, float]]] | None,
    *,
    point_factory=None,
) -> tuple[list[QPointF], list[tuple[int, float, float]]] | None:
    if result is None:
        return None
    points, merge = result
    return qpoints_from_pairs(points, point_factory=point_factory), merge


def atom_point_for(canvas, atom_id: int) -> QPointF:
    from PyQt6.QtCore import QPointF

    atom = canvas.model.atoms[atom_id]
    return QPointF(atom.x, atom.y)


def connected_atom_unit_vectors_for(canvas, atom_id: int) -> list[tuple[float, float]]:
    return connected_atom_unit_vectors(canvas.model, atom_id)


def default_bond_angle_for_vectors(vectors: list[tuple[float, float]]) -> float:
    if len(vectors) >= 2:
        sx = sum(dx for dx, _ in vectors)
        sy = sum(dy for _, dy in vectors)
        if math.hypot(sx, sy) > 1e-6:
            angle = math.degrees(math.atan2(-sy, -sx))
        else:
            angle = math.degrees(math.atan2(vectors[0][1], vectors[0][0])) - 90.0
        return unoccupied_bond_angle(angle, vectors)
    if vectors:
        return math.degrees(math.atan2(vectors[0][1], vectors[0][0])) - 120.0
    return 0.0


@overload
def default_bond_endpoint_for(
    canvas, start: PointLike, start_atom_id: int | None
) -> QPointF: ...
@overload
def default_bond_endpoint_for[P: PointLike](
    canvas,
    start: PointLike,
    start_atom_id: int | None,
    *,
    point_factory: Callable[[float, float], P],
) -> P: ...
def default_bond_endpoint_for(
    canvas, start: PointLike, start_atom_id: int | None, *, point_factory=None
) -> PointLike:
    """The default new-bond end from ``start``, built by ``point_factory``."""
    if point_factory is None:
        from PyQt6.QtCore import QPointF

        point_factory = QPointF

    angle = 0.0
    if start_atom_id is not None:
        angle = default_bond_angle_for_vectors(
            connected_atom_unit_vectors_for(canvas, start_atom_id)
        )
    rad = math.radians(angle)
    bond_len = canvas.renderer.style.bond_length_px
    return point_factory(
        start.x() + math.cos(rad) * bond_len, start.y() + math.sin(rad) * bond_len
    )


def sprout_bond_endpoint_for(
    canvas, atom_id: int, *, cyclic: bool = False, order: int = 1, point_factory=None
) -> QPointF | None:
    if point_factory is None:
        from PyQt6.QtCore import QPointF

        point_factory = QPointF

    atom = canvas.model.atom_for_id(atom_id)
    default_endpoint = None
    if atom is not None and not cyclic:
        start = point_factory(atom.x, atom.y)
        endpoint = default_bond_endpoint_for(
            canvas, start, atom_id, point_factory=point_factory
        )
        default_endpoint = (endpoint.x(), endpoint.y())
    point = compute_sprout_bond_endpoint(
        atom_id,
        atoms=canvas.model.atoms,
        bonds=canvas.model.bonds,
        bond_length=canvas.renderer.style.bond_length_px,
        cyclic=cyclic,
        default_endpoint=default_endpoint,
        order=order,
    )
    if point is None:
        return None
    return point_factory(point[0], point[1])


def regular_ring_radius_for(canvas, n: int, bond_length: float | None = None) -> float:
    return regular_ring_radius(
        n,
        bond_length
        if bond_length is not None
        else canvas.renderer.style.bond_length_px,
    )


def ring_points_for(
    canvas,
    center: QPointF,
    n: int,
    radius: float | None = None,
    *,
    point_factory=None,
) -> list[QPointF]:
    points = ring_points(
        (center.x(), center.y()), n, radius or canvas.renderer.style.bond_length_px
    )
    return qpoints_from_pairs(points, point_factory=point_factory)


def cyclohexane_chair_points_for(
    canvas, center: QPointF, *, point_factory=None
) -> list[QPointF]:
    points = cyclohexane_chair_points(
        (center.x(), center.y()), canvas.renderer.style.bond_length_px
    )
    return qpoints_from_pairs(points, point_factory=point_factory)


def cyclohexane_chair_flipped_points_for(
    canvas, center: QPointF, *, point_factory=None
) -> list[QPointF]:
    points = cyclohexane_chair_flipped_points(
        (center.x(), center.y()), canvas.renderer.style.bond_length_px
    )
    return qpoints_from_pairs(points, point_factory=point_factory)


def cyclohexane_boat_points_for(
    canvas, center: QPointF, *, point_factory=None
) -> list[QPointF]:
    points = cyclohexane_boat_points(
        (center.x(), center.y()), canvas.renderer.style.bond_length_px
    )
    return qpoints_from_pairs(points, point_factory=point_factory)


def ring_polygon_points_for_bond_for(
    canvas, bond_id: int
) -> list[tuple[float, float]] | None:
    return ring_polygon_points_for_bond(
        bond_id,
        bonds=canvas.model.bonds,
        ring_items=canvas.runtime_state.ring_items(),
    )


def regular_ring_points_for_atom_for(
    canvas,
    n: int,
    atom_id: int,
    *,
    point_factory=None,
) -> tuple[list[QPointF], list[tuple[int, float, float]]] | None:
    result = compute_regular_ring_points_for_atom(
        n,
        atom_id,
        atoms=canvas.model.atoms,
        bonds=canvas.model.bonds,
        bond_length=canvas.renderer.style.bond_length_px,
    )
    return template_geometry_result(result, point_factory=point_factory)


def _compute_bond_template_geometry_for(
    canvas,
    geometry_fn,
    geometry_input,
    bond_id: int,
    *,
    center_hint: QPointF | None = None,
    point_factory=None,
) -> tuple[list[QPointF], list[tuple[int, float, float]]] | None:
    atoms = canvas.model.atoms
    bonds = canvas.model.bonds
    occupied = graph_ring_polygons_for_bond(bond_id, atoms=atoms, bonds=bonds)
    if not occupied:
        legacy_polygon = ring_polygon_points_for_bond_for(canvas, bond_id)
        if legacy_polygon is not None:
            occupied.append(legacy_polygon)
    result = geometry_fn(
        geometry_input,
        bond_id,
        atoms=atoms,
        bonds=bonds,
        center_hint=point_pair(center_hint),
        occupied_polygon=occupied[0] if occupied else None,
    )
    if result is not None and len(occupied) > 1:
        bond = bonds[bond_id]
        assert bond is not None
        start, end = atoms[bond.a], atoms[bond.b]
        bond_start, bond_end = (start.x, start.y), (end.x, end.y)
        points, _ = result
        center = (
            sum(x for x, _ in points) / len(points),
            sum(y for _, y in points) / len(points),
        )
        # A shared interior edge can have an occupied ring on both sides.
        # Never let choosing the first ring conceal an overlap with the other.
        if any(
            bond_side_is_occupied(center, bond_start, bond_end, polygon)
            for polygon in occupied
        ):
            return None
    return template_geometry_result(result, point_factory=point_factory)


def regular_ring_points_for_bond_for(
    canvas,
    n: int,
    bond_id: int,
    center_hint: QPointF | None = None,
    *,
    point_factory=None,
) -> tuple[list[QPointF], list[tuple[int, float, float]]] | None:
    return _compute_bond_template_geometry_for(
        canvas,
        compute_regular_ring_points_for_bond,
        n,
        bond_id,
        center_hint=center_hint,
        point_factory=point_factory,
    )


def template_points_for_bond_for(
    canvas,
    points_local: list[QPointF],
    bond_id: int,
    center_hint: QPointF | None = None,
    *,
    point_factory=None,
) -> tuple[list[QPointF], list[tuple[int, float, float]]] | None:
    return _compute_bond_template_geometry_for(
        canvas,
        compute_template_points_for_bond,
        point_pairs(points_local),
        bond_id,
        center_hint=center_hint,
        point_factory=point_factory,
    )


__all__ = [
    "atom_point_for",
    "connected_atom_unit_vectors_for",
    "cyclohexane_boat_points_for",
    "cyclohexane_chair_flipped_points_for",
    "cyclohexane_chair_points_for",
    "default_bond_angle_for_vectors",
    "default_bond_endpoint_for",
    "point_pair",
    "point_pairs",
    "qpoints_from_pairs",
    "regular_ring_points_for_atom_for",
    "regular_ring_points_for_bond_for",
    "regular_ring_radius_for",
    "ring_points_for",
    "ring_polygon_points_for_bond_for",
    "sprout_bond_endpoint_for",
    "template_geometry_result",
    "template_points_for_bond_for",
]
