import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QGraphicsView

from chemvas.bootstrap.main_window import build_main_window
from chemvas.ui.scene.scene_group_operations import group_selection_for
from chemvas.ui.selection.selection_lasso import LASSO_ITEM_KIND, SelectionLasso
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    history_service_for_window,
    set_zoom_percent_for_window,
)

ALT = Qt.KeyboardModifier.AltModifier


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


@pytest.fixture
def drawing(app):
    window = build_main_window()
    window.resize(1120, 700)
    window.show()
    canvas = active_canvas_for_window(window)
    set_zoom_percent_for_window(window, 100)
    window.ui_references.tool_action_for_key("select").trigger()
    canvas.setFocus()
    app.processEvents()
    yield window, canvas
    window.services.canvas_document_service.mark_clean(canvas)
    window.close()
    app.processEvents()


def _center(canvas) -> QPointF:
    # Build every figure around what the viewport shows, wherever the sheet is.
    return canvas.mapToScene(canvas.viewport().rect().center())


def _add_line(canvas, start: QPointF, end: QPointF):
    return canvas.services.scene_decoration_service.add_arrow(start, end, "line")


def _scene(canvas, x: float, y: float) -> QPointF:
    return _center(canvas) + QPointF(x, y)


def _triangle(canvas) -> list[QPointF]:
    # The bounding box spans [-100, 100] x [-60, 60]; only y >= 0.6 x is inside.
    return [
        _scene(canvas, -100, -60),
        _scene(canvas, -100, 60),
        _scene(canvas, 100, 60),
    ]


def _figure_eight(canvas) -> list[QPointF]:
    # A bow tie: two mirror-image lobes of 6000 px^2 meeting at the centre. They
    # wind in opposite directions, so their signed areas cancel exactly.
    return [
        _scene(canvas, -100, -60),
        _scene(canvas, -100, 60),
        _scene(canvas, 100, -60),
        _scene(canvas, 100, 60),
    ]


def _inside_and_corner_lines(canvas):
    inside = _add_line(canvas, _scene(canvas, -80, 40), _scene(canvas, -50, 40))
    # Within the triangle's bounding box but outside the triangle itself.
    corner = _add_line(canvas, _scene(canvas, 50, -40), _scene(canvas, 80, -40))
    return inside, corner


def _lasso_items(canvas) -> list:
    return [item for item in canvas.scene().items() if item.data(0) == LASSO_ITEM_KIND]


def _press_and_trace(canvas, scene_points, modifiers=ALT, steps=8):
    viewport = canvas.viewport()
    points = [canvas.mapFromScene(point) for point in scene_points]
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, modifiers, points[0])
    trail = []
    for start, end in zip(points, [*points[1:], points[0]], strict=True):
        trail.extend(start + (end - start) * (step / steps) for step in range(1, steps))
        trail.append(end)
    for pos in trail[:-1]:
        QTest.mouseMove(viewport, pos, 5)
    QApplication.processEvents()
    return trail[-1]


def _release(canvas, pos, modifiers=ALT):
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, modifiers, pos)
    QApplication.processEvents()


def _lasso(canvas, scene_points, modifiers=ALT):
    end = _press_and_trace(canvas, scene_points, modifiers)
    _release(canvas, end, modifiers)


def test_lasso_draws_a_visible_polygon_and_removes_it_on_release(drawing):
    _, canvas = drawing
    inside, _ = _inside_and_corner_lines(canvas)
    end = _press_and_trace(canvas, _triangle(canvas))
    previews = _lasso_items(canvas)
    assert len(previews) == 1
    preview = previews[0]
    assert preview.isVisible()
    assert preview.pen().style() == Qt.PenStyle.DashLine
    assert preview.brush().color().alpha() > 0
    assert preview.path().elementCount() >= 3
    assert preview.path().contains(inside.sceneBoundingRect().center())
    # Feedback alone selects nothing; membership is decided on release.
    assert not inside.isSelected()
    _release(canvas, end)
    assert preview.scene() is None
    assert not _lasso_items(canvas)


def test_lasso_selects_items_inside_the_polygon_not_its_bounding_box(drawing):
    window, canvas = drawing
    inside, corner = _inside_and_corner_lines(canvas)
    history = history_service_for_window(window)
    count = len(history.state.history)
    _lasso(canvas, _triangle(canvas))
    assert inside.isSelected()
    assert not corner.isSelected()
    assert len(history.state.history) == count


@pytest.mark.parametrize(
    ("extra", "keeps_previous"),
    [
        (Qt.KeyboardModifier.NoModifier, False),
        (Qt.KeyboardModifier.ShiftModifier, True),
        (Qt.KeyboardModifier.ControlModifier, True),
    ],
)
def test_lasso_replaces_or_adds_to_the_selection(drawing, extra, keeps_previous):
    _, canvas = drawing
    inside, corner = _inside_and_corner_lines(canvas)
    corner.setSelected(True)
    _lasso(canvas, _triangle(canvas), ALT | extra)
    assert inside.isSelected()
    assert corner.isSelected() is keeps_previous


@pytest.mark.parametrize(
    ("extra", "keeps_previous"),
    [
        (Qt.KeyboardModifier.NoModifier, False),
        (Qt.KeyboardModifier.ShiftModifier, True),
    ],
)
def test_alt_click_on_empty_canvas_behaves_like_an_empty_click(
    drawing, extra, keeps_previous
):
    _, canvas = drawing
    _, corner = _inside_and_corner_lines(canvas)
    corner.setSelected(True)
    pos = canvas.mapFromScene(_scene(canvas, -100, -60))
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, ALT | extra, pos)
    assert len(_lasso_items(canvas)) == 1
    _release(canvas, pos, ALT | extra)
    assert corner.isSelected() is keeps_previous
    assert not _lasso_items(canvas)


def test_tool_switch_cancels_the_lasso_without_changing_selection(drawing):
    window, canvas = drawing
    inside, corner = _inside_and_corner_lines(canvas)
    corner.setSelected(True)
    end = _press_and_trace(canvas, _triangle(canvas))
    (preview,) = _lasso_items(canvas)
    window.ui_references.tool_action_for_key("line").trigger()
    assert preview.scene() is None
    assert corner.isSelected()
    assert not inside.isSelected()
    # End the synthetic pointer sequence back on the select tool.
    window.ui_references.tool_action_for_key("select").trigger()
    _release(canvas, end)
    assert corner.isSelected()
    assert not inside.isSelected()
    assert not _lasso_items(canvas)


def test_lasso_touching_one_group_member_selects_the_whole_group(drawing):
    _, canvas = drawing
    inside, corner = _inside_and_corner_lines(canvas)
    inside.setSelected(True)
    corner.setSelected(True)
    assert group_selection_for(canvas)
    canvas.scene().clearSelection()
    _lasso(canvas, _triangle(canvas))
    assert inside.isSelected()
    assert corner.isSelected()


@pytest.mark.parametrize(
    "extra",
    [
        Qt.KeyboardModifier.NoModifier,
        Qt.KeyboardModifier.ShiftModifier,
        Qt.KeyboardModifier.ControlModifier,
    ],
)
def test_lasso_copies_a_whole_group_of_notes_and_respects_additive_selection(
    drawing, extra
):
    _, canvas = drawing
    create = canvas.services.note_controller.create_text_note
    first = create(_scene(canvas, -80, 10), "First")
    second = create(_scene(canvas, 80, -60), "Second")
    selection = canvas.services.selection
    selection.select_all()
    assert group_selection_for(canvas)
    selection.clear()
    other = _add_line(canvas, _scene(canvas, -30, -110), _scene(canvas, 30, -110))
    other.setSelected(True)

    _lasso(canvas, _triangle(canvas), ALT | extra)

    assert set(canvas.runtime_state.selection_state.selected_notes) == {first, second}
    assert other.isSelected() == bool(extra)
    payload = (
        canvas.services.scene_clipboard_controller.selection_payload_for_clipboard()
    )
    assert {i["text"] for i in payload["scene_items"] if i["kind"] == "note"} == {
        "First",
        "Second",
    }
    assert len(payload["groups"][0]["items"]) == 2
    _lasso(canvas, [_scene(canvas, x, y) for x, y in [(0, 90), (30, 90), (30, 120)]])
    assert not canvas.scene().selectedItems()
    assert not canvas.runtime_state.selection_state.selected_notes


def test_plain_drag_on_empty_canvas_keeps_the_marquee(drawing):
    _, canvas = drawing
    inside, corner = _inside_and_corner_lines(canvas)
    assert canvas.dragMode() == QGraphicsView.DragMode.RubberBandDrag
    viewport = canvas.viewport()
    start = canvas.mapFromScene(_scene(canvas, -100, 20))
    end = canvas.mapFromScene(_scene(canvas, -30, 60))
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    assert not _lasso_items(canvas)
    QTest.mouseMove(viewport, end, 20)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    QApplication.processEvents()
    assert not _lasso_items(canvas)
    assert inside.isSelected()
    assert not corner.isSelected()


def test_alt_press_on_an_item_keeps_normal_selection(drawing):
    _, canvas = drawing
    inside, corner = _inside_and_corner_lines(canvas)
    pos = canvas.mapFromScene(_scene(canvas, -65, 40))
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, ALT, pos)
    assert not _lasso_items(canvas)
    _release(canvas, pos)
    assert inside.isSelected()
    assert not corner.isSelected()


def test_lasso_samples_spacing_and_rejects_degenerate_trails(drawing):
    _, canvas = drawing
    origin = _center(canvas)
    lasso = SelectionLasso(canvas, origin, additive=False, color=QColor("#1f5eff"))
    preview = lasso.preview_item
    assert preview is not None
    assert preview.scene() is canvas.scene()
    assert not lasso.extend(origin + QPointF(0.1, 0))
    assert lasso.extend(origin + QPointF(0.1, 0), force=True)
    assert not lasso.extend(origin + QPointF(0.1, 0), force=True)
    assert lasso.extend(origin + QPointF(10, 0))
    # A straight stroke encloses nothing, however many samples it has.
    assert lasso.path().isEmpty()
    assert lasso.extend(origin + QPointF(10, 10))
    path = lasso.path()
    assert not path.isEmpty()
    assert path.contains(origin + QPointF(8, 2))
    lasso.dispose()
    assert preview.scene() is None
    assert lasso.preview_item is None
    lasso.dispose()


def test_figure_eight_trail_fills_both_lobes_despite_cancelling_signed_area(drawing):
    _, canvas = drawing
    points = _figure_eight(canvas)
    twice_signed_area = sum(
        start.x() * end.y() - end.x() * start.y()
        for start, end in zip(points, [*points[1:], points[0]], strict=True)
    )
    assert twice_signed_area == pytest.approx(0.0, abs=1e-6)
    lasso = SelectionLasso(canvas, points[0], additive=False, color=QColor("#1f5eff"))
    for point in points[1:]:
        assert lasso.extend(point)
    path = lasso.path()
    assert not path.isEmpty()
    assert path.fillRule() == Qt.FillRule.OddEvenFill
    assert path.contains(_scene(canvas, -80, 0))
    assert path.contains(_scene(canvas, 80, 0))
    assert not path.contains(_scene(canvas, 0, -50))
    preview = lasso.preview_item
    assert preview is not None
    assert preview.path().fillRule() == Qt.FillRule.OddEvenFill
    lasso.dispose()


@pytest.mark.parametrize(
    ("extra", "keeps_previous"),
    [
        (Qt.KeyboardModifier.NoModifier, False),
        (Qt.KeyboardModifier.ShiftModifier, True),
    ],
)
def test_figure_eight_lasso_selects_items_in_both_lobes(drawing, extra, keeps_previous):
    _, canvas = drawing
    left = _add_line(canvas, _scene(canvas, -80, -10), _scene(canvas, -60, -10))
    right = _add_line(canvas, _scene(canvas, 60, -10), _scene(canvas, 80, -10))
    # Between the lobes' outer corners, but above the crossing: in neither lobe.
    outside = _add_line(canvas, _scene(canvas, -20, -50), _scene(canvas, 20, -50))
    outside.setSelected(True)
    _lasso(canvas, _figure_eight(canvas), ALT | extra)
    assert left.isSelected()
    assert right.isSelected()
    assert outside.isSelected() is keeps_previous
    assert not _lasso_items(canvas)


@pytest.mark.parametrize("lasso", [True, False])
def test_undo_stops_selection_drag_before_late_release(drawing, lasso):
    window, canvas = drawing
    inside, _ = _inside_and_corner_lines(canvas)
    history = history_service_for_window(window)
    if lasso:
        end = _press_and_trace(canvas, _triangle(canvas))
        assert _lasso_items(canvas)
    else:
        start = canvas.mapFromScene(_scene(canvas, -100, -60))
        end = canvas.mapFromScene(_scene(canvas, -30, -20))
        QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(canvas.viewport(), end, 20)
        assert not canvas.rubberBandRect().isEmpty()
    window.ui_references.undo_action.trigger()
    stopped = not _lasso_items(canvas) and canvas.rubberBandRect().isEmpty()
    selected = inside.isSelected()
    if lasso:
        _release(canvas, end)
    else:
        end = canvas.mapFromScene(_scene(canvas, -30, 60))
        QTest.mouseMove(canvas.viewport(), end, 20)
        _release(canvas, end, Qt.KeyboardModifier.NoModifier)
    assert stopped and inside.isSelected() == selected
    assert history.can_redo()
    history.redo()
    assert canvas.dragMode() == QGraphicsView.DragMode.RubberBandDrag


@pytest.mark.parametrize(
    ("tool", "move_first"),
    [("select", False), ("perspective", False), ("perspective", True)],
)
def test_undo_disarms_marquee_before_late_move(drawing, tool, move_first):
    window, canvas = drawing
    inside, _ = _inside_and_corner_lines(canvas)
    canvas.services.tool_mode_controller.set_tool(tool)
    viewport = canvas.viewport()
    start = canvas.mapFromScene(_scene(canvas, -100, -60))
    end = canvas.mapFromScene(_scene(canvas, -30, 60))
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    if move_first:
        QTest.mouseMove(viewport, canvas.mapFromScene(_scene(canvas, -30, -20)), 20)
    assert canvas.rubberBandRect().isEmpty() is not move_first
    window.ui_references.undo_action.trigger()
    selected = inside.isSelected()
    QTest.mouseMove(viewport, end, 20)
    stopped = canvas.rubberBandRect().isEmpty()
    _release(canvas, end, Qt.KeyboardModifier.NoModifier)
    assert stopped and inside.isSelected() == selected
    assert history_service_for_window(window).can_redo()
    assert canvas.dragMode() == QGraphicsView.DragMode.RubberBandDrag
