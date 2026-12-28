import os
import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QRect
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QGraphicsItem,
    QGraphicsRectItem,
    QLabel,
    QPushButton,
)

from chemvas.bootstrap.main_window import build_main_window
from chemvas.ui.export.figure_export_service import FigureExportService
from chemvas.ui.window.main_window_document_dialogs import prompt_export_options
from chemvas.ui.window.main_window_ports import active_canvas_for_window


@pytest.fixture
def drawing():
    app = QApplication.instance() or QApplication([])
    window = build_main_window()
    canvas = active_canvas_for_window(window)
    scene = canvas.render_context.scene
    items = []
    for x, color in ((0, "red"), (200, "blue")):
        item = QGraphicsRectItem(x, 0, 100, 50)
        item.setData(0, "shape")
        item.setBrush(QColor(color))
        item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        scene.addItem(item)
        items.append(item)
    yield window, canvas, items
    window.services.canvas_document_service.mark_clean(canvas)
    window.close()
    app.processEvents()


def test_preview_uses_export_scope_and_restores_scene(drawing, tmp_path):
    _, canvas, items = drawing
    service = FigureExportService(canvas.render_context)
    items[0].setSelected(True)
    before = [(item.isVisible(), item.isSelected()) for item in items]
    preview, plan = service.preview_figure_export(
        scope="selection", selection=[items[0]], sizing="col1", background="white"
    )
    assert preview.width() <= 720 and preview.height() <= 480
    assert [(item.isVisible(), item.isSelected()) for item in items] == before
    assert preview.pixelColor(preview.width() // 2, preview.height() // 2).red() > 240
    assert preview.pixelColor(preview.width() // 2, preview.height() // 2).blue() < 20
    path = tmp_path / "selection.png"
    exported = service.export_figure(
        str(path),
        fmt="png",
        scope="selection",
        selection=[items[0]],
        sizing="col1",
        background="white",
    )
    assert exported == plan
    assert not QImage(str(path)).isNull()
    transparent, _ = service.preview_figure_export(
        scope="selection", selection=[items[0]]
    )
    assert transparent.pixelColor(0, 0).alpha() == 0


def test_preview_size_matches_written_svg_and_raster(drawing, tmp_path):
    window, canvas, _ = drawing
    service = FigureExportService(canvas.render_context)

    def drive(dialog):
        fmt = dialog.findChild(QComboBox, "exportFormatCombo")
        size = dialog.findChild(QComboBox, "exportSizeCombo")
        dimensions = dialog.findChild(QLabel, "exportDimensions")
        size.setCurrentIndex(size.findData("col1"))
        svg = tmp_path / "figure.svg"
        service.export_figure(str(svg), sizing="col1")
        attrs = ET.parse(svg).getroot().attrib
        width = float(attrs["width"].removesuffix("mm"))
        height = float(attrs["height"].removesuffix("mm"))
        assert f"{width:.2f} × {height:.2f} mm" in dimensions.text()
        fmt.setCurrentIndex(fmt.findData("png"))
        png = tmp_path / "figure.png"
        service.export_figure(str(png), fmt="png", sizing="col1", dpi=300)
        image = QImage(str(png))
        assert f"{image.width()} × {image.height()} px" in dimensions.text()
        assert dialog.findChild(QLabel, "exportPreview").pixmap() is not None
        return QDialog.DialogCode.Rejected

    with patch.object(QDialog, "exec", drive):
        assert prompt_export_options(window) is None
    assert window.runtime_state.last_export_options is None


def test_visible_limits_and_empty_selection_prevent_invalid_export(drawing):
    window, _, _ = drawing

    def drive(dialog):
        assert dialog.findChild(QCheckBox, "exportMaxHeightCheck").isHidden() is False
        assert dialog.findChild(QCheckBox, "exportMinFontCheck").isHidden() is False
        export = next(
            b for b in dialog.findChildren(QPushButton) if b.text() == "Export"
        )
        assert export.isEnabled()
        scope = dialog.findChild(QComboBox, "exportScopeCombo")
        scope.setCurrentIndex(scope.findData("selection"))
        assert not export.isEnabled()
        assert "Select something" in dialog.findChild(QLabel, "exportPreview").text()
        assert dialog.findChild(QLabel, "exportDimensions").text() == ""
        scope.setCurrentIndex(scope.findData("sheet"))
        assert export.isEnabled()
        dialog.findChild(QDoubleSpinBox, "exportMaxHeightSpin").setValue(0.01)
        dialog.findChild(QCheckBox, "exportMaxHeightCheck").setChecked(True)
        assert not export.isEnabled()
        dialog.findChild(QCheckBox, "exportMaxHeightCheck").setChecked(False)
        assert export.isEnabled()
        return QDialog.DialogCode.Rejected

    with patch.object(QDialog, "exec", drive):
        prompt_export_options(window)


@pytest.mark.parametrize("change", ["scope", "format"])
def test_preview_round_trip_keeps_minimum_font_check(drawing, tmp_path, change):
    window, canvas, items = drawing
    canvas.services.canvas_atom_mutation_service.add_atom("N", 150, 25)
    items[0].setSelected(True)

    def drive(dialog):
        fmt = dialog.findChild(QComboBox, "exportFormatCombo")
        scope = dialog.findChild(QComboBox, "exportScopeCombo")
        check = dialog.findChild(QCheckBox, "exportMinFontCheck")
        font = dialog.findChild(QDoubleSpinBox, "exportMinFontSpin")
        fmt.setCurrentIndex(fmt.findData("png"))
        check.setChecked(True)
        font.setValue(72)
        if change == "scope":
            scope.setCurrentIndex(scope.findData("selection"))
        else:
            fmt.setCurrentIndex(fmt.findData("pdf"))
            fmt.setCurrentIndex(fmt.findData("tiff"))
        assert not check.isEnabled() and not check.isChecked()
        assert not font.isEnabled()
        scope.setCurrentIndex(scope.findData("sheet"))
        fmt.setCurrentIndex(fmt.findData("png"))
        return QDialog.DialogCode.Accepted

    path = tmp_path / "too-small.png"
    picker, messages = Mock(), Mock()
    picker.getSaveFileName.return_value = (str(path), "")
    with patch.object(QDialog, "exec", drive):
        window.services.document_action_service.export_figure(
            window, file_dialog=picker, message_box=messages
        )
    assert not path.exists()
    messages.warning.assert_called_once()
    assert "required minimum is 72 pt" in messages.warning.call_args.args[2]
    assert window.runtime_state.last_export_options.min_font_pt == 72
    assert items[0].isSelected()


def test_max_height_preview_shows_dialog_message_and_accessibility(drawing):
    window, _, _ = drawing

    def drive(dialog):
        preview = dialog.findChild(QLabel, "exportPreview")
        export = next(
            b for b in dialog.findChildren(QPushButton) if b.text() == "Export"
        )
        assert export.isEnabled()
        assert preview.accessibleDescription() == ""
        assert preview.accessibleName() == "Figure preview"

        dialog.findChild(QDoubleSpinBox, "exportMaxHeightSpin").setValue(10)
        dialog.findChild(QCheckBox, "exportMaxHeightCheck").setChecked(True)
        assert not export.isEnabled()
        message = preview.text()
        assert "Maximum height" in message
        assert "mm high" in message
        assert "--max-height-mm" not in message
        assert preview.accessibleName() == message
        assert preview.accessibleDescription() == message

        dialog.findChild(QCheckBox, "exportMaxHeightCheck").setChecked(False)
        assert export.isEnabled()
        assert preview.accessibleName() == "Figure preview"
        assert preview.accessibleDescription() == ""
        assert preview.pixmap() is not None
        return QDialog.DialogCode.Rejected

    with patch.object(QDialog, "exec", drive):
        prompt_export_options(window)


def test_blank_canvas_shows_empty_state():
    app = QApplication.instance() or QApplication([])
    window = build_main_window()

    def drive(dialog):
        assert (
            "Draw something first" in dialog.findChild(QLabel, "exportPreview").text()
        )
        export = next(
            b for b in dialog.findChildren(QPushButton) if b.text() == "Export"
        )
        assert not export.isEnabled()
        return QDialog.DialogCode.Rejected

    with patch.object(QDialog, "exec", drive):
        prompt_export_options(window)
    window.close()
    app.processEvents()


def test_background_pattern_is_preview_only(drawing, tmp_path):
    window, canvas, _ = drawing

    def drive(dialog):
        preview = dialog.findChild(QLabel, "exportPreview")
        background = dialog.findChild(QComboBox, "exportBackgroundCombo")
        patterned = preview.pixmap().toImage()
        assert patterned.pixelColor(0, 0).alpha() == 255
        assert patterned.pixelColor(0, 0) != patterned.pixelColor(
            round(12 * patterned.devicePixelRatio()), 0
        )
        background.setCurrentIndex(background.findData("white"))
        assert preview.pixmap().toImage().pixelColor(0, 0) == QColor("white")
        background.setCurrentIndex(background.findData("transparent"))
        assert preview.pixmap().toImage() == patterned
        return QDialog.DialogCode.Rejected

    with patch.object(QDialog, "exec", drive):
        prompt_export_options(window)
    path = tmp_path / "transparent.png"
    FigureExportService(canvas.render_context).export_figure(
        str(path), fmt="png", background="transparent"
    )
    assert QImage(str(path)).pixelColor(0, 0).alpha() == 0


def test_export_actions_stay_on_small_screen(drawing):
    window, _, _ = drawing
    window.setStyleSheet(window.styleSheet() + "QComboBox { font-size: 20px; }")

    def drive(dialog):
        dialog.show()
        QApplication.processEvents()
        assert dialog.width() <= 800
        assert dialog.height() <= 480
        for button in dialog.findChildren(QPushButton):
            assert button.isVisibleTo(dialog)
            assert dialog.rect().contains(
                button.mapTo(dialog, button.rect().bottomRight())
            )
        dialog.reject()
        return QDialog.DialogCode.Rejected

    with patch.object(window, "screen") as screen, patch.object(QDialog, "exec", drive):
        screen.return_value.availableGeometry.return_value = QRect(0, 0, 800, 480)
        prompt_export_options(window)
