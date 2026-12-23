from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest import mock

from chemvas.ui.window import main_window_action_availability_service as module
from chemvas.ui.window.main_window_action_availability_service import (
    MainWindowActionAvailabilityService,
)
from chemvas.ui.window.main_window_ports import EditCommandAvailability

if TYPE_CHECKING:
    import pytest


def _action():
    return SimpleNamespace(setEnabled=mock.Mock())


def _patch_ports(monkeypatch: pytest.MonkeyPatch, **ports) -> None:
    monkeypatch.setattr(
        module, "text_history_availability_for_window", lambda window: None
    )
    for name, port in ports.items():
        monkeypatch.setattr(module, name, port)


def test_update_action_availability_sets_history_actions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    undo_action = _action()
    redo_action = _action()
    canvas = object()
    history = SimpleNamespace(
        can_undo=mock.Mock(return_value=True), can_redo=mock.Mock(return_value=False)
    )
    history_service_for_window = mock.Mock(return_value=history)
    active_canvas_or_none_for_window = mock.Mock(return_value=canvas)
    window = SimpleNamespace(
        ui_references=SimpleNamespace(
            undo_action=undo_action,
            redo_action=redo_action,
            grid_snap_action=None,
            edit_actions={},
            transform_buttons=[],
            layout_controls=[],
        )
    )
    _patch_ports(
        monkeypatch,
        history_service_for_window=history_service_for_window,
        active_canvas_or_none_for_window=active_canvas_or_none_for_window,
    )
    service = MainWindowActionAvailabilityService()

    service.update_action_availability(window)

    active_canvas_or_none_for_window.assert_called_once_with(window)
    history_service_for_window.assert_called_once_with(window)
    undo_action.setEnabled.assert_called_once_with(True)
    redo_action.setEnabled.assert_called_once_with(False)


def test_update_action_availability_handles_missing_canvas_and_actions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    history_service_for_window = mock.Mock()
    active_canvas_or_none_for_window = mock.Mock(return_value=None)
    window = SimpleNamespace(
        ui_references=SimpleNamespace(
            undo_action=None,
            redo_action=None,
            grid_snap_action=None,
            edit_actions={},
            transform_buttons=[],
            layout_controls=[],
        )
    )
    _patch_ports(
        monkeypatch,
        history_service_for_window=history_service_for_window,
        active_canvas_or_none_for_window=active_canvas_or_none_for_window,
    )
    service = MainWindowActionAvailabilityService()

    service.update_action_availability(window)

    active_canvas_or_none_for_window.assert_called_once_with(window)
    history_service_for_window.assert_not_called()


def test_update_action_availability_applies_edit_command_availability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    keys = (
        "group",
        "ungroup",
        "flip_horizontal",
        "flip_vertical",
        "rotate",
        "bring_to_front",
        "send_to_back",
        "image_properties",
    )
    actions = {key: _action() for key in keys}
    window = SimpleNamespace(
        ui_references=SimpleNamespace(
            undo_action=None,
            redo_action=None,
            grid_snap_action=None,
            edit_actions=actions,
            transform_buttons=[],
            layout_controls=[],
        )
    )
    availability = mock.Mock(
        return_value=EditCommandAvailability(
            ungroup=True, transform=True, image_properties=True
        )
    )
    _patch_ports(
        monkeypatch,
        active_canvas_or_none_for_window=mock.Mock(return_value=None),
        edit_command_availability_for_window=availability,
    )

    MainWindowActionAvailabilityService().update_action_availability(window)

    availability.assert_called_once_with(window)
    enabled = {
        key for key, action in actions.items() if action.setEnabled.call_args.args[0]
    }
    assert enabled == {
        "ungroup",
        "flip_horizontal",
        "flip_vertical",
        "rotate",
        "image_properties",
    }
    for action in actions.values():
        action.setEnabled.assert_called_once()


def test_update_action_availability_skips_edit_commands_without_actions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = SimpleNamespace(
        ui_references=SimpleNamespace(
            undo_action=None,
            redo_action=None,
            grid_snap_action=None,
            edit_actions={},
            transform_buttons=[],
            layout_controls=[],
        )
    )
    availability = mock.Mock()
    _patch_ports(
        monkeypatch,
        active_canvas_or_none_for_window=mock.Mock(return_value=None),
        edit_command_availability_for_window=availability,
    )

    MainWindowActionAvailabilityService().update_action_availability(window)

    availability.assert_not_called()
