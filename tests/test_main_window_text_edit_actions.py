import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QTextCursor, QTextDocument
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit

from chemvas.ui.window.main_window_ports import history_service_for_window
from tests.gui_workflow_support import _click, _key, _saved_note, _tool, menu_text
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


def _edit_menu(window):
    return next(a.menu() for a in window.menuBar().actions() if a.text() == "Edit")


def _action(window, name):
    menu = _edit_menu(window)
    menu.aboutToShow.emit()
    return next(a for a in menu.actions() if menu_text(a) == name)


def _atom_field(window):
    _tool(window, "text")
    field = window.findChild(QLineEdit, "atomInput")
    assert field is not None and field.isVisible()
    field.setText("")
    return field


def _field_with_drawing(drawing):
    window, canvas = drawing
    _tool(window, "bond")
    _click(canvas, QPointF(70, -35))
    assert canvas.model.bonds
    _tool(window, "select")
    _key(canvas, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert canvas.scene().selectedItems()
    baseline = canvas.services.canvas_document_session_service.snapshot_state()
    field = _atom_field(window)
    field.setFocus()
    QTest.keyClicks(field, "CCN")
    assert field.hasFocus()
    return field, baseline


def test_atom_field_menu_cut_copy_paste_and_select_all_keep_drawing(drawing):
    window, canvas = drawing
    field, baseline = _field_with_drawing(drawing)
    field.setSelection(2, 1)
    _action(window, "Copy").trigger()
    assert QApplication.clipboard().text() == "N"
    _action(window, "Cut").trigger()
    assert field.text() == "CC"
    _action(window, "Paste").trigger()
    assert field.text() == "CCN"
    _action(window, "Select All").trigger()
    assert field.selectedText() == "CCN"
    assert field.hasFocus()
    assert canvas.services.canvas_document_session_service.snapshot_state() == baseline


def test_atom_field_menu_undo_redo_uses_text_history_then_canvas_history(drawing):
    window, canvas = drawing
    field, baseline = _field_with_drawing(drawing)
    undo = _action(window, "Undo")
    assert undo.isEnabled()
    undo.trigger()
    assert field.text() == ""
    assert not _action(window, "Undo").isEnabled()
    redo = _action(window, "Redo")
    assert redo.isEnabled()
    redo.trigger()
    assert field.text() == "CCN"
    assert canvas.services.canvas_document_session_service.snapshot_state() == baseline
    canvas.setFocus()
    _action(window, "Undo").trigger()
    assert not canvas.model.bonds
    assert field.text() == "CCN"
    _action(window, "Redo").trigger()
    assert canvas.services.canvas_document_session_service.snapshot_state() == baseline


def test_menu_delete_removes_selected_text_then_selected_objects(drawing):
    window, canvas = drawing
    field, baseline = _field_with_drawing(drawing)
    field.setSelection(0, 2)
    _action(window, "Delete").trigger()
    assert field.text() == "N"
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    assert snapshot() == baseline
    canvas.setFocus()
    _action(window, "Delete").trigger()
    assert not canvas.model.atoms
    canvas.services.history_service.undo()
    assert snapshot() == baseline


def test_cut_copy_and_delete_need_a_selection_or_a_text_editor(drawing):
    window, canvas = drawing
    names = ("Cut", "Copy", "Delete")
    _tool(window, "bond")
    _click(canvas, QPointF(70, -35))
    _tool(window, "select")
    canvas.setFocus()
    canvas.scene().clearSelection()
    assert not any(_action(window, name).isEnabled() for name in names)
    _key(canvas, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert all(_action(window, name).isEnabled() for name in names)
    canvas.scene().clearSelection()
    _atom_field(window).setFocus()
    assert all(_action(window, name).isEnabled() for name in names)


def test_edit_menu_works_on_the_number_in_a_focused_spin_box(drawing):
    window, canvas = drawing
    _tool(window, "bond")
    _click(canvas, QPointF(70, -35))
    _tool(window, "select")
    _key(canvas, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    baseline = snapshot()
    field = next(s for s in window.findChildren(QAbstractSpinBox) if s.isVisible())
    line = field.findChild(QLineEdit)
    field.setFocus()
    number = field.cleanText()
    field.selectAll()
    _action(window, "Copy").trigger()
    assert QApplication.clipboard().text() == number
    _action(window, "Delete").trigger()
    assert not field.cleanText()
    _action(window, "Paste").trigger()
    assert field.cleanText() == number
    line.deselect()
    _action(window, "Delete").trigger()
    assert field.cleanText() == number
    field.selectAll()
    _action(window, "Cut").trigger()
    assert not field.cleanText()
    assert snapshot() == baseline
    # The drawing set the number, so Undo still belongs to the drawing.
    _action(window, "Undo").trigger()
    assert not canvas.model.atoms


def test_empty_drawing_enables_menu_undo_for_typed_atom_label(drawing):
    window, _canvas = drawing
    field = _atom_field(window)
    field.setFocus()
    QTest.keyClicks(field, "CCN")
    assert not history_service_for_window(window).can_undo()
    undo = _action(window, "Undo")
    assert undo.isEnabled()
    undo.trigger()
    assert field.text() == ""
    assert _action(window, "Redo").isEnabled()


@pytest.mark.parametrize("action", ["Copy", "Cut", "Delete"])
def test_empty_text_selection_does_not_use_selected_canvas_objects(drawing, action):
    window, canvas = drawing
    field, baseline = _field_with_drawing(drawing)
    assert not field.hasSelectedText()
    QApplication.clipboard().setText("previous clipboard")
    _action(window, action).trigger()
    assert field.text() == "CCN"
    assert QApplication.clipboard().text() == "previous clipboard"
    assert canvas.services.canvas_document_session_service.snapshot_state() == baseline


@pytest.mark.parametrize("action", ["Cut", "Paste", "Delete", "Undo", "Redo"])
def test_read_only_text_field_does_not_edit_drawing(drawing, action):
    window, canvas = drawing
    field, baseline = _field_with_drawing(drawing)
    field.setReadOnly(True)
    field.selectAll()
    _action(window, action).trigger()
    assert field.text() == "CCN"
    assert canvas.services.canvas_document_session_service.snapshot_state() == baseline
    assert not _action(window, "Undo").isEnabled()
    assert not _action(window, "Redo").isEnabled()


def test_note_menu_clipboard_preserves_partial_rich_text_and_editor(drawing, tmp_path):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    cursor = note.textCursor()
    cursor.setPosition(6)
    cursor.setPosition(10, QTextCursor.MoveMode.KeepAnchor)
    fmt = cursor.charFormat()
    fmt.setFontWeight(700)
    cursor.mergeCharFormat(fmt)
    note.setTextCursor(cursor)
    history = history_service_for_window(window)
    count = len(history.state.history)
    _action(window, "Copy").trigger()
    mime = QApplication.clipboard().mimeData()
    assert mime.text() == "beta"
    assert mime.hasHtml()
    copied = QTextDocument()
    copied.setHtml(mime.html())
    copied_cursor = QTextCursor(copied)
    copied_cursor.movePosition(QTextCursor.MoveOperation.Right)
    assert copied_cursor.charFormat().fontWeight() == 700
    _action(window, "Cut").trigger()
    assert note.toPlainText() == "alpha  gamma"
    assert canvas.runtime_state.note_items() == [note]
    _action(window, "Paste").trigger()
    assert note.toPlainText() == "alpha beta gamma"
    _action(window, "Select All").trigger()
    assert note.textCursor().selectedText() == "alpha beta gamma"
    assert note.hasFocus()
    assert len(history.state.history) == count


def test_note_menu_undo_redo_stays_inside_active_edit_session(drawing, tmp_path):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    history = history_service_for_window(window)
    count = len(history.state.history)
    QTest.keyClicks(canvas, " changed")
    _action(window, "Undo").trigger()
    assert note.toPlainText() == "alpha beta gamma"
    assert not _action(window, "Undo").isEnabled()
    assert _action(window, "Redo").isEnabled()
    _action(window, "Redo").trigger()
    assert note.toPlainText() == "alpha beta gamma changed"
    assert note.hasFocus()
    assert len(history.state.history) == count


def test_text_target_is_owned_by_action_window(drawing):
    from chemvas.bootstrap.main_window import build_main_window
    from chemvas.ui.window.main_window_ports import active_canvas_for_window

    first, _canvas = drawing
    second = build_main_window()
    second.show()
    second.activateWindow()
    try:
        field = _atom_field(second)
        field.setFocus()
        QTest.keyClicks(field, "CCN")
        field.selectAll()
        _action(first, "Cut").trigger()
        assert field.text() == "CCN"
    finally:
        second.services.canvas_document_service.mark_clean(
            active_canvas_for_window(second)
        )
        second.close()
        QApplication.processEvents()
