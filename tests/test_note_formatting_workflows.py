"""Text controls share one selection scope and preserve mixed rich text."""

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFont,
    QInputMethodEvent,
    QKeySequence,
    QTextCharFormat,
    QTextCursor,
)
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QMessageBox,
    QToolButton,
)

from chemvas.ui.canvas.canvas_note_snapshots import _NoteSceneRectTransaction
from chemvas.ui.scene.note_item_access import NoteTextState
from tests.document_file_helpers import read_document
from tests.gui_workflow_support import _tool
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


def _select(note, start, end):
    cursor = note.textCursor()
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    note.setTextCursor(cursor)


def _char_format(note, position):
    cursor = QTextCursor(note.document())
    cursor.setPosition(position)
    cursor.movePosition(
        QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor
    )
    return cursor.charFormat()


def _format_range(note, start, end, fmt):
    cursor = QTextCursor(note.document())
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    cursor.mergeCharFormat(fmt)


def _button(window, tooltip):
    button = next(b for b in window.findChildren(QToolButton) if b.toolTip() == tooltip)
    assert button.isVisible() and button.isEnabled()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def _choose_popup(menu, action, open_popup):
    errors = []
    chosen = []
    if action is not None:
        action.triggered.connect(lambda: chosen.append(action.text()))

    def choose():
        try:
            assert menu.isVisible()
            # Dispatch the popup's activation before the synthetic click hides
            # it; otherwise offscreen can deliver a stale activation afterward.
            QApplication.processEvents()
            if action is None:
                QTest.keyClick(menu, Qt.Key.Key_Escape)
            else:
                assert action.isEnabled()
                QTest.mouseClick(
                    menu,
                    Qt.MouseButton.LeftButton,
                    pos=menu.actionGeometry(action).center(),
                )
        except Exception as error:
            errors.append(error)
        finally:
            menu.close()

    QTimer.singleShot(0, choose)
    open_popup()
    QApplication.processEvents()
    if errors:
        raise errors[0]
    assert chosen == ([] if action is None else [action.text()])


def _font_menu(window, family):
    button = window.findChild(QToolButton, "toolButton_note")
    menu = button.menu()
    action = (
        None
        if family is None
        else next(action for action in menu.actions() if action.text() == family)
    )
    _choose_popup(
        menu,
        action,
        lambda: QTest.mouseClick(
            button,
            Qt.MouseButton.LeftButton,
            pos=QPoint(button.width() - 3, button.height() - 3),
        ),
    )


def _main_menu(window, title, command):
    bar = window.menuBar()
    # QTest clicks QWidget coordinates, not the macOS system menu bar.
    bar.setNativeMenuBar(False)
    QApplication.processEvents()
    menu_action = next(action for action in bar.actions() if action.text() == title)
    menu = menu_action.menu()
    action = next(action for action in menu.actions() if action.text() == command)
    _choose_popup(
        menu,
        action,
        lambda: QTest.mouseClick(
            bar, Qt.MouseButton.LeftButton, pos=bar.actionGeometry(menu_action).center()
        ),
    )


def _note(drawing, text="Scheme 1\nconditions"):
    window, canvas = drawing
    _tool(window, "note")
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(-70, -20), text)
    controller.begin_note_edit(note)
    assert note.hasFocus()
    return controller, note


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("delta", [-1, 1])
def test_size_steps_each_selected_run_without_direction_or_other_format_loss(
    drawing, reverse, delta
):
    window, _canvas = drawing
    _controller, note = _note(drawing)
    title = QTextCharFormat()
    title.setFontPointSize(20)
    title.setFontWeight(QFont.Weight.Bold)
    title.setForeground(QColor("#123456"))
    body = QTextCharFormat()
    body.setFontPointSize(10)
    body.setFontItalic(True)
    body.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignSubScript)
    _format_range(note, 0, 8, title)
    _format_range(note, 9, 19, body)
    _select(note, 19 if reverse else 0, 0 if reverse else 19)
    before = note.toHtml()
    cursor_before = (note.textCursor().anchor(), note.textCursor().position())
    _button(window, "Increase font size" if delta > 0 else "Decrease font size")
    assert [_char_format(note, i).fontPointSize() for i in (0, 9)] == [
        20 + delta,
        10 + delta,
    ]
    assert _char_format(note, 0).fontWeight() == QFont.Weight.Bold
    assert _char_format(note, 0).foreground().color() == QColor("#123456")
    assert _char_format(note, 9).fontItalic()
    assert (
        _char_format(note, 9).verticalAlignment()
        == QTextCharFormat.VerticalAlignment.AlignSubScript
    )
    assert note.hasFocus()
    assert (note.textCursor().anchor(), note.textCursor().position()) == cursor_before
    QTest.keyClick(
        note.scene().views()[0], Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier
    )
    assert note.toHtml() == before


@pytest.mark.parametrize("reverse", [False, True])
def test_font_family_changes_only_selected_text_and_keeps_cursor(drawing, reverse):
    controller, note = _note(drawing, "CH2Cl2 reflux")
    before = note.toHtml()
    original_family = _char_format(note, 5).fontFamilies()
    _select(note, 3 if reverse else 0, 0 if reverse else 3)
    selection = (note.textCursor().anchor(), note.textCursor().position())
    controller.set_text_font_family("Courier New")
    assert _char_format(note, 0).fontFamilies() == ["Courier New"]
    assert _char_format(note, 5).fontFamilies() == original_family
    assert (note.textCursor().anchor(), note.textCursor().position()) == selection
    assert note.hasFocus()
    note.document().undo()
    assert note.toHtml() == before


def test_actual_font_menu_preserves_selected_text_scope_and_editor(drawing):
    window, canvas = drawing
    _controller, note = _note(drawing, "CH2Cl2 reflux")
    _select(note, 3, 0)
    before = note.toHtml()
    family = _char_format(note, 5).fontFamilies()
    _font_menu(window, "Courier New")
    assert _char_format(note, 0).fontFamilies() == ["Courier New"]
    assert _char_format(note, 5).fontFamilies() == family
    assert (note.textCursor().anchor(), note.textCursor().position()) == (3, 0)
    assert note.hasFocus()
    QTest.keyClick(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toHtml() == before


def test_reselecting_the_font_keeps_redo_but_still_updates_mixed_text(
    drawing, tmp_path
):
    window, canvas = drawing
    _controller, note = _note(drawing, "Pd/C")
    _select(note, 0, 2)
    _font_menu(window, "Courier New")
    actions = window.services.document_action_service
    assert actions.save_canvas_to_path(window, str(tmp_path / "catalyst.cdxml"))
    keys = QKeySequence.StandardKey
    _window_key(window, keys.MoveToEndOfDocument)
    QTest.keyClicks(canvas, " 5%")
    _window_key(window, keys.Undo)
    assert note.toPlainText() == "Pd/C" and note.document().isRedoAvailable()
    _select(note, 2, 0)
    _font_menu(window, "Courier New")
    assert note.textCursor().selectedText() == "Pd" and not window.isWindowModified()
    _window_key(window, keys.Redo)
    assert note.toPlainText() == "Pd/C 5%"

    # The cursor ends in the matching part, but the rest still needs formatting.
    _select(note, 4, 0)
    assert _char_format(note, 3).fontFamilies() != ["Courier New"]
    _font_menu(window, "Courier New")
    assert _char_format(note, 3).fontFamilies() == ["Courier New"]
    _window_key(window, keys.Undo)
    assert _char_format(note, 3).fontFamilies() != ["Courier New"]


@pytest.mark.parametrize("exit_route", ["tool", "other-widget"])
def test_font_popup_cancel_keeps_editor_until_a_real_focus_exit(drawing, exit_route):
    window, canvas = drawing
    controller, note = _note(drawing, "Caption")
    _select(note, 7, 7)
    QTest.keyClicks(canvas, " changed")
    _select(note, 3, 0)
    before = note.toHtml()
    history = canvas.services.history_service
    stack = history.capture_stack_snapshot()
    _font_menu(window, None)
    assert note.hasFocus()
    assert (note.textCursor().anchor(), note.textCursor().position()) == (3, 0)
    assert note.toHtml() == before
    history.verify_stack_snapshot(stack)
    if exit_route == "tool":
        _tool(window, "bond")
    else:
        window.findChild(QToolButton, "statusZoomFitButton").setFocus()
    assert not note.hasFocus()
    assert not note.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable
    assert not controller.text_format_targets()
    assert len(history.state.history) == len(stack.history) + 1
    history.undo()
    assert note.toPlainText() == "Caption"
    history.redo()
    assert note.toHtml() == before


def test_real_edit_menu_undo_redo_does_not_commit_the_note_session(drawing):
    window, canvas = drawing
    _controller, note = _note(drawing, "Caption")
    _select(note, 7, 7)
    history = canvas.services.history_service
    stack = history.capture_stack_snapshot()
    QTest.keyClicks(canvas, " changed")
    _main_menu(window, "Edit", "Undo")
    assert note.toPlainText() == "Caption"
    _main_menu(window, "Edit", "Redo")
    assert note.toPlainText() == "Caption changed"
    assert note.hasFocus()
    history.verify_stack_snapshot(stack)


def test_real_file_menu_save_preserves_live_editing_and_serializes_text(
    drawing, tmp_path
):
    window, canvas = drawing
    _controller, note = _note(drawing, "Caption")
    path = tmp_path / "menu-saved.cdxml"
    actions = window.services.document_action_service
    assert actions.save_canvas_to_path(window, str(path))
    _select(note, 7, 7)
    QTest.keyClicks(canvas, " changed")
    _main_menu(window, "File", "Save")
    assert read_document(path).state["notes"][0]["text"] == "Caption changed"
    assert note.hasFocus()
    QTest.keyClick(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "Caption"
    assert window.isWindowModified()


@pytest.mark.parametrize("command", ["Open...", "Close Window"])
def test_real_file_menu_cancel_keeps_note_text_and_document(
    drawing, monkeypatch, command
):
    window, canvas = drawing
    _controller, note = _note(drawing, "Caption")
    _select(note, 7, 7)
    QTest.keyClicks(canvas, " changed")
    before = canvas.services.canvas_document_session_service.snapshot_state()
    calls = []
    if command == "Open...":
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *args, **kwargs: calls.append(True) or ("", ""),
        )
    else:
        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *args, **kwargs: (
                calls.append(True) or QMessageBox.StandardButton.Cancel
            ),
        )
    _main_menu(window, "File", command)
    assert calls == [True]
    assert window.isVisible()
    assert note.toPlainText() == "Caption changed"
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


def test_real_font_menu_without_target_updates_only_future_note_default(drawing):
    window, canvas = drawing
    _tool(window, "note")
    controller = canvas.services.note_controller
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    count = len(history.state.history)
    _font_menu(window, "Courier New")
    assert canvas.runtime_state.text_style_state.text_font_family == "Courier New"
    assert len(history.state.history) == count + 1
    after = canvas.services.canvas_document_session_service.snapshot_state()
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    note = controller.create_text_note(QPointF(0, 0), "New note")
    assert note.font().family() == "Courier New"


@pytest.mark.parametrize("selection", [(0, 0), (0, 6), (6, 0), (0, 10), (10, 0)])
def test_alignment_changes_current_or_selected_paragraphs_only(drawing, selection):
    window, _canvas = drawing
    _controller, note = _note(drawing, "title\nbody\nfooter")
    _select(note, *selection)
    before = note.toHtml()
    _button(window, "Align center")
    alignments = []
    block = note.document().firstBlock()
    while block.isValid():
        alignments.append(block.blockFormat().alignment())
        block = block.next()
    expected = [
        Qt.AlignmentFlag.AlignHCenter,
        Qt.AlignmentFlag.AlignLeft,
        Qt.AlignmentFlag.AlignLeft,
    ]
    if max(selection) > len("title\n"):
        expected[1] = Qt.AlignmentFlag.AlignHCenter
    assert alignments == expected
    assert (note.textCursor().anchor(), note.textCursor().position()) == selection
    assert note.hasFocus()
    note.document().undo()
    assert note.toHtml() == before


FORMAT_BUTTONS = [
    ("Bold the selected text", "font-weight:700"),
    ("Italicize the selected text", "font-style:italic"),
    ("Superscript the selected text", "vertical-align:super"),
    ("Subscript the selected text", "vertical-align:sub"),
    ("Increase font size", "font-size:13pt"),
    ("Decrease font size", "font-size:11pt"),
    ("Align right", 'align="right"'),
]


@pytest.mark.parametrize("selection_route", ["note-registry", "qt-only", "both"])
@pytest.mark.parametrize(
    "tooltip,html_marker", FORMAT_BUTTONS + [("Font size entry", "font-size:18.5pt")]
)
def test_all_text_buttons_reach_selected_notes_once_and_roundtrip(
    drawing, tmp_path, selection_route, tooltip, html_marker
):
    window, canvas = drawing
    controller, note = _note(drawing, "Caption")
    controller.finish_note_edit()
    selection = canvas.services.selection
    selection.clear_note_selection()
    canvas.scene().clearSelection()
    if selection_route != "qt-only":
        selection.select_note(note, additive=False)
    if selection_route != "note-registry":
        note.setSelected(True)
    assert not note.hasFocus()
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    count = len(history.state.history)
    selected_before = (
        note.isSelected(),
        tuple(canvas.runtime_state.selection_state.selected_notes),
    )
    if tooltip == "Font size entry":
        controller.set_text_size(18.5)
    else:
        _button(window, tooltip)
    assert html_marker in note.toHtml()
    assert len(history.state.history) == count + 1
    assert (
        note.isSelected(),
        tuple(canvas.runtime_state.selection_state.selected_notes),
    ) == selected_before
    after = canvas.services.canvas_document_session_service.snapshot_state()
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    path = tmp_path / "formatted.cdxml"
    actions = window.services.document_action_service
    assert actions.save_canvas_to_path(window, str(path))
    canvas.services.canvas_document_session_service.apply_state(
        read_document(path).state
    )
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


def test_actual_marquee_then_text_page_formats_without_sticky_note_selection(drawing):
    window, canvas = drawing
    controller, note = _note(drawing, "Marquee caption")
    controller.finish_note_edit()
    canvas.services.selection.clear_note_selection()
    _tool(window, "select")
    rect = note.sceneBoundingRect().adjusted(-15, -15, 15, 15)
    start, end = (
        canvas.mapFromScene(rect.topLeft()),
        canvas.mapFromScene(rect.bottomRight()),
    )
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end, delay=10)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert note.isSelected() and not canvas.runtime_state.selection_state.selected_notes
    _tool(window, "note")
    assert not note.hasFocus()
    _button(window, "Bold the selected text")
    assert "font-weight:700" in note.toHtml()
    assert note.isSelected() and not canvas.runtime_state.selection_state.selected_notes
    # A new marquee replaces the Qt-only selection; formatting must not pin it.
    _tool(window, "select")
    start, end = (
        canvas.mapFromScene(QPointF(100, 100)),
        canvas.mapFromScene(QPointF(150, 140)),
    )
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end, delay=10)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert (
        not note.isSelected()
        and not canvas.runtime_state.selection_state.selected_notes
    )
    assert not controller.text_format_targets()


@pytest.mark.parametrize("tooltip,_marker", FORMAT_BUTTONS)
def test_text_button_without_target_explains_how_to_apply_it(drawing, tooltip, _marker):
    window, canvas = drawing
    _tool(window, "note")
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service.capture_stack_snapshot()
    _button(window, tooltip)
    assert "Select a note or edit its text" in window.statusBar().currentMessage()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    canvas.services.history_service.verify_stack_snapshot(history)


@pytest.mark.parametrize("phase", ["second-note", "history-raise", "disabled"])
def test_selected_note_formatting_failure_keeps_all_notes_and_history_exact(
    drawing, monkeypatch, phase
):
    _window, canvas = drawing
    controller, first = _note(drawing, "first")
    controller.finish_note_edit()
    second = controller.create_text_note(QPointF(0, 50), "second")
    canvas.services.selection.select_note(first, additive=False)
    second.setSelected(True)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stack = history.capture_stack_snapshot()
    old_update = controller.update_note_box
    old_push = history.push

    def update(item):
        old_update(item)
        if item is second:
            raise RuntimeError("second note failed")

    def push(command):
        old_push(command)
        raise RuntimeError("history publication failed")

    with monkeypatch.context() as patch:
        if phase == "second-note":
            patch.setattr(controller, "update_note_box", update)
        elif phase == "history-raise":
            patch.setattr(history, "push", push)
        else:
            patch.setattr(history.state, "enabled", False)
        with pytest.raises(RuntimeError):
            controller.adjust_text_size(1)
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.verify_stack_snapshot(stack)
    assert (
        first in canvas.runtime_state.selection_state.selected_notes
        and second.isSelected()
    )


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("signal_failure", [False, True])
def test_editing_note_format_failure_restores_text_cursor_focus_and_history(
    drawing, monkeypatch, reverse, signal_failure
):
    _window, canvas = drawing
    controller, note = _note(drawing, "pending text")
    _select(note, *(8, 1) if reverse else (1, 8))
    editor = NoteTextState.capture(note)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stack = history.capture_stack_snapshot()
    scene = canvas.scene()
    scene_rect = scene.sceneRect()
    document = note.document()
    blocked = document.signalsBlocked()
    block_signals = document.blockSignals
    error = RuntimeError("formatting failed after mutation")
    recovery_calls = []

    def fail_after_update(_transaction):
        # Fail at the synchronous commit boundary, not inside a Qt signal slot.
        assert note.toHtml() != editor.html
        raise error

    def block_then_fail_once(value):
        result = block_signals(value)
        recovery_calls.append(value)
        if len(recovery_calls) == 1:
            raise RuntimeError("signal blocker failed after applying")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(_NoteSceneRectTransaction, "release", fail_after_update)
        if signal_failure:
            patch.setattr(document, "blockSignals", block_then_fail_once)
        with pytest.raises(RuntimeError) as caught:
            controller.adjust_text_size(1)

    assert caught.value is error
    if signal_failure:
        assert recovery_calls
        assert any("signal blocker failed" in note for note in error.__notes__)
    assert NoteTextState.capture(note) == editor
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert scene.focusItem() is note and note.hasFocus()
    assert scene.sceneRect() == scene_rect
    assert document.signalsBlocked() == blocked
    history.verify_stack_snapshot(stack)
    # A failed formatting attempt must leave the editor usable for the retry.
    controller.adjust_text_size(1)
    assert note.toHtml() != editor.html
    assert (note.textCursor().anchor(), note.textCursor().position()) == (
        editor.cursor_anchor,
        editor.cursor_position,
    )


def test_partial_unicode_size_uses_inherited_size_and_preserves_unselected_text(
    drawing,
):
    _window, canvas = drawing
    controller, note = _note(drawing, "A😀한B")
    font = note.font()
    font.setPointSizeF(17)
    note.setFont(font)
    _select(note, 1, 4)  # UTF-16 positions: emoji (two units), then Hangul.
    before = note.toHtml()
    controller.adjust_text_size(1)
    assert _char_format(note, 1).fontPointSize() == 18
    assert _char_format(note, 3).fontPointSize() == 18
    assert _char_format(note, 0).fontPointSize() == 0
    assert _char_format(note, 4).fontPointSize() == 0
    QTest.keyClick(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toHtml() == before


def test_no_selection_family_and_size_change_only_future_typed_text(drawing):
    _window, canvas = drawing
    controller, note = _note(drawing, "existing")
    _select(note, 8, 8)
    previous = _char_format(note, 0)
    controller.set_text_font_family("Courier New")
    controller.adjust_text_size(1)
    QTest.keyClicks(canvas, " added")
    assert _char_format(note, 0).fontFamilies() == previous.fontFamilies()
    assert _char_format(note, 0).fontPointSize() == previous.fontPointSize()
    assert _char_format(note, 9).fontFamilies() == ["Courier New"]
    assert _char_format(note, 9).fontPointSize() == 13


@pytest.mark.parametrize("size,delta", [(6, -1), (96, 1)])
def test_clamped_selected_note_size_is_a_noop_and_keeps_redo(drawing, size, delta):
    _window, canvas = drawing
    controller, note = _note(drawing, "Caption")
    fmt = QTextCharFormat()
    fmt.setFontPointSize(size)
    _format_range(note, 0, 7, fmt)
    controller.finish_note_edit()
    canvas.services.selection.select_note(note, additive=False)
    controller.toggle_text_bold()
    assert "font-weight:700" in note.toHtml()
    history = canvas.services.history_service
    history.undo()
    assert "font-weight:700" not in note.toHtml()
    assert history.state.redo_stack
    before = canvas.services.canvas_document_session_service.snapshot_state()
    stack = history.capture_stack_snapshot()
    controller.adjust_text_size(delta)
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.verify_stack_snapshot(stack)


def test_text_option_highlights_follow_formatting_cursor_and_native_undo(drawing):
    window, _canvas = drawing
    _controller, note = _note(drawing, "AB")
    service = window.services.context_bar_service
    bold = service._text_buttons["bold"]
    _select(note, 0, 1)
    _button(window, "Bold the selected text")
    assert bold.isChecked()
    assert not service._text_buttons["italic"].isChecked()
    # Move out of the formatted run through the real viewport input path.
    QTest.keyClick(_canvas.viewport(), Qt.Key.Key_Right)
    QTest.keyClick(_canvas.viewport(), Qt.Key.Key_Right)
    QApplication.processEvents()
    assert not bold.isChecked()
    _select(note, 0, 2)
    service.reflect_text_state(window)
    assert not bold.isChecked(), "Mixed text must not be advertised as all bold"
    _select(note, 0, 1)
    _button(window, "Superscript the selected text")
    assert service._text_buttons["superscript"].isChecked()
    _button(window, "Subscript the selected text")
    assert service._text_buttons["subscript"].isChecked()
    assert not service._text_buttons["superscript"].isChecked()
    QTest.keySequence(_canvas.viewport(), QKeySequence(QKeySequence.StandardKey.Undo))
    QApplication.processEvents()
    assert service._text_buttons["superscript"].isChecked()
    assert not service._text_buttons["subscript"].isChecked()


def _window_key(window, command):
    # Let Qt deliver keyboard input to the focused widget.
    QTest.keySequence(window.windowHandle(), QKeySequence(command))
    QApplication.processEvents()


@pytest.mark.parametrize(
    "style,tooltip",
    [
        ("bold", "Bold the selected text"),
        ("italic", "Italicize the selected text"),
        ("superscript", "Superscript the selected text"),
        ("subscript", "Subscript the selected text"),
    ],
)
def test_mixed_selection_ending_in_styled_text_applies_the_unchecked_style(
    drawing, style, tooltip
):
    window, _canvas = drawing
    _controller, note = _note(drawing, "C12")
    _select(note, 2, 3)
    _button(window, tooltip)
    styled = _char_format(note, 2)
    plain = _char_format(note, 0)
    assert styled != plain
    _select(note, 1, 3)
    service = window.services.context_bar_service
    service.reflect_text_state(window)
    assert not service._text_buttons[style].isChecked()
    before = note.toHtml()

    _button(window, tooltip)

    assert _char_format(note, 1) == _char_format(note, 2) == styled
    assert _char_format(note, 0) == plain
    assert note.textCursor().selectedText() == "12"
    assert service._text_buttons[style].isChecked()
    _window_key(window, QKeySequence.StandardKey.Undo)
    assert note.toHtml() == before


def test_bold_applies_one_style_across_mixed_selected_notes(drawing):
    window, canvas = drawing
    controller, first = _note(drawing, "Route A")
    _window_key(window, QKeySequence.StandardKey.Bold)
    controller.finish_note_edit()
    second = controller.create_text_note(QPointF(0, 50), "Route B")
    canvas.services.selection.select_note(first, additive=False)
    second.setSelected(True)
    before = (first.toHtml(), second.toHtml())

    _button(window, "Bold the selected text")

    assert all(
        _char_format(note, 0).fontWeight() == QFont.Weight.Bold
        for note in (first, second)
    )
    canvas.services.history_service.undo()
    assert (first.toHtml(), second.toHtml()) == before


@pytest.mark.parametrize(
    "size,button",
    [(6, "Decrease font size"), (96, "Increase font size"), (18.5, None)],
)
def test_unchanged_font_size_keeps_text_redo_after_save(
    drawing, tmp_path, size, button
):
    window, canvas = drawing
    controller, note = _note(drawing, "Pd/C")
    _select(note, 2, 0)
    controller.set_text_size(size)
    actions = window.services.document_action_service
    assert actions.save_canvas_to_path(window, str(tmp_path / "catalyst.cdxml"))
    saved = note.toHtml()
    keys = QKeySequence.StandardKey
    _window_key(window, keys.MoveToEndOfDocument)
    QTest.keyClicks(canvas, " 5 mol%")
    _window_key(window, keys.Undo)
    assert note.toHtml() == saved and note.document().isRedoAvailable()
    steps = note.document().availableUndoSteps()
    _select(note, 2, 0)
    service = window.services.context_bar_service
    service.reflect_text_state(window)
    if button:
        _button(window, button)
    else:
        popup = service._text_size_button
        assert popup.size_input.value() == size

        def accept_current_size():
            QApplication.processEvents()
            QTest.keyClick(popup.size_input, Qt.Key.Key_Return)
            popup.menu().close()

        QTimer.singleShot(0, accept_current_size)
        QTest.mouseClick(popup, Qt.MouseButton.LeftButton)
        QApplication.processEvents()

    assert note.hasFocus() and note.textCursor().selectedText() == "Pd"
    assert note.toHtml() == saved and not window.isWindowModified()
    assert note.document().availableUndoSteps() == steps
    _window_key(window, keys.Redo)
    assert note.toPlainText() == "Pd/C 5 mol%" and window.isWindowModified()
    _window_key(window, keys.Undo)
    assert note.toHtml() == saved and not window.isWindowModified()


@pytest.mark.parametrize("alignment", ["left", "center", "right"])
def test_repeating_alignment_preserves_text_redo(drawing, alignment):
    window, canvas = drawing
    _controller, note = _note(drawing, "HCl, 10 mL")
    _button(window, f"Align {alignment}")
    keys = QKeySequence.StandardKey
    _window_key(window, keys.MoveToEndOfDocument)
    QTest.keyClicks(canvas, " (aq)")
    _window_key(window, keys.Undo)
    assert note.toPlainText() == "HCl, 10 mL" and note.document().isRedoAvailable()
    if alignment != "right":
        _window_key(window, keys.SelectAll)
    before = note.toHtml()
    steps = note.document().availableUndoSteps()
    _button(window, f"Align {alignment}")
    assert note.toHtml() == before and note.hasFocus()
    assert note.document().availableUndoSteps() == steps
    _window_key(window, keys.Redo)
    assert note.toPlainText() == "HCl, 10 mL (aq)"


def test_note_format_highlights_track_window_keys_and_partial_rich_paste(drawing):
    window, _canvas = drawing
    _controller, note = _note(drawing, "conditions\nH2O")
    subscript = window.services.context_bar_service._text_buttons["subscript"]

    keys = QKeySequence.StandardKey
    _window_key(window, keys.MoveToEndOfDocument)
    _window_key(window, keys.MoveToPreviousChar)
    _window_key(window, keys.SelectPreviousChar)
    assert note.textCursor().selectedText() == "2"
    _button(window, "Subscript the selected text")
    assert subscript.isChecked()
    _window_key(window, keys.MoveToEndOfLine)
    assert not subscript.isChecked()
    _window_key(window, keys.SelectStartOfLine)
    assert note.textCursor().selectedText() == "H2O"
    _window_key(window, keys.Copy)
    _window_key(window, keys.MoveToEndOfLine)
    _window_key(window, keys.InsertParagraphSeparator)
    _window_key(window, keys.Paste)
    assert note.toPlainText() == "conditions\nH2O\nH2O"
    assert not subscript.isChecked()
    _window_key(window, keys.MoveToPreviousChar)
    assert subscript.isChecked()
    _window_key(window, keys.Undo)
    assert note.hasFocus() and note.toPlainText() == "conditions\nH2O\n"
    assert not subscript.isChecked()


@pytest.mark.parametrize(
    "command,style",
    [
        (QKeySequence.StandardKey.Bold, "bold"),
        (QKeySequence.StandardKey.Italic, "italic"),
    ],
)
def test_note_style_shortcut_formats_selection_and_future_typing(
    drawing, command, style
):
    window, canvas = drawing
    _controller, note = _note(drawing, "H2O + EtOH")
    history = canvas.services.history_service
    stack = history.capture_stack_snapshot()
    _select(note, 2, 1)
    _button(window, "Subscript the selected text")
    _select(note, 3, 0)
    before = note.toHtml()

    def styled(index):
        fmt = _char_format(note, index)
        return (
            fmt.fontItalic()
            if style == "italic"
            else fmt.fontWeight() > QFont.Weight.Normal
        )

    _window_key(window, command)
    assert note.hasFocus() and note.textCursor().selectedText() == "H2O"
    assert all(styled(i) for i in range(3)) and not styled(4)
    assert (
        _char_format(note, 1).verticalAlignment()
        == QTextCharFormat.VerticalAlignment.AlignSubScript
    )
    assert window.services.context_bar_service._text_buttons[style].isChecked()
    _window_key(window, QKeySequence.StandardKey.Undo)
    assert note.toHtml() == before
    _select(note, 10, 10)
    _window_key(window, command)
    assert note.toHtml() == before
    QTest.keyClicks(canvas, "X")
    _window_key(window, command)
    QTest.keyClicks(canvas, "Y")
    assert note.toPlainText() == "H2O + EtOHXY"
    assert styled(10) and not styled(11)
    history.verify_stack_snapshot(stack)


def test_formula_formatting_keeps_the_live_selection(drawing, monkeypatch):
    window, _canvas = drawing
    _, note = _note(drawing, "K2CO3 H2O")
    _select(note, 5, 0)
    cursor = note.textCursor()
    resets = []
    monkeypatch.setattr(note, "setTextCursor", resets.append)
    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    assert not resets
    assert note.textCursor().anchor() == cursor.anchor()
    assert note.textCursor().position() == cursor.position()
    assert note.textCursor().selectedText() == "K2CO3"
    sub = QTextCharFormat.VerticalAlignment.AlignSubScript
    assert _char_format(note, 4).verticalAlignment() == sub
    assert _char_format(note, 7).verticalAlignment() != sub


def test_text_typed_after_the_formula_button_is_not_subscript(drawing):
    window, canvas = drawing
    _controller, note = _note(drawing, "K2CO3")
    _select(note, 5, 5)
    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    QTest.keyClicks(canvas.viewport(), "X")
    subscript = QTextCharFormat.VerticalAlignment.AlignSubScript
    roles = [
        _char_format(note, position).verticalAlignment() == subscript
        for position in range(len(note.toPlainText()))
    ]
    assert note.toPlainText() == "K2CO3X"
    assert roles == [False, True, False, False, True, False]


@pytest.mark.parametrize("method", ["type", "paste", "ime"])
def test_continuing_a_note_after_returning_to_a_formula(drawing, method):
    window, canvas = drawing
    _controller, note = _note(drawing, "K2CO3")
    _select(note, 5, 5)
    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    QTest.keyClick(canvas.viewport(), Qt.Key.Key_Left)
    QTest.keyClick(canvas.viewport(), Qt.Key.Key_Right)
    QApplication.processEvents()
    subscript = window.services.context_bar_service._text_buttons["subscript"]
    assert subscript.isChecked()
    suffix = "를 첨가" if method == "ime" else ", 2 equiv"
    if method == "ime":
        QApplication.sendEvent(canvas, QInputMethodEvent("를", []))
        event = QInputMethodEvent()
        event.setCommitString(suffix)
        QApplication.sendEvent(canvas, event)
    elif method == "paste":
        QApplication.clipboard().setText(suffix)
        QTest.keySequence(
            canvas.viewport(), QKeySequence(QKeySequence.StandardKey.Paste)
        )
    else:
        QTest.keyClicks(canvas.viewport(), suffix)
    QApplication.processEvents()
    assert not subscript.isChecked()
    assert note.toPlainText() == "K2CO3" + suffix
    assert [
        i
        for i in range(len(note.toPlainText()))
        if _char_format(note, i).verticalAlignment()
        == QTextCharFormat.VerticalAlignment.AlignSubScript
    ] == [1, 4]
    QTest.keySequence(canvas.viewport(), QKeySequence(QKeySequence.StandardKey.Undo))
    assert note.toPlainText() == "K2CO3"


@pytest.mark.parametrize("move_caret", [False, True])
def test_pasted_conditions_after_an_extended_count_return_to_the_baseline(
    drawing, move_caret
):
    window, canvas = drawing
    _controller, note = _note(drawing, "P4O1")
    _select(note, 4, 4)
    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    if move_caret:
        QTest.keyClick(canvas.viewport(), Qt.Key.Key_Left)
        QTest.keyClick(canvas.viewport(), Qt.Key.Key_Right)
    before = note.toHtml()
    try:
        QApplication.clipboard().setText("0, 2 equiv\nTHF, 20 min")
        _window_key(window, QKeySequence.StandardKey.Paste)
    finally:
        QApplication.clipboard().clear()
    assert note.toPlainText() == "P4O10, 2 equiv\nTHF, 20 min"
    assert [
        i
        for i in range(len(note.toPlainText()))
        if _char_format(note, i).verticalAlignment()
        == QTextCharFormat.VerticalAlignment.AlignSubScript
    ] == [1, 3, 4]
    after = note.toHtml()
    _window_key(window, QKeySequence.StandardKey.Undo)
    assert note.toHtml() == before
    _window_key(window, QKeySequence.StandardKey.Redo)
    assert note.toHtml() == after
    assert note.textCursor().position() == len(note.toPlainText())


@pytest.mark.parametrize("method", ["type", "paste", "ime"])
def test_replacing_a_note_formula_or_count_preserves_scripts_and_undo(drawing, method):
    window, canvas = drawing
    _controller, note = _note(drawing, "K2CO3")
    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    before = note.toHtml()
    if method == "type":
        QTest.keySequence(
            canvas.viewport(), QKeySequence(QKeySequence.StandardKey.SelectAll)
        )
        QTest.keyClicks(canvas.viewport(), "THF")
        assert note.toPlainText() == "THF"
        counts = []
    else:
        _select(note, 5, 4)
        if method == "paste":
            QApplication.clipboard().setText("2, 20 °C")
            QTest.keySequence(
                canvas.viewport(), QKeySequence(QKeySequence.StandardKey.Paste)
            )
        else:
            event = QInputMethodEvent()
            event.setCommitString("2, 20 °C")
            QApplication.sendEvent(canvas, event)
        assert note.toPlainText() == "K2CO2, 20 °C"
        counts = [1, 4]
    assert [
        i
        for i in range(len(note.toPlainText()))
        if _char_format(note, i).verticalAlignment()
        == QTextCharFormat.VerticalAlignment.AlignSubScript
    ] == counts
    after = note.toHtml()
    QTest.keySequence(canvas.viewport(), QKeySequence(QKeySequence.StandardKey.Undo))
    assert note.toHtml() == before
    QTest.keySequence(canvas.viewport(), QKeySequence(QKeySequence.StandardKey.Redo))
    assert note.toHtml() == after


def test_undo_composed_replacement_restores_selected_note_formula(drawing):
    window, canvas = drawing
    _controller, note = _note(drawing, "Add H2O now")
    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    before = note.toHtml()
    _select(note, 4, 7)
    for text in ("ㅁ", "무"):
        QApplication.sendEvent(canvas, QInputMethodEvent(text, []))
    commit = QInputMethodEvent()
    commit.setCommitString("물")
    QApplication.sendEvent(canvas, commit)
    assert note.toPlainText() == "Add 물 now"
    after = note.toHtml()
    QTest.keySequence(canvas.viewport(), QKeySequence(QKeySequence.StandardKey.Undo))
    assert note.toHtml() == before
    QTest.keySequence(canvas.viewport(), QKeySequence(QKeySequence.StandardKey.Redo))
    assert note.toHtml() == after


def test_formula_button_formats_a_selected_note_in_one_undo_step(drawing):
    window, canvas = drawing
    controller, note = _note(drawing, "K2CO3, 80 °C")
    controller.finish_note_edit()
    canvas.scene().clearSelection()
    note.setSelected(True)
    before = note.toHtml()
    history = canvas.services.history_service
    steps = len(history.state.history)

    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    subscript = QTextCharFormat.VerticalAlignment.AlignSubScript
    formatted = [
        position
        for position in range(len(note.toPlainText()))
        if _char_format(note, position).verticalAlignment() == subscript
    ]
    assert formatted == [1, 4]
    assert len(history.state.history) == steps + 1

    history.undo()
    assert note.toHtml() == before


@pytest.mark.parametrize(
    "action",
    ["Increase font size", "Bold the selected text", "Align center"],
)
def test_table_controls_use_only_the_selected_column(drawing, action):
    window, canvas = drawing
    controller, note = _note(drawing)
    note.setHtml(
        '<table><tr><td>A</td><td rowspan="2">NaCl</td><td>D</td></tr>'
        "<tr><td>B</td><td>E</td></tr>"
        "<tr><td>C</td><td>KBr</td><td>F</td></tr></table>"
    )
    table = note.document().rootFrame().childFrames()[0]
    _select(
        note,
        table.cellAt(0, 1).firstCursorPosition().position(),
        table.cellAt(2, 1).firstCursorPosition().position(),
    )
    assert note.textCursor().selectedTableCells() == (0, 3, 1, 1)
    before = note.toHtml()
    original_size = controller.text_format_state()["size"]

    _button(window, action)
    after = note.toHtml()
    assert note.textCursor().selectedTableCells() == (0, 3, 1, 1)
    for row in range(3):
        for column in range(3):
            cursor = table.cellAt(row, column).firstCursorPosition()
            fmt = _char_format(note, cursor.position())
            if action == "Increase font size":
                size = fmt.font().resolve(note.font()).pointSizeF()
                assert size == original_size + (column == 1)
            elif action == "Align center":
                centered = (
                    cursor.blockFormat().alignment() & Qt.AlignmentFlag.AlignHCenter
                )
                assert bool(centered) == (column == 1)
            else:
                assert (fmt.fontWeight() > QFont.Weight.Normal) == (column == 1)

    state = controller.text_format_state()
    if action == "Bold the selected text":
        assert state["bold"]
    elif action == "Align center":
        assert state["center"]
    else:
        assert state["size"] == original_size + 1
    QTest.keySequence(canvas.viewport(), QKeySequence(QKeySequence.StandardKey.Undo))
    assert note.toHtml() == before
    QTest.keySequence(canvas.viewport(), QKeySequence(QKeySequence.StandardKey.Redo))
    assert note.toHtml() == after


def test_text_option_without_target_does_not_stay_checked(drawing):
    window, _canvas = drawing
    _tool(window, "note")
    _button(window, "Bold the selected text")
    assert not window.services.context_bar_service._text_buttons["bold"].isChecked()


def test_annotation_options_follow_real_tool_settings(drawing):
    window, canvas = drawing
    controller = canvas.services.tool_mode_controller
    service = window.services.context_bar_service
    from chemvas.shell.palette import PALETTE

    for page_key, setting, value, setter in (
        ("orbital", "active_orbital_type", "p", controller.set_orbital_type),
        (
            "orbital",
            "orbital_phase_enabled",
            True,
            controller.set_orbital_phase_enabled,
        ),
        ("shape", "active_shape_type", "ellipse", controller.set_shape_type),
        ("shape", "active_shape_stroke", "dashed", controller.set_shape_stroke),
        ("line", "active_line_kind", "line_wavy", controller.set_line_kind),
    ):
        _tool(window, page_key)
        setter(value)
        QApplication.processEvents()
        buttons = service._annotations[page_key].buttons[setting]
        assert [key for key, button in buttons.items() if button.isChecked()] == [value]
        assert PALETTE["checked_border"] in buttons[value].styleSheet()
        other = next(key for key in buttons if key != value)
        QTest.mouseClick(buttons[other], Qt.MouseButton.LeftButton)
        assert getattr(canvas.runtime_state.tool_settings_state, setting) == other
        assert [key for key, button in buttons.items() if button.isChecked()] == [other]


@pytest.mark.parametrize("cancel", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_size_entry_preserves_selection_other_formats_and_native_undo(
    drawing, cancel, reverse
):
    window, canvas = drawing
    controller, note = _note(drawing, "CH2Cl2 reflux")
    fmt = QTextCharFormat()
    fmt.setFontItalic(True)
    _format_range(note, 0, 3, fmt)
    _select(note, 3 if reverse else 0, 0 if reverse else 3)
    selection = (note.textCursor().anchor(), note.textCursor().position())
    before = note.toHtml()
    unselected_size = _char_format(note, 5).fontPointSize()
    service = window.services.context_bar_service
    service.reflect_text_state(window)
    button = service._text_size_button
    assert button.text() == "12 pt"
    errors = []

    def enter_size():
        try:
            spin = button.size_input
            spin.setFocus()
            spin.selectAll()
            QTest.keyClicks(spin, "18.5")
            QTest.keyClick(spin, Qt.Key.Key_Escape if cancel else Qt.Key.Key_Return)
        except Exception as error:
            errors.append(error)
        finally:
            button.menu().close()

    QTimer.singleShot(0, enter_size)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    if errors:
        raise errors[0]
    assert (note.textCursor().anchor(), note.textCursor().position()) == selection
    assert note.hasFocus()
    assert _char_format(note, 0).fontItalic()
    assert _char_format(note, 5).fontPointSize() == unselected_size
    if cancel:
        assert note.toHtml() == before
    else:
        assert _char_format(note, 0).fontPointSize() == 18.5
        assert button.text() == "18.5 pt"
        QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Undo))
        assert note.toHtml() == before
        service.reflect_text_state(window)
        assert button.text() == "12 pt"
        QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Redo))
        assert _char_format(note, 0).fontPointSize() == 18.5
    _select(note, 0, 12)
    service.reflect_text_state(window)
    assert button.text() == ("12 pt" if cancel else "Mixed")


@pytest.mark.parametrize("size", [0, 97, float("nan"), float("inf")])
def test_direct_size_rejects_invalid_values_without_changing_text(drawing, size):
    controller, note = _note(drawing)
    before = note.toHtml()
    with pytest.raises(ValueError, match="Font size must be between"):
        controller.set_text_size(size)
    assert note.toHtml() == before


@pytest.mark.parametrize("dismissal", ["inactive", "removed", "deleted", "no-canvas"])
def test_size_popup_does_not_restore_an_inactive_or_disposed_editor(
    drawing, monkeypatch, dismissal
):
    from unittest.mock import Mock

    from PyQt6 import sip

    window, canvas = drawing
    controller, note = _note(drawing, "Popup lifetime")
    service = window.services.context_bar_service
    service.reflect_text_state(window)
    button = service._text_size_button
    scene = canvas.scene()
    activate = Mock()
    monkeypatch.setattr(QApplication, "setActiveWindow", activate)
    errors = []

    def dismiss():
        try:
            button.menu().close()
            if dismissal == "inactive":
                monkeypatch.setattr(
                    QApplication,
                    "applicationState",
                    lambda: Qt.ApplicationState.ApplicationInactive,
                )
            elif dismissal == "no-canvas":
                monkeypatch.setattr(
                    type(window.tab_references),
                    "active_canvas_or_none",
                    lambda self, index: None,
                )
            else:
                scene.removeItem(note)
                if dismissal == "deleted":
                    sip.delete(note)
        except Exception as exc:
            errors.append(exc)

    QTimer.singleShot(0, dismiss)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert not errors
    activate.assert_not_called()
    if dismissal != "deleted":
        assert not note.format_popup_open
    if dismissal == "removed":
        scene.addItem(note)


def test_extend_count_immediately_after_formula_button(drawing):
    window, canvas = drawing
    _, note = _note(drawing, "C1")
    _select(note, 2, 2)
    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    QTest.keyClicks(canvas.viewport(), "2H")
    assert note.toPlainText() == "C12H"
    assert (
        _char_format(note, 2).verticalAlignment()
        == QTextCharFormat.VerticalAlignment.AlignSubScript
    )
    assert (
        _char_format(note, 3).verticalAlignment()
        == QTextCharFormat.VerticalAlignment.AlignNormal
    )


def test_fix_missing_element_in_a_formatted_note(drawing):
    window, canvas = drawing
    _, note = _note(drawing, "C26")
    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    _select(note, 2, 2)
    before = note.toHtml()
    QTest.keyClicks(canvas.viewport(), "H")
    assert note.toPlainText() == "C2H6"
    alignment = QTextCharFormat.VerticalAlignment
    assert [_char_format(note, i).verticalAlignment() for i in range(1, 4)] == [
        alignment.AlignSubScript,
        alignment.AlignNormal,
        alignment.AlignSubScript,
    ]
    after = note.toHtml()
    _window_key(window, QKeySequence.StandardKey.Undo)
    assert note.toHtml() == before
    _window_key(window, QKeySequence.StandardKey.Redo)
    assert note.toHtml() == after


def test_replace_note_charge_after_count(drawing):
    window, canvas = drawing
    _, note = _note(drawing, "NH4+")
    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    _select(note, 3, 4)
    _button(window, "Superscript the selected text")
    _select(note, 4, 3)
    before = note.toHtml()
    QTest.keyClicks(canvas.viewport(), "-")
    assert note.toPlainText() == "NH4-"
    alignment = QTextCharFormat.VerticalAlignment
    assert _char_format(note, 2).verticalAlignment() == alignment.AlignSubScript
    assert _char_format(note, 3).verticalAlignment() == alignment.AlignSuperScript
    _window_key(window, QKeySequence.StandardKey.Undo)
    assert note.toHtml() == before


def test_composed_note_count_clears_preedit_before_new_line(drawing):
    window, canvas = drawing
    _, note = _note(drawing, "P4O1")
    _select(note, 4, 4)
    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    before = note.toHtml()
    QApplication.sendEvent(canvas, QInputMethodEvent("0", []))
    assert note.document().begin().layout().preeditAreaText() == "0"
    commit = QInputMethodEvent()
    commit.setCommitString("0, 실온\nTHF")
    QApplication.sendEvent(canvas, commit)
    assert not note.document().begin().layout().preeditAreaText()
    assert note.toPlainText() == "P4O10, 실온\nTHF"
    after = note.toHtml()
    _window_key(window, QKeySequence.StandardKey.Undo)
    assert note.toHtml() == before
    _window_key(window, QKeySequence.StandardKey.Redo)
    assert note.toHtml() == after


def test_note_conditions_after_a_charge_return_to_normal(drawing):
    window, canvas = drawing
    _, note = _note(drawing, "NH4+")
    _button(window, "Subscript the numbers in formulas, as in H₂SO₄")
    _select(note, 3, 4)
    _button(window, "Superscript the selected text")
    _select(note, 4, 4)
    before = note.toHtml()
    QTest.keyClicks(canvas.viewport(), ", rt")
    assert note.toPlainText() == "NH4+, rt"
    alignment = QTextCharFormat.VerticalAlignment
    assert _char_format(note, 2).verticalAlignment() == alignment.AlignSubScript
    assert _char_format(note, 3).verticalAlignment() == alignment.AlignSuperScript
    assert _char_format(note, 4).verticalAlignment() == alignment.AlignNormal
    _window_key(window, QKeySequence.StandardKey.Undo)
    assert note.toHtml() == before


@pytest.mark.parametrize("reverse", [False, True])
def test_composed_charge_magnitude_in_note_keeps_selection_format(drawing, reverse):
    window, canvas = drawing
    _, note = _note(drawing, "Fe3+")
    _select(note, 2, 4)
    _button(window, "Superscript the selected text")
    _select(note, 3 if reverse else 2, 2 if reverse else 3)
    before = note.toHtml()
    QApplication.sendEvent(canvas, QInputMethodEvent("2", []))
    commit = QInputMethodEvent()
    commit.setCommitString("2")
    QApplication.sendEvent(canvas, commit)
    assert note.toPlainText() == "Fe2+"
    assert not note.document().begin().layout().preeditAreaText()
    for i in (2, 3):
        assert (
            _char_format(note, i).verticalAlignment()
            == QTextCharFormat.VerticalAlignment.AlignSuperScript
        )
    after = note.toHtml()
    _window_key(window, QKeySequence.StandardKey.Undo)
    assert note.toHtml() == before
    _window_key(window, QKeySequence.StandardKey.Redo)
    assert note.toHtml() == after


@pytest.mark.parametrize("method", ["paste", "ime"])
def test_restore_note_charge_sign_and_conditions(drawing, method):
    window, canvas = drawing
    _, note = _note(drawing, "Fe3+")
    _select(note, 2, 4)
    _button(window, "Superscript the selected text")
    _select(note, 4, 4)
    original = note.toHtml()
    QTest.keyClick(canvas.viewport(), Qt.Key.Key_Backspace)
    deleted = note.toHtml()
    assert note.toPlainText() == "Fe3"
    text = "+, 실온\nTHF"
    if method == "paste":
        try:
            QApplication.clipboard().setText(text)
            _window_key(window, QKeySequence.StandardKey.Paste)
        finally:
            QApplication.clipboard().clear()
    else:
        QApplication.sendEvent(canvas, QInputMethodEvent("+", []))
        event = QInputMethodEvent()
        event.setCommitString(text)
        QApplication.sendEvent(canvas, event)
    assert note.toPlainText() == "Fe3" + text
    assert not note.document().begin().layout().preeditAreaText()
    alignment = QTextCharFormat.VerticalAlignment
    assert _char_format(note, 3).verticalAlignment() == alignment.AlignSuperScript
    assert _char_format(note, 4).verticalAlignment() == alignment.AlignNormal
    assert _char_format(note, 9).verticalAlignment() == alignment.AlignNormal
    after = note.toHtml()
    _window_key(window, QKeySequence.StandardKey.Undo)
    assert note.toHtml() == deleted
    _window_key(window, QKeySequence.StandardKey.Undo)
    assert note.toHtml() == original
    _window_key(window, QKeySequence.StandardKey.Redo)
    _window_key(window, QKeySequence.StandardKey.Redo)
    assert note.toHtml() == after
