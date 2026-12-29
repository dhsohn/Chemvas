"""A page that is shown whole has no scroll bars beside it."""

from unittest import mock

import pytest
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QNativeGestureEvent
from PyQt6.QtTest import QTest

from chemvas.ui.canvas.input_view_access import (
    fit_canvas_to_view_for,
    scroll_view_by_for,
    set_zoom_for,
    zoom_in_for,
    zoom_out_for,
)
from chemvas.ui.canvas.sheet_setup_access import set_sheet_setup_for
from chemvas.ui.molecule.structure_mutation_access import add_bond_between_points_for
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


def _bars(canvas):
    return (
        canvas.horizontalScrollBar().isVisible(),
        canvas.verticalScrollBar().isVisible(),
    )


def test_scroll_bars_show_only_when_the_fitted_page_leaves_something_out(drawing, app):
    window, canvas = drawing
    fit_canvas_to_view_for(canvas)
    app.processEvents()
    # The margin around the page alone is taller than the view.
    assert canvas.verticalScrollBar().maximum() > canvas.verticalScrollBar().minimum()
    assert _bars(canvas) == (False, False)
    assert canvas.viewport().size() == canvas.maximumViewportSize()

    window.resize(900, 520)
    app.processEvents()
    assert _bars(canvas) == (False, False)

    for _ in range(4):
        zoom_in_for(canvas)
    app.processEvents()
    assert _bars(canvas) == (True, True)

    fit_canvas_to_view_for(canvas)
    app.processEvents()
    assert _bars(canvas) == (False, False)
    zoom = canvas.transform().m11()
    add_bond_between_points_for(canvas, QPointF(2600, 0), QPointF(2620, 0))
    app.processEvents()
    assert canvas.horizontalScrollBar().isVisible()
    assert canvas.transform().m11() == zoom

    canvas.services.history_service.undo()
    app.processEvents()
    assert _bars(canvas) == (False, False)


def test_a_page_without_scroll_bars_stays_in_place(drawing, app):
    window, canvas = drawing
    fit_canvas_to_view_for(canvas)
    app.processEvents()

    def center():
        return canvas.mapToScene(canvas.viewport().rect().center())

    before = center()
    canvas.setFocus()
    for key in (Qt.Key.Key_Down, Qt.Key.Key_PageDown):
        QTest.keyClick(canvas.viewport(), key)
    assert center() == before
    scroll_view_by_for(canvas, 0, 200)
    assert center() == before

    add_bond_between_points_for(canvas, QPointF(2600, 0), QPointF(2620, 0))
    app.processEvents()
    canvas.centerOn(2600, 400)
    assert center() != before
    canvas.services.history_service.undo()
    app.processEvents()
    assert _bars(canvas) == (False, False)
    assert center() == before

    zoom_in_for(canvas)
    scrolled = center()
    scroll_view_by_for(canvas, 0, 20)
    assert center() != scrolled


def test_scroll_bars_stay_when_even_the_lowest_zoom_cuts_the_page(drawing, app):
    _window, canvas = drawing
    set_sheet_setup_for(canvas, "Custom", "landscape", (2000.0, 2000.0))
    fit_canvas_to_view_for(canvas)
    app.processEvents()
    assert _bars(canvas) == (True, True)


def test_zoom_out_at_minimum_keeps_fit_for_the_next_resize(drawing, app):
    window, canvas = drawing
    set_sheet_setup_for(canvas, "Custom", "landscape", (2000.0, 2000.0))
    assert fit_canvas_to_view_for(canvas) == 0.2
    state = canvas.runtime_state.input_view_state
    basis = state.sheet_fit_basis
    assert zoom_out_for(canvas) == 0.2
    window.resize(900, 520)
    app.processEvents()
    assert state.sheet_fit_basis != basis
    assert state.sheet_fit_limit is not None


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_zoom_keeps_the_fitted_view(drawing, app, value):
    _window, canvas = drawing
    fit_canvas_to_view_for(canvas)
    app.processEvents()
    state = canvas.runtime_state.input_view_state
    zoom = state.zoom
    limit = state.sheet_fit_limit
    transform = canvas.viewportTransform()

    assert set_zoom_for(canvas, value) == zoom
    event = mock.Mock(spec=QNativeGestureEvent)
    event.type.return_value = QEvent.Type.NativeGesture
    event.gestureType.return_value = Qt.NativeGestureType.ZoomNativeGesture
    event.value.return_value = value
    event.position.return_value = QPointF(170.5, 120.5)
    assert canvas.viewportEvent(event)
    event.accept.assert_called_once_with()

    assert state.zoom == zoom
    assert state.sheet_fit_limit == limit
    assert canvas.viewportTransform() == transform


def test_pinch_anchors_at_the_event_and_updates_only_its_tab(drawing, app):
    window, first = drawing
    second = window.services.canvas_document_service.new_canvas(window)
    app.processEvents()
    tabs = window.tab_references.canvas_tabs
    label = window.services.status_service.zoom_label
    second_zoom = second.transform().m11()
    tabs.setCurrentWidget(first)
    app.processEvents()
    assert label.text() == "180%"

    position = QPointF(170.5, 120.5)
    target = first.viewportTransform().inverted()[0].map(position)
    event = mock.Mock(spec=QNativeGestureEvent)
    event.type.return_value = QEvent.Type.NativeGesture
    event.gestureType.return_value = Qt.NativeGestureType.ZoomNativeGesture
    event.value.return_value = 0.25
    event.position.return_value = position
    assert first.viewportEvent(event)
    event.accept.assert_called_once_with()
    assert label.text() == "225%"
    offset = first.viewportTransform().map(target) - position
    assert abs(offset.x()) <= 1
    assert abs(offset.y()) <= 1

    event.value.return_value = -0.2
    event.position.return_value = first.viewport().mapTo(first, position)
    assert first.event(event)
    assert label.text() == "180%"
    tabs.setCurrentWidget(second)
    app.processEvents()
    assert second.transform().m11() == second_zoom
    assert label.text() == f"{round(second_zoom * 100)}%"
