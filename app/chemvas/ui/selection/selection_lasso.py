"""Freehand lasso feedback for the select tool.

The lasso only records the pointer trail and draws it as a closed polygon. It
never decides membership itself: the selection owner resolves the finished
polygon through the same scene selection area that the marquee uses.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainterPath, QPolygonF, QRegion

from chemvas.ui.canvas.graphics_items import NoSelectPathItem
from chemvas.ui.selection.selection_outline_items import selection_outline_pen
from chemvas.ui.tools.tool_overlay_logic import clear_temporary_tool_overlay

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QGraphicsView

LASSO_ITEM_KIND = "selection_lasso"
# Successive samples closer than this on screen add nothing visible but would
# grow the polygon on every pointer frame of a slow drag.
LASSO_POINT_SPACING_SCREEN_PX = 2.0
_LASSO_FILL_ALPHA = 32
# Above every selection outline layer, so the trail stays visible over them.
_LASSO_Z_VALUE = 30


class SelectionLasso:
    """One freehand lasso gesture and its transient scene preview."""

    def __init__(
        self,
        canvas: QGraphicsView,
        start: QPointF,
        *,
        additive: bool,
        color: QColor,
    ) -> None:
        self._canvas = canvas
        self.additive = additive
        self._points: list[QPointF] = [QPointF(start)]
        preview = NoSelectPathItem(QPainterPath())
        preview.setData(0, LASSO_ITEM_KIND)
        preview.setZValue(_LASSO_Z_VALUE)
        pen = selection_outline_pen(color)
        pen.setStyle(Qt.PenStyle.DashLine)
        preview.setPen(pen)
        fill = QColor(color)
        fill.setAlpha(_LASSO_FILL_ALPHA)
        preview.setBrush(QBrush(fill))
        self._preview: NoSelectPathItem | None = preview
        scene = canvas.scene()
        if scene is not None:
            scene.addItem(preview)
        self._refresh_preview()

    @property
    def preview_item(self) -> NoSelectPathItem | None:
        return self._preview

    def extend(self, scene_pos: QPointF, *, force: bool = False) -> bool:
        """Append a pointer sample; ``force`` keeps any distinct final point."""
        transform = self._canvas.transform()
        spacing = (
            transform.map(scene_pos) - transform.map(self._points[-1])
        ).manhattanLength()
        if spacing == 0.0 or (not force and spacing < LASSO_POINT_SPACING_SCREEN_PX):
            return False
        self._points.append(QPointF(scene_pos))
        self._refresh_preview()
        return True

    def path(self) -> QPainterPath:
        """The closed scene polygon, or an empty path for a degenerate trail."""
        if len(self._points) < 3 or not self._covers_pixel():
            return QPainterPath()
        return self._polygon_path()

    def dispose(self) -> None:
        preview = self._preview
        self._preview = None
        clear_temporary_tool_overlay(self._canvas, preview_item=preview)

    def _polygon_path(self) -> QPainterPath:
        path = QPainterPath()
        # Explicit so the preview, the membership query and the area check all
        # fill the same regions: a self-crossing trail fills every lobe.
        path.setFillRule(Qt.FillRule.OddEvenFill)
        path.addPolygon(QPolygonF(self._points))
        path.closeSubpath()
        return path

    def _covers_pixel(self) -> bool:
        """Check if the trail fills a screen pixel under its own fill rule.

        A signed polygon area would cancel lobes that wind in opposite
        directions (a figure eight), although Qt fills and selects both.
        """
        transform = self._canvas.transform()
        screen = QPolygonF([transform.map(point) for point in self._points])
        region = QRegion(screen.toPolygon(), Qt.FillRule.OddEvenFill)
        return not region.isEmpty()

    def _refresh_preview(self) -> None:
        if self._preview is not None:
            self._preview.setPath(self._polygon_path())


__all__ = [
    "LASSO_ITEM_KIND",
    "LASSO_POINT_SPACING_SCREEN_PX",
    "SelectionLasso",
]
