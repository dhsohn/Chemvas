"""The options bar shows what is active and hands the keyboard back."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QColorDialog, QLabel, QLineEdit, QToolButton

from chemvas.bootstrap.main_window import build_main_window
from chemvas.ui.window.main_window_ports import active_canvas_for_window
from tests.gui_workflow_support import _tool


@pytest.fixture
def window(qt_application):
    window = build_main_window()
    window.show()
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window, 5000)
    yield window
    window.deleteLater()


def _active_presets(window) -> list[str]:
    presets = window.services.context_bar_service._arrow_presets
    return [label for label, button in presets.items() if button.isChecked()]


def test_arrow_page_shows_the_preset_in_use(window):
    canvas = active_canvas_for_window(window)
    presets = window.services.context_bar_service._arrow_presets
    _tool(window, "arrow")
    assert _active_presets(window) == ["Default"]
    presets["Bold"].click()
    assert _active_presets(window) == ["Bold"]
    presets["Bold"].click()
    assert _active_presets(window) == ["Bold"]
    canvas.services.history_service.undo()
    assert _active_presets(window) == ["Default"]
    window.services.context_bar_service._arrow_width_slider.setValue(33)
    assert _active_presets(window) == []


def test_custom_color_is_shown_on_the_button_that_chose_it(window, monkeypatch):
    _tool(window, "color")
    more = window.findChild(QToolButton, "color_more_colors")
    asked = []

    def choose(initial, *_args):
        asked.append(initial.name())
        return type(initial)("#123456")

    monkeypatch.setattr(QColorDialog, "getColor", choose)
    assert more.icon().isNull()
    more.click()
    QTest.qWait(1)
    assert not more.icon().isNull()
    more.click()
    assert asked == ["#000000", "#123456"]
    swatch = window.services.context_bar_service._color_page.buttons["#d84a3a"]
    swatch.click()
    QTest.qWait(1)
    assert more.icon().isNull()
    assert swatch.isChecked()
    # A canvas without a color starts the dialog from black again.
    window.services.context_bar_service._color_page.reflect(None)
    more.click()
    assert asked[-1] == "#000000"


def test_ring_fill_does_not_claim_a_current_color(window, monkeypatch):
    # It colors the selected rings; nothing keeps the color afterwards.
    _tool(window, "ring_fill")
    more = window.findChild(QToolButton, "ring_fill_more_colors")
    monkeypatch.setattr(
        QColorDialog, "getColor", lambda initial, *_args: type(initial)("#123456")
    )
    more.click()
    QTest.qWait(1)
    assert more.icon().isNull()


@pytest.mark.parametrize(
    "tool, name", [("bond", "bondLengthInput"), ("text", "atomInput")]
)
def test_enter_in_a_field_returns_the_keyboard_to_the_drawing(window, tool, name):
    canvas = active_canvas_for_window(window)
    _tool(window, tool)
    if tool == "bond":
        field = window.services.context_bar_service._bond_length_spin
        assert field.objectName() == name
    else:
        field = window.findChild(QLineEdit, name)
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, "25")
    assert field.hasFocus()
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert canvas.hasFocus()
    if tool == "bond":
        assert canvas.renderer.style.bond_length_px == 25


def test_captions_are_equally_wide_and_not_cut(window):
    captions = window.findChildren(QLabel, "toolbarSectionLabel")
    assert len(captions) > 10
    assert len({caption.minimumWidth() for caption in captions}) == 1
    for caption in captions:
        caption.ensurePolished()
        assert caption.sizeHint().width() <= caption.minimumWidth(), caption.text()
