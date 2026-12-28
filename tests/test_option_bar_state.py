"""The options bar shows what is active and hands the keyboard back."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QColorDialog,
    QLabel,
    QLineEdit,
    QTabWidget,
    QToolButton,
)

from chemvas.bootstrap.main_window import build_main_window
from chemvas.ui.canvas.input_view_access import set_zoom_for
from chemvas.ui.window.main_window_ports import active_canvas_for_window
from tests.gui_workflow_support import _click, _tool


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


def test_escape_in_length_discards_the_resize_and_keeps_redo(window):
    canvas = active_canvas_for_window(window)
    _tool(window, "bond")
    _click(canvas, QPointF(0, 0))
    assert canvas.model.atoms
    history = canvas.services.history_service
    geometry = canvas.services.geometry_controller
    geometry.set_bond_length(24.125)
    geometry.set_bond_length(30)
    history.undo()
    assert history.can_redo()
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    stacks = history.capture_stack_snapshot()
    field = window.services.context_bar_service._bond_length_spin
    QTest.mouseMove(field)
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, "42")
    assert field.value() == 42 and snapshot() == before
    QTest.keyClick(field, Qt.Key.Key_Escape)
    assert canvas.hasFocus() and field.value() == 24.125
    QTest.keyClick(window.focusWidget(), Qt.Key.Key_A)
    assert canvas.services.tool_controller.active.name == "text"
    assert snapshot() == before
    history.verify_stack_snapshot(stacks)
    history.redo()
    assert canvas.renderer.style.bond_length_px == 30


@pytest.mark.parametrize("previous", ["Br", "OTs"])
def test_escape_in_atom_input_restores_the_previous_choice_and_tool_keys(
    window, previous
):
    canvas = active_canvas_for_window(window)
    _tool(window, "text")
    field = window.findChild(QLineEdit, "atomInput")
    if previous == "Br":
        button = next(
            b
            for b in field.parentWidget().findChildren(QToolButton)
            if b.text() == previous
        )
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    else:
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, previous)
        QTest.keyClick(field, Qt.Key.Key_Return)
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, "OMe")
    assert canvas.runtime_state.tool_settings_state.atom_symbol == "OMe"
    QTest.keyClick(field, Qt.Key.Key_Escape)
    assert canvas.hasFocus()
    assert field.text() == previous
    assert _marked_atoms(window) == (["Br"] if previous == "Br" else [])
    QTest.keyClick(window.focusWidget(), Qt.Key.Key_X)
    assert canvas.services.tool_controller.active.name == "bond"
    assert canvas.runtime_state.tool_settings_state.atom_symbol == previous


def test_captions_are_equally_wide_and_not_cut(window):
    captions = window.findChildren(QLabel, "toolbarSectionLabel")
    assert len(captions) > 10
    assert len({caption.minimumWidth() for caption in captions}) == 1
    for caption in captions:
        caption.ensurePolished()
        assert caption.sizeHint().width() <= caption.minimumWidth(), caption.text()


def _marked_atoms(window) -> list[str]:
    segments = window.findChild(QLineEdit, "atomInput").parentWidget()
    return [
        button.text()
        for button in segments.findChildren(QToolButton)
        if button.isChecked()
    ]


def test_atom_buttons_and_field_name_the_same_symbol(window):
    canvas = active_canvas_for_window(window)
    _tool(window, "text")
    field = window.findChild(QLineEdit, "atomInput")
    buttons = {
        button.text(): button
        for button in field.parentWidget().findChildren(QToolButton)
    }
    settings = canvas.runtime_state.tool_settings_state
    assert _marked_atoms(window) == ["C"]
    # A second click on the same element must not clear it.
    for _ in range(2):
        buttons["Br"].click()
        assert field.text() == settings.atom_symbol == "Br"
        assert _marked_atoms(window) == ["Br"]
    field.setText("OMe")
    assert settings.atom_symbol == "OMe"
    assert _marked_atoms(window) == []
    field.setText("N")
    assert _marked_atoms(window) == ["N"]


def test_atom_buttons_follow_the_canvas_in_front(window):
    _tool(window, "text")
    first = active_canvas_for_window(window)
    window.findChild(QLineEdit, "atomInput").setText("Cl")
    window.services.canvas_document_service.new_canvas(window)
    second = active_canvas_for_window(window)
    assert second is not first
    _tool(window, "text")
    window.findChild(QLineEdit, "atomInput").setText("S")
    window.findChild(QTabWidget, "canvasTabs").setCurrentIndex(0)
    QTest.qWait(1)
    assert active_canvas_for_window(window) is first
    assert _marked_atoms(window) == ["Cl"]


def test_ring_options_draw_a_flat_cyclohexane(window):
    _tool(window, "benzene")
    buttons = window.services.context_bar_service._ring_buttons
    buttons[(6, "regular")].click()
    state = active_canvas_for_window(window).runtime_state.insert_state
    assert (state.template_ring_size, state.template_ring_style) == (6, "regular")
    assert buttons[(6, "regular")].isChecked()
    assert not buttons[(6, "benzene")].isChecked()


@pytest.mark.parametrize(
    "dx,dy,expected",
    [
        (0.0, 0.0, ["Cl", "C"]),
        (0.75, 0.15, ["C", "Cl"]),
        (0.5, 0.575, ["C", "C", "Cl"]),
        (0.0, 0.7, ["C", "C", "Cl"]),
    ],
)
def test_atom_tool_click_matches_structure_highlight(window, dx, dy, expected):
    canvas = active_canvas_for_window(window)
    _tool(window, "bond")
    _click(canvas, QPointF())
    set_zoom_for(canvas, 4)
    canvas.centerOn(0, 0)
    first, second = canvas.model.atoms.values()
    direction = QPointF(second.x - first.x, second.y - first.y)
    point = (
        QPointF(first.x, first.y)
        + dx * direction
        + dy * QPointF(-direction.y(), direction.x())
    )
    _tool(window, "text")
    field = window.findChild(QLineEdit, "atomInput")
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, "Cl")
    QTest.keyClick(field, Qt.Key.Key_Return)
    QTest.mouseMove(canvas.viewport(), canvas.mapFromScene(point))
    hit = canvas.services.selection.preferred_structure_hit_at_scene_pos(point)
    assert (hit is None) == (len(expected) == 3)
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    _click(canvas, point)
    assert [atom.element for atom in canvas.model.atoms.values()] == expected
    after = snapshot()
    history = canvas.services.history_service
    history.undo()
    assert snapshot() == before
    history.redo()
    assert snapshot() == after


@pytest.mark.parametrize("move", [False, True])
def test_atom_tool_respects_foreground_note(window, move):
    canvas = active_canvas_for_window(window)
    _tool(window, "bond")
    _click(canvas, QPointF())
    set_zoom_for(canvas, 4)
    canvas.centerOn(0, 0)
    note = canvas.services.note_controller.create_text_note(QPointF(-5, -8), "Caption")
    point = QPointF()
    _tool(window, "text")
    field = window.findChild(QLineEdit, "atomInput")
    field.setText("Cl")
    selection = canvas.services.selection
    assert selection.item_at_scene_pos(point) is note
    if move:
        QTest.mouseMove(canvas.viewport(), canvas.mapFromScene(point))
        hover = canvas.runtime_state.hover_preview_state
        assert (hover.atom_id, hover.bond_id) == (None, None)
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    _click(canvas, point)
    assert [atom.element for atom in canvas.model.atoms.values()] == ["C", "C"]
    assert history.capture_stack_snapshot() == stacks
    assert selection.preferred_structure_item_at_scene_pos(point) is note


@pytest.mark.parametrize("with_bond", [False, True])
def test_bond_tool_respects_foreground_note(window, with_bond):
    canvas = active_canvas_for_window(window)
    _tool(window, "bond")
    if with_bond:
        _click(canvas, QPointF())
    QTest.mouseMove(canvas.viewport(), canvas.mapFromScene(QPointF(-10, 0)))
    note = canvas.services.note_controller.create_text_note(QPointF(-5, -8), "Caption")
    assert canvas.services.selection.item_at_scene_pos(QPointF()) is note
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    QTest.mouseMove(canvas.viewport(), canvas.mapFromScene(QPointF()))
    assert not canvas.runtime_state.hover_preview_state.items
    _click(canvas, QPointF())
    assert snapshot() == before
    _click(canvas, QPointF(0, 60))
    assert len(canvas.model.atoms) == (4 if with_bond else 2)


@pytest.mark.parametrize("x, move", [(0, False), (10, True)])
def test_ring_tool_does_not_attach_through_foreground_note(window, x, move):
    canvas = active_canvas_for_window(window)
    _tool(window, "bond")
    _click(canvas, QPointF())
    set_zoom_for(canvas, 4)
    canvas.centerOn(0, 0)
    note = canvas.services.note_controller.create_text_note(QPointF(-5, -8), "Caption")
    _tool(window, "benzene")
    point = QPointF(x, 0)
    state = canvas.runtime_state.insert_state
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    QTest.mouseMove(canvas.viewport(), canvas.mapFromScene(QPointF(0, 60)))
    assert state.template_preview_items
    assert canvas.services.selection.item_at_scene_pos(point) is note
    if move:
        QTest.mouseMove(canvas.viewport(), canvas.mapFromScene(point))
        assert not state.template_preview_items
    _click(canvas, point)
    assert snapshot() == before
    assert history.capture_stack_snapshot() == stacks
    assert not state.template_preview_items
    assert state.template_active
    _click(canvas, QPointF(0, 60))
    assert len(canvas.model.atoms) == 8
    history.undo()
    assert snapshot() == before


@pytest.mark.parametrize("shift, move", [(False, True), (False, False), (True, False)])
def test_bond_drag_ending_on_note_leaves_structure_unchanged(window, shift, move):
    canvas = active_canvas_for_window(window)
    _tool(window, "bond")
    _click(canvas, QPointF())
    set_zoom_for(canvas, 4)
    canvas.centerOn(0, 0)
    note = canvas.services.note_controller.create_text_note(QPointF(-5, -8), "Caption")
    assert canvas.services.selection.item_at_scene_pos(QPointF()) is note
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    view = canvas.viewport()
    start = canvas.mapFromScene(QPointF(-70 if shift else -20, 0))
    end = canvas.mapFromScene(QPointF())
    button = Qt.MouseButton.LeftButton
    modifiers = (
        Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
    )
    QTest.mousePress(view, button, modifiers, start)
    if move:
        QTest.mouseMove(view, end)
    QTest.mouseRelease(view, button, modifiers, end)
    assert snapshot() == before
    assert history.capture_stack_snapshot() == stacks
    _click(canvas, QPointF(0, 60))
    assert len(canvas.model.atoms) == 4
    history.undo()
    assert snapshot() == before


def test_bond_drag_resumes_after_leaving_note(window):
    canvas = active_canvas_for_window(window)
    _tool(window, "bond")
    set_zoom_for(canvas, 4)
    canvas.centerOn(0, 0)
    canvas.services.note_controller.create_text_note(QPointF(-5, -8), "Caption")
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    view = canvas.viewport()
    button = Qt.MouseButton.LeftButton
    start = canvas.mapFromScene(QPointF(-20, 0))
    end = canvas.mapFromScene(QPointF(-20, 20))
    QTest.mousePress(view, button, pos=start)
    QTest.mouseMove(view, canvas.mapFromScene(QPointF()))
    QTest.mouseMove(view, end)
    QTest.mouseRelease(view, button, pos=end)
    first, second = canvas.model.atoms.values()
    assert (first.x, first.y, second.x, second.y) == pytest.approx((-20, 0, -20, 20))
    canvas.services.history_service.undo()
    assert snapshot() == before


@pytest.mark.parametrize("tool", ["text", "bond", "benzene", "mark"])
def test_structure_tools_do_not_edit_through_arrow_label(window, tool):
    canvas = active_canvas_for_window(window)
    set_zoom_for(canvas, 4)
    canvas.centerOn(0, 0)
    service = canvas.services.scene_decoration_service
    arrow = service.add_arrow(QPointF(-60, 0), QPointF(60, 0), "arrow")
    assert service.set_arrow_labels(arrow, {"above": "THF"})
    (label,) = arrow.childItems()
    rect = label.sceneBoundingRect()
    point = QPointF(rect.center().x(), rect.top() + 4)
    atom = point - QPointF(0, 6)
    canvas.services.structure_build_service.add_bond_between_points(
        atom, atom + QPointF(40, 0), style="single", order=1
    )
    if tool == "mark":
        canvas.services.tool_mode_controller.set_mark_kind("plus")
    else:
        _tool(window, tool)
    if tool == "text":
        window.findChild(QLineEdit, "atomInput").setText("Cl")
    assert canvas.services.selection.item_at_scene_pos(point) is arrow
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    QTest.mouseMove(canvas.viewport(), canvas.mapFromScene(point))
    assert not canvas.runtime_state.hover_preview_state.items
    assert not canvas.runtime_state.insert_state.template_preview_items
    _click(canvas, point)
    assert snapshot() == before
    history.verify_stack_snapshot(stacks)
    if tool == "bond":
        view = canvas.viewport()
        button = Qt.MouseButton.LeftButton
        QTest.mousePress(view, button, pos=canvas.mapFromScene(point - QPointF(20, 0)))
        QTest.mouseRelease(view, button, pos=canvas.mapFromScene(point))
        assert snapshot() == before
        history.verify_stack_snapshot(stacks)
    _click(canvas, QPointF(0, 60))
    assert snapshot() != before
    history.undo()
    assert snapshot() == before
