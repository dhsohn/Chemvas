from shutil import copyfile

import pytest
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QTextCursor, QTextDocument
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog

from chemvas.features.annotations import sanitize_note_html
from chemvas.shell.window_registry import open_windows
from chemvas.ui.annotations.projections import group_projections
from chemvas.ui.annotations.state import arrow_state_dict_for, scene_item_state_for
from chemvas.ui.canvas.canvas_lifecycle import schedule_canvas_deletion_for
from chemvas.ui.canvas.canvas_scene_items_state import require_scene_record_id
from chemvas.ui.scene.scene_clipboard_controller import SceneClipboardController
from chemvas.ui.scene.scene_clipboard_logic import build_selection_clipboard_payload
from chemvas.ui.selection.selection_queries import (
    selected_ids_for,
    selection_status_count_for,
)
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    history_service_for_window,
    reset_zoom_for_window,
)
from tests.canvas_factory import build_canvas_view
from tests.document_file_helpers import read_payload
from tests.gui_workflow_support import _click, _key, _redo, _tool
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


@pytest.fixture
def canvas(app):
    view = build_canvas_view()
    yield view
    schedule_canvas_deletion_for(view)
    app.sendPostedEvents(view, QEvent.Type.DeferredDelete)


def _ctrl(canvas, key):
    _key(canvas, key, Qt.KeyboardModifier.ControlModifier)


def _drag(canvas, start, end, *, cancel=False):
    a, b = [canvas.mapFromScene(p) for p in (start, end)]
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=a)
    QTest.mouseMove(canvas.viewport(), b, 30)
    if cancel:
        _key(canvas, Qt.Key.Key_Escape)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=b)
    QApplication.processEvents()


def _note(window, canvas, text="Catalyst"):
    _tool(window, "note")
    _click(canvas, QPointF(-80, 35))
    QTest.keyClicks(canvas, text)
    note = canvas.runtime_state.note_items()[-1]
    _tool(window, "select")
    _click(canvas, QPointF(160, 130))
    return note


def _arrow(window, canvas):
    _tool(window, "arrow")
    _drag(canvas, QPointF(-20, -20), QPointF(60, -20))
    _tool(window, "select")
    return canvas.runtime_state.arrow_items()[-1]


def _save(window, canvas, path):
    assert window.services.document_action_service.save_canvas_to_path(
        window, str(path)
    )
    assert not window.services.canvas_document_service.is_dirty(canvas)


def test_undo_delete_restores_the_whole_mixed_selection(drawing, tmp_path):
    window, canvas = drawing
    _tool(window, "bond")
    _drag(canvas, QPointF(-120, 0), QPointF(-80, 0))
    _note(window, canvas, "K2CO3")
    _arrow(window, canvas)
    _save(window, canvas, tmp_path / "mixed.cdxml")
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    original = snapshot()
    _ctrl(canvas, Qt.Key.Key_A)
    selected = selected_ids_for(canvas)
    assert selected == ({0, 1}, {0})
    _key(canvas, Qt.Key.Key_Delete)
    deleted = snapshot()
    assert not canvas.model.atoms and not deleted["notes"] and not deleted["arrows"]

    for clear_selection in (True, False):
        _ctrl(canvas, Qt.Key.Key_Z)
        assert snapshot() == original
        assert not window.isWindowModified()
        assert selected_ids_for(canvas) == selected
        assert (
            canvas.runtime_state.selection_state.selected_notes
            == canvas.runtime_state.note_items()
        )
        assert canvas.runtime_state.arrow_items()[0].isSelected()
        if clear_selection:
            _click(canvas, QPointF(140, 80))
            assert selection_status_count_for(canvas) == 0
        _redo(canvas)
        assert snapshot() == deleted
    _ctrl(canvas, Qt.Key.Key_Z)
    _key(canvas, Qt.Key.Key_Delete)
    assert snapshot() == deleted


def test_undo_delete_reselects_only_the_bond_not_its_orphaned_atoms(drawing):
    window, canvas = drawing
    _tool(window, "bond")
    _drag(canvas, QPointF(-70, 0), QPointF(-30, 0))
    _tool(window, "select")
    _click(canvas, QPointF(-60, 0))
    assert selected_ids_for(canvas) == (set(), {0})
    _key(canvas, Qt.Key.Key_Delete)
    assert not canvas.model.atoms
    _ctrl(canvas, Qt.Key.Key_Z)
    assert selected_ids_for(canvas) == (set(), {0})


@pytest.mark.parametrize("cut_note", [True, False], ids=["cut-note", "delete-bond"])
def test_undo_deletion_replaces_selection_made_afterwards(drawing, cut_note):
    window, canvas = drawing
    _tool(window, "bond")
    _drag(canvas, QPointF(-70, 0), QPointF(-30, 0))
    note = _note(window, canvas)
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    original = snapshot()
    if cut_note:
        _click(canvas, note.sceneBoundingRect().center())
        _ctrl(canvas, Qt.Key.Key_X)
        assert not canvas.runtime_state.note_items() and canvas.model.atoms
    else:
        _click(canvas, QPointF(-60, 0))
        _key(canvas, Qt.Key.Key_Delete)
        assert not canvas.model.atoms and canvas.runtime_state.note_items()
    deleted = snapshot()
    _ctrl(canvas, Qt.Key.Key_A)
    assert selection_status_count_for(canvas) > 0
    _ctrl(canvas, Qt.Key.Key_Z)
    assert snapshot() == original
    _key(canvas, Qt.Key.Key_Delete)
    assert snapshot() == deleted


def test_note_spaces_survive_document_undo_redo(drawing, tmp_path):
    window, canvas = drawing
    text = "  k1 = 0.1   k2 = 0.2  "
    note = _note(window, canvas, text)
    _save(window, canvas, tmp_path / "spaces.cdxml")
    _tool(window, "note")
    _click(canvas, note.sceneBoundingRect().center())
    _key(canvas, Qt.Key.Key_End)
    QTest.keyClicks(canvas, " extra")
    _tool(window, "select")
    _ctrl(canvas, Qt.Key.Key_Z)
    assert note.toPlainText() == text
    assert not window.isWindowModified()
    _redo(canvas)
    assert note.toPlainText() == text + " extra"


def test_note_spaces_survive_file_open(drawing, tmp_path, monkeypatch):
    window, canvas = drawing
    text = "  k1 = 0.1   k2 = 0.2  "
    _note(window, canvas, text)
    saved, reopened = tmp_path / "spaces.cdxml", tmp_path / "reopen.cdxml"
    _save(window, canvas, saved)
    copyfile(saved, reopened)
    assert read_payload(saved.read_text())["state"]["notes"][0]["text"] == text
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *a, **kw: (str(reopened), "")
    )
    before = set(open_windows())
    _ctrl(canvas, Qt.Key.Key_O)
    opened = set(open_windows()) - before
    try:
        assert len(opened) == 1
        target = next(iter(opened))
        restored = active_canvas_for_window(target)
        assert restored.runtime_state.note_items()[0].toPlainText() == text
        assert not target.isWindowModified()
    finally:
        for target in opened:
            target.services.canvas_document_service.mark_clean(
                active_canvas_for_window(target)
            )
            target.close()


@pytest.mark.parametrize("kind", ["note", "shape"])
def test_unselected_annotation_moves_on_first_drag(drawing, tmp_path, kind):
    window, canvas = drawing
    if kind == "note":
        item = _note(window, canvas)
    else:
        _tool(window, "shape")
        _drag(canvas, QPointF(-70, 0), QPointF(-20, 40))
        _tool(window, "select")
        _click(canvas, QPointF(160, 130))
        item = canvas.runtime_state.shape_items()[-1]
    _save(window, canvas, tmp_path / "annotation.cdxml")
    baseline = canvas.services.canvas_document_session_service.snapshot_state()
    center = item.sceneBoundingRect().center()
    history = history_service_for_window(window)
    count = len(history.state.history)
    _drag(canvas, center, center + QPointF(30, 15))
    assert item.sceneBoundingRect().center() == center + QPointF(30, 15)
    assert len(history.state.history) == count + 1
    _ctrl(canvas, Qt.Key.Key_Z)
    assert canvas.services.canvas_document_session_service.snapshot_state() == baseline
    assert not window.isWindowModified()
    _redo(canvas)
    assert item.sceneBoundingRect().center() == center + QPointF(30, 15)


@pytest.fixture
def clipboard(monkeypatch):
    class MemoryClipboard:
        value = None

        def mimeData(self):
            return self.value

        def setMimeData(self, value):
            self.value = value

    memory = MemoryClipboard()
    monkeypatch.setattr(SceneClipboardController, "_clipboard", lambda self: memory)
    return memory


# The three factors are independent; these four cases hold every pair of values.
@pytest.mark.parametrize(
    ("previous_selection", "cancel", "pressed_member"),
    [
        ("blank", False, 0),
        ("blank", True, 1),
        ("arrow", False, 1),
        ("arrow", True, 0),
    ],
)
def test_first_drag_moves_notes_only_group_as_unit(
    drawing, tmp_path, pressed_member, cancel, previous_selection
):
    window, canvas = drawing
    first = _note(window, canvas, "First")
    _tool(window, "note")
    _click(canvas, QPointF(40, 35))
    QTest.keyClicks(canvas, "Second")
    second = canvas.runtime_state.note_items()[-1]
    _tool(window, "select")
    _ctrl(canvas, Qt.Key.Key_A)
    _ctrl(canvas, Qt.Key.Key_G)
    group = next(iter(canvas.runtime_state.group_state.groups.values()))
    assert set(group.item_ids) == {first.data(3), second.data(3)}
    arrow = _arrow(window, canvas)
    _click(canvas, QPointF(160, 130))
    if previous_selection == "arrow":
        _click(canvas, QPointF(20, -20))
        assert arrow.isSelected()
    assert not canvas.runtime_state.selection_state.selected_notes
    _save(window, canvas, tmp_path / "note-group.cdxml")
    baseline = canvas.services.canvas_document_session_service.snapshot_state()
    arrow_before = arrow_state_dict_for(canvas, arrow)
    notes = (first, second)
    centers = [note.sceneBoundingRect().center() for note in notes]
    start = centers[pressed_member]
    delta = QPointF(30, 15)
    history = history_service_for_window(window)
    count = len(history.state.history)
    _drag(canvas, start, start + delta, cancel=cancel)
    assert set(canvas.runtime_state.selection_state.selected_notes) == set(notes)
    assert not arrow.isSelected()
    assert arrow_state_dict_for(canvas, arrow) == arrow_before
    assert set(group.item_ids) == {item.data(3) for item in notes}
    if cancel:
        assert (
            canvas.services.canvas_document_session_service.snapshot_state() == baseline
        )
        assert len(history.state.history) == count
        assert not window.isWindowModified()
        return
    assert [note.sceneBoundingRect().center() for note in notes] == [
        center + delta for center in centers
    ]
    assert len(history.state.history) == count + 1
    moved = canvas.services.canvas_document_session_service.snapshot_state()
    _ctrl(canvas, Qt.Key.Key_Z)
    assert canvas.services.canvas_document_session_service.snapshot_state() == baseline
    assert not window.isWindowModified()
    _redo(canvas)
    assert canvas.services.canvas_document_session_service.snapshot_state() == moved


def _copy_pair(window, canvas, *, grouped):
    _note(window, canvas)
    _arrow(window, canvas)
    _ctrl(canvas, Qt.Key.Key_A)
    if grouped:
        _ctrl(canvas, Qt.Key.Key_G)
    _ctrl(canvas, Qt.Key.Key_C)
    _ctrl(canvas, Qt.Key.Key_V)


@pytest.mark.parametrize("grouped", [False, True])
def test_blank_click_clears_all_pasted_note_selection(drawing, clipboard, grouped):
    window, canvas = drawing
    _copy_pair(window, canvas, grouped=grouped)
    _click(canvas, QPointF(160, 130))
    assert selection_status_count_for(canvas) == 0
    assert not canvas.runtime_state.selection_state.selected_notes
    assert not canvas.scene().selectedItems()


def test_selecting_new_target_does_not_drag_unrelated_note(drawing, clipboard):
    window, canvas = drawing
    _copy_pair(window, canvas, grouped=False)
    note = canvas.runtime_state.note_items()[-1]
    before = QPointF(note.pos())
    # Click a different arrow without first clicking the blank canvas.
    _drag(canvas, QPointF(20, -20), QPointF(90, -20))
    assert note.pos() == before
    assert not canvas.runtime_state.selection_state.selected_notes


def test_first_drag_after_pasting_with_bond_tool_moves_only_the_copy(
    drawing, clipboard
):
    window, canvas = drawing
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    _tool(window, "bond")
    _drag(canvas, QPointF(-70, -15), QPointF(-30, -15))
    original = snapshot()
    _ctrl(canvas, Qt.Key.Key_A)
    _ctrl(canvas, Qt.Key.Key_C)
    _tool(window, "bond")
    _ctrl(canvas, Qt.Key.Key_V)
    pasted = snapshot()
    positions = [QPointF(a.x, a.y) for a in canvas.model.atoms.values()]
    assert len(positions) == 4
    delta = QPointF(80, 50)
    _drag(canvas, positions[-1], positions[-1] + delta)
    assert [QPointF(a.x, a.y) for a in canvas.model.atoms.values()] == [
        *positions[:2],
        *(point + delta for point in positions[2:]),
    ]
    moved = snapshot()
    _ctrl(canvas, Qt.Key.Key_Z)
    assert snapshot() == pasted
    _ctrl(canvas, Qt.Key.Key_Z)
    assert snapshot() == original
    _redo(canvas)
    _redo(canvas)
    assert snapshot() == moved


@pytest.mark.parametrize("mixed", [False, True])
def test_paste_redo_reselects_only_the_copy(drawing, clipboard, mixed):
    window, canvas = drawing
    _tool(window, "bond")
    _drag(canvas, QPointF(-120, 0), QPointF(-80, 0))
    if mixed:
        _note(window, canvas)
        _arrow(window, canvas)
    original_ids = set(canvas.model.atoms)
    _ctrl(canvas, Qt.Key.Key_A)
    _ctrl(canvas, Qt.Key.Key_C)
    _ctrl(canvas, Qt.Key.Key_V)
    copies = set(canvas.model.atoms) - original_ids
    assert len(copies) == 2
    assert selected_ids_for(canvas)[0] == copies
    for select_original in (False, True):
        _ctrl(canvas, Qt.Key.Key_Z)
        assert set(canvas.model.atoms) == original_ids
        if select_original:
            _ctrl(canvas, Qt.Key.Key_A)
        _redo(canvas)
        assert selected_ids_for(canvas)[0] == copies
        if mixed:
            first, second = canvas.runtime_state.arrow_items()
            assert second.isSelected() and not first.isSelected()
            assert canvas.runtime_state.selection_state.selected_notes == [
                canvas.runtime_state.note_items()[1]
            ]
    _key(canvas, Qt.Key.Key_Delete)
    assert set(canvas.model.atoms) == original_ids
    assert len(canvas.runtime_state.arrow_items()) == int(mixed)
    assert len(canvas.runtime_state.note_items()) == int(mixed)


def test_paste_redo_restores_a_single_selected_bond_in_the_copy(drawing, clipboard):
    window, canvas = drawing
    _tool(window, "bond")
    _drag(canvas, QPointF(-90, -30), QPointF(-50, -30))
    _tool(window, "select")
    _click(canvas, QPointF(-80, -30))
    assert selected_ids_for(canvas) == (set(), {0})
    _ctrl(canvas, Qt.Key.Key_C)
    _ctrl(canvas, Qt.Key.Key_V)
    _click(canvas, QPointF(120, 120))
    a, b = canvas.model.atoms[2], canvas.model.atoms[3]
    _click(canvas, QPointF((a.x + b.x) / 2, (a.y + b.y) / 2))
    assert selected_ids_for(canvas) == (set(), {1})

    for select_original in (False, True):
        _ctrl(canvas, Qt.Key.Key_Z)
        if select_original:
            _ctrl(canvas, Qt.Key.Key_A)
        _redo(canvas)
        assert selected_ids_for(canvas) == (set(), {1})
    _key(canvas, Qt.Key.Key_Delete)
    assert set(canvas.model.atoms) == {0, 1}


def test_empty_paste_keeps_the_drawing_tool(drawing, clipboard):
    window, canvas = drawing
    _tool(window, "bond")
    _ctrl(canvas, Qt.Key.Key_V)
    assert canvas.services.tool_controller.active.name == "bond"
    assert not history_service_for_window(window).can_undo()


def test_group_copy_paste_preserves_independent_group_and_undo(drawing, clipboard):
    window, canvas = drawing
    _copy_pair(window, canvas, grouped=True)
    assert len(canvas.runtime_state.group_state.groups) == 2
    pasted = canvas.services.canvas_document_session_service.snapshot_state()
    _ctrl(canvas, Qt.Key.Key_Z)
    assert len(canvas.runtime_state.group_state.groups) == 1
    assert len(canvas.runtime_state.note_items()) == 1
    _redo(canvas)
    assert canvas.services.canvas_document_session_service.snapshot_state() == pasted
    _click(canvas, QPointF(160, 130))
    copied_note = canvas.runtime_state.note_items()[-1]
    original_note = canvas.runtime_state.note_items()[0]
    before = QPointF(copied_note.pos())
    original = QPointF(original_note.pos())
    _drag(canvas, QPointF(38, -2), QPointF(108, -2))
    assert copied_note.pos() == before + QPointF(70, 0)
    assert original_note.pos() == original


def test_escape_rolls_back_drag_without_history_or_dirty_change(drawing, tmp_path):
    window, canvas = drawing
    arrow = _arrow(window, canvas)
    _save(window, canvas, tmp_path / "arrow.cdxml")
    before = arrow_state_dict_for(canvas, arrow)
    history = history_service_for_window(window)
    count = len(history.state.history)
    _drag(canvas, QPointF(20, -20), QPointF(90, -5), cancel=True)
    assert arrow_state_dict_for(canvas, arrow) == before
    assert len(history.state.history) == count
    assert not window.isWindowModified()
    _drag(canvas, QPointF(20, -20), QPointF(90, -5))
    assert len(history.state.history) == count + 1


def test_escape_finishes_note_edit_and_restores_shortcuts(drawing):
    window, canvas = drawing
    _tool(window, "note")
    _click(canvas, QPointF(-80, 35))
    QTest.keyClicks(canvas, "Catalyst")
    note = canvas.runtime_state.note_items()[0]
    _key(canvas, Qt.Key.Key_Escape)
    assert not note.hasFocus()
    assert note.textInteractionFlags() == Qt.TextInteractionFlag.NoTextInteraction
    _key(canvas, Qt.Key.Key_E)
    assert note.toPlainText() == "Catalyst"
    assert canvas.services.tool_controller.active.name == "arrow"
    _ctrl(canvas, Qt.Key.Key_Z)
    assert not canvas.runtime_state.note_items()


@pytest.mark.parametrize("text", ["  a   b  ", "a\tb", "  a\n\n b  \n", " "])
def test_note_html_roundtrip_preserves_spacing_and_bold(app, text):
    doc = QTextDocument()
    doc.setPlainText(text)
    cursor = QTextCursor(doc)
    cursor.select(QTextCursor.SelectionType.Document)
    fmt = cursor.charFormat()
    fmt.setFontWeight(700)
    cursor.mergeCharFormat(fmt)
    html = sanitize_note_html(doc.toHtml())
    assert html is not None
    assert sanitize_note_html(html) == html
    restored = QTextDocument()
    restored.setHtml(html)
    assert restored.toPlainText() == text
    cursor = QTextCursor(restored)
    cursor.movePosition(QTextCursor.MoveOperation.Right)
    assert cursor.charFormat().fontWeight() == 700


def test_repeated_paste_remaps_mixed_groups_without_touching_originals(
    drawing, clipboard
):
    window, canvas = drawing
    _note(window, canvas)
    _arrow(window, canvas)
    _tool(window, "bond")
    _click(canvas, QPointF(-80, -35))
    _tool(window, "shape")
    _drag(canvas, QPointF(80, 40), QPointF(110, 65))
    _tool(window, "mark")
    _click(canvas, QPointF(90, 85))
    _tool(window, "select")
    _ctrl(canvas, Qt.Key.Key_A)
    _ctrl(canvas, Qt.Key.Key_G)
    baseline = canvas.services.canvas_document_session_service.snapshot_state()
    original = next(iter(canvas.runtime_state.group_state.groups.values()))
    assert len(original.atom_ids) == 2
    assert {item.data(0) for item in group_projections(canvas, original.item_ids)} == {
        "note",
        "arrow",
        "shape",
        "mark",
    }
    _ctrl(canvas, Qt.Key.Key_C)
    _ctrl(canvas, Qt.Key.Key_V)
    _ctrl(canvas, Qt.Key.Key_V)
    groups = list(canvas.runtime_state.group_state.groups.values())
    assert len(groups) == 3
    assert len(set.union(*(g.atom_ids for g in groups))) == 6
    assert len({item for g in groups for item in g.item_ids}) == 12
    after = canvas.services.canvas_document_session_service.snapshot_state()
    _ctrl(canvas, Qt.Key.Key_Z)
    _ctrl(canvas, Qt.Key.Key_Z)
    assert canvas.services.canvas_document_session_service.snapshot_state() == baseline
    _redo(canvas)
    _redo(canvas)
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    _ctrl(canvas, Qt.Key.Key_A)
    _ctrl(canvas, Qt.Key.Key_C)
    _ctrl(canvas, Qt.Key.Key_V)
    groups = list(canvas.runtime_state.group_state.groups.values())
    assert len(groups) == 6
    assert len(set.union(*(g.atom_ids for g in groups))) == 12
    assert len({item for g in groups for item in g.item_ids}) == 24
    _ctrl(canvas, Qt.Key.Key_Z)
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


@pytest.mark.parametrize("kind", ["note", "shape", "arrow"])
def test_escape_cancels_creation_preview_or_finishes_empty_note(drawing, kind):
    window, canvas = drawing
    _tool(window, kind)
    if kind == "note":
        _click(canvas, QPointF(-80, 35))
        _key(canvas, Qt.Key.Key_Escape)
    else:
        _drag(canvas, QPointF(-70, 0), QPointF(20, 40), cancel=True)
    assert not canvas.runtime_state.note_items()
    assert not canvas.runtime_state.shape_items()
    assert not canvas.runtime_state.arrow_items()
    assert not history_service_for_window(window).can_undo()
    assert not window.isWindowModified()


def test_grouped_paste_failure_restores_document_and_history(
    drawing, clipboard, monkeypatch
):

    window, canvas = drawing
    _copy_pair(window, canvas, grouped=True)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = history_service_for_window(window)
    stacks = (tuple(history.state.history), tuple(history.state.redo_stack))

    def fail_record(*args, **kwargs):
        assert kwargs["added_groups"]
        raise RuntimeError("paste recording failed")

    monkeypatch.setattr(
        canvas.services.canvas_history_recording_service,
        "record_additions",
        fail_record,
    )
    # Call the same controller directly so an injected exception does not cross
    # Qt's C++ event boundary; real key-driven paste is covered above.
    controller = canvas.services.scene_clipboard_controller
    with pytest.raises(RuntimeError, match="paste recording failed"):
        controller.paste_selection_from_clipboard()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert (tuple(history.state.history), tuple(history.state.redo_stack)) == stacks


def test_copied_groups_survive_save_open(drawing, clipboard, tmp_path, monkeypatch):
    window, canvas = drawing
    _copy_pair(window, canvas, grouped=True)
    saved, reopened = tmp_path / "groups.cdxml", tmp_path / "reopen.cdxml"
    _save(window, canvas, saved)
    copyfile(saved, reopened)
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *a, **kw: (str(reopened), "")
    )
    before = set(open_windows())
    _ctrl(canvas, Qt.Key.Key_O)
    opened = set(open_windows()) - before
    try:
        assert len(opened) == 1
        target = next(iter(opened))
        restored = active_canvas_for_window(target)
        assert len(restored.runtime_state.group_state.groups) == 2
        reset_zoom_for_window(target)
        _tool(target, "select")
        note = restored.runtime_state.note_items()[-1]
        pos = QPointF(note.pos())
        _drag(restored, QPointF(38, -2), QPointF(108, -2))
        assert note.pos() == pos + QPointF(70, 0)
    finally:
        for target in opened:
            target.services.canvas_document_service.mark_clean(
                active_canvas_for_window(target)
            )
            target.close()


def test_escape_cancels_arrow_endpoint_drag(drawing, tmp_path):
    window, canvas = drawing
    arrow = _arrow(window, canvas)
    _save(window, canvas, tmp_path / "handle.cdxml")
    _click(canvas, QPointF(20, -20))
    handle = canvas.runtime_state.handle_state.active_handles[0]
    before = arrow_state_dict_for(canvas, arrow)
    start = handle.sceneBoundingRect().center()
    _drag(canvas, start, start + QPointF(30, 15), cancel=True)
    assert arrow_state_dict_for(canvas, arrow) == before
    assert not canvas.runtime_state.handle_state.active_handles
    assert not window.isWindowModified()


def test_partial_clipboard_selection_does_not_reference_uncopied_group_members(canvas):
    note = canvas.services.note_controller.create_text_note(
        QPointF(-80, 35), "Catalyst"
    )
    arrow = canvas.services.scene_decoration_service.add_arrow(
        QPointF(-20, -20), QPointF(60, -20), "arrow"
    )
    payload = build_selection_clipboard_payload(
        selected_items=[arrow],
        explicit_atom_ids=set(),
        selected_bond_ids=set(),
        bonds=[],
        ring_states=[],
        mark_states=[],
        atom_state_getter=lambda _: {},
        bond_state_getter=lambda _: {},
        scene_item_state_getter=lambda item: scene_item_state_for(canvas, item),
        version=3,
        groups=[
            (set(), [require_scene_record_id(arrow), require_scene_record_id(note)])
        ],
    )
    assert len(payload["scene_items"]) == 1
    assert "groups" not in payload


def test_escape_stops_marquee_even_while_mouse_remains_pressed(drawing):
    window, canvas = drawing
    _note(window, canvas)
    a, b, c = [
        canvas.mapFromScene(p)
        for p in (QPointF(-90, 0), QPointF(0, 65), QPointF(50, 90))
    ]
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=a)
    QTest.mouseMove(canvas.viewport(), b, 30)
    assert not canvas.rubberBandRect().isEmpty()
    _key(canvas, Qt.Key.Key_Escape)
    cancelled = canvas.rubberBandRect().isEmpty()
    QTest.mouseMove(canvas.viewport(), c, 30)
    continued = not canvas.rubberBandRect().isEmpty()
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=c)
    assert cancelled and not continued
    assert canvas.dragMode() == canvas.DragMode.RubberBandDrag
    # The next marquee gesture must still be usable.
    _click(canvas, QPointF(160, 130))
    _drag(canvas, QPointF(-90, 0), QPointF(0, 65))
    assert selection_status_count_for(canvas) == 1
