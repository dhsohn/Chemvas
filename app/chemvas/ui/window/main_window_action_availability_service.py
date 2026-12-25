from __future__ import annotations

from typing import TYPE_CHECKING

from chemvas.ui.window.main_window_ports import (
    active_canvas_or_none_for_window,
    edit_command_availability_for_window,
    history_service_for_window,
    text_history_availability_for_window,
)

if TYPE_CHECKING:
    from chemvas.ui.window.main_window_like import MainWindowLike


class MainWindowActionAvailabilityService:
    def update_action_availability(self, window: MainWindowLike) -> None:
        canvas = active_canvas_or_none_for_window(window)
        text_history = text_history_availability_for_window(window)
        if text_history is not None:
            can_undo, can_redo = text_history
        else:
            history_service = (
                history_service_for_window(window) if canvas is not None else None
            )
            can_undo = (
                history_service.can_undo() if history_service is not None else False
            )
            can_redo = (
                history_service.can_redo() if history_service is not None else False
            )

        for action, enabled in (
            (window.ui_references.undo_action, can_undo),
            (window.ui_references.redo_action, can_redo),
        ):
            if action is not None:
                action.setEnabled(enabled)

        edit_actions = window.ui_references.edit_actions
        transform_buttons = window.ui_references.transform_buttons
        if edit_actions or transform_buttons:
            availability = edit_command_availability_for_window(window)
            states = {
                "cut": availability.selection,
                "copy": availability.selection,
                "delete": availability.selection,
                "group": availability.group,
                "ungroup": availability.ungroup,
                "flip_horizontal": availability.transform,
                "flip_vertical": availability.transform,
                "rotate": availability.transform,
                "bring_to_front": availability.stack,
                "send_to_back": availability.stack,
                "image_properties": availability.image_properties,
            }
            for key, action in edit_actions.items():
                action.setEnabled(states[key])
            for button in transform_buttons:
                button.setEnabled(availability.transform)

        controls = window.ui_references.layout_controls
        if controls:
            count = (
                len(canvas.services.scene_transform_controller.alignment_objects())
                if canvas is not None
                else 0
            )
            for control, minimum, hint in controls:
                enabled = count >= minimum
                control.setEnabled(enabled)
                tooltip = (
                    hint
                    if enabled
                    else f"{hint} — Select at least {minimum} objects ({count} selected). Molecules and groups each count as one."
                )
                control.setToolTip(tooltip)
                control.setStatusTip(tooltip)

    def sync_grid_snap_action(self, window: MainWindowLike) -> None:
        """Show the grid state of the canvas the user is actually looking at."""
        action = window.ui_references.grid_snap_action
        if action is None:
            return
        canvas = active_canvas_or_none_for_window(window)
        enabled = (
            canvas.runtime_state.tool_settings_state.grid_snap_enabled
            if canvas is not None
            else False
        )
        blocked = action.blockSignals(True)
        action.setChecked(enabled)
        action.blockSignals(blocked)


__all__ = ["MainWindowActionAvailabilityService"]
