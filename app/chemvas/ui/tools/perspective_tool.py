from __future__ import annotations

from typing import override

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QGraphicsView

from chemvas.ui.canvas.canvas_hit_testing_service import is_caption_at
from chemvas.ui.selection.selection_queries import selected_scene_notes_for
from chemvas.ui.tools.perspective_drag_logic import resolve_perspective_drag_update
from chemvas.ui.tools.perspective_tool_controller import PerspectiveToolController
from chemvas.ui.tools.tool_base import Tool


def _perspective_tool_controller_for(canvas, *, context) -> PerspectiveToolController:
    return PerspectiveToolController(canvas, context=context)


class PerspectiveTool(Tool):
    def __init__(self, canvas, *, context=None) -> None:
        super().__init__("perspective", canvas, context=context)
        self._last_pos = None
        self._rotating = False
        self._axis_lock: str | None = None
        self._marquee_pending = False

    @property
    @override
    def has_active_gesture(self) -> bool:
        return self._rotating or self._marquee_pending

    @override
    def activate(self) -> None:
        self.context.set_rubber_band_drag_mode()

    @override
    def deactivate(self) -> None:
        self._commit_active_rotation()
        self._marquee_pending = False
        self.context.set_drag_mode(QGraphicsView.DragMode.NoDrag)

    def cancel_active_rotation(self) -> None:
        try:
            if self._rotating:
                self.context.cancel_selection_3d_rotation()
        finally:
            # A delayed release or tool switch must not commit the cancelled
            # preview, even when a rollback observer reports an error.
            self._last_pos = None
            self._rotating = False
            self._axis_lock = None

    def _commit_active_rotation(self) -> None:
        if not self._rotating:
            self._last_pos = None
            self._axis_lock = None
            return
        # A failed finalization fails closed in the controller (ADR 0002): the
        # session is cleared and the error propagates. Resetting the local drag
        # flags afterwards lets the next press start a fresh gesture.
        self.context.end_selection_3d_rotation()
        self._last_pos = None
        self._rotating = False
        self._axis_lock = None

    @override
    def on_mouse_press(self, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        self._marquee_pending = False
        if self._rotating:
            # A failed release left the local drag flags set while the
            # controller session is already closed. Consume this click to
            # reset them (end is a no-op without an active session); a later
            # click begins a fresh gesture.
            self._commit_active_rotation()
            return True
        item = self.context.item_at_event(event)
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            if self.context.toggle_item_selection(item):
                return True
        if item is not None and is_caption_at(
            item, self.context.scene_pos_from_event(event)
        ):
            # A selection outline may extend behind a foreground caption.
            # Consume the press so Qt cannot also select the atom below it.
            selected = (
                item in selected_scene_notes_for(self.canvas)
                if item.data(0) == "note"
                else item.isSelected()
            )
            if not selected:
                self.context.selection_controller.select_structure_for_item(item)
            return True
        self._rotating = _perspective_tool_controller_for(
            self.canvas, context=self.context
        ).begin_selection_rotation(event)
        if self._rotating:
            self._last_pos = event.position()
            self._axis_lock = None
        else:
            self._last_pos = None
            self._marquee_pending = (
                isinstance(self.canvas, QGraphicsView)
                and self.canvas.dragMode() == QGraphicsView.DragMode.RubberBandDrag
            )
        return self._rotating

    @override
    def on_mouse_move(self, event) -> bool:
        if self._last_pos is None or not self._rotating:
            return self._rotating
        buttons = getattr(event, "buttons", None)
        if callable(buttons) and not buttons() & Qt.MouseButton.LeftButton:
            # Rotation is a left-button drag; never rotate from plain hovering
            # after a delayed release event.
            return False
        self._update_rotation(event)
        return True

    def _update_rotation(self, event) -> None:
        current = event.position()
        delta = current - self._last_pos
        update = resolve_perspective_drag_update(
            delta_x=delta.x(),
            delta_y=delta.y(),
            axis_lock=self._axis_lock,
            rotation_mode=self.canvas.runtime_state.rotation_state.mode,
            shift_pressed=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier),
        )
        if not update.should_update:
            self._axis_lock = update.axis_lock
            return
        self.context.update_selection_3d_rotation(update.delta_x, update.delta_y)
        # Publish both local drag cursors only after the controller confirms
        # the preview update. A mutate-then-raise controller rolls its own
        # preview back; retaining these values lets the next move retry the
        # exact same delta and axis-lock decision.
        self._axis_lock = update.axis_lock
        self._last_pos = current

    @override
    def on_mouse_release(self, event) -> bool:
        if event.button() == Qt.MouseButton.LeftButton:
            self._marquee_pending = False
        was_rotating = self._rotating
        if was_rotating:
            if event.button() != Qt.MouseButton.LeftButton:
                return False
            # Qt can coalesce the last move. Do not replay an already shown
            # rotation if only the Shift key changed at release.
            if self._last_pos is not None and event.position() != self._last_pos:
                self._update_rotation(event)
        self._commit_active_rotation()
        # A release that ends no rotation belongs to the base view: this
        # tool's empty-canvas presses start a rubber-band marquee there, and
        # swallowing the release would leave that marquee on screen.
        return was_rotating


__all__ = ["PerspectiveTool"]
