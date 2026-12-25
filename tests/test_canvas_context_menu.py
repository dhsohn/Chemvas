"""Right-clicking the real canvas offers edit commands for what was clicked."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPointF, Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu

from chemvas.bootstrap.main_window import build_main_window
from chemvas.ui.selection.selection_queries import selected_scene_items_for
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    set_zoom_percent_for_window,
)

UPPER_ARROW = QPointF(0, 60)
LOWER_ARROW = QPointF(0, 100)
BOND = QPointF(0, -60)
BLANK = QPointF(-150, 0)


@pytest.fixture
def drawing(qt_application):
    window = build_main_window()
    window.resize(1100, 760)
    window.show()
    assert QTest.qWaitForWindowExposed(window, 5000)
    canvas = active_canvas_for_window(window)
    set_zoom_percent_for_window(window, 150)
    canvas.centerOn(0, 0)
    atoms = canvas.services.canvas_atom_mutation_service
    first, second = atoms.add_atom("C", -20, -60), atoms.add_atom("C", 20, -60)
    canvas.services.canvas_bond_mutation_service.add_bond(first, second)
    canvas.services.tool_mode_controller.set_tool("arrow")
    for center in (UPPER_ARROW, LOWER_ARROW):
        _drag(canvas, center + QPointF(-50, 0), center + QPointF(50, 0))
    canvas.services.tool_mode_controller.set_tool("select")
    yield window, canvas
    window.services.canvas_document_service.mark_clean(canvas)
    window.close()
    qt_application.processEvents()


def _drag(canvas, start, end):
    left = Qt.MouseButton.LeftButton
    view = canvas.viewport()
    QTest.mousePress(view, left, pos=canvas.mapFromScene(start))
    QTest.mouseMove(view, canvas.mapFromScene(end), delay=20)
    QTest.mouseRelease(view, left, pos=canvas.mapFromScene(end))


def _state(canvas):
    return canvas.services.canvas_document_session_service.snapshot_state()


def _kinds(canvas):
    return sorted(
        item.data(0) for item in selected_scene_items_for(canvas, excluded_kinds=set())
    )


def _right_click(canvas, scene_pos, choose=None):
    """Right-click, optionally run one command, and return the menu's labels."""
    seen: list[str] = []

    def answer() -> None:
        menu = QApplication.activePopupWidget()
        if not isinstance(menu, QMenu):
            return
        actions = [action for action in menu.actions() if not action.isSeparator()]
        # The keys are only drawn: a real shortcut would steal them.
        assert all(action.shortcut().isEmpty() for action in actions)
        labels = [action.text().split("\t")[0] for action in actions]
        seen.extend(labels)
        menu.close()
        if choose is not None:
            actions[labels.index(choose)].trigger()

    QTimer.singleShot(50, answer)
    QTest.mouseClick(
        canvas.viewport(),
        Qt.MouseButton.RightButton,
        pos=canvas.mapFromScene(scene_pos),
    )
    QTest.qWait(80)
    return seen


def test_click_inside_a_selection_keeps_all_of_it(drawing):
    _window, canvas = drawing
    canvas.services.selection.select_all()
    selected = _kinds(canvas)
    before = _state(canvas)
    labels = _right_click(canvas, UPPER_ARROW)
    assert labels[:4] == ["Cut", "Copy", "Paste", "Delete"]
    assert {"Group", "Flip Horizontal", "Align", "Distribute"} <= set(labels)
    assert "Arrow Labels..." not in labels
    assert _kinds(canvas) == selected
    assert _state(canvas) == before


def test_click_on_an_unselected_object_selects_only_that_object(drawing):
    _window, canvas = drawing
    _right_click(canvas, UPPER_ARROW)
    upper = selected_scene_items_for(canvas, excluded_kinds=set())
    labels = _right_click(canvas, LOWER_ARROW)
    lower = selected_scene_items_for(canvas, excluded_kinds=set())
    assert len(upper) == len(lower) == 1
    assert upper != lower
    assert "Arrow Labels..." in labels
    assert not {"Group", "Align", "Distribute"} & set(labels)


def test_click_on_blank_canvas_clears_the_selection(drawing):
    _window, canvas = drawing
    canvas.services.selection.select_all()
    assert _right_click(canvas, BLANK) == ["Paste", "Select All", "Fit to Window"]
    assert _kinds(canvas) == []
    _right_click(canvas, BLANK, "Select All")
    assert _kinds(canvas).count("arrow") == 2


def test_delete_is_one_undo_step(drawing):
    _window, canvas = drawing
    before = _state(canvas)
    _right_click(canvas, UPPER_ARROW, "Delete")
    assert len(_state(canvas)["arrows"]) == len(before["arrows"]) - 1
    canvas.services.history_service.undo()
    assert _state(canvas) == before


def test_group_then_ungroup(drawing):
    _window, canvas = drawing
    canvas.services.selection.select_all()
    _right_click(canvas, UPPER_ARROW, "Group")
    labels = _right_click(canvas, UPPER_ARROW, "Ungroup")
    assert "Group" not in labels
    assert "Group" in _right_click(canvas, UPPER_ARROW)


def test_double_bond_positions_come_before_the_edit_commands(drawing):
    _window, canvas = drawing
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    labels = _right_click(canvas, BOND, "Outward")
    assert labels.index("Outward") < labels.index("Cut")
    assert canvas.model.bonds[0].style == "double_outer"


def test_drawing_tool_stays_active_and_draws_nothing(drawing):
    _window, canvas = drawing
    canvas.services.tool_mode_controller.set_tool("bond")
    before = _state(canvas)
    assert "Cut" in _right_click(canvas, UPPER_ARROW)
    assert canvas.services.tool_controller.active.name == "bond"
    assert _state(canvas) == before


def test_menu_acts_on_the_object_after_note_editing(drawing):
    _window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(-150, -100), "Caption")
    controller.begin_note_edit(note)
    before = len(_state(canvas)["arrows"])
    _right_click(canvas, UPPER_ARROW, "Delete")
    assert not note.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable
    assert note.toPlainText() == "Caption"
    assert len(_state(canvas)["arrows"]) == before - 1


def test_note_being_edited_keeps_its_own_text_menu(drawing):
    _window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(-150, -100), "Caption")
    controller.begin_note_edit(note)
    center = note.sceneBoundingRect().center()
    assert "Flip Horizontal" not in _right_click(canvas, center)
    assert note.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable


@pytest.mark.parametrize(
    ("field", "stepper"),
    [("bondLengthInput", "bondLengthStepper"), ("rotateAngleInput", "rotateStepper")],
)
def test_number_field_holds_its_arrows(drawing, field, stepper):
    from PyQt6.QtWidgets import QAbstractSpinBox, QFrame, QToolButton

    window, _canvas = drawing
    spin = window.findChild(QAbstractSpinBox, field)
    arrows = spin.findChild(QFrame, stepper)
    assert spin.rect().contains(arrows.geometry())
    # The number keeps clear of the arrows.
    assert spin.lineEdit().geometry().right() <= arrows.geometry().left()
    before = spin.value()
    arrows.findChildren(QToolButton)[0].click()
    assert spin.value() > before
