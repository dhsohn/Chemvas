from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QPoint, QPointF, Qt

if TYPE_CHECKING:
    from chemvas.ui.tools.tool_context import ToolContext


class Tool:
    # The pointer shape over the canvas while this tool is active.
    cursor_shape = Qt.CursorShape.ArrowCursor

    def __init__(
        self, name: str, canvas=None, *, context: ToolContext | None = None
    ) -> None:
        self.name = name
        self.canvas: Any = (
            canvas
            if canvas is not None
            else (context.canvas if context is not None else None)
        )
        self._context = context
        self._angle_guide: tuple[tuple[float, float], tuple[float, float]] | None = None
        self._pointer_pixel: QPoint | None = None
        self._pointer_scene_pos: QPointF | None = None

    def cached_drag_position(self, pixel: QPoint) -> QPointF | None:
        # A view change can put a different scene point under a stationary
        # pointer. Only a new viewport pixel should change this drag's target.
        return self._pointer_scene_pos if self._pointer_pixel == pixel else None

    def _drag_scene_pos(self, event, *, press: bool = False) -> QPointF:
        pixel = event.position().toPoint()
        cached = None if press else self.cached_drag_position(pixel)
        if cached is not None:
            return cached
        self._pointer_scene_pos = self.context.scene_pos_from_event(event)
        self._pointer_pixel = pixel
        return self._pointer_scene_pos

    @property
    def context(self) -> ToolContext:
        if self._context is None:
            raise RuntimeError(f"Tool {self.name!r} has no active ToolContext.")
        return self._context

    @context.setter
    def context(self, value: ToolContext | None) -> None:
        self._context = value

    @property
    def has_active_gesture(self) -> bool:
        """Whether a later pointer frame can still mutate this document."""
        return False

    @property
    def angle_guide(self) -> tuple[tuple[float, float], tuple[float, float]] | None:
        return self._angle_guide

    def _clear_angle_guide(self) -> None:
        if self._angle_guide is not None:
            self._angle_guide = None
            self.canvas.viewport().update()

    def activate(self) -> None:
        pass

    def deactivate(self) -> None:
        pass

    def on_mouse_press(self, event) -> bool:
        return False

    def on_mouse_move(self, event) -> bool:
        return False

    def on_shift_changed(self, pressed: bool) -> bool:
        """Redraw a live drag if Shift affects its geometry."""
        return False

    def on_mouse_release(self, event) -> bool:
        return False


__all__ = ["Tool"]
