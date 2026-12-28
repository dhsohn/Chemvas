from __future__ import annotations

from itertools import pairwise
from typing import override

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainterPath, QPen
from PyQt6.QtWidgets import QGraphicsItem, QGraphicsPathItem, QGraphicsSimpleTextItem

from chemvas.shell.palette import PALETTE
from chemvas.ui.canvas.canvas_hit_testing_service import is_caption_at
from chemvas.ui.canvas.canvas_window_access import notify_error_for
from chemvas.ui.canvas.graphics_items import AtomLabelItem
from chemvas.ui.insert.preview_scene_renderer import clear_scene_items
from chemvas.ui.molecule.bond_preview_access import (
    add_bond_preview_items_for,
    build_bond_preview_items_for,
    update_bond_preview_items_for,
)
from chemvas.ui.molecule.structure_geometry_access import (
    bond_endpoint_tolerance,
    default_bond_endpoint_for,
)
from chemvas.ui.molecule.structure_mutation_access import (
    add_bond_between_points_for,
    add_bond_chain_for,
)
from chemvas.ui.selection.selection_queries import scene_selected_items_for
from chemvas.ui.tools.bond_tool_logic import (
    BOND_PICK_RADIUS_RATIO,
    BOND_SNAP_RADIUS_RATIO,
    CHAIN_STYLE,
    ZigzagChain,
    apply_active_bond_style,
    chain_anchor_neighbor,
    is_chain_bond_style,
    is_short_bond_gesture,
    resolve_bond_endpoint_target,
    resolve_bond_press_target,
    resolve_bond_snap_target,
    zigzag_chain,
)
from chemvas.ui.tools.tool_base import Tool
from chemvas.ui.tools.tool_overlay_logic import activate_tool_no_drag


class BondTool(Tool):
    cursor_shape = Qt.CursorShape.CrossCursor

    def __init__(self, canvas, *, context=None) -> None:
        super().__init__("bond", canvas, context=context)
        self._start_pos: QPointF | None = None
        self._start_atom_id: int | None = None
        self._press_scene_pos: QPointF | None = None
        self._preview_items: list = []
        self._preview_signature: str | None = None
        self._angle_guide: tuple[tuple[float, float], tuple[float, float]] | None = None
        self._chain_anchor: tuple[float, float] | None = None
        # Whether the last live preview was a chain (None: nothing moved yet).
        self._previewed_chain: bool | None = None

    @property
    @override
    def angle_guide(self) -> tuple[tuple[float, float], tuple[float, float]] | None:
        return self._angle_guide

    @property
    @override
    def has_active_gesture(self) -> bool:
        return self._start_pos is not None

    @override
    def activate(self) -> None:
        activate_tool_no_drag(self.canvas)

    @override
    def deactivate(self) -> None:
        self._clear_preview_items()
        self._reset_gesture()

    def _reset_gesture(self) -> None:
        self._start_pos = None
        self._start_atom_id = None
        self._press_scene_pos = None
        self._chain_anchor = None
        self._previewed_chain = None

    def _clear_preview_items(self) -> None:
        if self._angle_guide is not None:
            self._angle_guide = None
            self.canvas.viewport().update()
        if not self._preview_items:
            self._preview_signature = None
            return
        self._preview_items = clear_scene_items(
            self.canvas.scene(), self._preview_items
        )
        self._preview_signature = None

    def _set_preview_items(
        self, start: QPointF, end: QPointF, target_atom: int | None = None
    ) -> None:
        settings = self.canvas.runtime_state.tool_settings_state
        signature = f"{settings.active_bond_style}:{settings.active_bond_order}"
        if target_atom is not None:
            signature += f":{target_atom}"
        if self._preview_items and self._preview_signature == signature:
            if update_bond_preview_items_for(
                self.canvas,
                self._preview_items,
                start,
                end,
                a_id=self._start_atom_id,
                b_id=target_atom,
                style=settings.active_bond_style,
                order=settings.active_bond_order,
            ):
                return
        self._clear_preview_items()
        items = build_bond_preview_items_for(
            self.canvas, start, end, self._start_atom_id, target_atom
        )
        if not items:
            return
        self._preview_items = add_bond_preview_items_for(self.canvas, items)
        self._preview_signature = signature

    def _chain_mode(self, event) -> bool:
        """Shift+drag with the plain single bond draws a zig-zag alkyl chain."""
        settings = self.canvas.runtime_state.tool_settings_state
        return is_chain_bond_style(
            settings.active_bond_style, settings.active_bond_order
        ) and bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

    def _zigzag_chain(self, pos: QPointF) -> ZigzagChain | None:
        if self._start_pos is None:
            return None
        settings = self.canvas.runtime_state.tool_settings_state
        return zigzag_chain(
            (self._start_pos.x(), self._start_pos.y()),
            (pos.x(), pos.y()),
            bond_length=self.canvas.renderer.style.bond_length_px,
            snap_angle_step=settings.snap_angle_step,
            anchor_neighbor=self._chain_anchor,
        )

    def _set_chain_preview(self, chain: ZigzagChain) -> None:
        signature = f"chain:{chain.points}"
        if self._preview_items and self._preview_signature == signature:
            return
        self._clear_preview_items()
        points = [QPointF(x, y) for x, y in chain.points]
        end_atom = self.context.find_atom_near(
            points[-1].x(), points[-1].y(), bond_endpoint_tolerance(self.canvas)
        )
        last = chain.bond_count - 1
        items: list = []
        for index, (start, end) in enumerate(pairwise(points)):
            segment = build_bond_preview_items_for(
                self.canvas,
                start,
                end,
                self._start_atom_id if index == 0 else None,
                end_atom if index == last else None,
            )
            if segment:
                items.extend(segment)
        added = list(add_bond_preview_items_for(self.canvas, items)) if items else []
        self._preview_items = [*added, self._chain_count_label(chain)]
        self._preview_signature = signature
        self._angle_guide = (chain.points[0], chain.axis_end)

    def _chain_count_label(self, chain: ZigzagChain) -> QGraphicsPathItem:
        """The live bond count, kept at screen size beside the chain's end.

        It is a badge like the angle guide's beside it, so it reads as
        drawing feedback rather than ink.
        """
        font = QFont()
        font.setPixelSize(10)
        text = QGraphicsSimpleTextItem(str(chain.bond_count))
        text.setFont(font)
        text.setBrush(QColor(PALETTE["checked_text"]))
        text.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        text_rect = text.boundingRect()
        # Under the angle badge, which sits as far above the same point.
        rect = QRectF(12.0, 6.0, max(18.0, text_rect.width() + 12.0), 18.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 4, 4)
        label = QGraphicsPathItem(path)
        label.setPen(QPen(QColor(PALETTE["checked_border"]), 0.75))
        label.setBrush(QColor(PALETTE["checked_bg"]))
        label.setData(0, "bond_preview")
        text.setData(0, "bond_preview")
        text.setParentItem(label)
        text.setPos(rect.center() - text_rect.center())
        label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        label.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        label.setZValue(1_000_000)
        label.setPos(*chain.axis_end)
        self.canvas.scene().addItem(label)
        return label

    def _commit_chain(self, release_pos: QPointF) -> None:
        chain = self._zigzag_chain(release_pos)
        self._clear_preview_items()
        if chain is None:
            return
        style, order = CHAIN_STYLE
        add_bond_chain_for(
            self.canvas, [QPointF(x, y) for x, y in chain.points], style, order
        )

    def _apply_active_style_to_bond(self, bond_id: int) -> bool:
        settings = self.canvas.runtime_state.tool_settings_state
        bond = self.canvas.model.bond_for_id(bond_id)
        style = settings.active_bond_style
        if bond is not None and style == "double":
            style = self.canvas.runtime_state.bond_graphics_state.explicit_style(
                bond.a, bond.b, style
            )
        return apply_active_bond_style(
            bond,
            style,
            settings.active_bond_order,
            apply_style=lambda style, order: self.context.apply_bond_style(
                bond_id, style, order
            ),
            cycle_style=lambda: self.context.cycle_bond_style(bond_id),
            notify_error=lambda message: notify_error_for(self.canvas, message),
        )

    def _clear_existing_selection(self) -> None:
        if scene_selected_items_for(self.canvas):
            self.canvas.services.selection.clear_scene_selection()
        if self.canvas.runtime_state.selection_state.selected_notes:
            self.canvas.services.selection.clear_note_selection()

    @override
    def on_mouse_press(self, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        self._clear_existing_selection()
        press_pos = self._drag_scene_pos(event, press=True)
        target = self._pointer_target(press_pos)
        if target is None:
            return True
        item, atom_id = target
        if item is None:
            item = self.context.preferred_structure_item_at_scene_pos(press_pos)
        nearby_bond_id = None
        if atom_id is None:
            nearby_bond_id = self.context.find_bond_near(
                press_pos,
                self.canvas.renderer.style.bond_length_px * BOND_PICK_RADIUS_RATIO,
            )
        press_bond_id = resolve_bond_press_target(
            atom_id=atom_id,
            item_kind=item.data(0) if item is not None else None,
            item_bond_id=item.data(1) if item is not None else None,
            nearby_bond_id=nearby_bond_id,
            hover_bond_id=self.canvas.runtime_state.hover_preview_state.bond_id,
        )
        if press_bond_id is not None:
            return self._apply_active_style_to_bond(press_bond_id)
        self._press_scene_pos = press_pos
        self._previewed_chain = None
        self._start_pos = self._snap_to_atom(press_pos, atom_id)
        self._chain_anchor = chain_anchor_neighbor(
            self.canvas.model, self._start_atom_id
        )
        self._set_preview_items(self._start_pos, self._start_pos)
        return True

    def _click_endpoint(self, pos: QPointF) -> QPointF | None:
        if self._start_pos is None or not is_short_bond_gesture(
            (self._press_scene_pos.x(), self._press_scene_pos.y())
            if self._press_scene_pos is not None
            else None,
            (pos.x(), pos.y()),
            self.canvas.renderer.style.bond_length_px,
        ):
            return None
        return default_bond_endpoint_for(
            self.canvas, self._start_pos, self._start_atom_id
        )

    @override
    def on_mouse_move(self, event) -> bool:
        if self._start_pos is None:
            return False
        pos = self._drag_scene_pos(event)
        target = self._pointer_target(pos)
        if target is None:
            self._clear_preview_items()
            self._previewed_chain = None
            return True
        _, atom_id = target
        click_end = self._click_endpoint(pos)
        if click_end is None and self._chain_mode(event):
            chain = self._zigzag_chain(pos)
            if chain is not None:
                self._set_chain_preview(chain)
                self._previewed_chain = True
                self.canvas.viewport().update()
                return True
        snapped = (
            click_end if click_end is not None else self._drag_endpoint(pos, atom_id)
        )
        # Atom targets keep their exact geometry; they are not angle snaps.
        target_atom = self.context.find_atom_near(
            snapped.x(),
            snapped.y(),
            bond_endpoint_tolerance(self.canvas),
        )
        self._set_preview_items(self._start_pos, snapped, target_atom)
        # A tiny movement has not established a drag mode. A fast Shift-drag
        # can still end far away without another move event.
        self._previewed_chain = None if click_end is not None else False
        self._angle_guide = (
            ((self._start_pos.x(), self._start_pos.y()), (snapped.x(), snapped.y()))
            if target_atom is None and snapped != self._start_pos
            else None
        )
        self.canvas.viewport().update()
        return True

    @override
    def on_mouse_release(self, event) -> bool:
        if self._start_pos is None:
            return False
        if event.button() != Qt.MouseButton.LeftButton:
            # Only the left release that began the gesture ends it; another
            # button released mid-drag must not commit the unfinished bond.
            return False
        release_pos = self._drag_scene_pos(event)
        target = self._pointer_target(release_pos)
        if target is None:
            self._clear_preview_items()
            self._reset_gesture()
            return True
        _, atom_id = target
        end_pos = self._click_endpoint(release_pos)
        # Commit what the last preview showed: Shift may change after the final
        # move (no event follows), and the release's modifiers must not win.
        commit_chain = (
            self._previewed_chain
            if self._previewed_chain is not None
            else self._chain_mode(event)
        )
        if end_pos is None and commit_chain:
            try:
                self._commit_chain(release_pos)
            finally:
                self._reset_gesture()
            return True
        if end_pos is None:
            end_pos = self._drag_endpoint(release_pos, atom_id)
        self._clear_preview_items()
        settings = self.canvas.runtime_state.tool_settings_state
        add_bond_between_points_for(
            self.canvas,
            self._start_pos,
            end_pos,
            style=settings.active_bond_style,
            order=settings.active_bond_order,
        )
        self._reset_gesture()
        return True

    def _pointer_target(
        self, pos: QPointF
    ) -> tuple[QGraphicsItem | None, int | None] | None:
        # A label can extend past the atom's pick radius and even into a
        # nearby bond's. Use the same visible label hit as hover.
        item = self.context.item_at_scene_pos(pos)
        if is_caption_at(item, pos):
            return None
        if isinstance(item, AtomLabelItem) and item.data(0) == "atom":
            atom_id = item.data(1)
            if isinstance(atom_id, int) and atom_id in self.canvas.model.atoms:
                return item, atom_id
        return item, self.context.find_atom_near(
            pos.x(),
            pos.y(),
            self.canvas.renderer.style.bond_length_px * BOND_PICK_RADIUS_RATIO,
        )

    def _drag_endpoint(self, pos: QPointF, atom_id: int | None) -> QPointF:
        end = self._snap_to_atom(pos, atom_id, ignore_start=True)
        return self._snap_endpoint(self._start_pos, end)

    def _snap_to_atom(
        self, pos: QPointF, atom_id: int | None, *, ignore_start: bool = False
    ) -> QPointF:
        bond_id = None
        if atom_id is None:
            bond_id = self.context.find_bond_near(
                pos, self.canvas.renderer.style.bond_length_px * BOND_SNAP_RADIUS_RATIO
            )
        target = resolve_bond_snap_target(
            self.canvas.model,
            pos=(pos.x(), pos.y()),
            atom_id=atom_id,
            bond_id=bond_id,
            start_atom_id=self._start_atom_id,
            ignore_start=ignore_start,
        )
        self._start_atom_id = target.start_atom_id
        return QPointF(*target.pos)

    def _snap_endpoint(self, start, end):
        atom_id = self.context.find_atom_near(
            end.x(),
            end.y(),
            self.canvas.renderer.style.bond_length_px * BOND_PICK_RADIUS_RATIO,
        )
        target = resolve_bond_endpoint_target(
            self.canvas.model,
            start=(start.x(), start.y()),
            end=(end.x(), end.y()),
            atom_id=atom_id,
            start_atom_id=self._start_atom_id,
            snap_angle_step=self.canvas.runtime_state.tool_settings_state.snap_angle_step,
            bond_length=self.canvas.renderer.style.bond_length_px,
        )
        return QPointF(*target)


__all__ = ["BondTool"]
