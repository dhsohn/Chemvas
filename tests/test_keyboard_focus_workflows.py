"""Actual widget traversal remains available before and after note editing."""

import pytest
from PyQt6.QtCore import QEvent, QMetaObject, QPointF, Qt, QTimer
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QSpinBox, QToolButton

from chemvas.ui.window.main_window_ports import (
    active_tool_name_for_window,
    current_zoom_percent_for_window,
    set_zoom_percent_for_window,
)
from chemvas.ui.window.main_window_status_service import _ZoomPercentButton
from tests.gui_workflow_support import _click, _tool, activate
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import fresh_window as fresh_window
from tests.gui_workflow_support import qt_errors as qt_errors


def _cpp_click(button: QToolButton) -> None:
    QMetaObject.invokeMethod(button, "click", Qt.ConnectionType.DirectConnection)


def _tab_cycle(window, canvas, backwards):
    canvas.setFocus()
    seen = []
    modifiers = (
        Qt.KeyboardModifier.ShiftModifier
        if backwards
        else Qt.KeyboardModifier.NoModifier
    )
    for _ in range(30):
        focused = QApplication.focusWidget()
        assert focused is not None
        QTest.keyClick(focused, Qt.Key.Key_Tab, modifiers)
        QApplication.processEvents()
        focused = QApplication.focusWidget()
        assert focused is not None
        if focused is canvas:
            assert seen
            return seen
        assert focused not in seen, "Focus must wrap to the canvas, not a dead end"
        seen.append(focused)
    pytest.fail("Widget traversal did not return to the drawing")


def test_fresh_window_accepts_canvas_hotkey_without_click(fresh_window, monkeypatch):
    window, canvas = fresh_window
    assert QApplication.focusWidget() is canvas
    # Keep the hover cursor away from atoms on native and offscreen platforms.
    monkeypatch.setattr(
        "chemvas.ui.tools.hover.QCursor.pos",
        lambda: canvas.viewport().mapToGlobal(canvas.viewport().rect().center()),
    )
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_J)
    assert active_tool_name_for_window(window) == "benzene"


@pytest.mark.parametrize("backwards", [False, True])
@pytest.mark.parametrize("committed_note", [False, True])
def test_tab_cycle_preserves_drawing_and_history(
    fresh_window, backwards, committed_note
):
    window, canvas = fresh_window
    if committed_note:
        _tool(window, "note")
        _click(canvas, QPointF(0, 0))
        QTest.keyClicks(canvas, "caption")
        QTest.keyClick(canvas, Qt.Key.Key_Escape)
        _tool(window, "select")
        assert canvas.runtime_state.note_items()[0].toPlainText() == "caption"
        assert canvas.scene().focusItem() is None
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = (list(history.state.history), list(history.state.redo_stack))
    forward = _tab_cycle(window, canvas, backwards)
    reverse = _tab_cycle(window, canvas, not backwards)
    assert reverse == list(reversed(forward))
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert (history.state.history, history.state.redo_stack) == stacks


def test_active_note_keeps_tab_and_backtab_in_text_editor(fresh_window):
    window, canvas = fresh_window
    _tool(window, "note")
    _click(canvas, QPointF(0, 0))
    QTest.keyClicks(canvas, "before")
    note = canvas.runtime_state.note_items()[0]
    history = canvas.services.history_service
    count = len(history.state.history)
    QTest.keyClick(canvas, Qt.Key.Key_Tab)
    QTest.keyClicks(canvas, "after")
    assert note.toPlainText() == "before\tafter"
    QTest.keyClick(canvas, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert QApplication.focusWidget() is canvas
    assert canvas.scene().focusItem() is note
    assert note.toPlainText() == "before\tafter"
    assert len(history.state.history) == count
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert len(history.state.history) == count + 1


@pytest.mark.parametrize("which", ["context", "minus", "percent", "plus", "fit"])
def test_tab_focus_is_painted_without_resizing_control(fresh_window, which):
    window, canvas = fresh_window
    chain = _tab_cycle(window, canvas, backwards=True)
    buttons = [control for control in chain if isinstance(control, QToolButton)]
    if which == "context":
        target = next(button for button in buttons if not button.objectName())
    elif which == "percent":
        target = window.findChild(_ZoomPercentButton)
    elif which == "fit":
        target = window.findChild(QToolButton, "statusZoomFitButton")
    else:
        target = next(
            button
            for button in buttons
            if button.text() == {"minus": "−", "plus": "+"}[which]
        )
    assert target is not None
    canvas.setFocus()
    QApplication.processEvents()
    before = target.grab().toImage()
    geometry = target.geometry()
    for _ in range(30):
        QTest.keyClick(
            QApplication.focusWidget(),
            Qt.Key.Key_Tab,
            Qt.KeyboardModifier.ShiftModifier,
        )
        if QApplication.focusWidget() is target:
            break
    assert target.hasFocus()
    QApplication.processEvents()
    assert target.grab().toImage() != before
    assert target.geometry() == geometry


def test_unbound_view_chords_leave_canvas_zoom_unchanged(fresh_window):
    window, canvas = fresh_window
    set_zoom_percent_for_window(window, 175)
    control = Qt.KeyboardModifier.ControlModifier
    meta = Qt.KeyboardModifier.MetaModifier
    for extra in (Qt.KeyboardModifier.AltModifier, meta):
        for key in (Qt.Key.Key_0, Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus):
            QTest.keyClick(canvas, key, control | extra)
            assert current_zoom_percent_for_window(window) == 175
    QTest.keyClick(canvas, Qt.Key.Key_0, control | Qt.KeyboardModifier.ShiftModifier)
    assert current_zoom_percent_for_window(window) == 175
    for key in (Qt.Key.Key_F5, Qt.Key.Key_F6, Qt.Key.Key_F7, Qt.Key.Key_F8):
        QTest.keyClick(canvas, key, meta)
        assert current_zoom_percent_for_window(window) == 175


def test_shifted_plus_and_keypad_zoom_on_canvas(fresh_window):
    window, canvas = fresh_window
    control = Qt.KeyboardModifier.ControlModifier
    keypad = control | Qt.KeyboardModifier.KeypadModifier
    set_zoom_percent_for_window(window, 175)
    QTest.keyClick(canvas, Qt.Key.Key_Plus, control | Qt.KeyboardModifier.ShiftModifier)
    assert current_zoom_percent_for_window(window) > 175
    QTest.keyClick(canvas, Qt.Key.Key_Minus, keypad)
    assert current_zoom_percent_for_window(window) == 175
    QTest.keyClick(canvas, Qt.Key.Key_0, keypad)
    assert current_zoom_percent_for_window(window) == 100


@pytest.mark.parametrize(
    "key, modifiers",
    [
        (Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Enter, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier),
    ],
)
def test_zoom_percent_keyboard_opens_existing_exact_dialog(
    fresh_window, monkeypatch, key, modifiers
):
    window, canvas = fresh_window
    set_zoom_percent_for_window(window, 175)
    calls = []
    monkeypatch.setattr(
        "chemvas.ui.window.main_window_status_service.prompt_zoom_percent",
        lambda parent, current: calls.append((parent, current)) or 142,
    )
    button = window.findChild(_ZoomPercentButton)
    button.setFocus()
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = (list(history.state.history), list(history.state.redo_stack))
    if modifiers == Qt.KeyboardModifier.KeypadModifier:
        QTest.keyClick(button, key, modifiers | Qt.KeyboardModifier.AltModifier)
        assert not calls
    QTest.keyClick(button, key, modifiers)
    assert calls == [(window, 175)]
    assert current_zoom_percent_for_window(window) == 142
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert (history.state.history, history.state.redo_stack) == stacks


def test_zoom_percent_space_resets_without_mouse_delay(fresh_window):
    window, canvas = fresh_window
    set_zoom_percent_for_window(window, 175)
    button = window.findChild(_ZoomPercentButton)
    button.setFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    assert current_zoom_percent_for_window(window) == 100


def test_zoom_percent_accessibility_click_resets_without_document_change(fresh_window):
    window, canvas = fresh_window
    set_zoom_percent_for_window(window, 150)
    button = window.findChild(_ZoomPercentButton)
    button.setFocus()
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = (list(history.state.history), list(history.state.redo_stack))
    _cpp_click(button)
    assert current_zoom_percent_for_window(window) == 100
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert (history.state.history, history.state.redo_stack) == stacks


def test_zoom_dialog_accepts_enter_from_its_text_field(fresh_window):
    window, canvas = fresh_window
    set_zoom_percent_for_window(window, 175)
    seen = []

    def enter_value():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, QDialog)
        # Close even if a future input regression prevents Enter acceptance.
        QTimer.singleShot(1500, dialog.reject)
        assert dialog.windowTitle() == "Set Zoom"
        spin = dialog.findChild(QSpinBox)
        assert spin.value() == 175
        spin.setFocus()
        spin.selectAll()
        QTest.keyClicks(spin, "142")
        QTest.keyClick(spin, Qt.Key.Key_Return)
        seen.append(spin.value())

    button = window.findChild(_ZoomPercentButton)
    button.setFocus()
    before = canvas.services.canvas_document_session_service.snapshot_state()
    QTimer.singleShot(0, enter_value)
    QTest.keyClick(button, Qt.Key.Key_Return)
    assert seen == [142]
    assert current_zoom_percent_for_window(window) == 142
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


@pytest.mark.parametrize("accept", [False, True])
def test_zoom_dialog_keeps_the_live_note_selection_and_text_undo(fresh_window, accept):
    window, canvas = fresh_window
    _tool(window, "note")
    _click(canvas, QPointF(0, 0))
    QTest.keyClicks(canvas, "Pd/C")
    control = Qt.KeyboardModifier.ControlModifier
    QTest.keyClick(canvas, Qt.Key.Key_A, control)
    note = canvas.runtime_state.note_items()[0]
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    before = current_zoom_percent_for_window(window)
    seen = []

    def finish():
        dialog = QApplication.activeModalWidget()
        seen.append(dialog.windowTitle())
        if accept:
            dialog.findChild(QSpinBox, "zoomPercentSpin").setValue(172)
            dialog.accept()
        else:
            dialog.reject()

    button = window.findChild(_ZoomPercentButton)
    QTimer.singleShot(80, finish)
    QTest.mouseDClick(button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert seen == ["Set Zoom"]
    assert current_zoom_percent_for_window(window) == (172 if accept else before)
    assert note.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable
    history.verify_stack_snapshot(stacks)
    # Offscreen may leave the application inactive after the modal closes.
    activate(window)
    QApplication.processEvents()
    assert note.hasFocus() and note.textCursor().selectedText() == "Pd/C"
    QTest.keyClicks(canvas, "EtOH")
    assert note.toPlainText() == "EtOH"
    QTest.keyClick(canvas, Qt.Key.Key_Z, control)
    assert note.toPlainText() == "Pd/C"
    history.verify_stack_snapshot(stacks)


def test_zoom_percent_mouse_single_double_contract_is_unchanged(app):
    calls = []
    button = _ZoomPercentButton(
        lambda: calls.append("single"), lambda: calls.append("double")
    )
    button.show()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert calls == []
    button._emit_single()
    assert calls == ["single"]
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QTest.mouseDClick(button, Qt.MouseButton.LeftButton)
    button._emit_single()
    assert calls == ["single", "double"]
    button.close()


def test_zoom_percent_click_after_dialog_took_release_still_resets(app):
    calls = []
    button = _ZoomPercentButton(
        lambda: calls.append("single"), lambda: calls.append("double")
    )
    button.show()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QTest.mouseDClick(button, Qt.MouseButton.LeftButton)
    # Set Zoom opens on the second press and can take the release.
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    button._emit_single()
    assert calls == ["double", "single"]
    button.close()


def test_zoom_percent_dragging_off_the_button_cancels_the_click(app):
    calls = []
    button = _ZoomPercentButton(
        lambda: calls.append("single"), lambda: calls.append("double")
    )
    button.show()
    outside = button.rect().topRight() * 2
    QTest.mousePress(button, Qt.MouseButton.LeftButton)
    QTest.mouseMove(button, outside)
    QTest.mouseRelease(button, Qt.MouseButton.LeftButton, pos=outside)
    button._emit_single()
    assert not calls
    button.close()


def test_fit_overrides_pending_zoom_percent_reset(fresh_window):
    window, canvas = fresh_window
    set_zoom_percent_for_window(window, 175)
    status = window.services.status_service
    QTest.mouseClick(status.zoom_label, Qt.MouseButton.LeftButton)
    QTest.mouseClick(status.zoom_fit_button, Qt.MouseButton.LeftButton)
    fitted = current_zoom_percent_for_window(window)
    assert canvas.runtime_state.input_view_state.sheet_fit_limit is not None
    status.zoom_label._emit_single()
    assert current_zoom_percent_for_window(window) == fitted
    assert canvas.runtime_state.input_view_state.sheet_fit_limit is not None


def test_zoom_percent_cpp_click_invokes_single_once(app):
    calls = []
    button = _ZoomPercentButton(
        lambda: calls.append("single"), lambda: calls.append("double")
    )
    button.show()
    _cpp_click(button)
    assert calls == ["single"]
    button.close()


def test_zoom_percent_cpp_click_after_mouse_release_coalesces_to_one(app):
    calls = []
    button = _ZoomPercentButton(
        lambda: calls.append("single"), lambda: calls.append("double")
    )
    button.show()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert calls == []
    _cpp_click(button)
    assert calls == ["single"]
    button._emit_single()
    assert calls == ["single"]
    button.close()


def test_zoom_percent_full_mouse_double_sequence_stays_double_only(app):
    calls = []
    button = _ZoomPercentButton(
        lambda: calls.append("single"), lambda: calls.append("double")
    )
    button.show()
    local = QPointF(button.rect().center())
    global_pos = QPointF(button.mapToGlobal(button.rect().center()))
    QTest.mousePress(button, Qt.MouseButton.LeftButton)
    QTest.mouseRelease(button, Qt.MouseButton.LeftButton)
    QTest.mousePress(button, Qt.MouseButton.LeftButton)
    QApplication.sendEvent(
        button,
        QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            local,
            global_pos,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )
    QTest.mouseRelease(button, Qt.MouseButton.LeftButton)
    assert calls == ["double"]
    button._emit_single()
    assert calls == ["double"]
    button.close()


def test_zoom_percent_disabled_cpp_click_is_noop(app):
    calls = []
    button = _ZoomPercentButton(
        lambda: calls.append("single"), lambda: calls.append("double")
    )
    button.show()
    button.setEnabled(False)
    _cpp_click(button)
    assert calls == []
    button.close()


def test_zoom_percent_space_autorepeat_fires_single_once(app):
    calls = []
    button = _ZoomPercentButton(
        lambda: calls.append("single"), lambda: calls.append("double")
    )
    button.show()
    QTest.keyClick(button, Qt.Key.Key_Space)
    repeat = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_Space,
        Qt.KeyboardModifier.NoModifier,
        "",
        True,
        2,
    )
    QApplication.sendEvent(button, repeat)
    assert calls == ["single"]
    button.close()
