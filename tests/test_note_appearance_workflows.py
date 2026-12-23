"""Document-wide note appearance agrees in the canvas, history and saved file."""

import pytest
from PyQt6.QtCore import QDeadlineTimer, QPoint, QSize, Qt, QTimer
from PyQt6.QtGui import QAction, QColor, QTextOption
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QColorDialog, QDialog, QDialogButtonBox, QMessageBox

from chemvas.ui.canvas.canvas_text_style_state import set_text_style_for
from chemvas.ui.dialogs.note_appearance_dialog import NoteAppearanceDialog
from tests.canvas_factory import build_canvas_view
from tests.document_file_helpers import read_document
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import fresh_window as fresh_window
from tests.gui_workflow_support import populate, start_drag
from tests.gui_workflow_support import qt_errors as qt_errors


@pytest.fixture
def canvas(app):
    view = build_canvas_view()
    yield view
    view.close()
    view.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("failure", [None, "disabled", "undo"])
def test_restyle_text_preserves_qt_default_alignment_on_undo_and_failure(
    fresh_window, monkeypatch, failure
):
    _window, canvas = fresh_window
    set_text_style_for(canvas, "text_alignment", Qt.AlignmentFlag.AlignRight)
    notes = _notes(canvas)
    original_options = []
    for note in notes:
        option = note.document().defaultTextOption()
        tab = QTextOption.Tab()
        tab.position = 67.25
        tab.type = QTextOption.TabType.DelimiterTab
        tab.delimiter = ":"
        option.setTabs([tab])
        option.setUseDesignMetrics(True)
        option.setTextDirection(Qt.LayoutDirection.RightToLeft)
        option.setFlags(QTextOption.Flag.IncludeTrailingSpaces)
        note.document().setDefaultTextOption(option)
        original_options.append(QTextOption(option))
    # A later restyle applies the new default to the existing right-aligned notes.
    set_text_style_for(canvas, "text_alignment", Qt.AlignmentFlag.AlignLeft)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    if failure == "disabled":
        with monkeypatch.context() as patch:
            patch.setattr(history.state, "enabled", False)
            with pytest.raises(RuntimeError, match="History is disabled"):
                _style(canvas).set_text_color(QColor("#114477"))
        history.verify_stack_snapshot(stacks)
    else:
        _style(canvas).set_text_color(QColor("#114477"))
        if failure == "undo":
            after = canvas.services.canvas_document_session_service.snapshot_state()
            stacks = history.capture_stack_snapshot()
            controller = canvas.services.note_controller
            original_update = controller.update_note_box

            def fail(item):
                original_update(item)
                raise RuntimeError("alignment rollback probe")

            with monkeypatch.context() as patch:
                patch.setattr(controller, "update_note_box", fail)
                with pytest.raises(RuntimeError, match="alignment rollback probe"):
                    history.undo()
            assert (
                canvas.services.canvas_document_session_service.snapshot_state()
                == after
            )
            history.verify_stack_snapshot(stacks)
            assert all(note.defaultTextColor() == QColor("#114477") for note in notes)
            assert all(
                note.document().defaultTextOption().alignment()
                == Qt.AlignmentFlag.AlignLeft
                for note in notes
            )
        history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert all(note.defaultTextColor() == QColor("#222222") for note in notes)
    assert all(
        note.document().defaultTextOption().alignment() == Qt.AlignmentFlag.AlignRight
        for note in notes
    )
    for note, option in zip(notes, original_options, strict=True):
        actual = note.document().defaultTextOption()
        assert actual.tabs() == option.tabs()
        assert actual.flags() == option.flags()
        assert actual.textDirection() == option.textDirection()
        assert actual.useDesignMetrics() == option.useDesignMetrics()


@pytest.mark.parametrize("kind", ["note", "rotation", "handle"])
def test_appearance_menu_cancels_active_gesture_before_dialog(
    fresh_window, monkeypatch, kind
):
    window, canvas = fresh_window
    point, item = populate(canvas, kind)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    end = start_drag(canvas, kind, point, item)
    assert canvas.services.tool_controller.active.has_active_gesture

    def inspect(dialog):
        assert (
            canvas.services.canvas_document_session_service.snapshot_state() == before
        )
        assert not canvas.services.tool_controller.active.has_active_gesture
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(NoteAppearanceDialog, "exec", inspect)
    _appearance_action(window).trigger()
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.verify_stack_snapshot(stacks)


@pytest.mark.parametrize("failure", ["disabled", "raise"])
def test_default_font_failure_is_visible_and_exact(fresh_window, monkeypatch, failure):
    from tests.test_note_formatting_workflows import _font_menu

    window, canvas = fresh_window
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    warnings = []

    def push(_command):
        raise RuntimeError("font history failure")

    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    with monkeypatch.context() as patch:
        if failure == "disabled":
            patch.setattr(history.state, "enabled", False)
        else:
            patch.setattr(history, "push", push)
        _font_menu(window, "Courier New")
    assert len(warnings) == 1 and warnings[0][1] == "Text Font"
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.verify_stack_snapshot(stacks)


def _notes(canvas):
    return [
        canvas.services.scene_item_controller.create_scene_item_from_state(
            {"kind": "note", "text": "Condition\nSecond line", "x": x, "y": 0}
        )
        for x in (0, 150)
    ]


def _when_appearance_dialog(app, act):
    """Run ``act`` on the Note Appearance dialog once it is the active modal.

    Polling stops after five seconds, so a dialog that never opens fails the
    test instead of leaving a timer firing into later tests. A dialog that
    opens is rejected if ``act`` leaves it visible, so its exec() returns.
    """
    deadline = QDeadlineTimer(5000)

    def poll():
        dialog = app.activeModalWidget()
        if not isinstance(dialog, NoteAppearanceDialog):
            if not deadline.hasExpired():
                QTimer.singleShot(10, poll)
            return
        try:
            act(dialog)
        finally:
            if dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, poll)


@pytest.mark.parametrize("accept", [True, False])
def test_editing_note_then_actual_appearance_menu_keeps_exact_undo_steps(
    fresh_window, app, accept
):
    from tests.test_note_formatting_workflows import _main_menu

    window, canvas = fresh_window
    notes = _notes(canvas)
    note = notes[0]
    before = canvas.services.canvas_document_session_service.snapshot_state()
    controller = canvas.services.note_controller
    controller.begin_note_edit(note)
    QTest.keyClicks(canvas, "typed")
    edited_text = note.toPlainText()
    assert "typed" in edited_text
    done = []

    def accept_dialog(dialog):
        dialog.checks["note_box_enabled"].setChecked(True)
        buttons = dialog.findChild(QDialogButtonBox)
        QTest.mouseClick(
            buttons.button(
                QDialogButtonBox.StandardButton.Ok
                if accept
                else QDialogButtonBox.StandardButton.Cancel
            ),
            Qt.MouseButton.LeftButton,
        )
        done.append(True)

    _when_appearance_dialog(app, accept_dialog)
    _main_menu(window, "Edit", "Note Appearance...")
    assert done == [True]
    assert note.toPlainText() == edited_text
    history = canvas.services.history_service
    assert len(history.state.history) == (2 if accept else 1)
    if accept:
        history.undo()
        assert note.toPlainText() == edited_text
        assert not canvas.runtime_state.text_style_state.note_box_enabled
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


def _style(canvas):
    return canvas.services.style_controller


@pytest.mark.parametrize("change", ["appearance", "color"])
def test_text_style_change_updates_all_notes_with_one_exact_undo(
    fresh_window, tmp_path, change
):
    _window, canvas = fresh_window
    notes = _notes(canvas)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    if change == "appearance":
        _style(canvas).set_note_appearance(
            {
                "note_box_enabled": True,
                "note_border_enabled": True,
                "text_line_spacing": 1.1,
            }
        )
    else:
        _style(canvas).set_text_color(QColor("#114477"))
    history = canvas.services.history_service
    assert len(history.state.history) == 1
    style = canvas.runtime_state.text_style_state
    for item in notes:
        box = item.data(20)
        assert (box is not None and box.isVisible()) == (
            style.note_box_enabled or style.note_border_enabled
        )
        assert item.document().firstBlock().blockFormat().lineHeight() == int(
            style.text_line_spacing * 100
        )
        assert item.defaultTextColor() == style.text_color
    after = canvas.services.canvas_document_session_service.snapshot_state()
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    path = tmp_path / "notes.cdxml"
    session = canvas.services.canvas_document_session_service
    assert session.save_to_file(str(path)) == []
    session.apply_state(read_document(path).state)
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


def test_note_appearance_fields_are_global_but_preserve_character_formats(fresh_window):
    _window, canvas = fresh_window
    notes = _notes(canvas)
    notes[0].setHtml(
        '<p><span style="color:#cc2200; font-weight:700">TS</span><sub>2</sub></p>'
    )
    before_text = [item.toPlainText() for item in notes]
    before = canvas.services.canvas_document_session_service.snapshot_state()
    _style(canvas).set_note_appearance(
        {
            "note_box_enabled": True,
            "note_box_color": "#224466",
            "note_box_alpha": 0.35,
            "note_border_enabled": True,
            "note_border_color": "#884422",
            "note_border_width": 2.5,
            "note_padding": 9.5,
            "text_line_spacing": 1.25,
        }
    )
    for item in notes:
        box = item.data(20)
        assert box.isVisible()
        assert box.brush().color().name() == "#224466"
        assert box.brush().color().alphaF() == pytest.approx(0.35, abs=1e-5)
        assert box.pen().color().name() == "#884422"
        assert box.pen().widthF() == 2.5
        assert box.rect() == item.boundingRect().adjusted(-9.5, -9.5, 9.5, 9.5)
        assert item.document().firstBlock().blockFormat().lineHeight() == 125
    assert [item.toPlainText() for item in notes] == before_text
    assert "#cc2200" in notes[0].toHtml()
    assert "font-weight:700" in notes[0].toHtml()
    assert "vertical-align:sub" in notes[0].toHtml()
    canvas.services.history_service.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


@pytest.mark.parametrize("failure", ["second_note", "push_raise", "disabled"])
def test_note_appearance_failure_restores_settings_notes_and_history(
    fresh_window, monkeypatch, failure
):
    _window, canvas = fresh_window
    _notes(canvas)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    original_style = canvas.runtime_state.text_style_state
    with monkeypatch.context() as patch:
        if failure == "second_note":
            controller = canvas.services.note_controller
            original_apply = controller.apply_note_appearance
            calls = []

            def fail(item, *, line_spacing):
                original_apply(item, line_spacing=line_spacing)
                calls.append(item)
                if len(calls) == 2:
                    raise RuntimeError("note paint failed")

            patch.setattr(controller, "apply_note_appearance", fail)
        elif failure == "disabled":
            patch.setattr(history.state, "enabled", False)
        else:

            def refuse(_command):
                raise RuntimeError("history failed")

            patch.setattr(history, "push", refuse)
        with pytest.raises(RuntimeError):
            _style(canvas).set_note_appearance(
                {"note_box_enabled": True, "text_line_spacing": 1.25}
            )
    assert canvas.runtime_state.text_style_state is original_style
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.verify_stack_snapshot(stacks)
    _style(canvas).set_note_appearance({"note_box_enabled": True})
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


def test_note_style_undo_failure_is_exact_and_retryable(fresh_window, monkeypatch):
    _window, canvas = fresh_window
    _notes(canvas)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    _style(canvas).set_note_appearance({"note_box_enabled": True, "note_padding": 10.0})
    after = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    controller = canvas.services.note_controller
    original_update = controller.update_note_box
    calls = []

    def fail(item):
        original_update(item)
        calls.append(item)
        if len(calls) == 2:
            raise RuntimeError("note paint failed")

    with monkeypatch.context() as patch:
        patch.setattr(controller, "update_note_box", fail)
        with pytest.raises(RuntimeError, match="note paint failed"):
            history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    history.verify_stack_snapshot(stacks)
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


@pytest.mark.parametrize(
    "name,value",
    [
        ("note_box_enabled", 1),
        ("note_border_enabled", "yes"),
        ("note_box_color", "red"),
        ("note_border_color", "#ffffff00"),
        ("note_box_alpha", 1.1),
        ("note_box_alpha", -0.1),
        ("note_border_width", 0.4),
        ("note_padding", 1.9),
        ("text_line_spacing", 0.79),
        ("text_line_spacing", float("inf")),
        ("note_padding", float("nan")),
        ("text_font_size", 18),
    ],
)
def test_invalid_appearance_is_rejected_without_mutation(canvas, name, value):
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    with pytest.raises(ValueError):
        _style(canvas).set_note_appearance({name: value})
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.verify_stack_snapshot(stacks)


def _appearance_action(window):
    return next(
        action
        for action in window.findChildren(QAction)
        if action.text() == "Note Appearance..."
    )


@pytest.mark.parametrize("outcome", ["cancel", "noop", "disabled"])
def test_menu_appearance_dialog_and_error_surface(fresh_window, monkeypatch, outcome):
    window, canvas = fresh_window
    _notes(canvas)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    warnings = []

    def edit(dialog):
        if outcome != "noop":
            dialog.checks["note_box_enabled"].setChecked(True)
        return (
            QDialog.DialogCode.Rejected
            if outcome == "cancel"
            else QDialog.DialogCode.Accepted
        )

    monkeypatch.setattr(NoteAppearanceDialog, "exec", edit)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    with monkeypatch.context() as patch:
        if outcome == "disabled":
            patch.setattr(history.state, "enabled", False)
        _appearance_action(window).trigger()
    history.verify_stack_snapshot(stacks)
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert bool(warnings) == (outcome == "disabled")


def test_dialog_noop_preserves_rounding_and_existing_large_values(fresh_window):
    _window, canvas = fresh_window
    values = _style(canvas).note_appearance() | {
        "note_box_alpha": 0.123456789,
        "note_padding": 2_000_000.123456789,
        "text_line_spacing": 1.123456789,
    }
    dialog = NoteAppearanceDialog(values)
    assert dialog.appearance_values() == values
    dialog.numbers["note_border_width"].setValue(2)
    assert dialog.appearance_values() == values | {"note_border_width": 2}
    dialog.close()


def test_real_note_appearance_dialog_input_and_no_false_followup_edit(
    fresh_window, app
):
    window, canvas = fresh_window
    notes = _notes(canvas)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    completed = []

    def edit(dialog):
        for name in ("note_box_enabled", "note_border_enabled"):
            check = dialog.checks[name]
            QTest.mouseClick(
                check, Qt.MouseButton.LeftButton, pos=QPoint(8, check.height() // 2)
            )
            assert check.isChecked()
        padding = dialog.numbers["note_padding"]
        padding.setFocus()
        padding.selectAll()
        QTest.keyClicks(padding, "10")
        buttons = dialog.findChild(QDialogButtonBox)
        QTest.mouseClick(
            buttons.button(QDialogButtonBox.StandardButton.Ok),
            Qt.MouseButton.LeftButton,
        )
        completed.append(True)

    _when_appearance_dialog(app, edit)
    _appearance_action(window).trigger()
    assert completed == [True]
    assert all(item.data(20).isVisible() for item in notes)
    assert canvas.runtime_state.text_style_state.note_padding == 10
    history = canvas.services.history_service
    after = canvas.services.canvas_document_session_service.snapshot_state()
    assert len(history.state.history) == 1
    controller = canvas.services.note_controller
    controller.begin_note_edit(notes[0])
    controller.finish_note_edit()
    assert len(history.state.history) == 1
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


def _swatch(button):
    """Return the (center, edge) colors of the button's swatch icon."""
    image = button.icon().pixmap(QSize(16, 16)).toImage()
    middle = image.pixelColor(image.width() // 2, image.height() // 2)
    return middle, image.pixelColor(0, 0)


@pytest.mark.parametrize("color", ["#ffffff", "#000000", "#224466"])
def test_color_buttons_show_swatch_with_visible_outline(app, color):
    dialog = NoteAppearanceDialog(
        {
            "note_box_enabled": True,
            "note_border_enabled": True,
            "note_box_color": color,
            "note_border_color": color,
            "note_box_alpha": 0.5,
            "note_border_width": 1.0,
            "note_padding": 4.0,
            "text_line_spacing": 1.0,
        }
    )
    for button in dialog.colors.values():
        center, edge = _swatch(button)
        assert button.text() == color
        assert center == QColor(color)
        assert edge != center
        assert 40 < edge.lightness() < 210
    dialog.close()


@pytest.mark.parametrize("accept", [True, False])
def test_color_swatch_updates_on_choice_and_ignores_cancel(app, monkeypatch, accept):
    values = {
        "note_box_enabled": True,
        "note_border_enabled": True,
        "note_box_color": "#ffffff",
        "note_border_color": "#000000",
        "note_box_alpha": 0.5,
        "note_border_width": 1.0,
        "note_padding": 4.0,
        "text_line_spacing": 1.0,
    }
    dialog = NoteAppearanceDialog(values)
    monkeypatch.setattr(
        QColorDialog,
        "getColor",
        lambda *args: QColor("#336699") if accept else QColor(),
    )
    dialog.colors["note_box_color"].click()
    button = dialog.colors["note_box_color"]
    expected = "#336699" if accept else "#ffffff"
    assert button.text() == expected
    assert _swatch(button)[0] == QColor(expected)
    assert dialog.appearance_values()["note_box_color"] == expected
    assert dialog.colors["note_border_color"].text() == "#000000"
    assert _swatch(dialog.colors["note_border_color"])[0] == QColor("#000000")
    dialog.close()
