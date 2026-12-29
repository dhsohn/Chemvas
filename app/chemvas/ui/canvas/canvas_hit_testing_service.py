from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt
from PyQt6.QtGui import QTransform
from PyQt6.QtWidgets import QGraphicsPathItem

from chemvas.domain.document import VALID_ARROW_KINDS
from chemvas.features.selection import (
    ARROW_PICK_SCREEN_PX,
    AtomHitCandidate,
    BondHitCandidate,
    StructureHit,
    bond_pick_candidates,
    build_bond_grid,
    distance_point_to_segment,
    grid_candidates,
    mark_precedes_atom,
    nearest_atom_id,
    nearest_bond_id,
)
from chemvas.features.selection import (
    choose_preferred_structure_hit as choose_hit_from_candidates,
)
from chemvas.ui.annotations.arrows import ARROW_LABEL_ROLE
from chemvas.ui.canvas.graphics_items import AtomDotItem
from chemvas.ui.canvas.pick_radius_access import (
    STRUCTURE_BOND_PICK_RADIUS_RATIO,
    atom_pick_radius_for,
)
from chemvas.ui.canvas.spatial_index_state import (
    has_fresh_spatial_index_for,
    mark_spatial_index_dirty_for,
    set_spatial_index_for,
    spatial_cell_size_or_for,
)

if TYPE_CHECKING:
    from chemvas.ui.canvas.canvas_view import CanvasView


def arrow_label_side_at(item, pos: QPointF) -> str | None:
    """Recover the clicked field from its parent, including reversed arrows."""
    if item is None or item.data(0) not in VALID_ARROW_KINDS:
        return None
    for child in item.childItems():
        if (
            child.data(0) == ARROW_LABEL_ROLE
            and child.isVisible()
            and child.contains(child.mapFromScene(pos))
        ):
            return child.data(1)
    return None


def is_caption_at(item, pos: QPointF) -> bool:
    """Return whether the pointer hit a note or an arrow label."""
    return item is not None and (
        item.data(0) == "note" or arrow_label_side_at(item, pos) is not None
    )


def choose_preferred_structure_hit(
    canvas: CanvasView,
    atom_hit: tuple[int, float] | None,
    bond_hit: tuple[int, float] | None,
) -> StructureHit | None:
    """Compare nearby hits after the tool has applied its own search limits."""
    return choose_hit_from_candidates(
        AtomHitCandidate(*atom_hit) if atom_hit is not None else None,
        BondHitCandidate(*bond_hit) if bond_hit is not None else None,
        atom_pick_radius=atom_pick_radius_for(canvas),
        bond_pick_radius=canvas.renderer.style.bond_length_px
        * STRUCTURE_BOND_PICK_RADIUS_RATIO,
    )


def scene_items_at_pos_for_canvas(canvas, pos):
    # Handles keep their size on screen (ItemIgnoresTransformations), so the
    # scene needs the view's transform to place their shapes for picking.
    return canvas.scene().items(
        pos,
        Qt.ItemSelectionMode.IntersectsItemShape,
        Qt.SortOrder.DescendingOrder,
        canvas.viewportTransform(),
    )


def scene_items_in_rect_for_canvas(canvas, rect):
    return canvas.scene().items(
        rect,
        Qt.ItemSelectionMode.IntersectsItemBoundingRect,
        Qt.SortOrder.DescendingOrder,
        QTransform(),
    )


def _mark_hit_distance(item, pos: QPointF) -> float:
    """Distance to the painted bounds, excluding the extra picking margin."""
    rect = item.export_scene_bounding_rect()
    if rect.isEmpty():
        return math.inf
    return math.hypot(
        max(rect.left() - pos.x(), pos.x() - rect.right(), 0.0),
        max(rect.top() - pos.y(), pos.y() - rect.bottom(), 0.0),
    )


class CanvasHitTestingService:
    def __init__(
        self, canvas: CanvasView, *, viewport_transform, scene_pos_mapper=None
    ) -> None:
        self.canvas = canvas
        self._scene_pos_mapper = scene_pos_mapper
        self._viewport_transform = viewport_transform

    def scene_pos_from_event(self, event) -> QPointF:
        if callable(self._scene_pos_mapper):
            return self._scene_pos_mapper(event)
        raise AttributeError(
            "CanvasHitTestingService requires an injected scene_pos_mapper"
        )

    def item_at_scene_pos(
        self, pos: QPointF, *, prefer_marks: bool = False, direct_only: bool = False
    ):
        handle_items = []
        atom_item = None
        mark_item = None
        bond_item = None
        ring_item = None
        other_item = None
        foreground_caption = None
        for item in scene_items_at_pos_for_canvas(self.canvas, pos):
            if item in self.canvas.runtime_state.hover_preview_state.items:
                continue
            kind = item.data(0)
            if kind in {"selection_outline", "template_preview", "bond_preview"}:
                continue
            if kind in {"note_box", "note_select"}:
                continue
            is_caption = kind in {"note", ARROW_LABEL_ROLE}
            if kind == ARROW_LABEL_ROLE:
                # A label is part of its arrow: picking it picks the arrow.
                parent = item.parentItem()
                if parent is None:
                    continue
                item, kind = parent, parent.data(0)
            if kind is None:
                # Orbital lobes are Qt children; editing acts on their single
                # document-level group, not the individual painted ellipse.
                parent = item.parentItem()
                if parent is not None and parent.data(0) == "orbital":
                    item, kind = parent, "orbital"
            if kind == "handle":
                handle_items.append(item)
                continue
            if (
                direct_only
                and isinstance(item, AtomDotItem)
                and not item.export_scene_bounding_rect().contains(pos)
            ):
                continue
            if kind == "atom" and atom_item is None:
                atom_item = item
                continue
            if kind == "mark":
                # Pick the nearest symbol before comparing it to the atom.
                # Descending scene order still resolves ties on visible ink.
                if mark_item is None or _mark_hit_distance(
                    item, pos
                ) < _mark_hit_distance(mark_item, pos):
                    mark_item = item
                continue
            if kind == "bond" and bond_item is None:
                bond_item = item
                continue
            if kind == "ring" and ring_item is None:
                ring_item = item
                continue
            if (
                is_caption
                and all(
                    candidate is None
                    for candidate in (mark_item, bond_item, other_item)
                )
                and (
                    atom_item is None
                    or (
                        isinstance(atom_item, AtomDotItem)
                        and atom_item.export_scene_bounding_rect().isEmpty()
                    )
                )
            ):
                foreground_caption = item
            if other_item is None:
                other_item = item
        handle_item = self._handle_at(handle_items, pos) if handle_items else None
        if handle_item is not None:
            # Handles are drawn above everything and exist only while the user
            # is editing the selected item; letting the atom/near-bond
            # priority below outrank them makes arrow endpoints and resize
            # grips unreachable wherever they touch the structure.
            return handle_item
        if foreground_caption is not None:
            # The descending Qt stack puts this caption above any structure ink
            # at the pointer. Invisible carbon hit targets and nearby-bond
            # margins must not let an edit reach through the visible caption.
            return foreground_caption
        if mark_item is not None:
            # Explicit mark actions must still reach a glyph placed exactly
            # on an atom. Ordinary selection keeps its distance-based choice.
            if atom_item is None or prefer_marks:
                return mark_item
            atom = self.canvas.model.atom_for_id(atom_item.data(1))
            center = self.canvas.services.scene_decoration_build_service.mark_center(
                mark_item
            )
            if atom is not None and mark_precedes_atom(
                (pos.x(), pos.y()), (center.x(), center.y()), (atom.x, atom.y)
            ):
                return mark_item
        if atom_item is not None:
            return atom_item
        # A direct stroke hit wins over the extra pick margin of a bond.
        if (
            bond_item is None
            and ring_item is None
            and other_item is not None
            and other_item.data(0) in VALID_ARROW_KINDS
        ):
            return other_item
        if bond_item is None and not direct_only:
            bond_item = self._nearby_bond_item(pos)
        if bond_item is not None or ring_item is not None:
            return bond_item or ring_item
        if not direct_only and (other_item is None or other_item.data(0) == "shape"):
            return self._arrow_near(pos, stop_at=other_item) or other_item
        return other_item

    def _nearby_bond_item(self, pos: QPointF):
        bond_id = self.find_bond_near(
            pos,
            self.canvas.renderer.style.bond_length_px
            * STRUCTURE_BOND_PICK_RADIUS_RATIO,
        )
        if bond_id is None:
            return None
        items = self.canvas.runtime_state.bond_graphics_state.bond_items.get(
            bond_id, []
        )
        return items[0] if items else None

    def _handle_at(self, handles: list, pos: QPointF):
        """The nearest handle, or None where the middle of its item is nearer.

        Handles are gripped in a wider circle than they draw, so on a short
        arrow the circles meet; its middle stays free to move the arrow by.
        """
        view_transform = self._viewport_transform()
        point = view_transform.map(pos)

        def screen_distance(scene_pos: QPointF, offset: QPointF) -> float:
            delta = view_transform.map(scene_pos) + offset - point
            return math.hypot(delta.x(), delta.y())

        distance, handle = min(
            (
                (screen_distance(handle.scenePos(), handle.hit_center), handle)
                for handle in handles
            ),
            key=lambda entry: entry[0],
        )
        target = handle.data(2)
        if target is None:
            return handle
        if target.data(0) == "orbital" or str(handle.data(1)).startswith("curved_"):
            # Orbital grips keep their distance from its anchor, and a curve
            # has a handle at its middle already.
            return handle
        middle = target.sceneBoundingRect().center()
        if screen_distance(middle, QPointF()) >= distance:
            return handle
        # The middle of an arc is off its line: only what is there can be moved.
        on_target = (
            self._arrow_near(pos) is target
            if target.data(0) in VALID_ARROW_KINDS
            else target.contains(target.mapFromScene(pos))
        )
        return None if on_target else handle

    def _arrow_near(self, pos: QPointF, *, stop_at=None):
        view_transform = self._viewport_transform()
        inverse, invertible = view_transform.inverted()
        if not invertible:
            return None
        point = view_transform.map(pos)
        radius = ARROW_PICK_SCREEN_PX
        search_rect = inverse.mapRect(
            QRectF(point.x() - radius, point.y() - radius, radius * 2, radius * 2)
        )
        nearest = None
        best_distance = radius
        for item in scene_items_in_rect_for_canvas(self.canvas, search_rect):
            # A background panel must not swallow a foreground connector's
            # margin, but picking must not reach through a covering shape.
            if item is stop_at:
                break
            if not isinstance(item, QGraphicsPathItem) or item.data(0) not in {
                *VALID_ARROW_KINDS,
                "ts_bracket",
            }:
                continue
            # Flatten in view coordinates, so the same reach works for zoom,
            # perspective scaling and translated or rotated scene items.
            path = view_transform.map(item.mapToScene(item.path()))
            distance = min(
                (
                    self.distance_point_to_segment(
                        point, polygon[index - 1], polygon[index]
                    )
                    for polygon in path.toSubpathPolygons()
                    for index in range(1, len(polygon))
                ),
                default=math.inf,
            )
            if distance < best_distance:
                nearest, best_distance = item, distance
        return nearest

    def item_at_event(self, event, *, prefer_marks: bool = False):
        item = self.item_at_scene_pos(
            self.scene_pos_from_event(event), prefer_marks=prefer_marks
        )
        if (
            item is not None
            and item.data(0) == "handle"
            and item.data(2) is not None
            and event.type() == QEvent.Type.MouseButtonDblClick
        ):
            # A double click is meant for the object: the first of its clicks
            # may only just have put this handle under the pointer.
            return item.data(2)
        return item

    def grid_cell_size(self) -> float:
        return max(8.0, self.canvas.renderer.style.bond_length_px)

    @staticmethod
    def cell_coords(x: float, y: float, cell_size: float) -> tuple[int, int]:
        return math.floor(x / cell_size), math.floor(y / cell_size)

    def ensure_spatial_index(self) -> None:
        cell_size = self.grid_cell_size()
        if has_fresh_spatial_index_for(
            self.canvas,
            cell_size,
            atom_count=len(self.canvas.model.atoms),
            bond_slot_count=len(self.canvas.model.bonds),
        ):
            return
        self.rebuild_spatial_index(cell_size)

    def rebuild_spatial_index(self, cell_size: float) -> None:
        atom_grid: dict[tuple[int, int], set[int]] = {}
        for atom_id, atom in self.canvas.model.atoms.items():
            key = self.cell_coords(atom.x, atom.y, cell_size)
            atom_grid.setdefault(key, set()).add(atom_id)

        # A normal bond spans at most four cells. Bound the cache for long
        # diagonals whose bounding boxes can cover millions of empty cells.
        bond_grid = build_bond_grid(
            self.canvas.model,
            cell_size,
            entry_limit=max(4096, 8 * len(self.canvas.model.bonds)),
        )

        set_spatial_index_for(
            self.canvas,
            atom_grid=atom_grid,
            bond_grid=bond_grid,
            cell_size=cell_size,
            atom_count=len(self.canvas.model.atoms),
            bond_slot_count=len(self.canvas.model.bonds),
        )

    def mark_spatial_index_dirty(self) -> None:
        mark_spatial_index_dirty_for(self.canvas)

    def find_atom_near(self, x: float, y: float, max_dist: float) -> int | None:
        if not bool(self.canvas.model.atoms):
            return None
        self.ensure_spatial_index()
        cell_size = spatial_cell_size_or_for(self.canvas, self.grid_cell_size())
        if cell_size <= 0:
            return None
        candidates = grid_candidates(
            self.canvas.runtime_state.spatial_index_state.atom_grid,
            x,
            y,
            max_dist,
            cell_size,
        )
        return nearest_atom_id(
            self.canvas.model.atoms, candidates, x=x, y=y, max_dist=max_dist
        )

    def find_bond_near(self, pos: QPointF, max_dist: float) -> int | None:
        if not self.canvas.model.bonds:
            return None
        self.ensure_spatial_index()
        cell_size = spatial_cell_size_or_for(self.canvas, self.grid_cell_size())
        if cell_size <= 0:
            return None
        grid = self.canvas.runtime_state.spatial_index_state.bond_grid
        if grid is None:
            candidates = bond_pick_candidates(
                self.canvas.model, pos.x(), pos.y(), max_dist, cell_size
            )
        else:
            candidates = grid_candidates(grid, pos.x(), pos.y(), max_dist, cell_size)
        return nearest_bond_id(self.canvas.model, candidates, pos, max_dist)

    distance_point_to_segment = staticmethod(distance_point_to_segment)

    def nearest_atom_hit(self, pos: QPointF) -> tuple[int, float] | None:
        atom_id = self.find_atom_near(
            pos.x(), pos.y(), atom_pick_radius_for(self.canvas)
        )
        if atom_id is None:
            return None
        atom = self.canvas.model.atom_for_id(atom_id)
        if atom is None:
            return None
        return atom_id, math.hypot(atom.x - pos.x(), atom.y - pos.y())

    def nearest_bond_hit(self, pos: QPointF) -> tuple[int, float] | None:
        bond_id = self.find_bond_near(
            pos,
            self.canvas.renderer.style.bond_length_px
            * STRUCTURE_BOND_PICK_RADIUS_RATIO,
        )
        if bond_id is None:
            return None
        bond = self.canvas.model.bond_for_id(bond_id)
        if bond is None:
            return None
        atom_a = self.canvas.model.atom_for_id(bond.a)
        atom_b = self.canvas.model.atom_for_id(bond.b)
        if atom_a is None or atom_b is None:
            return None
        dist = self.distance_point_to_segment(
            pos,
            QPointF(atom_a.x, atom_a.y),
            QPointF(atom_b.x, atom_b.y),
        )
        return bond_id, dist

    def bond_id_from_event(self, event) -> int | None:
        # A context click can precede the move that would refresh hover.
        return self.find_bond_near(
            self.scene_pos_from_event(event),
            self.canvas.renderer.style.bond_length_px
            * STRUCTURE_BOND_PICK_RADIUS_RATIO,
        )


__all__ = ["CanvasHitTestingService", "arrow_label_side_at", "is_caption_at"]
