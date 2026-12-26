from __future__ import annotations

from typing import TYPE_CHECKING

from chemvas.ui.window.main_window_config import ORBITAL_PHASE_SPECS
from chemvas.ui.window.main_window_ports import (
    active_tool_name_for_window,
    prepare_document_edit_for_window,
    tool_mode_controller_for_window,
)
from chemvas.ui.window.main_window_toolbar_logic import (
    arrow_preset_from_label,
    bond_style_from_label,
    orbital_type_from_label,
)

if TYPE_CHECKING:
    from chemvas.ui.window.main_window_like import MainWindowLike


class MainWindowToolStateService:
    """Translate tool choices and reflect the canvas's one completed update.

    CanvasToolModeController owns mode changes and publishes their result. UI
    commands never refresh again after that callback; direct canvas changes and
    tab activation use the same reflection path.
    """

    def __init__(
        self,
        *,
        status_service,
        refresh_context_bar_for_window,
    ) -> None:
        self._status = status_service
        self._refresh_context_bar_for_window = refresh_context_bar_for_window

    def _tool_mode_controller(self, window: MainWindowLike):
        return tool_mode_controller_for_window(window)

    def set_bond_style(self, window: MainWindowLike, value: str) -> None:
        style, order = bond_style_from_label(value)
        self._tool_mode_controller(window).set_bond_style(style, order)

    def sync_tool_actions_from_canvas(self, window: MainWindowLike) -> None:
        window.runtime_state.clear_context_bar_page_override()
        active = active_tool_name_for_window(window)
        action = (
            window.ui_references.tool_action_for_key(active)
            if active is not None
            else None
        )
        if action is not None:
            action.setChecked(True)
        self._status.show_active_tool_hint(window)
        self._refresh_context_bar_for_window(window)

    def show_context_page(self, window: MainWindowLike, page_key: str) -> None:
        window.runtime_state.set_context_bar_page_override(page_key)
        action = window.ui_references.tool_action_for_key(page_key)
        if action is not None and action.isCheckable():
            action.setChecked(True)
        self._status.show_active_tool_hint(window)
        self._refresh_context_bar_for_window(window)

    def set_tool_with_status(
        self, window: MainWindowLike, tool: str, reset_bond_style: bool = True
    ) -> None:
        controller = self._tool_mode_controller(window)
        if tool == "mark":
            controller.set_mark_kind("plus")
        elif tool == "bond" and reset_bond_style:
            self.set_bond_style(window, "Single")
        else:
            controller.set_tool(tool)

    def show_rotate_options(self, window: MainWindowLike) -> None:
        # Select owns the angle field. Keep typed digits away from the
        # drawing's atom and bond shortcuts until the angle is submitted.
        if active_tool_name_for_window(window) == "select":
            # Restarting Select would rebuild its outline and forget the pivot
            # of the preceding rotation, even though the selection is unchanged.
            prepare_document_edit_for_window(window)
            self.sync_tool_actions_from_canvas(window)
        else:
            self.set_tool_with_status(window, "select")
        angle = window.ui_references.rotate_angle_input
        if angle is not None:
            angle.setFocus()
            angle.selectAll()

    def set_mark_kind(self, window: MainWindowLike, kind: str) -> None:
        self._tool_mode_controller(window).set_mark_kind(kind)

    def set_arrow_type(self, window: MainWindowLike, kind: str) -> None:
        self._tool_mode_controller(window).set_arrow_type(kind)

    def set_bracket_type(self, window: MainWindowLike, value: str) -> None:
        self._tool_mode_controller(window).set_bracket_type(value)

    def set_orbital_type(self, window: MainWindowLike, value: str) -> None:
        self._tool_mode_controller(window).set_orbital_type(
            orbital_type_from_label(value)
        )

    def set_orbital_phase(self, window: MainWindowLike, value: str) -> None:
        self._tool_mode_controller(window).set_orbital_phase_enabled(
            dict(ORBITAL_PHASE_SPECS)[value]
        )

    def set_shape_type(self, window: MainWindowLike, value: str) -> None:
        self._tool_mode_controller(window).set_shape_type(value)

    def set_shape_stroke(self, window: MainWindowLike, value: str) -> None:
        self._tool_mode_controller(window).set_shape_stroke(value)

    def set_line_kind(self, window: MainWindowLike, value: str) -> None:
        self._tool_mode_controller(window).set_line_kind(value)

    def set_arrow_preset(self, window: MainWindowLike, value: str) -> None:
        width, head = arrow_preset_from_label(value)
        controller = self._tool_mode_controller(window)
        controller.set_arrow_style(width, head)


__all__ = ["MainWindowToolStateService"]
