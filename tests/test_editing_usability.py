import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QTextCursor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QToolButton

from chemvas.ui.annotations.records import require_shape_record_for
from chemvas.ui.annotations.state import scene_item_state_for
from chemvas.ui.scene.scene_decoration_access import add_shape_for
from chemvas.ui.window.main_window_ports import history_service_for_window
from tests.gui_workflow_support import _click, _tool
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


@pytest.mark.parametrize("kind", ["rect", "rounded_rect", "ellipse", "circle"])
def test_first_shape_selection_exposes_resize_and_supports_undo(drawing, kind):
    window, canvas = drawing
    _tool(window, "select")
    shape = add_shape_for(canvas, QRectF(-60, -40, 100, 80), shape_kind=kind)
    before = require_shape_record_for(canvas, shape)
    assert before.shape_kind == kind
    _click(canvas, shape.sceneBoundingRect().center())
    handles = canvas.runtime_state.handle_state.active_handles
    assert len(handles) == 8
    handle = next(h for h in handles if h.data(1) == "shape_se")
    start = canvas.mapFromScene(handle.sceneBoundingRect().center())
    end = start + canvas.mapFromScene(QPointF(30, 20)) - canvas.mapFromScene(QPointF())
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end, 30)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    after = require_shape_record_for(canvas, shape)
    assert after.right > before.right + 20
    assert after.bottom > before.bottom + 10
    assert (after.left, after.top) == (before.left, before.top)
    history = history_service_for_window(window)
    history.undo()
    assert require_shape_record_for(canvas, shape) == before
    history.redo()
    assert require_shape_record_for(canvas, shape) == after


@pytest.mark.parametrize("handle_kind", ["shape_se", "arrow_end"])
@pytest.mark.parametrize("gesture", ["quick", "partial", "return"])
def test_handle_drag_uses_release_when_the_last_move_is_missing(
    drawing, handle_kind, gesture
):
    window, canvas = drawing
    _tool(window, "select")
    if handle_kind == "shape_se":
        item = add_shape_for(canvas, QRectF(-60, -40, 100, 80), shape_kind="rect")
    else:
        item = canvas.services.scene_decoration_service.add_arrow(
            QPointF(-60, 0), QPointF(40, 0), "arrow"
        )
    _click(canvas, item.sceneBoundingRect().center())
    handles = canvas.runtime_state.handle_state.active_handles
    handle = next(h for h in handles if h.data(1) == handle_kind)
    # A grip need not be pressed exactly at its centre. Returning the pointer
    # to the press point must still restore the exact original geometry.
    start = canvas.mapFromScene(handle.sceneBoundingRect().center()) + QPoint(1, 0)
    end = start if gesture == "return" else start + QPoint(72, 48)
    history = history_service_for_window(window)
    depth = len(history.state.history)
    before = scene_item_state_for(canvas, item)
    viewport = canvas.viewport()
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    if gesture != "quick":
        QTest.mouseMove(viewport, start + QPoint(18, 12), 15)
        assert scene_item_state_for(canvas, item) != before
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    after = scene_item_state_for(canvas, item)
    assert not canvas.services.tool_controller.active.has_active_gesture
    if gesture == "return":
        assert after == before
        assert len(history.state.history) == depth
        return
    target = canvas.mapToScene(end)
    if handle_kind == "shape_se":
        assert (after["left"], after["top"]) == (before["left"], before["top"])
        assert (after["right"], after["bottom"]) == pytest.approx(
            (target.x(), target.y())
        )
    else:
        assert after == {**before, "end": (target.x(), target.y())}
    assert len(history.state.history) == depth + 1
    history.undo()
    assert scene_item_state_for(canvas, item) == before
    history.redo()
    assert scene_item_state_for(canvas, item) == after


# The pointer takes the same path onto the text bar for every button, so one
# button rests on the bar for 300 ms and the others check once.
@pytest.mark.parametrize(
    ("tooltip", "rest_checks"),
    [
        ("Bold the selected text", 30),
        ("Italicize the selected text", 1),
        ("Align center", 1),
    ],
)
def test_pointer_travel_to_text_toolbar_preserves_partial_selection(
    drawing, tooltip, rest_checks
):
    window, canvas = drawing
    _tool(window, "note")
    controller = canvas.services.note_controller
    note = controller.create_text_note(QPointF(-80, 35), "alpha beta gamma")
    controller.begin_note_edit(note)
    cursor = note.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(5, QTextCursor.MoveMode.KeepAnchor)
    note.setTextCursor(cursor)
    original = note.toHtml()
    QTest.mouseMove(
        canvas.viewport(),
        canvas.mapFromScene(note.sceneBoundingRect().bottomRight() + QPointF(80, 40)),
    )
    button = next(b for b in window.findChildren(QToolButton) if b.toolTip() == tooltip)
    QTest.mouseMove(button, button.rect().center())
    for _ in range(rest_checks):
        QTest.qWait(10)
        assert note.hasFocus()
        assert note.textCursor().selectedText() == "alpha"
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert note.textCursor().selectedText() == "alpha"
    assert note.toHtml() != original
    note.document().undo()
    assert note.toHtml() == original
