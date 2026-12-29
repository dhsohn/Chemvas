from __future__ import annotations

from math import ceil, hypot
from typing import TYPE_CHECKING, override

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor

from chemvas.domain.document import VALID_ARROW_KINDS
from chemvas.domain.transactions import add_recovery_error_note
from chemvas.ui.canvas.canvas_window_access import notify_error_for
from chemvas.ui.scene.scene_item_access import item_is_in_canvas_scene
from chemvas.ui.tools.delete_tool_logic import (
    build_delete_tool_history_command,
    erase_delete_tool_item,
)
from chemvas.ui.tools.tool_base import Tool
from chemvas.ui.tools.tool_overlay_logic import activate_tool_no_drag
from chemvas.ui.window.main_window_config import (
    COLOR_TARGET_KINDS,
    COLOR_TOOL_MESSAGES,
)

if TYPE_CHECKING:
    from chemvas.core.history import HistoryCommand
    from chemvas.ui.scene.scene_delete_session import SceneDeleteTransactionSession


class ColorTool(Tool):
    cursor_shape = Qt.CursorShape.PointingHandCursor

    def __init__(self, canvas, *, context=None) -> None:
        super().__init__("color", canvas, context=context)
        self._last_color: str | None = None

    @override
    def activate(self) -> None:
        activate_tool_no_drag(self.canvas)

    def set_color(self, color) -> None:
        qcolor = color if isinstance(color, QColor) else QColor(color)
        self._last_color = qcolor.name() if qcolor.isValid() else None

    @property
    def current_color(self) -> str | None:
        return self._last_color

    def _apply_color_to_items(self, items, color: QColor) -> None:
        self.context.apply_color_to_items(items, color)

    @override
    def on_mouse_press(self, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if self._last_color is None:
            notify_error_for(self.canvas, COLOR_TOOL_MESSAGES["choose"])
            return True
        item = self.context.item_at_event(event)
        targets = []
        if item is not None:
            targets = [item]
        else:
            targets = [
                sel
                for sel in self.context.selected_scene_items(excluded_kinds=set())
                if sel.data(0) in COLOR_TARGET_KINDS | VALID_ARROW_KINDS
            ]
            if not targets:
                return True
        color = QColor(self._last_color)
        if not color.isValid():
            return True
        self._apply_color_to_items(targets, color)
        return True


class FlipTool(Tool):
    def __init__(self, canvas, *, context=None) -> None:
        super().__init__("flip", canvas, context=context)

    @override
    def activate(self) -> None:
        activate_tool_no_drag(self.canvas)

    @override
    def on_mouse_press(self, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        item = self.context.item_at_event(event)
        if item is None or item.data(0) != "bond":
            return True
        bond_id = item.data(1)
        if isinstance(bond_id, int):
            self.context.flip_bond_direction(bond_id)
        return True


class DeleteTool(Tool):
    cursor_shape = Qt.CursorShape.PointingHandCursor

    def __init__(self, canvas, *, context=None) -> None:
        super().__init__("delete", canvas, context=context)
        self._erasing = False
        self._changed = False
        self._commands: list[HistoryCommand] = []
        self._delete_session: SceneDeleteTransactionSession | None = None
        self._last_erase_scene_pos: QPointF | None = None

    @property
    @override
    def has_active_gesture(self) -> bool:
        return self._delete_session is not None

    @override
    def activate(self) -> None:
        activate_tool_no_drag(self.canvas)

    @override
    def deactivate(self) -> None:
        if self._delete_session is not None and self._changed:
            self._rollback_active_session()
            return
        self._finish_active_session()

    def _clear_session_state(self) -> None:
        self._erasing = False
        self._changed = False
        self._commands = []
        self._delete_session = None
        self._last_erase_scene_pos = None

    def _rollback_active_session(
        self, original_error: BaseException | None = None
    ) -> None:
        rollback_errors: list[BaseException] = []
        session = self._delete_session
        rollback_completed = session is None
        try:
            if session is not None:
                try:
                    rollback_result = self.context.rollback_delete_tool_session(session)
                    rollback_errors = list(rollback_result)
                    rollback_completed = rollback_result.completed
                except Exception as caught_rollback_error:
                    rollback_errors = [caught_rollback_error]
        finally:
            if rollback_completed:
                self._clear_session_state()
            else:
                # Stop consuming pointer events, but retain the live session
                # and its command metadata so deactivate/new press can retry.
                self._erasing = False
        if original_error is not None:
            for rollback_error in rollback_errors:
                add_recovery_error_note(
                    original_error,
                    rollback_error,
                    phase="rolling back a delete tool session",
                )
            return
        if rollback_errors:
            primary_error = rollback_errors[0]
            for rollback_error in rollback_errors[1:]:
                add_recovery_error_note(
                    primary_error,
                    rollback_error,
                    phase="rolling back a delete tool session",
                )
            raise primary_error

    def _finish_active_session(self, command: HistoryCommand | None = None) -> None:
        session = self._delete_session
        try:
            if session is not None:
                self.context.commit_delete_tool_session(session, command)
        except Exception as original_error:
            self._rollback_active_session(original_error)
            raise
        self._clear_session_state()

    def _erase_or_rollback(self, event) -> None:
        try:
            self._erase_at_event(event)
        except Exception as original_error:
            self._rollback_active_session(original_error)
            raise

    @override
    def on_mouse_press(self, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if self._delete_session is not None:
            if self._changed:
                self._rollback_active_session()
            else:
                self._finish_active_session()
        try:
            self._delete_session = self.context.begin_delete_tool_session()
            self._erasing = True
            self._erase_or_rollback(event)
        except Exception as original_error:
            if self._erasing or self._delete_session is not None:
                self._rollback_active_session(original_error)
            raise
        return True

    @override
    def on_mouse_move(self, event) -> bool:
        if not self._erasing:
            return False
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._erase_or_rollback(event)
            return True
        return False

    @override
    def on_mouse_release(self, event) -> bool:
        if not self._erasing:
            # An incomplete cancellation retains the session for an explicit
            # retry, not for publication by a delayed pointer release.
            return True
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        # Qt may coalesce the last move. The stationary-point guard keeps
        # a click from erasing the item exposed by its own press.
        self._erase_or_rollback(event)
        self._erasing = False
        if not self._changed:
            self._finish_active_session()
            return True
        if not self._commands:
            self._rollback_active_session()
            return True
        try:
            command = build_delete_tool_history_command(
                self._commands,
            )
            if command is None:
                self._rollback_active_session()
                return True
            self._finish_active_session(command)
        except Exception as original_error:
            self._rollback_active_session(original_error)
            raise
        return True

    def _erase_at_event(self, event) -> None:
        position = self.context.scene_pos_from_event(event)
        previous = self._last_erase_scene_pos
        if position == previous:
            return
        self._last_erase_scene_pos = QPointF(position)

        # Pick the whole segment before changing the scene. Removing a caption
        # early must not let the same event erase a bond hidden underneath it.
        targets = {}
        if previous is not None:
            # Qt coalesces moves during fast strokes. Sample in scene units,
            # bounding the work for unusually large jumps.
            delta = position - previous
            steps = min(4096, ceil(hypot(delta.x(), delta.y())))
            for index in range(1, steps):
                point = previous + delta * (index / steps)
                # A stroke passing nearby must not use the extra click margin.
                item = self.context.direct_item_at_scene_pos(point)
                if item is not None:
                    targets[id(item)] = item
        endpoint = self.context.item_at_event(event)
        if endpoint is not None:
            targets[id(endpoint)] = endpoint
        for item in targets.values():
            self._erase_item(item)

    def _erase_item(self, item) -> None:
        if not item_is_in_canvas_scene(self.canvas, item):
            return
        # Erasing starts only once begin_delete_tool_session has returned.
        session = self._delete_session
        assert session is not None
        changed, command = erase_delete_tool_item(
            self.canvas, item, delete_session=session
        )
        if not changed:
            return
        if command is not None:
            self._commands.append(command)
        self._changed = True


__all__ = ["ColorTool", "DeleteTool", "FlipTool"]
