from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainterPath
from PyQt6.QtWidgets import QGraphicsLineItem

from chemvas.features.selection import selection_frame_applies
from chemvas.ui.canvas.graphics_items import AtomLabelItem
from chemvas.ui.canvas.pick_radius_access import atom_pick_radius_for
from chemvas.ui.scene.mark_item_access import mark_selection_radius_for
from chemvas.ui.scene.mark_ownership import (
    DISTANT_MARK_COLOR,
    MARK_OWNER_GUIDANCE,
    mark_is_distant_for,
)
from chemvas.ui.scene.scene_group_operations import selected_group_rects_for
from chemvas.ui.scene.scene_item_access import (
    add_item_to_canvas_scene,
    remove_item_from_canvas_scene,
)
from chemvas.ui.selection.selection_center import bounding_box_center_for_atoms
from chemvas.ui.selection.selection_info_access import emit_selection_info_for
from chemvas.ui.selection.selection_outline_items import (
    selection_center_outline_items,
    selection_component_outline_item,
    selection_frame_outline_items,
    selection_group_outline_item,
    selection_object_outline_item,
    selection_outline_pen,
)
from chemvas.ui.selection.selection_outline_paths import (
    ARROW_OBJECT_KINDS,
    atom_outline_path,
    note_outline_rect,
    simplified_outline_path,
)
from chemvas.ui.selection.selection_outline_paths import (
    selection_line_stroke_path as build_selection_line_stroke_path,
)
from chemvas.ui.selection.selection_outline_paths import (
    selection_path_for_bond_item as build_selection_path_for_bond_item,
)
from chemvas.ui.selection.selection_outline_paths import (
    selection_path_for_object_item as build_selection_path_for_object_item,
)
from chemvas.ui.selection.selection_queries import (
    rotation_targets_for,
    scene_selected_items_for,
    selected_ids_for,
)
from chemvas.ui.selection.selection_state import (
    append_selection_outline_for,
    clear_selection_outlines_for,
)
from chemvas.ui.selection.selection_style_access import (
    IMAGE_SELECTION_PADDING,
    SELECTION_OBJECT_PADDING_RATIO,
    selection_bond_overlay_width_for,
    selection_bond_parts,
    selection_indicator_rect_for_atom_for,
    selection_structure_ids,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from chemvas.ui.canvas.canvas_view import CanvasView


OBJECT_OVERLAY_KINDS = {
    *ARROW_OBJECT_KINDS,
    "ts_bracket",
    "shape",
    "image",
    "mark",
    "orbital",
}
# The items that get a frame and its rotation knob by themselves. The other
# items only join a frame that atoms or one of these call for; once drawn, it
# encloses everything the knob turns.
ROTATABLE_OBJECT_KINDS = {*ARROW_OBJECT_KINDS, "orbital"}


class SelectionOutlineService:
    def __init__(
        self,
        canvas: CanvasView,
        *,
        graph_service,
        active_tool_name_provider: Callable[[], str | None] | None = None,
    ) -> None:
        self.canvas = canvas
        self.graph_service = graph_service
        self._active_tool_name = active_tool_name_provider or (lambda: None)

    def update_selection_outline(self) -> None:
        if bool(self.canvas.runtime_state.selection_state.suspend_outline):
            return
        items = scene_selected_items_for(self.canvas)
        # Notes carry their own selection state, so a notes-only group has no
        # scene-selected items yet still needs its dashed group box.
        group_rects = selected_group_rects_for(self.canvas)
        if not items and not group_rects:
            self.clear_selection_outlines()
            emit_selection_info_for(self.canvas)
            return
        items = [
            item
            for item in items
            if item.data(0)
            not in {"handle", "note_box", "note_select", "selection_outline"}
        ]
        if not items and not group_rects:
            return
        explicit_atom_ids, bond_ids = selected_ids_for(self.canvas)
        object_items = [item for item in items if item.data(0) in OBJECT_OVERLAY_KINDS]

        self.clear_selection_outlines()

        color = QColor(self.canvas.runtime_state.selection_state.color)
        graph = getattr(self.graph_service, "graph", None)
        atom_ids, overlay_bond_ids = selection_structure_ids(
            self.canvas.model,
            explicit_atom_ids,
            bond_ids,
            getattr(graph, "atom_bond_ids", {}),
        )
        components = self.graph_service.connected_components(atom_ids)
        # Components partition the selected atoms. Route each bond once while
        # preserving component order and the original per-component insertion order.
        bonds_by_component: list[set[int]] = [set() for _ in components]
        if overlay_bond_ids:
            component_index = {
                atom_id: index
                for index, component in enumerate(components)
                for atom_id in component
            }
            for bond_id in overlay_bond_ids:
                bond = self.canvas.model.bond_for_id(bond_id)
                if bond is None:
                    continue
                index = component_index.get(bond.a)
                if index is not None and bond.b in components[index]:
                    bonds_by_component[index].add(bond_id)
        for component, component_bond_ids in zip(
            components, bonds_by_component, strict=True
        ):
            self.add_selection_component_overlay(component, component_bond_ids, color)

        if self.selection_center_marker_enabled():
            center = self.selection_center_for_atoms(atom_ids)
            if center is not None:
                self.add_selection_center_marker(center)

        for item in object_items:
            self.add_selection_object_overlay(item, color)
            if item.data(0) == "mark" and self._active_tool_name() in {
                "select",
                "move",
            }:
                self.add_mark_owner_overlay(item)
        for group_rect in group_rects:
            self.add_selection_group_overlay(group_rect)
        rotatable_count = sum(
            item.data(0) in ROTATABLE_OBJECT_KINDS for item in object_items
        )
        if selection_frame_applies(len(atom_ids), rotatable_count):
            frame_rect = self.current_selection_frame_rect()
            if frame_rect is not None:
                self.add_selection_frame_overlay(frame_rect)
        emit_selection_info_for(self.canvas)

    def clear_selection_outlines(self) -> None:
        for outline in self.canvas.runtime_state.selection_state.outlines:
            remove_item_from_canvas_scene(self.canvas, outline)
        clear_selection_outlines_for(self.canvas)

    def shift_selection_outlines(self, dx: float, dy: float) -> None:
        if not self.canvas.runtime_state.selection_state.outlines:
            return
        has_owners = any(
            (item.data(2) or {}).get("kind") == "mark_owner"
            for item in self.canvas.runtime_state.selection_state.outlines
        )
        marks = {
            id(item): item
            for item in (scene_selected_items_for(self.canvas) if has_owners else ())
            if item.data(0) == "mark"
        }
        for outline in self.canvas.runtime_state.selection_state.outlines:
            data = outline.data(2) or {}
            if data.get("kind") == "mark_owner":
                mark = marks.get(data["mark_id"])
                if mark is not None:
                    self._update_mark_owner_overlay(outline, mark)
            else:
                outline.moveBy(dx, dy)

    def _update_mark_owner_overlay(self, outline, mark) -> None:
        atom_id = (mark.data(1) or {}).get("atom_id")
        if not isinstance(atom_id, int):
            return
        atom = self.canvas.model.atom_for_id(atom_id)
        if atom is None:
            return
        path = QPainterPath()
        path.addEllipse(selection_indicator_rect_for_atom_for(self.canvas, atom_id))
        path.moveTo(atom.x, atom.y)
        path.lineTo(
            self.canvas.services.scene_decoration_build_service.mark_center(mark)
        )
        outline.setPath(path)
        outline.setPos(0, 0)
        color = (
            QColor(DISTANT_MARK_COLOR)
            if mark_is_distant_for(self.canvas, mark)
            else self.canvas.runtime_state.selection_state.color
        )
        pen = selection_outline_pen(color)
        pen.setStyle(Qt.PenStyle.DashLine)
        outline.setPen(pen)

    def add_mark_owner_overlay(self, mark) -> None:
        atom_id = (mark.data(1) or {}).get("atom_id")
        atom = self.canvas.model.atom_for_id(atom_id)
        if atom is None:
            return
        outline = selection_object_outline_item(
            QPainterPath(), self.canvas.runtime_state.selection_state.color
        )
        outline.setData(
            2, {"kind": "mark_owner", "mark_id": id(mark), "atom_id": atom_id}
        )
        # Keep the tooltip invariant during a drag. Only path/pen/position,
        # already covered by the move savepoint, change frame by frame.
        outline.setToolTip(f"Owner: {atom.element} #{atom_id}. {MARK_OWNER_GUIDANCE}")
        self._update_mark_owner_overlay(outline, mark)
        add_item_to_canvas_scene(self.canvas, outline)
        append_selection_outline_for(self.canvas, outline)

    def selection_line_stroke_path(
        self,
        start: QPointF,
        end: QPointF,
        width: float,
    ) -> QPainterPath:
        return build_selection_line_stroke_path(start, end, width)

    def _selection_bond_overlay_width(self, pen) -> float:
        return selection_bond_overlay_width_for(self.canvas, pen)

    def selection_path_for_bond_item(
        self, item, width: float | None = None
    ) -> QPainterPath:
        return build_selection_path_for_bond_item(
            item,
            width=width,
            default_width_for_pen=self._selection_bond_overlay_width,
            line_stroke_path=self.selection_line_stroke_path,
        )

    def selection_path_for_bond(self, bond_id: int) -> QPainterPath:
        bond = self.canvas.model.bond_for_id(bond_id)
        if bond is None:
            return QPainterPath()
        items = self.canvas.runtime_state.bond_graphics_state.bond_items.get(
            bond_id, []
        )
        if not items:
            return QPainterPath()
        in_ring = (
            bond.order == 2
            and self.canvas.render_context.geometry.ring_center_for_bond(bond)
            is not None
        )
        parts: list[dict[str, Any]] = []
        for item in items:
            if isinstance(item, QGraphicsLineItem):
                line = item.line()
                start = item.mapToScene(line.p1())
                end = item.mapToScene(line.p2())
                line_part = {
                    "line": (start.x(), start.y(), end.x(), end.y()),
                    "width": self._selection_bond_overlay_width(item.pen()),
                }
                # Only the first ring stroke needs a visibility check. Other
                # lines are stroked after the selection band has been chosen.
                if in_ring and not parts:
                    line_part["empty"] = self.selection_path_for_bond_item(
                        item
                    ).isEmpty()
                parts.append(line_part)
            else:
                path = self.selection_path_for_bond_item(item)
                parts.append({"shape": path, "empty": path.isEmpty()})
        parts = selection_bond_parts(
            parts,
            bond=bond,
            atom_a=self.canvas.model.atom_for_id(bond.a),
            atom_b=self.canvas.model.atom_for_id(bond.b),
            trim_line=lambda *args: (
                self.canvas.render_context.geometry.trim_line_for_labels(*args)
            ),
            in_ring=in_ring,
        )
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        for part in parts:
            if "line" in part:
                x1, y1, x2, y2 = part["line"]
                path.addPath(
                    self.selection_line_stroke_path(
                        QPointF(x1, y1), QPointF(x2, y2), part["width"]
                    )
                )
            else:
                path.addPath(part["shape"])
        return path

    def selection_path_for_object_item(self, item) -> QPainterPath:
        kind = item.data(0)
        pad = self.canvas.renderer.style.bond_length_px * SELECTION_OBJECT_PADDING_RATIO
        mark_center = (
            self.canvas.services.scene_decoration_build_service.mark_center(item)
            if kind == "mark"
            else None
        )
        mark_radius = mark_selection_radius_for(self.canvas) if kind == "mark" else None
        return build_selection_path_for_object_item(
            item,
            kind=kind,
            pad=pad,
            mark_center=mark_center,
            mark_radius=mark_radius,
            atom_pick_radius=atom_pick_radius_for(self.canvas),
            default_width_for_pen=self._selection_bond_overlay_width,
            line_stroke_path=self.selection_line_stroke_path,
        )

    def add_selection_object_overlay(self, item, color: QColor) -> None:
        if item.data(0) == "image":
            path = QPainterPath()
            path.addRect(
                item.sceneBoundingRect().adjusted(
                    -IMAGE_SELECTION_PADDING,
                    -IMAGE_SELECTION_PADDING,
                    IMAGE_SELECTION_PADDING,
                    IMAGE_SELECTION_PADDING,
                )
            )
        else:
            path = self.selection_path_for_object_item(item)
        if path.isEmpty():
            return
        outline = selection_object_outline_item(path, color)
        outline.setData(2, {"kind": "object", "object_kind": item.data(0)})
        add_item_to_canvas_scene(self.canvas, outline)
        append_selection_outline_for(self.canvas, outline)

    def add_selection_group_overlay(self, rect) -> None:
        outline = selection_group_outline_item(
            rect, QColor(self.canvas.runtime_state.selection_state.color)
        )
        add_item_to_canvas_scene(self.canvas, outline)
        append_selection_outline_for(self.canvas, outline)

    def add_selection_frame_overlay(self, rect) -> None:
        for item in selection_frame_outline_items(
            rect, QColor(self.canvas.runtime_state.selection_state.color)
        ):
            add_item_to_canvas_scene(self.canvas, item)
            append_selection_outline_for(self.canvas, item)

    def current_selection_frame_rect(self) -> QRectF | None:
        atom_ids, bound_marks, items = rotation_targets_for(self.canvas)
        return self.selection_frame_rect(atom_ids, bound_marks + items)

    def selection_frame_rect(self, atom_ids: set[int], items: list):
        """The box the rotation frame draws: every atom mark and turning item."""
        rect = None
        atom_labels = self.canvas.runtime_state.atom_graphics_state.atom_items
        for atom_id in sorted(atom_ids):
            atom_rect = selection_indicator_rect_for_atom_for(self.canvas, atom_id)
            if atom_rect is None:
                continue
            label = atom_labels.get(atom_id)
            if isinstance(label, AtomLabelItem):
                # The frame encloses all the ink of a label, not the empty
                # margins of its text box, which would widen some sides only.
                atom_rect = atom_rect.united(label.export_scene_bounding_rect())
            rect = atom_rect if rect is None else rect.united(atom_rect)
        for item in items:
            if item.data(0) == "note":
                # Its hidden background box is still a child, at its last size.
                item_rect = item.mapRectToScene(note_outline_rect(item))
            else:
                # An arrow's labels are its children and turn with it, so the
                # frame (and the knob above it) clears them.
                item_rect = item.sceneBoundingRect().united(
                    item.mapRectToScene(item.childrenBoundingRect())
                )
            rect = item_rect if rect is None else rect.united(item_rect)
        if rect is None:
            return None
        pad = self.canvas.renderer.style.bond_length_px * SELECTION_OBJECT_PADDING_RATIO
        return rect.adjusted(-pad, -pad, pad, pad)

    def add_selection_component_overlay(
        self,
        atom_ids: set[int],
        bond_ids: set[int],
        color: QColor,
    ) -> None:
        # The outline follows the bonds. Only an atom that draws a label gets
        # its own rounded box, and an atom with no selected bond gets a ring,
        # so a selected chain reads as one band instead of a row of bubbles.
        atom_labels = self.canvas.runtime_state.atom_graphics_state.atom_items
        bonded_atom_ids: set[int] = set()
        for bond_id in bond_ids:
            bond = self.canvas.model.bond_for_id(bond_id)
            if bond is not None:
                bonded_atom_ids.add(bond.a)
                bonded_atom_ids.add(bond.b)
        component_path = QPainterPath()
        component_path.setFillRule(Qt.FillRule.WindingFill)
        for atom_id in atom_ids:
            if atom_id in bonded_atom_ids and atom_labels.get(atom_id) is None:
                continue
            rect = selection_indicator_rect_for_atom_for(self.canvas, atom_id)
            if rect is None:
                continue
            component_path.addPath(atom_outline_path(rect))
        for bond_id in bond_ids:
            bond_path = self.selection_path_for_bond(bond_id)
            if not bond_path.isEmpty():
                component_path.addPath(bond_path)
        if component_path.isEmpty():
            return
        # Qt flattens every cap before computing intersections. For very large
        # components, trade subpixel precision in this temporary overlay for a
        # smaller union. The scene geometry and exported paths are unchanged.
        if len(bond_ids) >= 500:
            component_path = simplified_outline_path(component_path, scale=2.0)
        else:
            component_path = simplified_outline_path(component_path)
        outline = selection_component_outline_item(
            component_path, color=color, atom_ids=atom_ids
        )
        add_item_to_canvas_scene(self.canvas, outline)
        append_selection_outline_for(self.canvas, outline)

    def selection_center_for_atoms(self, atom_ids: set[int]) -> QPointF | None:
        if len(atom_ids) < 2:
            return None
        return bounding_box_center_for_atoms(atom_ids, atoms=self.canvas.model.atoms)

    def selection_center_marker_enabled(self) -> bool:
        return self._active_tool_name() == "perspective"

    def add_selection_center_marker(self, center: QPointF) -> None:
        outer_radius = max(3.5, self.canvas.renderer.style.bond_length_px * 0.14)
        inner_radius = max(1.2, self.canvas.renderer.style.bond_length_px * 0.05)
        for marker in selection_center_outline_items(
            center, outer_radius=outer_radius, inner_radius=inner_radius
        ):
            add_item_to_canvas_scene(self.canvas, marker)
            append_selection_outline_for(self.canvas, marker)


__all__ = [
    "OBJECT_OVERLAY_KINDS",
    "ROTATABLE_OBJECT_KINDS",
    "SelectionOutlineService",
]
