"""A bounded, on-demand preview of one page of a multipage CDXML file.

The page bytes are parsed in memory and drawn by the same scene builder the
document uses, but into a detached scene: no canvas, document, history or file
is touched. Only the page being shown is ever rendered, and every limit below
turns an unsupported, oversized or blank page into a short message instead of
work.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QFrame, QLabel

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_render_preprocessing import native_annotation_render_state
from chemvas.ui.canvas.document_scene import detached_document_scene

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QGraphicsScene, QWidget

PREVIEW_EDGE_PX = 320
# Pages above this are not even parsed; the dialog stays responsive and the
# page can still be chosen from the list.
MAX_PREVIEW_PAGE_BYTES = 512 * 1024
_MAX_SCALE = 2.0
_MARGIN_FRACTION = 0.04

UNSUPPORTED_MESSAGE = "This page cannot be previewed."
OVERSIZE_MESSAGE = "This page is too large to preview."
BLANK_MESSAGE = "This page is blank."
NO_PAGE_MESSAGE = "Select a page to preview it."

# Parsing and drawing report bad documents with these; anything else is a bug
# and is left to surface.
_PREVIEW_ERRORS = (ValueError, RuntimeError, KeyError, TypeError, ArithmeticError)


@dataclass(frozen=True)
class PagePreview:
    """One rendered page, or ``None`` with the reason there is no picture."""

    image: QImage | None
    message: str = ""


def render_page_preview(page: bytes, *, pixel_ratio: float = 1.0) -> PagePreview:
    """Draw one single-page CDXML document into a white square at up to twice logical resolution."""
    if len(page) > MAX_PREVIEW_PAGE_BYTES:
        return PagePreview(None, OVERSIZE_MESSAGE)
    try:
        document = parse_cdxml_document(
            page, allow_decorative_omissions=True, preprocess_for_render=True
        )
        state = native_annotation_render_state(document.state)
        with detached_document_scene(state) as context:
            return _paint_scene(context.scene, min(2.0, max(1.0, pixel_ratio)))
    except _PREVIEW_ERRORS:
        return PagePreview(None, UNSUPPORTED_MESSAGE)


def _finite_extent(bounds: QRectF) -> bool:
    values = (bounds.x(), bounds.y(), bounds.width(), bounds.height())
    return all(math.isfinite(value) for value in values) and (
        bounds.width() > 0.0 or bounds.height() > 0.0
    )


def _paint_scene(scene: QGraphicsScene, ratio: float) -> PagePreview:
    edge = PREVIEW_EDGE_PX
    bounds = scene.itemsBoundingRect()
    if not _finite_extent(bounds):
        return PagePreview(None, BLANK_MESSAGE)
    margin = max(bounds.width(), bounds.height()) * _MARGIN_FRACTION + 1.0
    source = bounds.adjusted(-margin, -margin, margin, margin)
    scale = min(edge / source.width(), edge / source.height(), _MAX_SCALE)
    width = source.width() * scale
    height = source.height() * scale
    target = QRectF((edge - width) / 2.0, (edge - height) / 2.0, width, height)

    size = round(edge * ratio)
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        scene.render(painter, target, source)
    finally:
        painter.end()
    return PagePreview(image)


class CdxmlPagePreview(QLabel):
    """Shows the preview of the page last passed to ``show_page``."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("cdxmlPagePreview")
        self.setAccessibleName("Page preview")
        self.setFixedSize(PREVIEW_EDGE_PX, PREVIEW_EDGE_PX)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.image: QImage | None = None
        self.message = ""
        self.show_page(None)

    def show_page(self, page: bytes | None) -> None:
        """Replace the whole preview with ``page``, or with a prompt for ``None``."""
        result = (
            PagePreview(None, NO_PAGE_MESSAGE)
            if page is None
            else render_page_preview(page, pixel_ratio=self.devicePixelRatioF())
        )
        self.image = result.image
        self.message = result.message
        self.clear()
        if result.image is None:
            self.setText(result.message)
        else:
            self.setPixmap(QPixmap.fromImage(result.image))


__all__ = [
    "BLANK_MESSAGE",
    "MAX_PREVIEW_PAGE_BYTES",
    "NO_PAGE_MESSAGE",
    "OVERSIZE_MESSAGE",
    "PREVIEW_EDGE_PX",
    "UNSUPPORTED_MESSAGE",
    "CdxmlPagePreview",
    "PagePreview",
    "render_page_preview",
]
