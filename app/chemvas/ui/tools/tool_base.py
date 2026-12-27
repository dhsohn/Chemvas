from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import Qt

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
        return None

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
