"""Selection transforms stay in sync across the Edit menu and Select page."""

from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QMenuBar, QSpinBox, QToolButton

from chemvas.ui.window.main_window_ports import active_tool_name_for_window
from tests.gui_workflow_support import _click, populate
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


def _menu_action(window, menu_title: str, text: str):
    menu_bar = window.findChild(QMenuBar)
    menu = next(a.menu() for a in menu_bar.actions() if a.text() == menu_title)
    return next(a for a in menu.actions() if a.text().split("\t")[0] == text)


def test_edit_rotate_switches_the_canvas_to_the_select_tool(drawing):
    window, canvas = drawing
    canvas.services.tool_mode_controller.set_tool("bond")
    rotate = _menu_action(window, "Edit", "Rotate...")
    angle = window.findChild(QSpinBox, "rotateAngleInput")
    assert angle is not None

    def assert_transforms_enabled(enabled: bool) -> None:
        for label, name in (
            ("Flip Horizontal", "flip_horizontal_button"),
            ("Flip Vertical", "flip_vertical_button"),
            ("Rotate...", "rotateApplyButton"),
        ):
            button = window.findChild(QToolButton, name)
            assert button is not None
            assert button.isEnabled() == enabled, name
            assert _menu_action(window, "Edit", label).isEnabled() == enabled, label
        assert angle.isEnabled()

    assert_transforms_enabled(False)
    populate(canvas, "bond")
    canvas.services.selection.select_all()
    assert_transforms_enabled(True)
    assert active_tool_name_for_window(window) == "bond"
    rotate.trigger()

    assert active_tool_name_for_window(window) == "select"
    rotate_button = window.findChild(QToolButton, "rotateApplyButton")
    assert rotate_button is not None
    assert rotate_button.isVisibleTo(window)
    _click(canvas, QPointF(160, 100))
    assert_transforms_enabled(False)
