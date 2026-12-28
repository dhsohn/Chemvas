"""Read-only figure preview using the same scope and geometry as export."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from chemvas.features.export import export_error_message, svg_viewport_size_points
from chemvas.shell.palette import PALETTE
from chemvas.ui.dialogs.dialog_layout import secondary_label
from chemvas.ui.export.export_guard_service import validate_export_budget
from chemvas.ui.export.export_scope import collect_export_items, content_bounds
from chemvas.ui.export.export_vector import pdf_page_size
from chemvas.ui.export.figure_export_service import FigureExportService
from chemvas.ui.export.reviewed_cdxml_snapshot import canvas_figure_scene

if TYPE_CHECKING:
    from chemvas.ui.canvas.canvas_view import CanvasView


def _show_transparency(pixmap: QPixmap) -> None:
    """Paint behind the preview only, leaving the export image untouched."""
    tile = QPixmap(20, 20)
    tile.fill(QColor(PALETTE["surface_canvas"]))
    with QPainter(tile) as painter:
        shade = QColor(PALETTE["surface_desk"])
        painter.fillRect(0, 0, 10, 10, shade)
        painter.fillRect(10, 10, 10, 10, shade)
    with QPainter(pixmap) as painter:
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_DestinationOver
        )
        painter.drawTiledPixmap(painter.viewport(), tile)


class FigureExportPreview(QWidget):
    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 0, 0, 0)
        layout.addWidget(QLabel("Figure preview"))
        self.image = QLabel()
        self.image.setObjectName("exportPreview")
        self.image.setAccessibleName("Figure preview")
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setFixedSize(380, 280)
        self.image.setWordWrap(True)
        self.image.setStyleSheet(
            f"background: {PALETTE['surface_canvas']}; color: {PALETTE['text']}; "
            f"border: 1px solid {PALETTE['border_strong']}; border-radius: 8px;"
        )
        layout.addWidget(self.image)
        self.dimensions = secondary_label()
        self.dimensions.setObjectName("exportDimensions")
        layout.addWidget(self.dimensions)
        self.note = secondary_label()
        layout.addWidget(self.note)
        layout.addStretch(1)

    def fit_space(self, width: int, height: int) -> None:
        width = max(200, min(self.image.width(), width))
        self.image.setFixedSize(width, max(140, min(self.image.height(), height)))
        self.dimensions.setFixedWidth(width)
        self.note.setFixedWidth(width)

    def update_options(
        self,
        canvas: CanvasView | None,
        *,
        fmt: str,
        sizing: str,
        scope: str,
        background: str,
        dpi: int,
        target_width_mm: float | None,
        max_height_mm: float | None,
        min_font_check: bool,
    ) -> bool:
        self.image.clear()
        self.image.setAccessibleName("Figure preview")
        self.image.setAccessibleDescription("")
        self.dimensions.clear()
        self.note.setText("Adjust the options to preview and export.")
        if canvas is None:
            self._show_message("Open a drawing to preview and export.")
            return False
        try:
            with canvas_figure_scene(canvas, fmt=fmt, scope=scope) as (
                context,
                selection,
            ):
                if content_bounds(collect_export_items(context.scene)) is None:
                    self.note.clear()
                    self._show_message("Draw something first, then export it.")
                    return False
                image, plan = FigureExportService(context).preview_figure_export(
                    scope=scope,
                    selection=selection,
                    sizing=sizing,
                    target_width_mm=target_width_mm,
                    background=background,
                )
            pixels_w, pixels_h = validate_export_budget(
                plan,
                output_format=fmt,
                dpi=dpi,
                max_height_mm=max_height_mm,
            )
            width_pt, height_pt = plan.out_w_pt, plan.out_h_pt
            if fmt == "svg":
                width_pt, height_pt = svg_viewport_size_points(plan)
            elif fmt == "pdf":
                size = pdf_page_size(plan).sizePoints()
                width_pt, height_pt = size.width(), size.height()
            elif pixels_w is not None and pixels_h is not None:
                width_pt, height_pt = pixels_w * 72 / dpi, pixels_h * 72 / dpi
            self.dimensions.setText(
                f"Output: {width_pt * 25.4 / 72:.2f} × {height_pt * 25.4 / 72:.2f} mm"
                + (f" · {pixels_w} × {pixels_h} px" if pixels_w is not None else "")
                + f"\nBackground: {background}"
            )
            ratio = self.devicePixelRatioF()
            pixmap = QPixmap.fromImage(image).scaled(
                round((self.image.width() - 20) * ratio),
                round((self.image.height() - 20) * ratio),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            pixmap.setDevicePixelRatio(ratio)
            if background == "transparent":
                _show_transparency(pixmap)
            self.image.setPixmap(pixmap)
            self.note.setText(
                "Minimum font size checked on export." if min_font_check else ""
            )
            return True
        except ValueError as error:
            self._show_message(export_error_message(error))
            return False

    def _show_message(self, message: str) -> None:
        self.image.setText(message)
        self.image.setAccessibleName(message)
        self.image.setAccessibleDescription(message)
