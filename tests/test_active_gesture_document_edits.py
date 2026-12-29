"""Document actions cancel an unfinished pointer edit before changing history."""

from unittest import mock

import pytest
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QKeySequence, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QGraphicsView, QMenu, QMessageBox

from chemvas.ui.transactions.document import DocumentSavepoint
from chemvas.ui.window.main_window_path_logic import resolve_save_as_path
from chemvas.ui.window.main_window_ports import (
    cut_selection_for_window,
    group_selection_for_window,
    paste_selection_for_window,
    set_zoom_percent_for_window,
)
from tests.document_file_helpers import read_document
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing
from tests.gui_workflow_support import populate, release, start_drag
from tests.gui_workflow_support import qt_errors as qt_errors


def _menu_action(window, text: str):
    for menu_action in window.menuBar().actions():
        menu = menu_action.menu()
        if menu is None:
            continue
        for action in menu.actions():
            if action.text() == text:
                return action
    raise AssertionError(f"Could not find menu action with text={text!r}")


def test_double_bond_menu_cancels_drag_before_style_edit(drawing, qt_errors):
    _window, canvas = drawing
    canvas.services.structure_build_service.add_bond_between_points(
        QPointF(-40, 0), QPointF(40, 0), style="double_center", order=2
    )
    session = canvas.services.canvas_document_session_service
    before = session.snapshot_state()
    history = canvas.services.history_service
    count = len(history.state.history)
    end = start_drag(canvas, "molecule", QPointF(0, 0))
    assert canvas.services.tool_controller.active.has_active_gesture
    assert session.snapshot_state() != before

    class SelectingMenu(QMenu):
        def exec(self, _position):
            assert not canvas.services.tool_controller.active.has_active_gesture
            action = self.actions()[2]
            action.trigger()
            return action

    bond_item = canvas.runtime_state.bond_graphics_state.bond_items[0][0]
    menu_position = canvas.mapFromScene(bond_item.sceneBoundingRect().center())
    event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(menu_position),
        QPointF(canvas.viewport().mapToGlobal(menu_position)),
        Qt.MouseButton.RightButton,
        Qt.MouseButton.LeftButton | Qt.MouseButton.RightButton,
        Qt.KeyboardModifier.NoModifier,
    )
    assert canvas.services.pointer_controller._show_double_bond_context_menu(
        event, menu_factory=SelectingMenu
    )
    after = session.snapshot_state()
    assert after["model"]["atoms"] == before["model"]["atoms"]
    assert canvas.model.bonds[0].style == "double_outer"
    assert len(history.state.history) == count + 1
    release(canvas, end)
    assert not qt_errors
    assert session.snapshot_state() == after
    history.undo()
    assert session.snapshot_state() == before
    history.redo()
    assert session.snapshot_state() == after


def invoke(window, canvas, operation, route):
    if route == "window":
        if operation == "undo":
            action = window.ui_references.undo_action
            assert action.isEnabled()
            action.trigger()
        elif operation == "redo":
            action = window.ui_references.redo_action
            assert action.isEnabled()
            action.trigger()
        else:
            cut_selection_for_window(window)
        return
    key = {
        "undo": Qt.Key.Key_Z,
        "redo": Qt.Key.Key_Y,
        "cut": Qt.Key.Key_X,
        "delete": Qt.Key.Key_Delete,
    }[operation]
    modifiers = (
        Qt.KeyboardModifier.NoModifier
        if operation == "delete"
        else Qt.KeyboardModifier.ControlModifier
    )
    if operation == "redo":
        combination = QKeySequence(QKeySequence.StandardKey.Redo)[0]
        key = combination.key()
        modifiers = combination.keyboardModifiers()
    # The canvas has a standalone key route in addition to window QActions.
    canvas.services.input_controller.key_press_event(
        QKeyEvent(QEvent.Type.KeyPress, key, modifiers)
    )


@pytest.mark.parametrize("route", ["window", "canvas"])
@pytest.mark.parametrize(
    "kind",
    [
        "note",
        "arrow",
        "molecule",
        "handle",
        "rotation",
        "perspective",
        "bond",
        "delete",
        "move",
        "line",
        "shape",
    ],
)
def test_undo_during_gesture_preserves_redo_after_late_release(
    drawing, qt_errors, kind, route
):
    window, canvas = drawing
    empty = canvas.services.canvas_document_session_service.snapshot_state()
    point, item = populate(canvas, kind)
    original = canvas.services.canvas_document_session_service.snapshot_state()
    assert original != empty
    end = start_drag(canvas, kind, point, item)
    invoke(window, canvas, "undo", route)
    after_action = canvas.services.canvas_document_session_service.snapshot_state()
    stacks = canvas.services.history_service.capture_stack_snapshot()
    release(canvas, end)
    assert not qt_errors
    assert (
        canvas.services.canvas_document_session_service.snapshot_state()
        == after_action
        == empty
    )
    canvas.services.history_service.verify_stack_snapshot(stacks)
    invoke(window, canvas, "redo", route)
    assert canvas.services.canvas_document_session_service.snapshot_state() == original


@pytest.mark.parametrize(
    "operation,route", [("delete", "canvas"), ("cut", "canvas"), ("cut", "window")]
)
def test_delete_or_cut_cancels_move_before_mutating_selection(
    drawing, qt_errors, operation, route
):
    window, canvas = drawing
    empty = canvas.services.canvas_document_session_service.snapshot_state()
    point, item = populate(canvas, "arrow")
    original = canvas.services.canvas_document_session_service.snapshot_state()
    end = start_drag(canvas, "arrow", point, item)
    invoke(window, canvas, operation, route)
    after_action = canvas.services.canvas_document_session_service.snapshot_state()
    stacks = canvas.services.history_service.capture_stack_snapshot()
    release(canvas, end)
    assert not qt_errors
    assert (
        canvas.services.canvas_document_session_service.snapshot_state()
        == after_action
        == empty
    )
    canvas.services.history_service.verify_stack_snapshot(stacks)
    canvas.services.history_service.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == original


@pytest.mark.parametrize("route", ["window", "canvas"])
@pytest.mark.parametrize("operation", ["undo", "redo"])
def test_history_action_during_move_of_still_existing_atoms_is_exact(
    drawing, qt_errors, operation, route
):
    window, canvas = drawing
    point, _ = populate(canvas, "molecule")
    canvas.services.selection.select_all()
    original = canvas.services.canvas_document_session_service.snapshot_state()
    canvas.services.scene_transform_controller.translate_selected_items(8.1, -4.3)
    edited = canvas.services.canvas_document_session_service.snapshot_state()
    if operation == "redo":
        canvas.services.history_service.undo()
        expected = edited
    else:
        point += QPointF(8.1, -4.3)
        expected = original
    end = start_drag(canvas, "molecule", point)
    invoke(window, canvas, operation, route)
    stacks = canvas.services.history_service.capture_stack_snapshot()
    release(canvas, end)
    assert not qt_errors
    assert canvas.services.canvas_document_session_service.snapshot_state() == expected
    canvas.services.history_service.verify_stack_snapshot(stacks)
    history = canvas.services.history_service
    while history.can_undo():
        history.undo()
    while history.can_redo():
        history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == edited


@pytest.mark.parametrize("route", ["window", "canvas"])
def test_cancel_failure_does_not_run_requested_history_operation(drawing, route):
    window, canvas = drawing
    point, item = populate(canvas, "arrow")
    end = start_drag(canvas, "arrow", point, item)
    tool = canvas.services.tool_controller.active
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    cancel = tool.deactivate
    error = RuntimeError("gesture cancellation failed")
    with (
        mock.patch.object(tool, "deactivate", side_effect=error),
        mock.patch.object(history, "undo") as undo,
    ):
        with pytest.raises(RuntimeError, match="gesture cancellation failed"):
            if route == "window":
                from chemvas.ui.window.main_window_ports import undo_for_window

                undo_for_window(window)
            else:
                invoke(window, canvas, "undo", route)
        undo.assert_not_called()
    history.verify_stack_snapshot(stacks)
    cancel()
    release(canvas, end)


@pytest.mark.parametrize("route", ["window", "canvas"])
@pytest.mark.parametrize("retry", ["document-edit", "new-press"])
def test_failed_eraser_cancel_cannot_publish_on_late_release(
    drawing, qt_errors, route, retry
):
    window, canvas = drawing
    point, item = populate(canvas, "molecule")
    history = canvas.services.history_service
    canvas.services.scene_decoration_service.add_arrow(
        QPointF(130, 90), QPointF(175, 90), "arrow"
    )
    history.undo()
    original = canvas.services.canvas_document_session_service.snapshot_state()
    stacks = history.capture_stack_snapshot()
    assert stacks.redo_stack
    end = start_drag(canvas, "delete", point, item)
    tool = canvas.services.tool_controller.active
    session = tool._delete_session
    assert session is not None and session.active and tool._changed
    pending = canvas.services.canvas_document_session_service.snapshot_state()
    assert pending != original
    commands = tuple(tool._commands)
    restore = DocumentSavepoint.restore

    def fail_this_restore(savepoint, *args, **kwargs):
        if savepoint is session.snapshot:
            raise RuntimeError("delete snapshot restore failed")
        return restore(savepoint, *args, **kwargs)

    with (
        mock.patch.object(DocumentSavepoint, "restore", fail_this_restore),
        mock.patch.object(history, "undo", wraps=history.undo) as undo,
    ):
        with pytest.raises(RuntimeError, match="delete snapshot restore failed"):
            if route == "window":
                from chemvas.ui.window.main_window_ports import undo_for_window

                undo_for_window(window)
            else:
                invoke(window, canvas, "undo", route)
        undo.assert_not_called()
    assert not tool._erasing
    assert tool._delete_session is session and session.active
    history.verify_stack_snapshot(stacks)
    release(canvas, end)
    assert not qt_errors
    assert canvas.services.canvas_document_session_service.snapshot_state() == pending
    history.verify_stack_snapshot(stacks)
    assert tool._delete_session is session and session.active
    assert tuple(tool._commands) == commands

    # The failed cancellation still has its original recovery owner. A new
    # explicit cancellation or the next press can retry after the fault clears.
    if retry == "document-edit":
        canvas.services.tool_controller.prepare_for_document_edit()
    else:
        empty = canvas.mapFromScene(QPointF(120, 160))
        QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=empty)
        QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=empty)
    assert not session.active
    assert not tool.has_active_gesture
    assert canvas.services.canvas_document_session_service.snapshot_state() == original
    history.verify_stack_snapshot(stacks)
    release(canvas, end)
    assert canvas.services.canvas_document_session_service.snapshot_state() == original
    history.verify_stack_snapshot(stacks)


def test_idle_history_action_does_not_reset_select_handles(drawing):
    window, canvas = drawing
    _point, item = populate(canvas, "arrow")
    tool = canvas.services.tool_controller.active
    canvas.services.handle_overlay_service.show_endpoint_handles(item)
    with mock.patch.object(tool, "deactivate", wraps=tool.deactivate) as deactivate:
        invoke(window, canvas, "undo", "window")
        deactivate.assert_not_called()


@pytest.mark.parametrize(
    "operation,route",
    [
        ("paste", "window"),
        ("paste", "canvas"),
        ("group", "window"),
        ("group", "canvas"),
        ("nudge", "canvas"),
        ("rotate", "canvas"),
        ("flip", "canvas"),
    ],
)
def test_other_keyboard_document_edits_do_not_keep_stale_gesture(
    drawing, qt_errors, operation, route
):
    window, canvas = drawing
    point, item = populate(canvas, "arrow")
    populate(canvas, "molecule")
    canvas.services.selection.select_all()
    original = canvas.services.canvas_document_session_service.snapshot_state()
    if operation == "paste":
        assert canvas.services.scene_clipboard_controller.copy_selection_to_clipboard()
    end = start_drag(canvas, "arrow", point, item)
    if route == "window" and operation in {"paste", "group"}:
        {"paste": paste_selection_for_window, "group": group_selection_for_window}[
            operation
        ](window)
    else:
        key, modifiers = {
            "paste": (Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier),
            "group": (Qt.Key.Key_G, Qt.KeyboardModifier.ControlModifier),
            "nudge": (Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier),
            "rotate": (Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier),
            "flip": (
                Qt.Key.Key_H,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            ),
        }[operation]
        event = QKeyEvent(QEvent.Type.KeyPress, key, modifiers)
        canvas.services.input_controller.key_press_event(event)
    expected = canvas.services.canvas_document_session_service.snapshot_state()
    assert expected != original
    stacks = canvas.services.history_service.capture_stack_snapshot()
    release(canvas, end)
    assert not qt_errors
    assert canvas.services.canvas_document_session_service.snapshot_state() == expected
    canvas.services.history_service.verify_stack_snapshot(stacks)
    canvas.services.history_service.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == original
    canvas.services.history_service.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == expected


@pytest.mark.parametrize(
    "kind", ["line", "shape", "move", "perspective", "delete", "bond"]
)
def test_middle_click_during_left_drag_keeps_edit_pending(drawing, qt_errors, kind):
    _window, canvas = drawing
    point, item = populate(canvas, kind)
    history = canvas.services.history_service
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    initial = snapshot()
    stacks = history.capture_stack_snapshot()
    end = start_drag(canvas, kind, point, item)
    tool = canvas.services.tool_controller.active
    assert tool.has_active_gesture
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.MiddleButton, pos=end)
    try:
        assert tool.has_active_gesture
        history.verify_stack_snapshot(stacks)
    finally:
        release(canvas, canvas.mapFromScene(QPointF(-15, 75)))
    assert not qt_errors
    assert not tool.has_active_gesture
    finished = snapshot()
    assert finished != initial
    history.undo()
    assert snapshot() == initial
    history.redo()
    assert snapshot() == finished


@pytest.mark.parametrize("kind", ["arrow", "line", "shape", "ts_bracket", "bond"])
def test_zoom_before_stationary_release_preserves_the_drawn_geometry(
    drawing, qt_errors, kind
):
    window, canvas = drawing
    canvas.services.tool_mode_controller.set_tool(kind)
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    results = []
    view = canvas.viewport()
    for zoom in (False, True):
        set_zoom_percent_for_window(window, 285)
        canvas.centerOn(0, 0)
        start = canvas.mapFromScene(QPointF(40, -18))
        end = canvas.mapFromScene(QPointF(48, 20))
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(view, end)
        if zoom:
            preview_point = canvas.mapToScene(end)
            QTest.keyClick(canvas, Qt.Key.Key_F5)
            assert canvas.mapToScene(end) != preview_point
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
        assert not qt_errors
        results.append(snapshot())
        assert results[-1] != before
        canvas.services.history_service.undo()
        assert snapshot() == before
    assert results[1] == results[0]


@pytest.mark.parametrize("kind", ["line_bold", "arc_180_left"])
def test_shift_updates_a_stationary_drawing_preview(drawing, qt_errors, kind):
    _window, canvas = drawing
    tools = canvas.services.tool_mode_controller
    if kind == "line_bold":
        tools.set_line_kind(kind)
    else:
        tools.set_arrow_type(kind)
    tool = canvas.services.tool_controller.active
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    start = canvas.mapFromScene(QPointF(-60, 0))
    end = canvas.mapFromScene(QPointF(60, 10))
    left = Qt.MouseButton.LeftButton
    QTest.mousePress(canvas.viewport(), left, pos=start)
    QTest.mouseMove(canvas.viewport(), end)
    record = canvas.services.arrow_build_service.record
    raw = record(tool._preview_item)
    QTest.keyPress(canvas, Qt.Key.Key_Shift)
    locked = record(tool._preview_item)
    QTest.keyRelease(canvas, Qt.Key.Key_Shift)
    unlocked = record(tool._preview_item)
    history.verify_stack_snapshot(stacks)
    QTest.mouseRelease(canvas.viewport(), left, pos=end)
    assert not qt_errors
    assert raw.kind == kind and raw.end[1] != raw.start[1]
    if kind == "line_bold":
        assert locked.end[1] == pytest.approx(locked.start[1])
    else:
        assert locked.kind == "arc_180_right"
    assert unlocked == raw
    (item,) = canvas.runtime_state.arrow_items()
    assert record(item) == unlocked
    history.undo()
    assert not canvas.runtime_state.arrow_items()


def test_shift_modifier_does_not_cancel_active_rotation(drawing, qt_errors):
    _window, canvas = drawing
    point, item = populate(canvas, "molecule")
    before = canvas.services.canvas_document_session_service.snapshot_state()
    end = start_drag(canvas, "rotation", point, item)
    tool = canvas.services.tool_controller.active
    session = tool._rotation_session
    assert session is not None
    QTest.keyPress(canvas, Qt.Key.Key_Shift)
    assert tool._rotation_session is session
    QTest.keyRelease(canvas, Qt.Key.Key_Shift)
    release(canvas, end)
    assert not qt_errors
    assert canvas.services.canvas_document_session_service.snapshot_state() != before
    canvas.services.history_service.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


@pytest.mark.parametrize("kind", ["molecule", "handle", "rotation", "move", "note"])
def test_save_action_during_gesture_writes_cancelled_state(
    drawing, qt_errors, tmp_path, kind
):
    window, canvas = drawing
    point, item = populate(canvas, kind)
    session = canvas.services.canvas_document_session_service
    original = session.snapshot_state()
    path = tmp_path / f"{kind}.cdxml"
    actions = window.services.document_action_service
    documents = window.services.canvas_document_service
    assert actions.save_canvas_to_path(window, str(path))
    on_disk = read_document(path).state
    on_disk_bytes = path.read_bytes()
    assert not documents.is_dirty(canvas)
    stacks = canvas.services.history_service.capture_stack_snapshot()
    end = start_drag(canvas, kind, point, item)
    tool = canvas.services.tool_controller.active
    assert tool.has_active_gesture
    assert session.snapshot_state() != original
    _menu_action(window, "Save").trigger()
    after_save = session.snapshot_state()
    assert not qt_errors
    assert not tool.has_active_gesture
    assert after_save == original
    assert read_document(path).state == on_disk
    assert path.read_bytes() == on_disk_bytes
    assert not documents.is_dirty(canvas)
    canvas.services.history_service.verify_stack_snapshot(stacks)
    release(canvas, end)
    assert session.snapshot_state() == original
    canvas.services.history_service.verify_stack_snapshot(stacks)


@pytest.mark.parametrize("kind", ["molecule", "handle", "rotation", "move", "note"])
def test_save_action_during_gesture_does_not_write_when_cancel_fails(
    drawing, tmp_path, kind
):
    window, canvas = drawing
    point, item = populate(canvas, kind)
    session = canvas.services.canvas_document_session_service
    original = session.snapshot_state()
    path = tmp_path / f"{kind}-bound.cdxml"
    actions = window.services.document_action_service
    documents = window.services.canvas_document_service
    assert actions.save_canvas_to_path(window, str(path))
    on_disk = read_document(path).state
    on_disk_bytes = path.read_bytes()
    bound = documents.file_path(canvas)
    assert bound is not None
    stacks = canvas.services.history_service.capture_stack_snapshot()
    end = start_drag(canvas, kind, point, item)
    tool = canvas.services.tool_controller.active
    warning = mock.Mock()
    with (
        mock.patch.object(
            tool, "deactivate", side_effect=RuntimeError("gesture cancellation failed")
        ),
        mock.patch(
            "chemvas.ui.window.main_window_document_action_service.QMessageBox",
            warning,
        ),
    ):
        _menu_action(window, "Save").trigger()
    warning.warning.assert_called_once()
    assert warning.warning.call_args.args[1] == "Save Error"
    assert read_document(path).state == on_disk
    assert path.read_bytes() == on_disk_bytes
    assert documents.file_path(canvas) == bound
    canvas.services.history_service.verify_stack_snapshot(stacks)
    assert session.snapshot_state() != original
    release(canvas, end)


def test_open_dialog_ends_drag_before_it_can_take_the_mouse_release(drawing, qt_errors):
    window, canvas = drawing
    point, _item = populate(canvas, "molecule")
    session = canvas.services.canvas_document_session_service
    original = session.snapshot_state()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    start_drag(canvas, "molecule", point)
    tool = canvas.services.tool_controller.active
    assert tool.has_active_gesture
    assert session.snapshot_state() != original
    file_dialog = mock.Mock()

    def cancel_open(*_args):
        # The modal file picker receives the release instead of the canvas.
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton)
        return "", ""

    file_dialog.getOpenFileName.side_effect = cancel_open
    actions = window.services.document_action_service
    try:
        assert not actions.load_canvas(window, file_dialog=file_dialog)
        file_dialog.getOpenFileName.assert_called_once()
        QTest.mouseMove(
            canvas.viewport(), canvas.mapFromScene(QPointF(85, 20)), delay=20
        )
        assert not qt_errors
        assert session.snapshot_state() == original
        assert not tool.has_active_gesture
        history.verify_stack_snapshot(stacks)
    finally:
        QTest.keyClick(canvas, Qt.Key.Key_Escape)


def test_open_does_not_show_dialog_if_gesture_cancellation_fails(drawing):
    window, canvas = drawing
    point, _item = populate(canvas, "molecule")
    end = start_drag(canvas, "molecule", point)
    file_dialog = mock.Mock()
    file_dialog.getOpenFileName.return_value = ("", "")
    message_box = mock.Mock()
    with mock.patch.object(
        canvas.services.tool_controller.active,
        "deactivate",
        side_effect=RuntimeError("gesture cancellation failed"),
    ):
        assert not window.services.document_action_service.load_canvas(
            window, file_dialog=file_dialog, message_box=message_box
        )
    release(canvas, end)
    file_dialog.getOpenFileName.assert_not_called()
    message_box.warning.assert_called_once()
    assert message_box.warning.call_args.args[1] == "Open Error"


def test_save_as_opens_dialog_after_gesture_cancelled(drawing, qt_errors, tmp_path):
    window, canvas = drawing
    point, _item = populate(canvas, "molecule")
    session = canvas.services.canvas_document_session_service
    original = session.snapshot_state()
    baseline_path = tmp_path / "baseline.cdxml"
    path = tmp_path / "settled.cdxml"
    actions = window.services.document_action_service
    assert actions.save_canvas_to_path(window, str(baseline_path))
    on_disk_baseline = read_document(baseline_path).state
    end = start_drag(canvas, "molecule", point)
    assert canvas.services.tool_controller.active.has_active_gesture
    file_dialog = mock.Mock()

    def settled_dialog(*_args, **_kwargs):
        assert not canvas.services.tool_controller.active.has_active_gesture
        assert session.snapshot_state() == original
        return (str(path), "")

    file_dialog.getSaveFileName.side_effect = settled_dialog
    assert actions.save_canvas_as(
        window,
        file_dialog=file_dialog,
        resolve_save_as_path=resolve_save_as_path,
    )
    assert not qt_errors
    assert read_document(path).state == on_disk_baseline
    release(canvas, end)


def test_save_as_cancelled_dialog_leaves_settled_canvas(drawing, qt_errors):
    window, canvas = drawing
    point, _item = populate(canvas, "molecule")
    session = canvas.services.canvas_document_session_service
    original = session.snapshot_state()
    end = start_drag(canvas, "molecule", point)
    file_dialog = mock.Mock()
    file_dialog.getSaveFileName.return_value = ("", "")
    actions = window.services.document_action_service
    assert not actions.save_canvas_as(
        window,
        file_dialog=file_dialog,
        resolve_save_as_path=resolve_save_as_path,
    )
    assert not qt_errors
    assert not canvas.services.tool_controller.active.has_active_gesture
    assert session.snapshot_state() == original
    release(canvas, end)


def test_save_as_does_not_open_dialog_when_gesture_cancel_fails(drawing):
    window, canvas = drawing
    point, _item = populate(canvas, "molecule")
    end = start_drag(canvas, "molecule", point)
    tool = canvas.services.tool_controller.active
    file_dialog = mock.Mock()
    message_box = mock.Mock()
    actions = window.services.document_action_service
    with mock.patch.object(
        tool, "deactivate", side_effect=RuntimeError("gesture cancellation failed")
    ):
        assert not actions.save_canvas_as(
            window,
            file_dialog=file_dialog,
            message_box=message_box,
            resolve_save_as_path=resolve_save_as_path,
        )
    file_dialog.getSaveFileName.assert_not_called()
    message_box.warning.assert_called_once()
    assert message_box.warning.call_args.args[1] == "Save Error"
    release(canvas, end)


def test_confirm_close_canvas_skips_prompt_for_clean_saved_mid_drag(
    drawing, qt_errors, tmp_path
):
    window, canvas = drawing
    point, item = populate(canvas, "molecule")
    session = canvas.services.canvas_document_session_service
    original = session.snapshot_state()
    path = tmp_path / "clean.cdxml"
    actions = window.services.document_action_service
    documents = window.services.canvas_document_service
    assert actions.save_canvas_to_path(window, str(path))
    assert not documents.is_dirty(canvas)
    end = start_drag(canvas, "molecule", point, item)
    assert session.snapshot_state() != original
    assert documents.is_dirty(canvas)
    message_box = mock.Mock()
    assert actions.confirm_close_canvas(window, canvas, message_box=message_box)
    message_box.question.assert_not_called()
    assert not qt_errors
    release(canvas, end)


def test_confirm_close_canvas_still_prompts_for_dirty_mid_drag(drawing, qt_errors):
    window, canvas = drawing
    point, item = populate(canvas, "arrow")
    session = canvas.services.canvas_document_session_service
    committed = session.snapshot_state()
    documents = window.services.canvas_document_service
    assert documents.is_dirty(canvas)
    end = start_drag(canvas, "arrow", point, item)
    assert session.snapshot_state() != committed
    message_box = mock.Mock()
    message_box.question.return_value = QMessageBox.StandardButton.Cancel
    actions = window.services.document_action_service
    assert not actions.confirm_close_canvas(window, canvas, message_box=message_box)
    message_box.question.assert_called_once()
    assert documents.is_dirty(canvas)
    assert session.snapshot_state() == committed
    assert not qt_errors
    release(canvas, end)


@pytest.mark.parametrize("kind", ["molecule", "handle", "rotation", "move", "note"])
def test_confirm_close_canvas_refuses_close_when_gesture_cancel_fails(
    drawing, tmp_path, kind
):
    window, canvas = drawing
    point, item = populate(canvas, kind)
    session = canvas.services.canvas_document_session_service
    original = session.snapshot_state()
    path = tmp_path / f"{kind}-close.cdxml"
    actions = window.services.document_action_service
    documents = window.services.canvas_document_service
    assert actions.save_canvas_to_path(window, str(path))
    on_disk = read_document(path).state
    bound = documents.file_path(canvas)
    stacks = canvas.services.history_service.capture_stack_snapshot()
    end = start_drag(canvas, kind, point, item)
    tool = canvas.services.tool_controller.active
    warning = mock.Mock()
    with (
        mock.patch.object(
            tool, "deactivate", side_effect=RuntimeError("gesture cancellation failed")
        ),
        mock.patch(
            "chemvas.ui.window.main_window_document_action_service.QMessageBox",
            warning,
        ),
    ):
        assert not actions.confirm_close_canvas(window, canvas, message_box=warning)
    warning.warning.assert_called_once()
    assert warning.warning.call_args.args[1] == "Close Error"
    assert read_document(path).state == on_disk
    assert documents.file_path(canvas) == bound
    canvas.services.history_service.verify_stack_snapshot(stacks)
    assert session.snapshot_state() != original
    release(canvas, end)


@pytest.mark.parametrize("start_x", [0, -80, -150])
def test_eraser_release_consumes_final_point_once(drawing, qt_errors, start_x):
    _, canvas = drawing
    canvas.services.structure_build_service.add_bond_between_points(
        QPointF(), QPointF(20, 0), style="single", order=1
    )
    notes = canvas.services.note_controller
    notes.create_text_note(QPointF(-5, -8), "End")
    if start_x == -80:
        notes.create_text_note(QPointF(-85, -8), "Start")
    canvas.services.tool_mode_controller.set_tool("delete")
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    history = canvas.services.history_service
    count = len(history.state.history)
    view = canvas.viewport()
    button = Qt.MouseButton.LeftButton
    QTest.mousePress(view, button, pos=canvas.mapFromScene(QPointF(start_x, 0)))
    # A fast stroke can reach the endpoint without an intervening move.
    QTest.mouseRelease(view, button, pos=canvas.mapFromScene(QPointF()))
    after = snapshot()
    assert after["notes"] == []
    assert after["model"] == before["model"]
    assert len(history.state.history) == count + 1
    history.undo()
    assert snapshot() == before
    history.redo()
    assert snapshot() == after


@pytest.mark.parametrize("kind", ["arrow", "delete", "perspective"])
@pytest.mark.parametrize("hide", ["window", "tab"])
def test_hiding_canvas_rolls_back_drag_before_late_release(
    drawing, qt_errors, kind, hide
):
    window, canvas = drawing
    point, item = populate(canvas, kind)
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    original = snapshot()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    end = start_drag(canvas, kind, point, item)
    tool = canvas.services.tool_controller.active
    assert tool.has_active_gesture
    if hide == "tab":
        window.services.canvas_document_service.new_canvas(window)
        window.tab_references.canvas_tabs.setCurrentWidget(canvas)
    else:
        window.hide()
        window.show()
    cancelled = not tool.has_active_gesture
    release(canvas, end)
    assert not qt_errors
    assert cancelled and snapshot() == original
    history.verify_stack_snapshot(stacks)
    history.undo()
    assert snapshot() != original
    history.redo()
    assert snapshot() == original


def test_hide_reports_failed_rollback_and_still_forwards_event(drawing, qt_errors):
    _, canvas = drawing
    point, item = populate(canvas, "molecule")
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    original = snapshot()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    end = start_drag(canvas, "molecule", point, item)
    pending = snapshot()
    assert pending != original
    tool = canvas.services.tool_controller.active
    event = QEvent(QEvent.Type.Hide)
    with (
        mock.patch.object(tool, "deactivate", side_effect=RuntimeError("rollback")),
        mock.patch("chemvas.ui.canvas.canvas_view.notify_error_for") as notify,
        mock.patch.object(canvas.services.hover, "clear_hover_highlight") as clear,
        mock.patch.object(
            QGraphicsView, "viewportEvent", new=mock.Mock(return_value=True)
        ) as base,
    ):
        assert canvas.viewportEvent(event)
    notify.assert_called_once()
    clear.assert_called_once_with()
    base.assert_called_once_with(event)
    assert snapshot() == pending
    history.verify_stack_snapshot(stacks)
    canvas.services.tool_controller.prepare_for_document_edit()
    release(canvas, end)
    assert not qt_errors
    assert snapshot() == original
    history.verify_stack_snapshot(stacks)


def test_window_close_checks_active_drag_before_hiding_tab(drawing, qt_errors):
    window, canvas = drawing
    tabs = window.tab_references.canvas_tabs
    other = window.services.canvas_document_service.new_canvas(window)
    tabs.tabBar().moveTab(tabs.indexOf(other), 0)
    tabs.setCurrentWidget(canvas)
    assert tabs.currentIndex() > 0
    point, item = populate(canvas, "molecule")
    end = start_drag(canvas, "molecule", point, item)
    tool = canvas.services.tool_controller.active
    with (
        mock.patch.object(
            tool, "deactivate", side_effect=RuntimeError("rollback")
        ) as cancel,
        mock.patch(
            "chemvas.ui.window.main_window_document_action_service.QMessageBox"
        ) as box,
    ):
        assert not window.services.document_action_service.confirm_close_window(window)
    cancel.assert_called_once_with()
    box.warning.assert_called_once()
    assert box.warning.call_args.args[1] == "Close Error"
    box.question.assert_not_called()
    canvas.services.tool_controller.prepare_for_document_edit()
    release(canvas, end)
    assert not qt_errors
