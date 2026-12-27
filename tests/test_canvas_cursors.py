"""The canvas pointer shape for each tool and for what Select would grab."""

from types import SimpleNamespace
from unittest import mock

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QCursor, QEnterEvent, QKeySequence, QMouseEvent, QTransform
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QGraphicsRectItem

from chemvas.features.selection import ROTATION_SNAP_STEP_DEGREES
from chemvas.ui.canvas.canvas_feedback_renderer import draw_canvas_feedback_for
from chemvas.ui.canvas.canvas_pointer_controller import CanvasPointerController
from chemvas.ui.molecule.structure_mutation_access import add_bond_between_points_for
from chemvas.ui.scene.scene_decoration_access import add_shape_from_points_for
from chemvas.ui.selection.selection_handles import create_handle_item
from chemvas.ui.selection.selection_queries import selected_ids_for
from chemvas.ui.tools.tool_cursor import handle_cursor_shape
from chemvas.ui.window.main_window_config import (
    HANDLE_SCREEN_PX,
    ROTATION_HANDLE_STEM_PX,
    ROTATION_HANDLE_TYPE,
    TOOL_HINTS,
)
from tests.canvas_factory import build_canvas_view
from tests.gui_workflow_support import _click, _key, _redo, populate
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing

ARROW = Qt.CursorShape.ArrowCursor
CROSS = Qt.CursorShape.CrossCursor
SIZE_ALL = Qt.CursorShape.SizeAllCursor

_TOOL_CURSORS = {
    "bond": CROSS,
    "benzene": CROSS,
    "arrow": CROSS,
    "line": CROSS,
    "ts_bracket": CROSS,
    "mark": CROSS,
    "orbital": CROSS,
    "shape": CROSS,
    "text": CROSS,
    "note": Qt.CursorShape.IBeamCursor,
    "color": Qt.CursorShape.PointingHandCursor,
    "ring_fill": ARROW,
    "select": ARROW,
}

_RESIZE_CURSORS = {
    "shape_nw": Qt.CursorShape.SizeFDiagCursor,
    "shape_se": Qt.CursorShape.SizeFDiagCursor,
    "shape_ne": Qt.CursorShape.SizeBDiagCursor,
    "shape_sw": Qt.CursorShape.SizeBDiagCursor,
    "shape_n": Qt.CursorShape.SizeVerCursor,
    "shape_s": Qt.CursorShape.SizeVerCursor,
    "shape_e": Qt.CursorShape.SizeHorCursor,
    "shape_w": Qt.CursorShape.SizeHorCursor,
}


def _cursor(canvas):
    return canvas.viewport().cursor().shape()


def _hover(canvas, scene_pos=None, *, view_pos=None):
    if view_pos is None:
        view_pos = canvas.mapFromScene(scene_pos)
    QTest.mouseMove(canvas.viewport(), view_pos)
    QApplication.processEvents()


def _rest_pointer(monkeypatch, canvas, scene_pos) -> None:
    """Hold the pointer still over ``scene_pos`` for deferred refreshes."""
    global_pos = canvas.viewport().mapToGlobal(canvas.mapFromScene(scene_pos))
    monkeypatch.setattr(QCursor, "pos", lambda: global_pos)


def _selected_shape(canvas):
    canvas.services.tool_mode_controller.set_tool("select")
    shape = add_shape_from_points_for(
        canvas, QPointF(-60, -40), QPointF(60, 40), shape_kind="rect"
    )
    canvas.scene().clearSelection()
    shape.setSelected(True)
    canvas.services.handle_overlay_service.show_shape_handles(shape)
    QApplication.processEvents()
    return shape


def _knob_view_pos(canvas):
    knob = next(
        outline
        for outline in canvas.runtime_state.selection_state.outlines
        if outline.data(1) == ROTATION_HANDLE_TYPE
    )
    # The knob's circle sits a fixed screen distance above its anchor.
    lift = round(ROTATION_HANDLE_STEM_PX + HANDLE_SCREEN_PX / 2)
    return canvas.mapFromScene(knob.pos()) - QPoint(0, lift)


def test_each_tool_shows_its_cursor_on_the_viewport(drawing):
    window, canvas = drawing
    for name, shape in _TOOL_CURSORS.items():
        window.ui_references.tool_action_for_key(name).trigger()
        QApplication.processEvents()
        assert _cursor(canvas) == shape, name
    canvas.services.tool_mode_controller.set_tool("delete")
    assert _cursor(canvas) == Qt.CursorShape.PointingHandCursor


def test_keys_and_a_new_canvas_set_the_tool_cursor(drawing):
    window, canvas = drawing
    canvas.setFocus()
    QTest.keyClick(canvas, Qt.Key.Key_T)
    QApplication.processEvents()
    assert canvas.services.tool_controller.active.name == "note"
    assert _cursor(canvas) == Qt.CursorShape.IBeamCursor
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert canvas.services.tool_controller.active.name == "select"
    assert _cursor(canvas) == ARROW

    second = window.services.canvas_document_service.new_canvas(window)
    QApplication.processEvents()
    active = second.services.tool_controller.active
    assert _cursor(second) == _TOOL_CURSORS[active.name]


def test_select_hover_follows_shape_handles_and_the_selected_shape(drawing):
    _window, canvas = drawing
    shape = _selected_shape(canvas)
    handles = canvas.runtime_state.handle_state.active_handles
    assert sorted(handle.data(1) for handle in handles) == sorted(_RESIZE_CURSORS)

    for handle in handles:
        _hover(canvas, handle.pos())
        assert _cursor(canvas) == _RESIZE_CURSORS[handle.data(1)], handle.data(1)

    _hover(canvas, QPointF(-30, -40))
    assert _cursor(canvas) == SIZE_ALL
    _hover(canvas, QPointF(150, 110))
    assert _cursor(canvas) == ARROW

    shape.setSelected(False)
    QApplication.processEvents()
    _hover(canvas, QPointF(-30, -40))
    assert _cursor(canvas) == ARROW


def test_select_hover_shows_rotation_knob_and_arrow_handles(drawing):
    _window, canvas = drawing
    point, arrow = populate(canvas, "arrow")
    canvas.services.tool_mode_controller.set_tool("select")
    canvas.scene().clearSelection()
    arrow.setSelected(True)
    QApplication.processEvents()

    _hover(canvas, view_pos=_knob_view_pos(canvas))
    assert _cursor(canvas) == Qt.CursorShape.PointingHandCursor
    _hover(canvas, point)
    assert _cursor(canvas) == SIZE_ALL
    _hover(canvas, QPointF(150, 110))
    assert _cursor(canvas) == ARROW

    canvas.services.handle_overlay_service.show_endpoint_handles(arrow)
    for handle in canvas.runtime_state.handle_state.active_handles:
        _hover(canvas, QPointF(150, 110))
        _hover(canvas, handle.pos())
        assert _cursor(canvas) == SIZE_ALL


def test_resize_cursor_turns_with_a_rotated_shape(app):
    target = QGraphicsRectItem(-10, -10, 20, 20)
    handle = create_handle_item(QPointF(0, -10), "shape_n", target)
    assert handle_cursor_shape(handle, QTransform()) == Qt.CursorShape.SizeVerCursor
    target.setRotation(90)
    assert handle_cursor_shape(handle, QTransform()) == Qt.CursorShape.SizeHorCursor
    target.setRotation(45)
    assert handle_cursor_shape(handle, QTransform()) == Qt.CursorShape.SizeBDiagCursor


def test_edited_note_keeps_the_text_cursor_in_select(drawing):
    _window, canvas = drawing
    center, note = populate(canvas, "note")
    canvas.services.tool_mode_controller.set_tool("select")
    canvas.services.tool_controller.context.begin_note_edit(note)
    QApplication.processEvents()
    _hover(canvas, center)
    assert _cursor(canvas) == Qt.CursorShape.IBeamCursor


def test_cursor_refreshes_after_selection_change_undo_and_reentry(drawing, monkeypatch):
    _window, canvas = drawing
    shape = _selected_shape(canvas)
    on_shape = QPointF(-30, -40)
    _hover(canvas, on_shape)
    assert _cursor(canvas) == SIZE_ALL
    _rest_pointer(monkeypatch, canvas, on_shape)

    canvas.scene().clearSelection()
    QApplication.processEvents()
    assert _cursor(canvas) == ARROW

    shape.setSelected(True)
    QApplication.processEvents()
    assert _cursor(canvas) == SIZE_ALL

    # Leaving and coming back reads the place again, not a stale shape.
    viewport = canvas.viewport()
    viewport.setCursor(ARROW)
    QApplication.sendEvent(viewport, QEvent(QEvent.Type.Leave))
    local = QPointF(canvas.mapFromScene(on_shape))
    QApplication.sendEvent(
        viewport, QEnterEvent(local, local, QPointF(viewport.mapToGlobal(local)))
    )
    QApplication.processEvents()
    assert _cursor(canvas) == SIZE_ALL

    # Undoing the shape takes the selection with it.
    canvas.setFocus()
    QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Undo))
    QApplication.processEvents()
    assert not canvas.scene().selectedItems()
    assert _cursor(canvas) == ARROW


@pytest.mark.parametrize("style", ["wedge", "hash"])
def test_hover_follows_a_selected_bond_under_a_resting_pointer(
    drawing, monkeypatch, style
):
    _window, canvas = drawing
    add_bond_between_points_for(canvas, QPointF(0, 0), QPointF(20, 0), style)
    add_bond_between_points_for(canvas, QPointF(20, 0), QPointF(40, 0))
    canvas.services.tool_mode_controller.set_tool("select")
    _click(canvas, QPointF(10, 0))
    _rest_pointer(monkeypatch, canvas, QPointF(0, 0))
    canvas.services.hover.refresh()

    def check_atom(atom_id):
        assert selected_ids_for(canvas) == (set(), {0})
        assert canvas.model.bonds[0].style == style
        hover = canvas.runtime_state.hover_preview_state
        assert hover.atom_id == atom_id
        (indicator,) = hover.items
        atom = canvas.model.atoms[atom_id]
        assert indicator.sceneBoundingRect().center() == QPointF(atom.x, atom.y)

    check_atom(0)
    # The same atom is still within reach but its centre has moved.
    _key(canvas, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    check_atom(0)
    _key(
        canvas,
        Qt.Key.Key_H,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    check_atom(1)
    QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Undo))
    check_atom(0)
    _redo(canvas)
    check_atom(1)
    _key(canvas, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    assert not canvas.runtime_state.hover_preview_state.items


def test_held_buttons_keep_the_cursor_and_release_updates_it(app):
    view = build_canvas_view()
    tool_controller = SimpleNamespace(
        active=None, update_cursor=mock.Mock(), refresh_cursor=mock.Mock()
    )
    hover = SimpleNamespace(
        clear_hover_highlight=mock.Mock(),
        update_hover_highlight=mock.Mock(),
        refresh=mock.Mock(),
    )
    scene_pos = QPointF(4.0, 5.0)
    controller = CanvasPointerController(
        view,
        hit_testing_service=SimpleNamespace(
            scene_pos_from_event=mock.Mock(return_value=scene_pos)
        ),
        insert_controller=SimpleNamespace(),
        hover_controller=hover,
        tool_controller=tool_controller,
        scene_transform_controller=SimpleNamespace(),
    )

    def event(event_type, buttons):
        return QMouseEvent(
            event_type,
            QPointF(4.0, 5.0),
            QPointF(4.0, 5.0),
            Qt.MouseButton.LeftButton,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )

    held = Qt.MouseButton.LeftButton
    controller.mouse_move_event(
        event(QEvent.Type.MouseMove, held), base_mouse_move_event=mock.Mock()
    )
    tool_controller.update_cursor.assert_not_called()

    controller.mouse_release_event(
        event(QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
        base_mouse_release_event=mock.Mock(),
    )
    tool_controller.update_cursor.assert_called_once_with(scene_pos)

    tool_controller.update_cursor.reset_mock()
    controller.mouse_move_event(
        event(QEvent.Type.MouseMove, Qt.MouseButton.NoButton),
        base_mouse_move_event=mock.Mock(),
    )
    tool_controller.update_cursor.assert_called_once_with(scene_pos)

    single_shot = mock.Mock()
    controller.viewport_event(
        QEvent(QEvent.Type.Leave),
        single_shot=single_shot,
        base_viewport_event=mock.Mock(return_value=False),
    )
    controller.viewport_event(
        SimpleNamespace(type=lambda: QEvent.Type.Enter),
        single_shot=single_shot,
        base_viewport_event=mock.Mock(return_value=False),
    )
    assert mock.call(0, tool_controller.refresh_cursor) in single_shot.call_args_list


def test_line_shift_lock_draws_the_angle_guide(drawing):
    _window, canvas = drawing
    canvas.services.tool_mode_controller.set_tool("line")
    tool = canvas.services.tool_controller.active
    viewport = canvas.viewport()
    start = canvas.mapFromScene(QPointF(-60, -30))
    end = QPointF(canvas.mapFromScene(QPointF(0, -27)))
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    QApplication.sendEvent(
        viewport,
        QMouseEvent(
            QEvent.Type.MouseMove,
            end,
            QPointF(viewport.mapToGlobal(end)),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ShiftModifier,
        ),
    )
    QApplication.processEvents()
    assert tool.angle_guide is not None
    painter = mock.Mock()
    painter.worldTransform.return_value = canvas.viewportTransform()
    painter.font.return_value = canvas.font()
    draw_canvas_feedback_for(canvas, painter, canvas.sceneRect())
    assert painter.drawText.call_args.args[-1] == "0°"

    QTest.mouseRelease(
        viewport,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ShiftModifier,
        end.toPoint(),
    )
    QApplication.processEvents()
    assert tool.angle_guide is None


def test_select_hint_says_what_the_selection_offers(drawing):
    window, canvas = drawing
    status = window.services.status_service
    canvas.services.tool_mode_controller.set_tool("select")
    window.statusBar().clearMessage()
    assert status.active_tool_hint_text(window) == TOOL_HINTS["select"]

    shape = _selected_shape(canvas)
    assert status.active_tool_hint_text(window) == TOOL_HINTS["select_selection"]
    assert window.statusBar().currentMessage() == TOOL_HINTS["select_selection"]

    _point, arrow = populate(canvas, "arrow")
    shape.setSelected(False)
    arrow.setSelected(True)
    QApplication.processEvents()
    assert status.active_tool_hint_text(window) == TOOL_HINTS["select_rotation"]

    canvas.scene().clearSelection()
    QApplication.processEvents()
    assert status.active_tool_hint_text(window) == TOOL_HINTS["select"]


def test_selection_hints_name_the_real_snap_step_and_stay_compact():
    rotation = TOOL_HINTS["select_rotation"]
    assert f"Shift for {ROTATION_SNAP_STEP_DEGREES:g}° steps" in rotation
    assert "knob" not in TOOL_HINTS["select_selection"]
    # As compact as the Select hint, so they fit the status bar too.
    for key in ("select_selection", "select_rotation"):
        assert len(TOOL_HINTS[key]) < 62


def test_selection_hit_test_skips_outlines_away_from_the_pointer(drawing):
    _window, canvas = drawing
    add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
    canvas.services.selection.select_all()
    outlines = canvas.runtime_state.selection_state.outlines
    assert outlines

    with mock.patch.object(
        type(outlines[0]), "contains", side_effect=AssertionError("strokes the path")
    ):
        assert not canvas.services.selection.selection_hit_test(QPointF(9000, 9000))


def test_a_hit_outline_answers_without_reading_the_whole_selection(drawing):
    _window, canvas = drawing
    add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
    canvas.services.selection.select_all()

    with mock.patch(
        "chemvas.ui.selection.selection_controller.selection_snapshot_for",
        side_effect=AssertionError("reads every selected item"),
    ):
        assert canvas.services.selection.selection_hit_test(QPointF(0, 0))


def test_a_deleted_canvas_gets_no_late_cursor_refresh(app, monkeypatch):
    canvas = build_canvas_view()
    add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
    canvas.services.selection.select_all()
    controller = canvas.services.tool_controller
    QApplication.processEvents()
    refreshed = []
    monkeypatch.setattr(controller, "refresh_cursor", lambda: refreshed.append(1))

    controller.refresh_cursor_later()
    # Its scene drops the selected items while the view is torn down.
    sip.delete(canvas)
    QApplication.processEvents()

    assert refreshed == []


def test_a_hidden_canvas_keeps_its_cursor(drawing, monkeypatch):
    _window, canvas = drawing
    _rest_pointer(monkeypatch, canvas, QPointF(0, 0))
    canvas.hide()
    controller = canvas.services.tool_controller
    with mock.patch.object(controller, "update_cursor") as update_cursor:
        controller.refresh_cursor()
    update_cursor.assert_not_called()
