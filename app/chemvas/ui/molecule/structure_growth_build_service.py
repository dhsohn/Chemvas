from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from chemvas.ui.molecule.structure_growth_geometry import (
    BondPlacementContext,
    mirrored_local_points,
    other_atom_id_from_bond_result,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from PyQt6.QtCore import QPointF

    from chemvas.domain.points import PointLike
    from chemvas.ui.molecule.structure_geometry_logic import Point

RingPoints = tuple[list["QPointF"], list[tuple[int, float, float]]]


@dataclass(frozen=True, kw_only=True)
class StructureGrowthBuildActions:
    atom_point: Callable[[int], PointLike]
    sprout_bond_endpoint: Callable[..., QPointF | None]
    add_bond_between_points: Callable[
        [PointLike, PointLike, str, int], tuple[int, int] | None
    ]
    add_benzene_ring: Callable[..., object | None]
    has_atom: Callable[[int], bool]
    default_bond_endpoint: Callable[[PointLike, int | None], PointLike]
    add_atom_label: Callable[..., None]
    regular_ring_points_for_atom: Callable[[int, int], RingPoints | None]
    regular_ring_points_for_bond: Callable[[int, int, QPointF], RingPoints | None]
    cyclohexane_chair_points: Callable[[QPointF], list[QPointF]]
    template_points_for_bond: Callable[[list[QPointF], int, QPointF], RingPoints | None]
    add_ring_from_points: Callable[..., list[int]]
    bond_placement_context: Callable[[int], BondPlacementContext | None]
    run_recorded_additions_action: Callable[[Callable[[], bool]], bool]
    add_atom: Callable[[str, float, float], int] | None = None
    add_bond: Callable[..., int] | None = None
    add_bond_graphics: Callable[[int], None] | None = None
    # Group connection preflight for shortcuts that may join molecules.
    growth_allowed: Callable[..., bool] | None = None
    dimethyl_endpoints: (
        Callable[[int, PointLike], tuple[Point, Point | None] | None] | None
    ) = None


class StructureGrowthBuildService:
    def __init__(
        self, actions: StructureGrowthBuildActions, *, point_factory=None
    ) -> None:
        self.actions = actions
        if point_factory is None:
            from PyQt6.QtCore import QPointF

            point_factory = QPointF
        self.point_factory = point_factory

    def sprout_bond_from_atom(
        self,
        atom_id: int,
        *,
        style: str,
        order: int,
        cyclic: bool = False,
    ) -> tuple[int, int] | None:
        start = self.actions.atom_point(atom_id)
        end = self.actions.sprout_bond_endpoint(atom_id, cyclic=cyclic, order=order)
        if end is None:
            return None
        return self.actions.add_bond_between_points(start, end, style, order)

    def sprout_benzene_from_atom(self, atom_id: int) -> object | None:
        return self.actions.add_benzene_ring(
            self.actions.atom_point(atom_id), attach_atom_id=atom_id
        )

    def _allowed(
        self, *, atom_id: int | None = None, bond_id: int | None = None
    ) -> bool:
        allowed = self.actions.growth_allowed
        return allowed is None or allowed(atom_id=atom_id, bond_id=bond_id)

    def sprout_acetyl_from_atom(self, atom_id: int) -> None:
        if not self._allowed(atom_id=atom_id):
            return
        start = self.actions.atom_point(atom_id)
        carbon_end = self.actions.sprout_bond_endpoint(atom_id, cyclic=False)
        if carbon_end is None:
            return
        if (
            self.actions.add_atom is None
            or self.actions.add_bond is None
            or self.actions.add_bond_graphics is None
        ):
            self._sprout_acetyl_with_bond_builder(atom_id, start, carbon_end)
            return

        def _build() -> bool:
            if self.actions.add_atom is None:
                raise RuntimeError("acetyl build lost the add_atom port")
            if self.actions.add_bond is None:
                raise RuntimeError("acetyl build lost the add_bond port")
            if self.actions.add_bond_graphics is None:
                raise RuntimeError("acetyl build lost the add_bond_graphics port")
            carbon_id = self.actions.add_atom("C", carbon_end.x(), carbon_end.y())
            anchor_bond_id = self.actions.add_bond(
                atom_id, carbon_id, 1, style="single"
            )
            self.actions.add_bond_graphics(anchor_bond_id)
            carbon_point = self.actions.atom_point(carbon_id)

            oxygen_end = self.actions.default_bond_endpoint(carbon_point, carbon_id)
            if oxygen_end is None:
                return False
            oxygen_id = self.actions.add_atom("O", oxygen_end.x(), oxygen_end.y())
            oxygen_bond_id = self.actions.add_bond(
                carbon_id, oxygen_id, 2, style="double"
            )
            self.actions.add_bond_graphics(oxygen_bond_id)
            self.actions.add_atom_label(oxygen_id, "O", record=False, show_carbon=True)

            methyl_end = self.actions.default_bond_endpoint(carbon_point, carbon_id)
            if methyl_end is None:
                return False
            methyl_id = self.actions.add_atom("C", methyl_end.x(), methyl_end.y())
            methyl_bond_id = self.actions.add_bond(
                carbon_id, methyl_id, 1, style="single"
            )
            self.actions.add_bond_graphics(methyl_bond_id)
            return True

        self.actions.run_recorded_additions_action(_build)

    def _sprout_acetyl_with_bond_builder(
        self, atom_id: int, start: PointLike, carbon_end: PointLike
    ) -> None:
        result = self.actions.add_bond_between_points(start, carbon_end, "single", 1)
        carbon_id = other_atom_id_from_bond_result(atom_id, result)
        if carbon_id is None or not self.actions.has_atom(carbon_id):
            return
        carbon_point = self.actions.atom_point(carbon_id)
        oxygen_end = self.actions.default_bond_endpoint(carbon_point, carbon_id)
        result = self.actions.add_bond_between_points(
            carbon_point, oxygen_end, "double", 2
        )
        oxygen_id = other_atom_id_from_bond_result(carbon_id, result)
        if oxygen_id is not None and self.actions.has_atom(oxygen_id):
            self.actions.add_atom_label(oxygen_id, "O", show_carbon=True)
        methyl_end = self.actions.default_bond_endpoint(carbon_point, carbon_id)
        self.actions.add_bond_between_points(carbon_point, methyl_end, "single", 1)

    def sprout_dimethyl_from_atom(self, atom_id: int) -> None:
        if not self._allowed(atom_id=atom_id):
            return
        start = self.actions.atom_point(atom_id)
        first_end = self.actions.sprout_bond_endpoint(atom_id, cyclic=False)
        if first_end is None:
            return
        if (
            self.actions.add_atom is None
            or self.actions.add_bond is None
            or self.actions.add_bond_graphics is None
        ):
            self._sprout_dimethyl_with_bond_builder(atom_id, start, first_end)
            return

        second_point = None
        if self.actions.dimethyl_endpoints is not None:
            pair = self.actions.dimethyl_endpoints(atom_id, first_end)
            if pair is None:
                return
            first_point, second_point = pair
            first_end = self.point_factory(*first_point)

        def _build() -> bool:
            if self.actions.add_atom is None:
                raise RuntimeError("dimethyl build lost the add_atom port")
            if self.actions.add_bond is None:
                raise RuntimeError("dimethyl build lost the add_bond port")
            if self.actions.add_bond_graphics is None:
                raise RuntimeError("dimethyl build lost the add_bond_graphics port")
            first_id = self.actions.add_atom("C", first_end.x(), first_end.y())
            first_bond_id = self.actions.add_bond(atom_id, first_id, 1, style="single")
            self.actions.add_bond_graphics(first_bond_id)
            second_end = (
                self.point_factory(*second_point)
                if second_point is not None
                else self.actions.sprout_bond_endpoint(atom_id, cyclic=False)
            )
            if second_end is None:
                return True
            second_id = self.actions.add_atom("C", second_end.x(), second_end.y())
            second_bond_id = self.actions.add_bond(
                atom_id, second_id, 1, style="single"
            )
            self.actions.add_bond_graphics(second_bond_id)
            return True

        self.actions.run_recorded_additions_action(_build)

    def _sprout_dimethyl_with_bond_builder(
        self, atom_id: int, start: PointLike, first_end: PointLike
    ) -> None:
        self.actions.add_bond_between_points(start, first_end, "single", 1)
        second_end = self.actions.sprout_bond_endpoint(atom_id, cyclic=False)
        if second_end is None:
            return
        self.actions.add_bond_between_points(start, second_end, "single", 1)

    def sprout_regular_ring_from_atom(self, atom_id: int, n: int) -> None:
        if not self._allowed(atom_id=atom_id):
            return

        def _build() -> bool:
            result = self.actions.regular_ring_points_for_atom(n, atom_id)
            if result is None:
                return False
            points, merge = result
            self.actions.add_ring_from_points(points, merge=merge)
            return True

        self.actions.run_recorded_additions_action(_build)

    def fuse_regular_ring_to_bond(self, bond_id: int, n: int) -> None:
        if not self._allowed(bond_id=bond_id):
            return

        def _build() -> bool:
            placement = self.actions.bond_placement_context(bond_id)
            if placement is None:
                return False
            result = self.actions.regular_ring_points_for_bond(
                n, bond_id, placement.midpoint
            )
            if result is None:
                return False
            points, merge = result
            self.actions.add_ring_from_points(points, merge=merge)
            return True

        self.actions.run_recorded_additions_action(_build)

    def fuse_chair_to_bond(self, bond_id: int, mirrored: bool = False) -> None:
        if not self._allowed(bond_id=bond_id):
            return

        def _build() -> bool:
            local_center = self.point_factory(0.0, 0.0)
            points_local = mirrored_local_points(
                self.actions.cyclohexane_chair_points(local_center),
                mirrored,
                point_factory=self.point_factory,
            )
            placement = self.actions.bond_placement_context(bond_id)
            if placement is None:
                return False
            result = self.actions.template_points_for_bond(
                points_local, bond_id, placement.midpoint
            )
            if result is None:
                return False
            points, merge = result
            self.actions.add_ring_from_points(points, merge=merge)
            return True

        self.actions.run_recorded_additions_action(_build)

    def fuse_benzene_to_bond(self, bond_id: int) -> object | None:
        placement = self.actions.bond_placement_context(bond_id)
        if placement is None:
            return None
        return self.actions.add_benzene_ring(placement.midpoint, attach_bond_id=bond_id)


__all__ = ["StructureGrowthBuildActions", "StructureGrowthBuildService"]
