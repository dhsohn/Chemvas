from __future__ import annotations

import math
from itertools import pairwise
from typing import TYPE_CHECKING

from chemvas.features.rendering import (
    BOLD_BOND_STYLES,
    DOTTED_DOUBLE_STYLE_DEFAULT,
    DOTTED_DOUBLE_STYLE_OUTER,
    DOUBLE_STYLE_CENTER,
    DOUBLE_STYLE_OUTER,
    incompatible_bond_style_reason,
    style_for_existing_bond_overlay,
)
from chemvas.ui.canvas.canvas_window_access import notify_error_for
from chemvas.ui.molecule.native_edit_guard import require_savable_native_edit
from chemvas.ui.molecule.structure_geometry_access import bond_endpoint_tolerance

if TYPE_CHECKING:
    from collections.abc import Sequence

    from chemvas.domain.points import PointLike
    from chemvas.ui.molecule.structure_build_committer import StructureBuildCommitter


class StructureBondBuildService:
    def __init__(
        self,
        canvas,
        committer: StructureBuildCommitter,
        *,
        hit_testing_service,
        move_controller,
        graph_service,
        connection_allowed=None,
    ) -> None:
        self.canvas = canvas
        self.committer = committer
        self.hit_testing_service = hit_testing_service
        self.move_controller = move_controller
        self.graph_service = graph_service
        self.connection_allowed = connection_allowed

    def _accept_bond_style(self, style: str, order: int) -> bool:
        reason = incompatible_bond_style_reason(style, order)
        if reason is None:
            return True
        notify_error_for(self.canvas, f"Cannot apply this bond: {reason}.")
        return False

    def add_bond_between_points(
        self,
        start: PointLike,
        end: PointLike,
        style: str,
        order: int,
        *,
        record: bool = True,
    ) -> tuple[int, int] | None:
        """Build through the same rules; an unrecorded caller owns its transaction."""
        snap_tol = bond_endpoint_tolerance(self.canvas)
        if (
            start == end
            or math.hypot(start.x() - end.x(), start.y() - end.y()) <= snap_tol
        ):
            return None
        start_id = self.hit_testing_service.find_atom_near(
            start.x(), start.y(), snap_tol
        )
        end_id = self.hit_testing_service.find_atom_near(end.x(), end.y(), snap_tol)
        if start_id is not None and start_id == end_id:
            return None
        existing_bond_id = None
        if start_id is not None and end_id is not None:
            # bond_id_between only ever returns ids whose bond slot is live
            # (tombstones fail its atom-match check), so no stale-id guard is
            # needed here; a missing bond simply means "draw a new one".
            existing_bond_id = self.graph_service.bond_id_between(start_id, end_id)
        existing_bond = self.canvas.model.bond_for_id(existing_bond_id)
        if (
            existing_bond is not None
            and existing_bond.style == "double_either"
            and style
            in {
                *BOLD_BOND_STYLES,
                DOTTED_DOUBLE_STYLE_DEFAULT,
                DOTTED_DOUBLE_STYLE_OUTER,
                "dotted",
                DOUBLE_STYLE_CENTER,
                DOUBLE_STYLE_OUTER,
            }
        ):
            notify_error_for(
                self.canvas,
                "This appearance change would erase unknown double-bond stereo. "
                "Choose Double (2) first to clear it explicitly.",
            )
            return None
        if existing_bond_id is None and not self._accept_bond_style(style, order):
            return None
        anchors = {atom_id for atom_id in (start_id, end_id) if atom_id is not None}
        if existing_bond_id is None and anchors:
            if self.connection_allowed is None:
                from chemvas.ui.scene.scene_group_operations import (
                    group_connection_allowed_for,
                )

                allowed = group_connection_allowed_for(self.canvas, anchors)
            else:
                allowed = self.connection_allowed(anchors)
            if not allowed:
                return None

        def build(snapshot):
            a = start_id
            b = end_id
            if a is None:
                a = self.committer.add_atom("C", start.x(), start.y())
            if b is None:
                b = self.committer.add_atom("C", end.x(), end.y())
            bond_id = existing_bond_id
            if bond_id is None:
                bond_id = self.graph_service.bond_id_between(a, b)
            if bond_id is not None:
                return self._update_existing_bond(
                    bond_id, style, order, a, b, record=record
                )
            return self._add_new_bond(snapshot, a, b, style, order)

        if not record:
            return build(None)
        return self.committer.run_recorded_change(build, subject="connection")

    def add_bond_chain(
        self, points: Sequence[PointLike], style: str, order: int
    ) -> list[int] | None:
        """Build a connected run of new bonds through ``points`` as one edit.

        Points landing on existing atoms reuse them. A chain that would retrace
        an existing bond or meet one atom twice is refused whole, so the edit
        only ever adds atoms and bonds and undoes as a single step.
        """
        if len(points) < 2 or not self._accept_bond_style(style, order):
            return None
        snap_tol = bond_endpoint_tolerance(self.canvas)
        if any(
            math.hypot(a.x() - b.x(), a.y() - b.y()) <= snap_tol
            for a, b in pairwise(points)
        ):
            return None
        found = [
            self.hit_testing_service.find_atom_near(point.x(), point.y(), snap_tol)
            for point in points
        ]
        anchors = [atom_id for atom_id in found if atom_id is not None]
        retraces = any(
            a is not None
            and b is not None
            and self.graph_service.bond_id_between(a, b) is not None
            for a, b in pairwise(found)
        )
        if retraces or len(set(anchors)) != len(anchors):
            notify_error_for(
                self.canvas,
                "Cannot draw this chain: it would retrace an existing bond "
                "or meet the same atom twice.",
            )
            return None
        if anchors and not self._connection_allowed(set(anchors)):
            return None

        def build(snapshot):
            atom_ids: list[int] = []
            for point, atom_id in zip(points, found, strict=True):
                if atom_id is None:
                    atom_id = self.committer.add_atom("C", point.x(), point.y())
                atom_ids.append(atom_id)
            for a, b in pairwise(atom_ids):
                if self._add_new_bond(None, a, b, style, order) is None:
                    return None
            self.committer.record_additions(snapshot)
            return atom_ids

        return self.committer.run_recorded_change(build, subject="connection")

    def _connection_allowed(self, anchors: set[int]) -> bool:
        if self.connection_allowed is not None:
            return bool(self.connection_allowed(anchors))
        from chemvas.ui.scene.scene_group_operations import (
            group_connection_allowed_for,
        )

        return bool(group_connection_allowed_for(self.canvas, anchors))

    def _update_existing_bond(
        self,
        bond_id: int,
        style: str,
        order: int,
        start_id: int,
        end_id: int,
        *,
        record: bool = True,
    ) -> tuple[int, int] | None:
        bond = self.canvas.model.bond_for_id(bond_id)
        if bond is None:
            return None
        if record:
            from chemvas.ui.annotations.state import bond_state_dict

            before_state = bond_state_dict(bond)
        next_style, next_order = style_for_existing_bond_overlay(
            bond.style,
            bond.order,
            style,
            order,
        )
        if next_style == "double" and style == "double":
            next_style = self.canvas.runtime_state.bond_graphics_state.explicit_style(
                bond.a, bond.b, next_style
            )
        if not self._accept_bond_style(next_style, next_order):
            return None
        bond.style = next_style
        bond.order = next_order
        self.move_controller.redraw_bond(bond_id)
        self.move_controller.redraw_connected_bonds(bond.a, skip_bond_id=bond_id)
        self.move_controller.redraw_connected_bonds(bond.b, skip_bond_id=bond_id)
        if record:
            require_savable_native_edit(self.canvas)
            after_state = bond_state_dict(bond)
            self.canvas.services.canvas_history_recording_service.record_bond_update(
                bond_id,
                before_state,
                after_state,
            )
        return start_id, end_id

    def _add_new_bond(
        self,
        snapshot,
        start_id: int,
        end_id: int,
        style: str,
        order: int,
    ) -> tuple[int, int] | None:
        bond_id = self.committer.add_bond(start_id, end_id, order)
        bond = self.canvas.model.bond_for_id(bond_id)
        if bond is None:
            return None
        bond.style = style
        self.committer.add_bond_graphics(bond_id)
        self.move_controller.redraw_connected_bonds(start_id, skip_bond_id=bond_id)
        self.move_controller.redraw_connected_bonds(end_id, skip_bond_id=bond_id)
        if snapshot is not None:
            self.committer.record_additions(snapshot)
        return start_id, end_id


__all__ = ["StructureBondBuildService"]
