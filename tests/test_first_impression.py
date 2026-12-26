"""What a new window and a newly opened document show before any editing."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QComboBox,
    QDialog,
    QFrame,
    QMessageBox,
    QPushButton,
    QToolButton,
)

from chemvas.bootstrap.main_window import build_main_window
from chemvas.shell.palette import PALETTE
from chemvas.ui.canvas.graphics_items import AtomLabelItem
from chemvas.ui.canvas.sheet_setup_access import set_sheet_setup_for, sheet_rect_for
from chemvas.ui.molecule.atom_label_access import add_or_update_atom_label
from chemvas.ui.selection.selection_style_access import (
    selection_indicator_rect_for_atom_for,
)
from chemvas.ui.window.main_window_document_dialogs import prompt_export_options
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    current_zoom_percent_for_window,
    fit_canvas_to_view_for_window,
    history_service_for_window,
    set_sheet_setup_for_window,
    set_zoom_percent_for_window,
)
from tests.gui_workflow_support import app as app


@pytest.fixture
def window(app):
    window = build_main_window()
    window.resize(1100, 760)
    window.show()
    app.processEvents()
    yield window
    window.services.canvas_document_service.mark_clean(active_canvas_for_window(window))
    window.close()
    app.processEvents()


def _sheet_is_in_view(canvas) -> bool:
    shown = canvas.mapToScene(canvas.viewport().rect()).boundingRect()
    return shown.contains(sheet_rect_for(canvas))


@pytest.mark.parametrize("size", [(1100, 760), (860, 560), (1900, 1300)])
def test_a_new_window_shows_the_whole_page_at_no_more_than_full_size(app, size):
    window = build_main_window()
    window.resize(*size)
    window.show()
    app.processEvents()
    try:
        assert _sheet_is_in_view(active_canvas_for_window(window))
        assert current_zoom_percent_for_window(window) <= 100
        label = window.services.status_service.status_context_texts()["zoom"]
        assert label == f"{current_zoom_percent_for_window(window)}%"
    finally:
        window.close()


def test_the_page_follows_the_window_until_the_user_picks_a_zoom(app, window):
    canvas = active_canvas_for_window(window)
    before = current_zoom_percent_for_window(window)
    window.resize(860, 560)
    app.processEvents()
    assert current_zoom_percent_for_window(window) < before
    assert _sheet_is_in_view(canvas)

    set_zoom_percent_for_window(window, 150)
    window.resize(1100, 760)
    app.processEvents()
    assert current_zoom_percent_for_window(window) == 150

    fit_canvas_to_view_for_window(window)
    window.resize(1900, 1300)
    app.processEvents()
    # An explicit Fit may enlarge the page, unlike the first view.
    assert current_zoom_percent_for_window(window) > 100
    assert _sheet_is_in_view(canvas)


def test_a_fitted_page_stays_whole_when_its_setup_changes(app, window):
    canvas = active_canvas_for_window(window)
    set_sheet_setup_for_window(window, "A4", "portrait")
    assert _sheet_is_in_view(canvas)
    portrait = current_zoom_percent_for_window(window)
    history_service_for_window(window).undo()
    assert current_zoom_percent_for_window(window) > portrait
    assert _sheet_is_in_view(canvas)

    set_zoom_percent_for_window(window, 150)
    history_service_for_window(window).redo()
    assert current_zoom_percent_for_window(window) == 150


def test_drawing_does_not_move_a_fitted_page(app, window):
    canvas = active_canvas_for_window(window)
    before = canvas.transform(), canvas.mapToScene(0, 0)
    canvas.services.canvas_atom_mutation_service.add_atom("N", 380.0, 280.0)
    app.processEvents()
    assert (canvas.transform(), canvas.mapToScene(0, 0)) == before


def test_an_opened_document_is_fitted_to_its_own_page(app, window):
    canvas = active_canvas_for_window(window)
    set_sheet_setup_for(canvas, "A4", "portrait")
    state = canvas.services.canvas_document_session_service.snapshot_state()
    set_sheet_setup_for(canvas, "A4", "landscape")
    set_zoom_percent_for_window(window, 300)

    window.services.canvas_document_service.replace_canvas_with_state(
        window, canvas, state=state, file_path=None, display_name="Portrait"
    )

    assert sheet_rect_for(canvas).height() > sheet_rect_for(canvas).width()
    assert _sheet_is_in_view(canvas)
    assert current_zoom_percent_for_window(window) <= 100


def _page_ink(canvas) -> int:
    """Count the pixels in the middle of the shown page that are not white."""
    image = canvas.viewport().grab().toImage()
    center = image.rect().center()
    return sum(
        image.pixelColor(center.x() + dx, center.y() + dy) != QColor("#ffffff")
        for dx in range(-200, 200, 2)
        for dy in range(-60, 60, 2)
    )


def test_an_empty_page_says_how_to_begin_until_something_is_drawn(app, window):
    canvas = active_canvas_for_window(window)
    assert _page_ink(canvas) > 0
    atoms = canvas.services.canvas_atom_mutation_service
    atoms.add_atom("N", 350.0, 250.0)
    assert _page_ink(canvas) == 0


def test_the_hint_is_not_part_of_the_drawing(app, window):
    canvas = active_canvas_for_window(window)
    assert _page_ink(canvas) > 0
    image = QImage(400, 280, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    canvas.scene().render(painter, QRectF(image.rect()), sheet_rect_for(canvas))
    painter.end()
    blank = QImage(image)
    blank.fill(Qt.GlobalColor.white)
    assert image == blank
    assert not canvas.scene().items()


def test_enter_accepts_the_export_dialog_when_cancel_is_laid_out_first(
    app, window, monkeypatch
):
    canvas = active_canvas_for_window(window)
    canvas.services.canvas_atom_mutation_service.add_atom("N", 0.0, 0.0)
    # The macOS button order, which puts Cancel before the accept button.
    window.setStyleSheet(window.styleSheet() + "QDialogButtonBox { button-layout: 1; }")
    seen = {}

    def press_enter(dialog):
        dialog.show()
        app.processEvents()
        buttons = dialog.findChildren(QPushButton)
        seen["default"] = [button.text() for button in buttons if button.isDefault()]
        export = next(button for button in buttons if button.text() == "Export")
        edge = export.grab().toImage()
        seen["color"] = edge.pixelColor(edge.width() // 2, 4).name()
        QTest.keyClick(dialog.findChild(QComboBox), Qt.Key.Key_Return)
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", press_enter)
    assert prompt_export_options(window) is not None
    assert seen["default"] == ["Export"]
    assert seen["color"] == PALETTE["accent_hover"]


@pytest.mark.parametrize("label", ["OH", "NH2", "Cl", "CO2Me"])
def test_the_selection_outline_holds_the_whole_label(window, label):
    canvas = active_canvas_for_window(window)
    atom_id = canvas.services.canvas_atom_mutation_service.add_atom("C", 0.0, 0.0)
    add_or_update_atom_label(canvas, atom_id, label, record=False)
    item = canvas.runtime_state.atom_graphics_state.atom_items[atom_id]
    assert isinstance(item, AtomLabelItem)
    outline = selection_indicator_rect_for_atom_for(canvas, atom_id)
    assert outline.contains(item.painted_scene_rect())
    assert outline.contains(QPointF(0.0, 0.0))
    # Hugging the text, not the wider click target around it.
    assert outline.width() < item.sceneBoundingRect().width()


@pytest.mark.parametrize("boxed", [False, True])
def test_a_selected_note_is_outlined_where_it_is_drawn(window, boxed):
    canvas = active_canvas_for_window(window)
    if boxed:
        canvas.services.style_controller.set_note_appearance({"note_box_enabled": True})
    note = canvas.services.note_controller.create_text_note(
        QPointF(0.0, 0.0), "aspirin"
    )
    canvas.services.selection.select_note(note, additive=False)
    outline = note.data(21)
    assert outline.isVisible()
    box = note.data(20)
    assert (box is not None and box.isVisible()) is boxed
    drawn = box.rect() if boxed else note.boundingRect()
    assert outline.rect() == drawn


@pytest.mark.parametrize("tool", ["line", "shape", "orbital", "bond", "mark"])
def test_every_choice_of_kind_sits_in_a_frame(app, window, tool):
    window.ui_references.tool_action_for_key(tool).trigger()
    app.processEvents()
    choices = [
        button
        for button in window.findChildren(QToolButton)
        if button.isVisible() and button.group() is not None
    ]
    framed = [
        button
        for button in choices
        if isinstance(button.parentWidget(), QFrame)
        and button.parentWidget().objectName() == "segmentedControl"
    ]
    assert framed
    assert choices == framed


@pytest.mark.parametrize("name", ["black", "white", "yellow"])
def test_the_picked_color_is_marked_inside_its_swatch(app, window, name):
    window.ui_references.tool_action_for_key("color").trigger()
    app.processEvents()
    swatch = window.findChild(QToolButton, f"color_swatch_{name}")
    before = swatch.grab().toImage()
    swatch.click()
    app.processEvents()
    assert swatch.isChecked()
    after = swatch.grab().toImage()
    assert after != before
    ring = after.pixelColor(after.width() // 2, round(3 * after.devicePixelRatio()))
    assert ring.lightness() > 240


def test_the_text_page_shows_the_size_a_new_note_will_use(app, window):
    window.ui_references.tool_action_for_key("note").trigger()
    app.processEvents()
    size = window.findChild(QToolButton, "textSizeButton")
    style = active_canvas_for_window(window).runtime_state.text_style_state
    assert size.text() == f"{style.text_font_size:g} pt"
    assert not size.isEnabled()


def test_number_fields_are_as_tall_as_the_lists_beside_them(app, window):
    heights = {}

    def measure():
        dialog = app.activeModalWidget()
        for kind in (QComboBox, QAbstractSpinBox):
            heights[kind] = {field.height() for field in dialog.findChildren(kind)}
        dialog.reject()

    QTimer.singleShot(50, measure)
    prompt_export_options(window)
    assert heights[QComboBox] == heights[QAbstractSpinBox]
    assert len(heights[QComboBox]) == 1


@pytest.mark.parametrize(
    "icon, color",
    [
        (QMessageBox.Icon.Information, "#d6ece7"),
        (QMessageBox.Icon.Question, "#d6ece7"),
        (QMessageBox.Icon.Warning, "#fbe9c6"),
        (QMessageBox.Icon.Critical, "#f8dcd8"),
    ],
)
def test_messages_use_the_icons_of_the_app(app, window, icon, color):
    box = QMessageBox(icon, "Title", "Text", parent=window)
    image = box.iconPixmap().toImage()
    # Inside every shape and beside its sign.
    inside = image.pixelColor(image.width() * 23 // 64, image.height() * 43 // 64)
    assert inside.name() == color
    box.deleteLater()
