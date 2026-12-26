"""Selection transforms stay in sync across the Edit menu and Select page."""

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenuBar, QSpinBox, QToolButton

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


@pytest.mark.parametrize("tool", ["bond", "select"])
def test_rotate_menu_takes_an_angle_without_sending_digits_to_the_drawing(
    drawing, tool
):
    window, canvas = drawing
    canvas.services.tool_mode_controller.set_tool(tool)
    populate(canvas, "bond")
    canvas.services.selection.select_all()
    canvas.setFocus()
    history = canvas.services.history_service.state.history
    size = len(history)

    def positions():
        return [(atom.x, atom.y) for atom in canvas.model.atoms.values()]

    before = positions()
    _menu_action(window, "Edit", "Rotate...").trigger()
    QApplication.processEvents()
    angle = window.findChild(QSpinBox, "rotateAngleInput")
    assert angle.hasFocus()
    QTest.keyClicks(QApplication.focusWidget(), "90")
    assert angle.value() == 90
    assert positions() == before
    assert len(history) == size
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Return)
    QApplication.processEvents()
    assert canvas.hasFocus()
    assert len(history) == size + 1
    assert len(canvas.model.bonds) == 1
    (x0, y0), (x1, y1) = positions()
    (u0, v0), (u1, v1) = before
    assert abs(x1 - x0) == pytest.approx(abs(v1 - v0))
    assert abs(y1 - y0) == pytest.approx(abs(u1 - u0))
    QTest.keyClick(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert positions() == before


@pytest.mark.parametrize("finish", ["cancel", "button"])
def test_leaving_angle_input_returns_shortcuts_to_the_canvas(drawing, finish):
    window, canvas = drawing
    populate(canvas, "bond")
    canvas.services.selection.select_all()
    _menu_action(window, "Edit", "Rotate...").trigger()
    QApplication.processEvents()
    angle = window.findChild(QSpinBox, "rotateAngleInput")
    history = canvas.services.history_service.state.history
    size = len(history)
    QTest.keyClicks(angle, "60")
    if finish == "cancel":
        QTest.keyClick(angle, Qt.Key.Key_Escape)
    else:
        button = window.findChild(QToolButton, "rotateApplyButton")
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert len(history) == size + 1
    QApplication.processEvents()
    assert canvas.hasFocus()
    if finish == "button":
        QTest.keyClick(
            QApplication.focusWidget(),
            Qt.Key.Key_Z,
            Qt.KeyboardModifier.ControlModifier,
        )
    assert len(history) == size
