import os

from chemvas.ui.scene.note_item_access import new_note_item_for
from tests.document_file_helpers import read_payload

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QMimeData, QPoint, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QImage,
    QKeySequence,
    QPainter,
    QTextCursor,
)
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QToolButton

from chemvas.ui.annotations.materialize import create_note_item_from_state
from chemvas.ui.annotations.state import note_state_dict
from chemvas.ui.canvas.canvas_text_style_state import set_text_style_for
from chemvas.ui.window import main_window_document_action_service
from chemvas.ui.window.main_window_document_dialogs import FigureExportOptions
from chemvas.ui.window.main_window_ports import (
    copy_selection_for_window,
    history_service_for_window,
    paste_selection_for_window,
    set_zoom_percent_for_window,
)
from tests.gui_workflow_support import _click, _key, _redo, _saved_note, _tool, activate
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing

_NOTE_PASTE_APPEARANCE = {
    "note_box_enabled": True,
    "note_border_enabled": True,
    "note_box_alpha": 0.4,
    "note_padding": 12.0,
    "text_line_spacing": 1.5,
}
_NOTE_PASTE_TEXT = "Recovery probe 2026-11-14\nOnly synthetic test content"
_NOTE_PASTE_LINE_HEIGHT = (1, 150.0)


def _note_paragraph_heights(note):
    heights = []
    block = note.document().begin()
    while block.isValid():
        fmt = block.blockFormat()
        heights.append((fmt.lineHeightType(), fmt.lineHeight()))
        block = block.next()
    return heights


def _note_paragraph_gap(note):
    document = note.document()
    layout = document.documentLayout()
    first = document.firstBlock()
    second = first.next()
    return (
        layout.blockBoundingRect(second).top() - layout.blockBoundingRect(first).top()
    )


def _set_note_clipboard(*, plain: str | None = None, html: str | None = None) -> None:
    mime = QMimeData()
    if html is not None:
        mime.setHtml(html)
    else:
        assert plain is not None
        mime.setText(plain)
    QApplication.clipboard().setMimeData(mime)


def _paste_into_note(window, canvas, route: str) -> None:
    if route == "edit_menu":
        paste_selection_for_window(window)
    else:
        QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Paste))
    QApplication.processEvents()


def _drop_text_through_viewport(
    canvas, scene_pos: QPointF, *, plain: str | None = None, html: str | None = None
) -> None:
    mime = QMimeData()
    if html is not None:
        mime.setHtml(html)
    else:
        assert plain is not None
        mime.setText(plain)
    viewport = canvas.viewport()
    view_pos = canvas.mapFromScene(scene_pos)
    pos = QPoint(int(view_pos.x()), int(view_pos.y()))
    drop_pos = QPointF(view_pos)
    actions = Qt.DropAction.CopyAction
    button = Qt.MouseButton.LeftButton
    modifiers = Qt.KeyboardModifier.NoModifier
    QApplication.sendEvent(
        viewport, QDragEnterEvent(pos, actions, mime, button, modifiers)
    )
    QApplication.sendEvent(
        viewport, QDragMoveEvent(pos, actions, mime, button, modifiers)
    )
    QApplication.sendEvent(
        viewport, QDropEvent(drop_pos, actions, mime, button, modifiers)
    )
    QApplication.processEvents()


def _commit_note_by_defocus(window, canvas) -> None:
    _tool(window, "select")
    _click(canvas, QPointF(300, 220))


def _note_bold_runs(note):
    runs = []
    block = note.document().begin()
    while block.isValid():
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            runs.append((fragment.text(), fragment.charFormat().fontWeight()))
            iterator += 1
        block = block.next()
    return runs


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
@pytest.mark.parametrize("reedit", [False, True])
def test_two_enters_preserve_an_empty_note_paragraph(drawing, tmp_path, key, reedit):
    window, canvas = drawing
    if reedit:
        note = _saved_note(drawing, tmp_path)
        _key(canvas, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    else:
        _tool(window, "note")
        _click(canvas, QPointF(-80, 35))
        note = canvas.runtime_state.note_items()[0]
    QTest.keyClicks(canvas, "a")
    _key(canvas, key)
    _key(canvas, key)
    QTest.keyClicks(canvas, "b")
    assert note.toPlainText() == "a\n\nb"
    heights = []
    block = note.document().begin()
    while block.isValid():
        heights.append(block.blockFormat().lineHeight())
        block = block.next()
    assert heights == [heights[0]] * 3


@pytest.mark.parametrize("route", ["edit_menu", "cmd_v"])
@pytest.mark.parametrize("html", [False, True])
def test_pasted_multiline_note_keeps_document_line_spacing(drawing, route, html):
    window, canvas = drawing
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    _tool(window, "note")
    _click(canvas, QPointF(-80, 35))
    note = canvas.runtime_state.note_items()[-1]
    if html:
        _set_note_clipboard(
            html=(
                '<p style="margin:0">Recovery <b>probe</b> 2026-11-14</p>'
                '<p style="margin:0">Only synthetic test content</p>'
            )
        )
    else:
        _set_note_clipboard(plain=_NOTE_PASTE_TEXT)
    _paste_into_note(window, canvas, route)
    assert note.toPlainText() == _NOTE_PASTE_TEXT
    heights = _note_paragraph_heights(note)
    assert heights == [_NOTE_PASTE_LINE_HEIGHT] * len(heights)
    live_gap = _note_paragraph_gap(note)
    if html:
        assert ("probe", QFont.Weight.Bold) in _note_bold_runs(note)
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == ""
    assert _note_paragraph_heights(note) == [_NOTE_PASTE_LINE_HEIGHT]
    _redo(canvas)
    assert note.toPlainText() == _NOTE_PASTE_TEXT
    assert _note_paragraph_heights(note) == [_NOTE_PASTE_LINE_HEIGHT] * 2
    _commit_note_by_defocus(window, canvas)
    session = canvas.services.canvas_document_session_service
    state = session.snapshot_state()
    record = next(n for n in state["notes"] if n["text"] == _NOTE_PASTE_TEXT)
    assert record["html"].count("line-height:150%") == len(heights)
    session.restore_state(state)
    restored = next(
        n
        for n in canvas.runtime_state.note_items()
        if n.toPlainText() == _NOTE_PASTE_TEXT
    )
    assert _note_paragraph_heights(restored) == heights
    assert _note_paragraph_gap(restored) == pytest.approx(live_gap)
    if html:
        assert ("probe", QFont.Weight.Bold) in _note_bold_runs(restored)


def test_paste_at_note_end_keeps_line_spacing_on_new_paragraphs(drawing):
    window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "old one\nold two")
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    controller.begin_note_edit(note)
    _key(canvas, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    _key(canvas, Qt.Key.Key_Return)
    _set_note_clipboard(plain="X\nY")
    paste_selection_for_window(window)
    assert note.toPlainText() == "old one\nold two\nX\nY"
    assert _note_paragraph_heights(note) == [_NOTE_PASTE_LINE_HEIGHT] * 4


def test_paste_replacing_selection_keeps_destination_line_spacing(drawing):
    window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "keep\nreplace me\nkeep")
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    controller.begin_note_edit(note)
    cursor = note.textCursor()
    block = note.document().findBlockByNumber(1)
    cursor.setPosition(block.position())
    cursor.movePosition(
        QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor
    )
    note.setTextCursor(cursor)
    _set_note_clipboard(plain="new one\nnew two")
    paste_selection_for_window(window)
    assert note.toPlainText() == "keep\nnew one\nnew two\nkeep"
    assert _note_paragraph_heights(note) == [_NOTE_PASTE_LINE_HEIGHT] * 4


def test_paste_with_empty_clipboard_does_not_touch_note(drawing):
    window, canvas = drawing
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    _tool(window, "note")
    _click(canvas, QPointF(-80, 35))
    note = canvas.runtime_state.note_items()[-1]
    before_heights = _note_paragraph_heights(note)
    document = note.document()
    assert document is not None
    QApplication.clipboard().clear()
    paste_selection_for_window(window)
    assert note.toPlainText() == ""
    assert _note_paragraph_heights(note) == before_heights
    assert not document.isUndoAvailable()


@pytest.mark.parametrize("html", [False, True])
def test_dropped_multiline_note_keeps_document_line_spacing(drawing, html):
    window, canvas = drawing
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    _tool(window, "note")
    _click(canvas, QPointF(-80, 35))
    note = canvas.runtime_state.note_items()[-1]
    drop_point = note.sceneBoundingRect().center()
    if html:
        payload = (
            '<p style="margin:0">Recovery <b>probe</b> 2026-11-14</p>'
            '<p style="margin:0">Only synthetic test content</p>'
        )
        _drop_text_through_viewport(canvas, drop_point, html=payload)
    else:
        _drop_text_through_viewport(canvas, drop_point, plain=_NOTE_PASTE_TEXT)
    assert note.toPlainText() == _NOTE_PASTE_TEXT
    heights = _note_paragraph_heights(note)
    assert heights == [_NOTE_PASTE_LINE_HEIGHT] * len(heights)
    live_gap = _note_paragraph_gap(note)
    live_height = note.sceneBoundingRect().height()
    if html:
        assert ("probe", QFont.Weight.Bold) in _note_bold_runs(note)
    _commit_note_by_defocus(window, canvas)
    session = canvas.services.canvas_document_session_service
    state = session.snapshot_state()
    record = next(n for n in state["notes"] if n["text"] == _NOTE_PASTE_TEXT)
    assert record["html"].count("line-height:150%") == len(heights)
    session.restore_state(state)
    restored = next(
        n
        for n in canvas.runtime_state.note_items()
        if n.toPlainText() == _NOTE_PASTE_TEXT
    )
    assert _note_paragraph_heights(restored) == heights
    assert _note_paragraph_gap(restored) == pytest.approx(live_gap)
    assert restored.sceneBoundingRect().height() == pytest.approx(live_height)
    if html:
        assert ("probe", QFont.Weight.Bold) in _note_bold_runs(restored)


def test_drop_into_note_middle_keeps_destination_line_spacing(drawing):
    window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "keep\nreplace me\nkeep")
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    controller.begin_note_edit(note)
    block = note.document().findBlockByNumber(1)
    layout = block.layout()
    line = layout.lineAt(0)
    drop_point = note.mapToScene(layout.position() + QPointF(2, line.height() / 2))
    view_point = canvas.mapFromScene(drop_point)
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=view_point)
    _drop_text_through_viewport(canvas, drop_point, plain="new one\nnew two")
    assert note.toPlainText() == "keep\nnew one\nnew tworeplace me\nkeep"
    heights = _note_paragraph_heights(note)
    assert heights == [_NOTE_PASTE_LINE_HEIGHT] * len(heights)


def test_paste_undo_restores_caret_before_insertion(drawing):
    window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "abc")
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    controller.begin_note_edit(note)
    caret_before = len("abc")
    cursor = note.textCursor()
    cursor.setPosition(caret_before)
    note.setTextCursor(cursor)
    before_html = note.toHtml()
    _set_note_clipboard(plain="XYZ")
    paste_selection_for_window(window)
    assert note.toPlainText() == "abcXYZ"
    document = note.document()
    assert document is not None
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "abc"
    assert note.toHtml() == before_html
    assert note.textCursor().position() == caret_before
    assert not note.textCursor().hasSelection()


def test_paste_undo_restores_caret_after_selection_replace(drawing):
    window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "keep\npick me\nkeep")
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    controller.begin_note_edit(note)
    block = note.document().findBlockByNumber(1)
    cursor = note.textCursor()
    cursor.setPosition(block.position())
    cursor.movePosition(
        QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor
    )
    caret_before = cursor.position()
    note.setTextCursor(cursor)
    _set_note_clipboard(plain="new")
    paste_selection_for_window(window)
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "keep\npick me\nkeep"
    assert note.textCursor().position() == caret_before


def test_empty_html_paste_does_not_add_undo_entry(drawing):
    window, canvas = drawing
    _tool(window, "note")
    _click(canvas, QPointF(-80, 35))
    note = canvas.runtime_state.note_items()[-1]
    document = note.document()
    assert document is not None
    _set_note_clipboard(html="")
    paste_selection_for_window(window)
    assert note.toPlainText() == ""
    assert not document.isUndoAvailable()


def test_image_only_clipboard_paste_is_no_op_without_undo(drawing):
    window, canvas = drawing
    _tool(window, "note")
    _click(canvas, QPointF(-80, 35))
    note = canvas.runtime_state.note_items()[-1]
    document = note.document()
    assert document is not None
    mime = QMimeData()
    mime.setImageData(QImage(4, 4, QImage.Format.Format_ARGB32))
    QApplication.clipboard().setMimeData(mime)
    paste_selection_for_window(window)
    assert note.toPlainText() == ""
    assert not document.isUndoAvailable()


@pytest.mark.parametrize(
    "payload,expected_text",
    [
        ("XY", "abcXYdef\nghi"),
        ("X\nY", "abcX\nYdef\nghi"),
    ],
    ids=["plain-inline", "plain-multiline"],
)
def test_midparagraph_paste_undo_redo_caret_and_typing(drawing, payload, expected_text):
    window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "abcdef\nghi")
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    controller.begin_note_edit(note)
    caret_before = 3
    cursor = note.textCursor()
    cursor.setPosition(caret_before)
    note.setTextCursor(cursor)
    _set_note_clipboard(plain=payload)
    paste_selection_for_window(window)
    assert note.toPlainText() == expected_text
    pasted_end = caret_before + len(payload)
    assert note.textCursor().position() == pasted_end
    assert (
        _note_paragraph_heights(note)
        == [_NOTE_PASTE_LINE_HEIGHT] * note.document().blockCount()
    )
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "abcdef\nghi"
    assert note.textCursor().position() == caret_before
    _redo(canvas)
    assert note.toPlainText() == expected_text
    assert note.textCursor().position() == pasted_end
    QTest.keyClicks(canvas, "!")
    assert (
        note.toPlainText()
        == expected_text[:pasted_end] + "!" + expected_text[pasted_end:]
    )


def test_midparagraph_html_paste_undo_redo_keeps_spacing_and_rich_text(drawing):
    window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "abcdef\nghi")
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    controller.begin_note_edit(note)
    caret_before = 3
    cursor = note.textCursor()
    cursor.setPosition(caret_before)
    note.setTextCursor(cursor)
    _set_note_clipboard(html='<p style="margin:0;line-height:300%"><b>XY</b></p>')
    paste_selection_for_window(window)
    assert "XY" in note.toPlainText()
    pasted_end = caret_before + len("XY")
    assert note.textCursor().position() == pasted_end
    assert (
        _note_paragraph_heights(note)
        == [_NOTE_PASTE_LINE_HEIGHT] * note.document().blockCount()
    )
    assert ("XY", QFont.Weight.Bold) in _note_bold_runs(note)
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "abcdef\nghi"
    assert note.textCursor().position() == caret_before
    _redo(canvas)
    assert note.textCursor().position() == pasted_end
    assert (
        _note_paragraph_heights(note)
        == [_NOTE_PASTE_LINE_HEIGHT] * note.document().blockCount()
    )
    assert ("XY", QFont.Weight.Bold) in _note_bold_runs(note)


def test_midparagraph_paste_undo_redo_caret_after_selection_replace(drawing):
    window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "keep\npick me\nkeep")
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    controller.begin_note_edit(note)
    block = note.document().findBlockByNumber(1)
    cursor = note.textCursor()
    cursor.setPosition(block.position())
    cursor.movePosition(
        QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor
    )
    selection_end = cursor.position()
    note.setTextCursor(cursor)
    _set_note_clipboard(plain="new")
    paste_selection_for_window(window)
    pasted_end = block.position() + len("new")
    assert note.toPlainText() == "keep\nnew\nkeep"
    assert note.textCursor().position() == pasted_end
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.textCursor().position() == selection_end
    _redo(canvas)
    assert note.textCursor().position() == pasted_end
    QTest.keyClicks(canvas, "!")
    assert note.toPlainText() == "keep\nnew!\nkeep"


def test_midparagraph_drop_undo_redo_caret_and_persisted_snapshot(drawing):
    window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "keep\nreplace me\nkeep")
    canvas.services.style_controller.set_note_appearance(_NOTE_PASTE_APPEARANCE)
    controller.begin_note_edit(note)
    block = note.document().findBlockByNumber(1)
    layout = block.layout()
    line = layout.lineAt(0)
    caret_before = block.position()
    cursor = note.textCursor()
    cursor.setPosition(caret_before)
    note.setTextCursor(cursor)
    drop_point = note.mapToScene(layout.position() + QPointF(2, line.height() / 2))
    payload = "N1\nN2"
    _drop_text_through_viewport(canvas, drop_point, plain=payload)
    expected_text = f"keep\n{payload}replace me\nkeep"
    assert note.toPlainText() == expected_text
    pasted_end = caret_before + len(payload)
    assert note.textCursor().position() == pasted_end
    assert (
        _note_paragraph_heights(note)
        == [_NOTE_PASTE_LINE_HEIGHT] * note.document().blockCount()
    )
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "keep\nreplace me\nkeep"
    assert note.textCursor().position() == caret_before
    _redo(canvas)
    assert note.toPlainText() == expected_text
    assert note.textCursor().position() == pasted_end
    _commit_note_by_defocus(window, canvas)
    session = canvas.services.canvas_document_session_service
    state = session.snapshot_state()
    record = next(n for n in state["notes"] if n["text"] == expected_text)
    assert record["text"] == expected_text
    assert record["html"].count("line-height:150%") == note.document().blockCount()


@pytest.mark.parametrize(
    "alignment,fraction", [("left", 0), ("center", 0.5), ("right", 1)]
)
def test_note_alignment_moves_short_line_within_longest_line(
    drawing, alignment, fraction
):
    _window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "Hi\na much longer second line")
    controller.begin_note_edit(note)
    controller.set_text_alignment(alignment)
    first = note.document().firstBlock().layout().lineAt(0)
    second = note.document().lastBlock().layout().lineAt(0)
    start = first.cursorToX(0)[0] - second.cursorToX(0)[0]
    expected = fraction * (second.naturalTextWidth() - first.naturalTextWidth())
    assert start == pytest.approx(expected, abs=0.1)
    assert note.toPlainText() == "Hi\na much longer second line"


def test_note_natural_width_tracks_edits_and_restores_alignment(drawing):
    _window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "Hi\na much longer second line")
    controller.begin_note_edit(note)
    controller.set_text_alignment("right")
    initial_width = note.textWidth()
    _key(canvas, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClicks(canvas, " extended several words")
    assert note.textWidth() > initial_width
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.textWidth() == pytest.approx(initial_width)
    controller.finish_note_edit()
    state = note_state_dict(note)
    restored = create_note_item_from_state(
        state,
        note_item_factory=lambda: new_note_item_for(canvas),
        note_style_applier=controller.apply_note_style,
    )
    assert restored.toPlainText() == note.toPlainText()
    assert restored.textWidth() == pytest.approx(initial_width)
    for item in (note, restored):
        first = item.document().firstBlock().layout().lineAt(0)
        last = item.document().lastBlock().layout().lineAt(0)
        assert first.cursorToX(0)[0] > last.cursorToX(0)[0]
        assert item.document().firstBlock().layout().lineCount() == 1
        assert item.document().lastBlock().layout().lineCount() == 1
    assert note_state_dict(note) == state


def test_return_keeps_native_list_exit_and_shift_line_break(drawing):
    _window, canvas = drawing
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(0, 0), "")
    note.setHtml("<ul><li>one</li></ul>")
    controller.begin_note_edit(note)
    _key(canvas, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    assert note.textCursor().currentList() is not None
    _key(canvas, Qt.Key.Key_Return)
    assert note.textCursor().currentList() is not None
    assert not note.textCursor().block().text()
    _key(canvas, Qt.Key.Key_Return)
    assert note.textCursor().currentList() is None
    block_count = note.document().blockCount()
    _key(canvas, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert note.document().blockCount() == block_count
    assert note.toPlainText() == "one\n\n"


def test_opaque_note_box_paints_behind_text(drawing):
    _window, canvas = drawing
    set_text_style_for(canvas, "note_box_enabled", True)
    set_text_style_for(canvas, "note_box_color", QColor("white"))
    set_text_style_for(canvas, "note_box_alpha", 1.0)
    note = canvas.services.note_controller.create_text_note(QPointF(0, 0), "HHHHHHHH")
    image = QImage(400, 120, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    canvas.scene().render(painter, QRectF(0, 0, 400, 120), note.sceneBoundingRect())
    painter.end()
    assert any(
        image.pixelColor(x, y).lightness() < 100
        for y in range(image.height())
        for x in range(image.width())
    )


def test_tool_switch_commits_note_and_routes_undo_to_drawing(drawing, tmp_path):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    QTest.keyClicks(canvas, " changed")
    _tool(window, "bond")
    assert not note.hasFocus()
    assert note.textInteractionFlags() == Qt.TextInteractionFlag.NoTextInteraction
    _click(canvas, QPointF(70, -35))
    assert len(canvas.model.bonds) == 1
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert not canvas.model.bonds
    assert note.toPlainText() == "alpha beta gamma changed"
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "alpha beta gamma"


def test_text_undo_stays_inside_reopened_edit_session(drawing, tmp_path):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    history = history_service_for_window(window)
    count = len(history.state.history)
    QTest.keyClicks(canvas, " changed", delay=10)
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "alpha beta gamma"
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "alpha beta gamma"
    _redo(canvas)
    assert note.toPlainText() == "alpha beta gamma changed"
    assert len(history.state.history) == count


def _text_point(canvas, note, index):
    block = note.document().firstBlock()
    layout = block.layout()
    line = layout.lineAt(0)
    x, _ = line.cursorToX(index)
    # Stay inside the text area even when view-coordinate rounding shifts the
    # left margin by a fraction of a scene pixel.
    local = layout.position() + QPointF(x + 0.5, line.y() + line.height() / 2)
    return canvas.mapFromScene(note.mapToScene(local))


def test_editing_note_supports_mouse_drag_selection(drawing, tmp_path):
    _, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    start, end = [_text_point(canvas, note, i) for i in (0, 6)]
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end, 30)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert note.textCursor().selectedText() == "alpha "
    QTest.keyClicks(canvas, "new ")
    assert note.toPlainText() == "new beta gamma"


def test_unsaved_chrome_tracks_live_text_and_undo(drawing, tmp_path):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    services = window.services
    count = len(history_service_for_window(window).state.history)
    QTest.keyClicks(canvas, " changed")
    QApplication.processEvents()
    assert services.canvas_document_service.is_dirty(canvas)
    assert window.isWindowModified()
    assert "●" in window.tab_references.canvas_tabs.tabText(0)
    assert note.hasFocus()
    assert len(history_service_for_window(window).state.history) == count
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert not services.canvas_document_service.is_dirty(canvas)
    assert not window.isWindowModified()
    assert "●" not in window.tab_references.canvas_tabs.tabText(0)


def test_double_click_selects_word_and_later_click_places_caret(drawing, tmp_path):
    _, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    QTest.mouseDClick(
        canvas.viewport(),
        Qt.MouseButton.LeftButton,
        pos=_text_point(canvas, note, 2),
    )
    assert note.textCursor().selectedText() == "alpha"
    QTest.mouseRelease(
        canvas.viewport(), Qt.MouseButton.LeftButton, pos=_text_point(canvas, note, 2)
    )
    # A prompt third click selects a paragraph. Advance both the actual Qt
    # timer and QTest's synthetic event timestamps beyond that gesture window.
    interval = QApplication.doubleClickInterval() + 100
    QTest.qWait(interval)
    QTest.mouseClick(
        canvas.viewport(),
        Qt.MouseButton.LeftButton,
        pos=_text_point(canvas, note, 1),
        delay=interval,
    )
    assert not note.textCursor().hasSelection()


def test_shift_click_extends_text_selection(drawing, tmp_path):
    _, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    QTest.mouseClick(
        canvas.viewport(),
        Qt.MouseButton.LeftButton,
        pos=_text_point(canvas, note, 1),
    )
    QTest.mouseClick(
        canvas.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ShiftModifier,
        _text_point(canvas, note, 6),
    )
    assert note.textCursor().selectedText() == "lpha "


def test_bold_toolbar_keeps_editor_focus_and_live_dirty_state(drawing, tmp_path):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    html = note.toHtml()
    _key(canvas, Qt.Key.Key_Home)
    _key(canvas, Qt.Key.Key_End, Qt.KeyboardModifier.ShiftModifier)
    button = next(
        b
        for b in window.findChildren(QToolButton)
        if b.toolTip() == "Bold the selected text"
    )
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert note.hasFocus()
    assert note.toHtml() != html
    assert window.isWindowModified()
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toHtml() == html
    assert not window.isWindowModified()


def test_empty_new_note_leaves_no_undo_or_dirty_marker(drawing):
    window, canvas = drawing
    _tool(window, "note")
    _click(canvas, QPointF(-80, 35))
    QTest.keyClicks(canvas, "draft")
    assert window.isWindowModified()
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    _tool(window, "bond")
    assert not canvas.runtime_state.note_items()
    assert not history_service_for_window(window).can_undo()
    assert not window.services.canvas_document_service.is_dirty(canvas)
    assert not window.isWindowModified()


def test_saving_an_empty_new_note_keeps_the_editor_but_not_a_blank_note(
    drawing, tmp_path
):
    window, canvas = drawing
    path = tmp_path / "drawing.cdxml"
    _tool(window, "bond")
    _click(canvas, QPointF(-70, -40))
    set_text_style_for(canvas, "note_box_enabled", True)
    actions = window.services.document_action_service
    assert actions.save_canvas_to_path(window, str(path))
    history = history_service_for_window(window)
    stacks = history.capture_stack_snapshot()
    _tool(window, "note")
    _click(canvas, QPointF(20, 35))
    note = canvas.runtime_state.note_items()[0]
    assert not window.services.canvas_document_service.is_dirty(canvas)
    _key(canvas, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert read_payload(path.read_bytes())["state"]["notes"] == []
    assert b"<embeddedobject" not in path.read_bytes()
    assert note.hasFocus()
    QTest.keyClicks(canvas, "reagent")
    assert window.isWindowModified()
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert not window.isWindowModified()
    _key(canvas, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    _redo(canvas)
    assert note.toPlainText() == "reagent"
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    _key(canvas, Qt.Key.Key_Escape)
    assert not canvas.runtime_state.note_items()
    assert not window.services.canvas_document_service.is_dirty(canvas)
    assert not window.isWindowModified()
    history.verify_stack_snapshot(stacks)


@pytest.mark.parametrize(
    "prompt", ["cancel", "error", "overwrite", "figure", "mol", "open", "open_error"]
)
def test_save_dialog_returns_to_live_note(drawing, tmp_path, monkeypatch, prompt):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    before = note.toPlainText()
    QTest.keyClicks(canvas, " Pd/C")
    _key(canvas, Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
    position = note.textCursor().position()
    assert note.textCursor().selectedText() == "C"
    history = history_service_for_window(window)
    stacks = history.capture_stack_snapshot()
    dialogs = []

    def dismiss(parent, title, *args, **kwargs):
        dialogs.append(title)
        # Exercise modal focus changes without opening a native file picker.
        dialog = QDialog(parent)
        QTimer.singleShot(60, dialog.reject)
        dialog.exec()
        return "", ""

    actions = window.services.document_action_service
    if prompt == "cancel":
        monkeypatch.setattr(QFileDialog, "getSaveFileName", dismiss)
        assert not actions.save_canvas_as(window)
    elif prompt == "open":
        monkeypatch.setattr(QFileDialog, "getOpenFileName", dismiss)
        assert not actions.load_canvas(window)
    elif prompt == "open_error":
        path = tmp_path / "interrupted.cdxml"
        path.write_text("<CDXML><page>", encoding="utf-8")
        monkeypatch.setattr(QMessageBox, "warning", dismiss)
        assert not actions.load_canvas_from_path(window, str(path))
        assert dialogs == ["Open Error"]
    elif prompt == "figure":
        options = FigureExportOptions(
            fmt="png", sizing="col1", scope="canvas", dpi=300, background="transparent"
        )
        monkeypatch.setattr(
            main_window_document_action_service,
            "prompt_export_options",
            lambda w: options,
        )
        path = tmp_path / "figure.png"

        def choose_png(*args, **kwargs):
            dismiss(*args, **kwargs)
            return str(path), "PNG (*.png)"

        monkeypatch.setattr(QFileDialog, "getSaveFileName", choose_png)
        actions.export_figure(window)
        assert not QImage(str(path)).isNull()
    elif prompt == "mol":
        monkeypatch.setattr(QMessageBox, "warning", dismiss)
        actions.export_mol(window, selected_only=True)
        assert dialogs == ["Export Error"]
    elif prompt == "overwrite":
        path = tmp_path / "existing.cdxml"
        path.write_bytes(b"unchanged")

        def cancel_overwrite(box):
            dialogs.append(box.windowTitle())
            QTimer.singleShot(60, box.reject)
            return QDialog.exec(box)

        monkeypatch.setattr(QMessageBox, "exec", cancel_overwrite)
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *a, **kw: (str(path.with_suffix("")), "ChemDraw XML (*.cdxml)"),
        )
        assert not actions.save_canvas_as(window)
        assert path.read_bytes() == b"unchanged"
    else:

        def fail_save(*args, **kwargs):
            raise OSError("write failed")

        monkeypatch.setattr(QMessageBox, "warning", dismiss)
        monkeypatch.setattr(
            canvas.services.canvas_document_session_service, "save_to_file", fail_save
        )
        assert not actions.save_canvas(window)

    activate(window)
    QApplication.processEvents()
    assert len(dialogs) == 1
    assert note.hasFocus() and not note.format_popup_open
    assert note.textCursor().position() == position
    assert note.textCursor().selectedText() == "C"
    history.verify_stack_snapshot(stacks)
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.hasFocus() and note.toPlainText() == before
    assert not window.isWindowModified()


def test_dialog_owned_by_another_window_still_ends_note_editing(drawing):
    window, canvas = drawing
    _tool(window, "note")
    _click(canvas, QPointF(-80, 35))
    QTest.keyClicks(canvas, "EtOH")
    note = canvas.runtime_state.note_items()[0]
    assert note.hasFocus()
    other = QDialog()
    dialog = QDialog(other)
    QTimer.singleShot(60, dialog.reject)
    dialog.exec()
    activate(window)
    assert not note.hasFocus()
    assert note.textInteractionFlags() == Qt.TextInteractionFlag.NoTextInteraction
    assert history_service_for_window(window).can_undo()


@pytest.mark.parametrize("choose_save", [False, True])
def test_cancel_close_returns_to_selected_note_text(drawing, monkeypatch, choose_save):
    window, canvas = drawing
    _tool(window, "note")
    _click(canvas, QPointF(-80, 35))
    QTest.keyClicks(canvas, "Pd/C 10%")
    note = canvas.runtime_state.note_items()[0]
    for _ in range(3):
        _key(canvas, Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
    assert note.textCursor().selectedText() == "10%"
    history = history_service_for_window(window)
    stacks = history.capture_stack_snapshot()
    dialogs = []

    def cancel_dialog(parent, title, *args, **kwargs):
        dialogs.append(title)
        dialog = QDialog(parent)
        QTimer.singleShot(60, dialog.reject)
        dialog.exec()
        return "", ""

    def confirm(*args, **kwargs):
        cancel_dialog(*args, **kwargs)
        return (
            QMessageBox.StandardButton.Save
            if choose_save
            else QMessageBox.StandardButton.Cancel
        )

    monkeypatch.setattr(QMessageBox, "question", confirm)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", cancel_dialog)
    assert not window.close()
    assert len(dialogs) == (2 if choose_save else 1)
    assert window.isVisible() and window.isWindowModified()
    history.verify_stack_snapshot(stacks)
    activate(window)
    assert note.hasFocus() and not note.format_popup_open
    assert note.textCursor().selectedText() == "10%"
    QTest.keyClicks(canvas, "5%")
    assert note.toPlainText() == "Pd/C 5%"
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "Pd/C 10%"
    history.verify_stack_snapshot(stacks)


@pytest.mark.parametrize("blank", [False, True])
@pytest.mark.parametrize("fail_render", [False, True])
def test_orbital_save_preserves_live_note_and_text_history(
    drawing, tmp_path, monkeypatch, blank, fail_render
):
    window, canvas = drawing
    _tool(window, "orbital")
    _click(canvas, QPointF(-80, 0))
    path = tmp_path / "orbital.cdxml"
    assert window.services.document_action_service.save_canvas_to_path(
        window, str(path)
    )
    original = path.read_bytes()
    assert b"<embeddedobject" in original
    history = history_service_for_window(window)
    stacks = history.capture_stack_snapshot()
    _tool(window, "note")
    _click(canvas, QPointF(40, 40))
    note = canvas.runtime_state.note_items()[0]
    QTest.keyClicks(canvas, "reagent")
    if blank:
        _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    if fail_render:
        note.setOpacity(0.625)

        def fail(*args, **kwargs):
            assert note.hasFocus() and note.effectiveOpacity() == 0
            raise RuntimeError("orbital rendering failed")

        monkeypatch.setattr(canvas.scene(), "render", fail)

    # Check the renderer's cleanup before a modal warning can take focus.
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    _key(canvas, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert note.hasFocus()
    assert note.opacity() == (0.625 if fail_render else 1.0)
    history.verify_stack_snapshot(stacks)
    if fail_render:
        assert len(warnings) == 1 and "orbital rendering failed" in warnings[0]
        assert path.read_bytes() == original
    else:
        assert not warnings
        notes = read_payload(path.read_bytes())["state"]["notes"]
        assert [n["text"] for n in notes] == ([] if blank else ["reagent"])
    if blank:
        _redo(canvas)
    else:
        _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.hasFocus()
    assert note.toPlainText() == ("reagent" if blank else "")
    history.verify_stack_snapshot(stacks)


def test_tool_switch_deletes_empty_existing_note_and_undo_restores_it(
    drawing, tmp_path
):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    _key(canvas, Qt.Key.Key_Home)
    _key(canvas, Qt.Key.Key_End, Qt.KeyboardModifier.ShiftModifier)
    _key(canvas, Qt.Key.Key_Backspace)
    _tool(window, "bond")
    assert not canvas.runtime_state.note_items()
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert canvas.runtime_state.note_items() == [note]
    assert note.toPlainText() == "alpha beta gamma"
    assert not window.isWindowModified()
    _redo(canvas)
    assert not canvas.runtime_state.note_items()
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "alpha beta gamma"


def test_repeated_begin_edit_does_not_clear_active_session_undo(drawing, tmp_path):
    _, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    QTest.keyClicks(canvas, " changed")
    canvas.services.note_controller.begin_note_edit(note)
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "alpha beta gamma"


def test_save_while_editing_keeps_session_undo_and_updates_chrome(drawing, tmp_path):

    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    QTest.keyClicks(canvas, " changed")
    _key(canvas, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert note.hasFocus()
    assert not window.isWindowModified()
    payload = read_payload((tmp_path / "note.cdxml").read_text(encoding="utf-8"))
    assert payload["state"]["notes"][0]["text"] == "alpha beta gamma changed"
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "alpha beta gamma"
    assert window.isWindowModified()
    _redo(canvas)
    assert note.toPlainText() == "alpha beta gamma changed"
    assert not window.isWindowModified()


def test_switch_between_notes_commits_each_edit_independently(drawing, tmp_path):
    window, canvas = drawing
    first = _saved_note(drawing, tmp_path)
    QTest.keyClicks(canvas, " changed")
    _click(canvas, QPointF(-80, 80))
    QTest.keyClicks(canvas, "second")
    second = next(n for n in canvas.runtime_state.note_items() if n is not first)
    _tool(window, "bond")
    history = history_service_for_window(window)
    history.undo()
    assert canvas.runtime_state.note_items() == [first]
    assert first.toPlainText() == "alpha beta gamma changed"
    history.undo()
    assert first.toPlainText() == "alpha beta gamma"
    history.redo()
    history.redo()
    assert second in canvas.runtime_state.note_items()
    assert second.toPlainText() == "second"


def test_rich_text_session_undo_preserves_committed_format(drawing, tmp_path):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    cursor = note.textCursor()
    cursor.select(QTextCursor.SelectionType.Document)
    note.setTextCursor(cursor)
    canvas.services.note_controller.toggle_text_bold()
    _tool(window, "select")
    html = note.toHtml()
    _tool(window, "note")
    _click(canvas, note.sceneBoundingRect().center())
    _key(canvas, Qt.Key.Key_End)
    QTest.keyClicks(canvas, " changed")
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toHtml() == html


def test_dirty_observer_failure_does_not_lose_editor_text_or_history(drawing, tmp_path):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    callback_state = canvas.runtime_state.callback_state
    original = callback_state.document_change

    refresh_calls = []

    def fail_refresh(**kwargs):
        refresh_calls.append(kwargs)
        raise RuntimeError("chrome refresh failed")

    callback_state.document_change = fail_refresh
    try:
        QTest.keyClicks(canvas, " changed")
        assert refresh_calls and refresh_calls[0]["edited_note"] is note
        assert note.toPlainText() == "alpha beta gamma changed"
        _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        assert note.toPlainText() == "alpha beta gamma"
        _redo(canvas)
        _tool(window, "bond")
        history_service_for_window(window).undo()
        assert note.toPlainText() == "alpha beta gamma"
    finally:
        callback_state.document_change = original


@pytest.mark.parametrize("origin", ["typed", "reopened", "pasted"])
# Both finishes end in the note tool's deactivation, so each one takes every
# rich and padded value once instead of the full product.
@pytest.mark.parametrize(
    "rich,padded,finish",
    [
        (False, False, "escape"),
        (True, True, "escape"),
        (True, False, "tool"),
        (False, True, "tool"),
    ],
)
def test_note_reentry_without_edit_preserves_document_redo(
    drawing, tmp_path, origin, finish, rich, padded
):

    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    if padded:
        _key(canvas, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClicks(canvas, "  padded note  ")
    if rich:
        _key(canvas, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        canvas.services.note_controller.toggle_text_bold()
    _key(canvas, Qt.Key.Key_Escape)
    services = window.services
    path = tmp_path / "reentry.cdxml"
    assert services.document_action_service.save_canvas_to_path(window, str(path))
    if origin == "reopened":
        state = read_payload(path.read_text(encoding="utf-8"))["state"]
        services.canvas_document_service.replace_canvas_with_state(
            window, canvas, state=state, file_path=str(path)
        )
        note = canvas.runtime_state.note_items()[0]
    elif origin == "pasted":
        _tool(window, "select")
        _click(canvas, note.sceneBoundingRect().center())
        assert copy_selection_for_window(window)
        paste_selection_for_window(window)
        note = next(
            item for item in canvas.runtime_state.note_items() if item is not note
        )
    history = history_service_for_window(window)
    set_zoom_percent_for_window(window, 180)
    canvas.centerOn(0, 0)
    _tool(window, "bond")
    start, end = [canvas.mapFromScene(QPointF(x, 100)) for x in (160, 210)]
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert sum(atom is not None for atom in canvas.model.atoms) == 2
    history.undo()
    assert not any(atom is not None for atom in canvas.model.atoms)
    before_stacks = history.capture_stack_snapshot()
    before_note = note_state_dict(note)
    before_dirty = window.isWindowModified()
    _tool(window, "note")
    _click(canvas, note.sceneBoundingRect().center())
    assert note.hasFocus()
    if finish == "escape":
        _key(canvas, Qt.Key.Key_Escape)
    else:
        _tool(window, "bond")
    history.verify_stack_snapshot(before_stacks)
    assert note_state_dict(note) == before_note
    assert window.isWindowModified() == before_dirty
    if padded:
        assert note.toPlainText() == "  padded note  "
    _redo(canvas)
    assert sum(atom is not None for atom in canvas.model.atoms) == 2


@pytest.mark.parametrize("key", [Qt.Key.Key_Backtab, Qt.Key.Key_Tab])
def test_note_shift_tab_keeps_editor_and_canvas_keyboard_focus(
    drawing, monkeypatch, key
):
    window, canvas = drawing
    atom_id = canvas.services.canvas_atom_mutation_service.add_atom("C", 80, -30)
    _tool(window, "note")
    _click(canvas, QPointF(-80, 35))
    QTest.keyClicks(canvas, "abc")
    note = canvas.runtime_state.note_items()[0]
    history = history_service_for_window(window)
    stacks = history.capture_stack_snapshot()
    _key(canvas, key, Qt.KeyboardModifier.ShiftModifier)
    assert note.hasFocus()
    assert QApplication.focusWidget() in (canvas, canvas.viewport())
    assert note.toPlainText() == "abc"
    history.verify_stack_snapshot(stacks)
    _key(canvas, Qt.Key.Key_Tab)
    assert note.toPlainText() == "abc\t"
    _key(canvas, Qt.Key.Key_Escape)
    # Wayland may prohibit QTest's pointer warp; provide only the global
    # cursor source. Key dispatch and the hover hit test remain real.
    monkeypatch.setattr(
        "chemvas.ui.tools.hover.QCursor.pos",
        lambda: canvas.viewport().mapToGlobal(canvas.mapFromScene(QPointF(80, -30))),
    )
    _key(canvas, Qt.Key.Key_N)
    assert canvas.model.atoms[atom_id].element == "N"
    monkeypatch.setattr(
        "chemvas.ui.tools.hover.QCursor.pos",
        lambda: canvas.viewport().mapToGlobal(canvas.mapFromScene(QPointF(160, 100))),
    )
    _key(canvas, Qt.Key.Key_X)
    assert window.services.context_bar_service.active_tool_name(window) == "bond"
    _key(canvas, Qt.Key.Key_Space)
    assert window.services.context_bar_service.active_tool_name(window) == "select"
