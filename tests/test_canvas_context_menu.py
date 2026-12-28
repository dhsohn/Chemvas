"""Right-clicking the real canvas offers edit commands for what was clicked."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from PyQt6.QtCore import QEvent, QPointF, Qt, QTimer
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu

from chemvas.bootstrap.main_window import build_main_window
from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for
from chemvas.ui.molecule.atom_label_access import add_or_update_atom_label
from chemvas.ui.scene.scene_decoration_access import add_mark_for_atom_for
from chemvas.ui.selection.selection_queries import (
    selected_ids_for,
    selected_scene_items_for,
)
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    set_zoom_percent_for_window,
)
from tests.document_file_helpers import read_document

UPPER_ARROW = QPointF(0, 60)
LOWER_ARROW = QPointF(0, 100)
BOND = QPointF(0, -60)
BLANK = QPointF(-150, 0)
NOTE_OVER_BOND = QPointF(-8, -62)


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
        if choose is not None and choose in labels:
            actions[labels.index(choose)].trigger()

    QTimer.singleShot(50, answer)
    QTest.mouseClick(
        canvas.viewport(),
        Qt.MouseButton.RightButton,
        pos=canvas.mapFromScene(scene_pos),
    )
    QTest.qWait(80)
    assert choose is None or choose in seen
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
    assert _right_click(canvas, BLANK) == ["Paste Here", "Select All", "Fit to Window"]
    assert _kinds(canvas) == []
    _right_click(canvas, BLANK, "Select All")
    assert _kinds(canvas).count("arrow") == 2


@pytest.mark.parametrize("bitmap", [False, True], ids=["group", "bitmap"])
def test_paste_here_centers_the_copy_and_replays_as_one_edit(drawing, bitmap):
    _window, canvas = drawing
    clipboard = QApplication.clipboard()
    if bitmap:
        image = QImage(36, 20, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.darkBlue)
        clipboard.setImage(image)
    else:
        canvas.services.selection.select_all()
        _right_click(canvas, UPPER_ARROW, "Group")
        assert canvas.services.scene_clipboard_controller.copy_selection_to_clipboard()
    before = _state(canvas)
    target = canvas.mapToScene(canvas.mapFromScene(BLANK))
    try:
        _right_click(canvas, BLANK, "Paste Here")
    finally:
        clipboard.clear()
    pasted = _state(canvas)
    frame = canvas.services.selection.outline_service.current_selection_frame_rect()
    assert (frame.center() - target).manhattanLength() < 0.01
    if bitmap:
        assert len(pasted["images"]) == 1
    else:
        assert len(pasted["arrows"]) == 4
        assert len(pasted["model"]["bonds"]) == 2
        assert len(pasted["groups"]) == 2
    canvas.services.history_service.undo()
    assert _state(canvas) == before
    canvas.services.history_service.redo()
    assert _state(canvas) == pasted


def test_paste_here_keeps_the_copy_on_paper_and_preserves_keyboard_offset(drawing):
    window, canvas = drawing
    set_zoom_percent_for_window(window, 50)
    sheet = sheet_rect_for(canvas)
    target = sheet.topLeft() + QPointF(5, 5)
    canvas.centerOn(target)
    canvas.services.selection.select_all()
    outline = canvas.services.selection.outline_service
    original = outline.current_selection_frame_rect()
    controller = canvas.services.scene_clipboard_controller
    assert controller.copy_selection_to_clipboard()
    try:
        _right_click(canvas, target, "Paste Here")
        frame = outline.current_selection_frame_rect()
        assert (frame.topLeft() - sheet.topLeft()).manhattanLength() < 0.01
        assert canvas.runtime_state.scene_clipboard_state.paste_count == 0
        assert controller.paste_selection_from_clipboard()
        offset = outline.current_selection_frame_rect().center() - original.center()
        assert offset.x() == pytest.approx(offset.y())
        assert offset.x() > 0
        assert canvas.runtime_state.scene_clipboard_state.paste_count == 1
    finally:
        QApplication.clipboard().clear()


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


def test_marquee_commits_the_whole_note_group_only_on_release(drawing):
    _, canvas = drawing
    create = canvas.services.note_controller.create_text_note
    first = create(QPointF(-130, -45), "First")
    second = create(QPointF(60, -45), "Second")
    selection = canvas.services.selection
    selection.select_note(first)
    selection.select_note(second, additive=True)
    point = first.sceneBoundingRect().center()
    _right_click(canvas, point, "Group")
    selection.clear()
    before = _state(canvas)
    rect = first.sceneBoundingRect().adjusted(-8, -8, 8, 8)
    start, end = (
        canvas.mapFromScene(rect.topLeft()),
        canvas.mapFromScene(rect.bottomRight()),
    )
    view = canvas.viewport()
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(view, end, 20)
    assert not second.isSelected()
    QTest.mouseMove(view, start - (end - start), 20)
    assert not _kinds(canvas)
    QTest.mouseMove(view, end, 20)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)

    assert _kinds(canvas) == ["note", "note"]
    _right_click(canvas, point, "Delete")
    assert not _state(canvas)["notes"]
    canvas.services.history_service.undo()
    assert _state(canvas) == before


def test_double_bond_positions_come_before_the_edit_commands(drawing):
    _window, canvas = drawing
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    labels = _right_click(canvas, BOND, "Outward")
    assert labels.index("Outward") < labels.index("Cut")
    assert canvas.model.bonds[0].style == "double_outer"


def test_click_on_the_end_of_a_double_bond_selects_the_bond(drawing):
    _window, canvas = drawing
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    end = QPointF(-20, -60)
    assert "Outward" in _right_click(canvas, end)
    assert set(_kinds(canvas)) == {"bond"}
    canvas.services.selection.clear()
    _right_click(canvas, end, "Delete")
    assert canvas.model.bonds[0] is None


def test_object_over_a_double_bond_gets_its_own_menu(drawing):
    _window, canvas = drawing
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    note = canvas.services.note_controller.create_text_note(
        QPointF(-10, -66), "Caption"
    )
    labels = _right_click(canvas, NOTE_OVER_BOND)
    assert labels[0] == "Cut"
    assert selected_scene_items_for(canvas, excluded_kinds=set()) == [note]


def test_group_is_offered_only_when_it_would_succeed(drawing):
    _window, canvas = drawing
    marks = [
        add_mark_for_atom_for(canvas, atom_id, QPointF(x, -75), kind="plus")
        for atom_id, x in ((0, -20), (1, 20))
    ]
    canvas.services.selection.clear()
    for mark in marks:
        mark.setSelected(True)
    # Both marks belong to one molecule, which cannot be a group by itself.
    labels = _right_click(canvas, marks[0].sceneBoundingRect().center())
    assert _kinds(canvas) == ["mark", "mark"]
    assert "Delete" in labels
    assert "Group" not in labels


def test_closed_menus_are_deleted(drawing):
    _window, canvas = drawing
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    mark = add_mark_for_atom_for(canvas, 0, QPointF(-20, -75), kind="plus")
    for point in (UPPER_ARROW, BOND, mark.sceneBoundingRect().center()):
        assert _right_click(canvas, point)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    assert canvas.findChildren(QMenu) == []


def test_template_waiting_to_be_placed_keeps_the_selection(drawing):
    _window, canvas = drawing
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    _right_click(canvas, UPPER_ARROW)
    canvas.runtime_state.insert_state.template_active = True
    try:
        labels = _right_click(canvas, BOND)
        assert labels == ["Inward", "Centered", "Outward"]
        assert _kinds(canvas) == ["arrow"]
        assert _right_click(canvas, LOWER_ARROW) == []
    finally:
        canvas.runtime_state.insert_state.template_active = False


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


@pytest.mark.parametrize("over_double_bond", [False, True])
def test_no_canvas_menu_over_the_note_being_edited(drawing, over_double_bond):
    _window, canvas = drawing
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    controller = canvas.services.note_controller
    corner = QPointF(-10, -66) if over_double_bond else QPointF(-150, -100)
    note = controller.create_text_note(corner, "Caption")
    point = NOTE_OVER_BOND if over_double_bond else note.sceneBoundingRect().center()
    # The same click does open a menu once the note is not being edited.
    assert "Cut" in _right_click(canvas, point)
    controller.begin_note_edit(note)
    assert _right_click(canvas, point) == []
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


@pytest.mark.parametrize("edge", ["right", "bottom", "corner"])
def test_keyboard_paste_turns_inward_at_sheet_edges(drawing, edge):
    _, canvas = drawing
    sheet = sheet_rect_for(canvas)
    note = canvas.services.note_controller.create_text_note(QPointF(), "THF, 실온")
    canvas.services.selection.select_note(note)
    clipboard = canvas.services.scene_clipboard_controller
    outline = canvas.services.selection.outline_service
    history = canvas.services.history_service
    try:
        assert clipboard.copy_selection_to_clipboard()
        assert clipboard.paste_selection_from_clipboard(
            center=(
                sheet.right() if edge != "bottom" else 0,
                sheet.bottom() if edge != "right" else 0,
            )
        )
        origin = outline.current_selection_frame_rect().center()
        assert clipboard.copy_selection_to_clipboard()
        for step in (1, 2):
            before = _state(canvas)
            QTest.keyClick(
                canvas.viewport(), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier
            )
            frame = outline.current_selection_frame_rect()
            assert sheet.contains(frame)
            delta = frame.center() - origin
            assert delta.x() == pytest.approx(step * (18 if edge == "bottom" else -18))
            assert delta.y() == pytest.approx(step * (18 if edge == "right" else -18))
            pasted = _state(canvas)
            history.undo()
            assert _state(canvas) == before
            history.redo()
            assert _state(canvas) == pasted
            assert outline.current_selection_frame_rect() == frame
    finally:
        QApplication.clipboard().clear()


def test_repeated_paste_of_nearly_full_sheet_uses_remaining_space(drawing):
    _, canvas = drawing
    for x in (-375, 330):
        for y in (-245, 235):
            canvas.services.note_controller.create_text_note(QPointF(x, y), "THF")
    canvas.services.selection.select_all()
    clipboard = canvas.services.scene_clipboard_controller
    outline = canvas.services.selection.outline_service
    sheet = sheet_rect_for(canvas)
    frames = [outline.current_selection_frame_rect()]
    try:
        assert clipboard.copy_selection_to_clipboard()
        for _ in range(5):
            assert clipboard.paste_selection_from_clipboard()
            frame = outline.current_selection_frame_rect()
            assert sheet.adjusted(-0.01, -0.01, 0.01, 0.01).contains(frame)
            assert all(
                (frame.center() - old.center()).manhattanLength() > 1 for old in frames
            )
            frames.append(frame)
        pasted = _state(canvas)
        canvas.services.history_service.undo()
        canvas.services.history_service.redo()
        assert _state(canvas) == pasted
    finally:
        QApplication.clipboard().clear()


def test_cut_group_paste_here_and_reopen(drawing, tmp_path):
    _, canvas = drawing
    canvas.services.note_controller.create_text_note(QPointF(0, -120), "THF, 실온")
    canvas.services.selection.select_all()
    _right_click(canvas, UPPER_ARROW, "Group")
    before = _state(canvas)
    try:
        _right_click(canvas, UPPER_ARROW, "Cut")
        cut = _state(canvas)
        assert not cut.get("groups") and not cut["notes"] and not cut["arrows"]
        _right_click(canvas, BLANK, "Paste Here")
    finally:
        QApplication.clipboard().clear()
    pasted = _state(canvas)
    assert len(pasted["groups"]) == len(pasted["notes"]) == 1
    assert len(pasted["arrows"]) == 2
    history = canvas.services.history_service
    history.undo()
    assert _state(canvas) == cut
    history.undo()
    assert _state(canvas) == before
    history.redo()
    history.redo()
    assert _state(canvas) == pasted
    session = canvas.services.canvas_document_session_service
    path = tmp_path / "pasted-group.cdxml"
    assert session.save_to_file(str(path)) == []
    session.apply_state(read_document(path).state)
    restored = _state(canvas)
    for key in ("groups", "notes", "arrows", "model"):
        assert restored[key] == pasted[key]


@pytest.mark.parametrize("blank", [True, False])
def test_right_click_without_move_does_not_reuse_hovered_double_bond(drawing, blank):
    _, canvas = drawing
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    canvas.services.structure_build_service.add_bond_between_points(
        QPointF(60, -60), QPointF(100, -60), style="double", order=2
    )
    canvas.services.selection.clear()
    before = _state(canvas)
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    QTest.mouseMove(canvas.viewport(), canvas.mapFromScene(BOND))
    assert canvas.runtime_state.hover_preview_state.bond_id == 0
    if blank:
        assert _right_click(canvas, BLANK) == [
            "Paste Here",
            "Select All",
            "Fit to Window",
        ]
        assert not _kinds(canvas)
        history.verify_stack_snapshot(stacks)
        assert _state(canvas) == before
    else:
        _right_click(canvas, QPointF(60, -60), "Outward")
        assert canvas.model.bonds[0].style == "double"
        assert canvas.model.bonds[1].style == "double_outer"
        history.undo()
        assert _state(canvas) == before


@pytest.mark.parametrize("target", [0, 1])
def test_delete_targets_clicked_bond_even_when_neighbor_is_selected(drawing, target):
    _, canvas = drawing
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    canvas.services.structure_build_service.add_bond_between_points(
        QPointF(20, -60), QPointF(60, -60), style="single", order=1
    )
    before = _state(canvas)
    points = [QPointF(16, -60), QPointF(30, -60)]
    neighbor = 1 - target
    _right_click(canvas, [BOND, QPointF(40, -60)][neighbor])
    assert selected_ids_for(canvas)[1] == {neighbor}
    labels = _right_click(canvas, points[target], "Delete")
    assert ("Outward" in labels) == (target == 0)
    assert canvas.model.bond_for_id(target) is None
    assert canvas.model.bond_for_id(neighbor) is not None
    after = _state(canvas)
    history = canvas.services.history_service
    history.undo()
    assert _state(canvas) == before
    history.redo()
    assert _state(canvas) == after


def test_right_click_selected_bond_preserves_multi_selection(drawing):
    _, canvas = drawing
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    canvas.services.selection.select_all()
    selected = _kinds(canvas)
    assert "Outward" in _right_click(canvas, BOND)
    assert _kinds(canvas) == selected


@pytest.mark.parametrize("double, prior", [(False, True), (True, False), (True, True)])
def test_copy_visible_atom_label_does_not_include_adjacent_bond(drawing, double, prior):
    _, canvas = drawing
    add_or_update_atom_label(canvas, 1, "O")
    if double:
        canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    canvas.services.selection.clear()
    if prior:
        _right_click(canvas, BOND)
        assert selected_ids_for(canvas)[1] == {0}
    before = _state(canvas)
    try:
        labels = _right_click(canvas, QPointF(20, -60), "Copy")
        assert "Outward" not in labels
        assert selected_ids_for(canvas) == ({1}, set())
        _right_click(canvas, BLANK, "Paste Here")
    finally:
        QApplication.clipboard().clear()
    assert sorted(atom.element for atom in canvas.model.atoms.values()) == [
        "C",
        "O",
        "O",
    ]
    after = _state(canvas)
    assert after["model"]["bonds"] == before["model"]["bonds"]
    history = canvas.services.history_service
    history.undo()
    assert _state(canvas) == before
    history.redo()
    assert _state(canvas) == after


def test_delete_visible_atom_label_after_bond_selection(drawing):
    _, canvas = drawing
    add_or_update_atom_label(canvas, 0, "N")
    add_or_update_atom_label(canvas, 1, "O")
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    _right_click(canvas, BOND)
    assert selected_ids_for(canvas)[1] == {0}
    before = _state(canvas)
    _right_click(canvas, QPointF(20, -60), "Delete")
    assert [atom.element for atom in canvas.model.atoms.values()] == ["N"]
    assert canvas.model.bond_for_id(0) is None
    canvas.services.history_service.undo()
    assert _state(canvas) == before


def test_right_click_selected_label_preserves_multi_selection(drawing):
    _, canvas = drawing
    add_or_update_atom_label(canvas, 1, "O")
    canvas.services.scene_transform_controller.apply_bond_style(0, "double", 2)
    canvas.services.selection.select_all()
    selected = _kinds(canvas)
    assert "Outward" not in _right_click(canvas, QPointF(20, -60))
    assert _kinds(canvas) == selected


@pytest.mark.parametrize(
    "kind, annotation, action, mark_only",
    [
        ("plus", {"formal_charge": 1}, "Copy", False),
        ("circled_minus", {"formal_charge": -1}, "Cut", False),
        ("radical", {"radical_electrons": 1}, "Copy", True),
        ("plus", {"formal_charge": 1}, "Cut", True),
    ],
)
def test_paste_here_preserves_mark_ownership_and_chemistry(
    drawing, tmp_path, kind, annotation, action, mark_only
):
    _, canvas = drawing
    add_or_update_atom_label(canvas, 1, "N")
    mark = add_mark_for_atom_for(canvas, 1, QPointF(30, -75), kind=kind)
    canvas.services.selection.clear()
    before = _state(canvas)
    assert canvas.model.atom_annotations == {1: annotation}
    source = mark.sceneBoundingRect().center() if mark_only else QPointF(20, -60)
    try:
        _right_click(canvas, source, action)
        intermediate = _state(canvas)
        _right_click(canvas, BLANK, "Paste Here")
    finally:
        QApplication.clipboard().clear()
    new_ids = set(canvas.model.atoms) - set(intermediate["model"]["atoms"])
    if mark_only:
        assert not new_ids
    else:
        (new_owner,) = new_ids
        assert canvas.model.atom_annotations[new_owner] == annotation
    pasted = _state(canvas)
    history = canvas.services.history_service
    history.undo()
    assert _state(canvas) == intermediate
    if action == "Cut":
        history.undo()
        assert _state(canvas) == before
        history.redo()
    history.redo()
    assert _state(canvas) == pasted

    def check_marks():
        marks = _state(canvas)["marks"]
        assert [m["kind"] for m in marks] == [kind] * (2 if action == "Copy" else 1)
        owners = [m["atom_id"] for m in marks if m.get("atom_id") is not None]
        assert len(owners) == len(marks) - int(mark_only)
        assert len(set(owners)) == len(owners)
        assert all(canvas.model.atoms[i].element == "N" for i in owners)
        assert canvas.model.atom_annotations == {i: annotation for i in owners}

    check_marks()
    session = canvas.services.canvas_document_session_service
    path = tmp_path / "pasted-mark.cdxml"
    assert session.save_to_file(str(path)) == []
    session.apply_state(read_document(path).state)
    check_marks()


def _labeled_arrow_point(canvas, target):
    decoration = canvas.services.scene_decoration_service
    arrow = decoration.add_arrow(QPointF(-60, 0), QPointF(60, 0), "arrow")
    assert decoration.set_arrow_labels(arrow, {"above": "THF", "below": "2 h"})
    return (
        QPointF()
        if target == "shaft"
        else next(i for i in arrow.childItems() if i.data(1) == target)
        .sceneBoundingRect()
        .center()
    )


@pytest.mark.parametrize("target", ["above", "below", "shaft"])
@pytest.mark.parametrize("action", ["Delete", "Copy"])
def test_arrow_next_to_double_bond(drawing, target, action):
    _, canvas = drawing
    point = _labeled_arrow_point(canvas, target)
    bond_y = point.y() + (8 if target != "above" else -8)
    canvas.services.structure_build_service.add_bond_between_points(
        QPointF(-20, bond_y), QPointF(20, bond_y), style="double", order=2
    )
    canvas.services.selection.clear()
    hit = canvas.services.selection.preferred_structure_hit_at_scene_pos(point)
    assert hit is None or hit.kind == "other"
    assert (
        canvas.services.selection.preferred_structure_hit_at_scene_pos(
            QPointF(0, bond_y)
        ).kind
        == "bond"
    )
    before = _state(canvas)
    try:
        labels = _right_click(canvas, point, action)
        assert "Outward" not in labels
        if action == "Copy":
            _right_click(canvas, BLANK, "Paste Here")
    finally:
        QApplication.clipboard().clear()
    after = _state(canvas)
    assert after["model"] == before["model"]
    assert len(after["arrows"]) == len(before["arrows"]) + (
        1 if action == "Copy" else -1
    )
    canvas.services.history_service.undo()
    assert _state(canvas) == before
    canvas.services.history_service.redo()
    assert _state(canvas) == after


@pytest.mark.parametrize("target", ["above", "below", "shaft"])
def test_arrow_label_menu_focus(drawing, target):
    _, canvas = drawing
    point = _labeled_arrow_point(canvas, target)
    canvas.services.selection.clear()
    with patch(
        "chemvas.ui.scene.scene_decoration_service.prompt_arrow_labels",
        return_value=None,
    ) as prompt:
        _right_click(canvas, point, "Arrow Labels...")
    prompt.assert_called_once_with(
        canvas,
        above="THF",
        below="2 h",
        initial_side="below" if target == "below" else "above",
    )
