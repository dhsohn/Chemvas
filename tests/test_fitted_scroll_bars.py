"""A page that is shown whole has no scroll bars beside it."""

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest

from chemvas.ui.canvas.input_view_access import (
    fit_canvas_to_view_for,
    scroll_view_by_for,
    zoom_in_for,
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
