from __future__ import annotations

from typing import override

from PyQt6.QtCore import QLineF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainterPath, QPen, QPolygonF

from chemvas.ui.canvas.graphics_items import (
    NoSelectLineItem,
    NoSelectPathItem,
    NoSelectPolygonItem,
)


def fit_hash_strokes(items, line_width: float) -> None:
    """Keep a gap between adjacent hatches, even on a label-trimmed stem."""
    if len(items) < 2:
        return
    span = QLineF(items[0].line().center(), items[-1].line().center()).length()
    # A zero pen width would select Qt's cosmetic one-pixel pen. Leave
    # fully clipped stems collapsed and restore the nominal width on a drag.
    if span > 0:
        line_width = min(line_width, (2 / 3) * span / (len(items) - 1))
    for item in items:
        pen = item.pen()
        if pen.widthF() != line_width:
            pen.setWidthF(line_width)
            item.setPen(pen)


class BondStrokeItem(NoSelectLineItem):
    """A bond centerline with its shared, explicitly joined paint silhouette."""

    def __init__(self, x1, y1, x2, y2):
        self._stroke_polygon: QPolygonF | None = None
        super().__init__(x1, y1, x2, y2)

    def set_stroke_polygon(self, polygon: QPolygonF | None) -> None:
        # Most hatch and parallel strokes use the line geometry alone.
        if polygon is None and self._stroke_polygon is None:
            return
        self.prepareGeometryChange()
        self._stroke_polygon = None if polygon is None else QPolygonF(polygon)
        self.update()

    def stroke_polygon(self) -> QPolygonF | None:
        return self._stroke_polygon

    @override
    def boundingRect(self):
        if self._stroke_polygon is not None:
            return self._stroke_polygon.boundingRect()
        return super().boundingRect()

    @override
    def shape(self):
        if self._stroke_polygon is None:
            return super().shape()
        path = QPainterPath()
        path.addPolygon(self._stroke_polygon)
        path.closeSubpath()
        return path

    @override
    def paint(self, painter, option, widget=None):
        if self._stroke_polygon is None:
            return super().paint(painter, option, widget)
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.pen().color())
        painter.drawPolygon(self._stroke_polygon)
        painter.restore()


class BondGraphicsFactory:
    def __init__(self, renderer) -> None:
        self.renderer = renderer

    @property
    def _bond_color(self) -> str:
        return self.renderer.style.bond_color

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        dotted: bool = False,
    ) -> NoSelectLineItem:
        item = BondStrokeItem(x1, y1, x2, y2)
        pen = self.renderer.dotted_bond_pen() if dotted else self.renderer.bond_pen()
        item.setPen(pen)
        return item

    def filled_polygon(
        self,
        polygon: QPolygonF,
        *,
        pen: QPen | None = None,
        color: QColor | str | None = None,
    ) -> NoSelectPolygonItem:
        item = NoSelectPolygonItem(polygon)
        item.setPen(pen if pen is not None else QPen(Qt.PenStyle.NoPen))
        item.setBrush(QBrush(QColor(color or self._bond_color)))
        return item

    def path_fill(
        self,
        path: QPainterPath,
        *,
        color: QColor | str | None = None,
    ) -> NoSelectPathItem:
        item = NoSelectPathItem(path)
        item.setPen(QPen(Qt.PenStyle.NoPen))
        item.setBrush(QBrush(QColor(color or self._bond_color)))
        return item


__all__ = ["BondGraphicsFactory", "fit_hash_strokes"]
