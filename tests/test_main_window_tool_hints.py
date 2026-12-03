import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from chemvas.ui.window.main_window_config import TOOL_HINTS
from chemvas.ui.window.main_window_ports import (
    active_tool_name_for_window,
    select_all_for_window,
    set_zoom_percent_for_window,
    tool_mode_controller_for_window,
)
from tests.gui_workflow_support import _key, _tool
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


@pytest.mark.parametrize(
    ("initial", "key", "modifiers", "expected_tool"),
    [
        ("bond", Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, "select"),
        ("arrow", Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier, "select"),
        ("bond", Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier, "select"),
        ("select", Qt.Key.Key_X, Qt.KeyboardModifier.NoModifier, "bond"),
        ("select", Qt.Key.Key_E, Qt.KeyboardModifier.NoModifier, "arrow"),
        ("select", Qt.Key.Key_T, Qt.KeyboardModifier.NoModifier, "note"),
        ("select", Qt.Key.Key_J, Qt.KeyboardModifier.NoModifier, "benzene"),
    ],
)
def test_canvas_shortcuts_refresh_tool_hint(
    drawing, initial, key, modifiers, expected_tool
):
    window, canvas = drawing
    _tool(window, initial)
    canvas.setFocus()
    QApplication.processEvents()

    _key(canvas, key, modifiers)

    assert active_tool_name_for_window(window) == expected_tool
    assert window.statusBar().currentMessage() == TOOL_HINTS[expected_tool]


def test_select_all_action_refreshes_tool_hint(drawing):
    window, canvas = drawing
    _tool(window, "bond")
    canvas.setFocus()

    select_all_for_window(window)

    assert active_tool_name_for_window(window) == "select"
    hint = window.statusBar().currentMessage()
    assert "Backspace" in hint and "Delete" in hint


def test_inactive_canvas_cannot_replace_active_tool_hint(drawing):
    window, _canvas = drawing
    _tool(window, "bond")
    first_controller = tool_mode_controller_for_window(window)
    window.services.canvas_document_service.new_canvas(window)
    _tool(window, "note")

    first_controller.set_arrow_type("normal")

    assert active_tool_name_for_window(window) == "note"
    assert window.statusBar().currentMessage() == TOOL_HINTS["note"]
    window.tab_references.canvas_tabs.setCurrentIndex(0)
    QApplication.processEvents()
    assert active_tool_name_for_window(window) == "arrow"
    assert window.statusBar().currentMessage() == TOOL_HINTS["arrow"]


def test_zoom_and_selection_updates_preserve_operation_feedback(drawing):
    window, _canvas = drawing
    window.statusBar().showMessage("Saved drawing", 5000)

    set_zoom_percent_for_window(window, 125)
    window.services.active_canvas_ui_service.handle_selection_info(window)

    assert window.statusBar().currentMessage() == "Saved drawing"
