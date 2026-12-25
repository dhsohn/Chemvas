"""The guidance on an empty page, and what takes it away."""

from unittest import mock

import pytest
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chemvas.ui.canvas.canvas_feedback_renderer import draw_canvas_feedback_for
from chemvas.ui.scene.scene_decoration_access import add_shape_for
from tests.gui_workflow_support import _click, _tool
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing

CENTER = QPointF(0.0, 0.0)


def _hint_lines(canvas):
    painter = mock.Mock()
    painter.worldTransform.return_value = canvas.viewportTransform()
    painter.font.return_value = canvas.font()
    draw_canvas_feedback_for(canvas, painter, canvas.sceneRect())
    return [call.args[-1] for call in painter.drawText.call_args_list]


def test_the_hint_stays_while_the_pointer_previews_a_bond(drawing):
    window, canvas = drawing
    _tool(window, "bond")
    for x in (0.0, 15.0, 30.0):
        canvas.services.hover.update_hover_highlight(QPointF(x, 0.0))
        assert canvas.runtime_state.hover_preview_state.items
        title, first_line, _second_line = _hint_lines(canvas)
        assert title == "Start drawing"
        assert first_line == "Drag on the page to draw, or pick another tool above"


@pytest.mark.parametrize("tool", ["bond", "arrow", "shape"])
def test_a_press_that_starts_drawing_removes_the_hint_at_once(drawing, tool):
    window, canvas = drawing
    _tool(window, tool)
    canvas.services.hover.update_hover_highlight(CENTER)
    assert _hint_lines(canvas)
    point = canvas.mapFromScene(CENTER)

    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
    # The press itself asked for the repaint; nothing has been drawn yet.
    assert not canvas.runtime_state.input_view_state.start_hint_shown
    assert _hint_lines(canvas) == []
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
    QApplication.processEvents()

    # A click draws a bond or a shape, but no arrow.
    assert bool(_hint_lines(canvas)) is (tool == "arrow")


def test_a_note_being_typed_replaces_the_hint(drawing):
    window, canvas = drawing
    _tool(window, "bond")
    canvas.services.hover.update_hover_highlight(CENTER)
    assert _hint_lines(canvas)
    _tool(window, "note")
    _click(canvas, CENTER)
    (note,) = canvas.runtime_state.note_items()
    assert note.hasFocus() and note.toPlainText() == ""
    assert _hint_lines(canvas) == []


def test_document_items_count_as_content_until_undone(drawing):
    _window, canvas = drawing
    add_shape_for(canvas, QRectF(-20.0, -20.0, 40.0, 40.0), shape_kind="rect")
    assert _hint_lines(canvas) == []
    canvas.services.history_service.undo()
    canvas.services.hover.update_hover_highlight(CENTER)
    assert _hint_lines(canvas)
