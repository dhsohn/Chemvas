from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QPainterPath, QPainterPathStroker, QPen, QTransform
from PyQt6.QtWidgets import (
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPolygonItem,
    QGraphicsRectItem,
    QGraphicsTextItem,
)

from chemvas.domain.document import VALID_ARROW_KINDS
from chemvas.ui.selection.selection_style_access import selection_arrow_overlay_width

PenWidthGetter = Callable[[QPen], float]
LineStrokePathBuilder = Callable[[QPointF, QPointF, float], QPainterPath]

# The document schema owns the arrow kinds; outlines read the same set.
ARROW_OBJECT_KINDS = VALID_ARROW_KINDS


def _default_width_for_pen(pen: QPen) -> float:
    return float(pen.widthF())


# QPainterPath.simplified() flattens curves with a tolerance fixed in path
# units, so a band a few document units wide comes back with visibly
# polygonal caps once the view zooms in. Simplifying an enlarged copy and
# scaling the result back keeps the round caps round.
_SIMPLIFY_SCALE = 32.0


def simplified_outline_path(
    path: QPainterPath, *, scale: float = _SIMPLIFY_SCALE
) -> QPainterPath:
    """The union of ``path``'s overlapping subpaths, with its curves kept smooth."""
    enlarged = QTransform().scale(scale, scale).map(path)
    reduced = QTransform().scale(1.0 / scale, 1.0 / scale)
    simplified = reduced.map(enlarged.simplified())
    simplified.setFillRule(Qt.FillRule.WindingFill)
    return simplified


def atom_outline_path(rect: QRectF) -> QPainterPath:
    """The mark around one atom: a circle, or a capsule around a longer label."""
    corner = min(rect.width(), rect.height()) / 2.0
    path = QPainterPath()
    path.addRoundedRect(rect, corner, corner)
    return path


def note_outline_rect(item: QGraphicsTextItem) -> QRectF:
    """The box a note draws, or its text when it draws none, in item coordinates."""
    box = item.data(20)
    if isinstance(box, QGraphicsRectItem) and box.isVisible():
        return box.rect()
    return item.boundingRect()


def selection_line_stroke_path(
    start: QPointF,
    end: QPointF,
    width: float,
) -> QPainterPath:
    bond_path = QPainterPath(start)
    bond_path.lineTo(end)
    stroker = QPainterPathStroker()
    stroker.setWidth(width)
    stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
    stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return stroker.createStroke(bond_path)


def selection_path_for_bond_item(
    item: QGraphicsItem,
    *,
    width: float | None = None,
    default_width_for_pen: PenWidthGetter = _default_width_for_pen,
    line_stroke_path: LineStrokePathBuilder = selection_line_stroke_path,
) -> QPainterPath:
    stroke_polygon = getattr(item, "stroke_polygon", None)
    if callable(stroke_polygon) and stroke_polygon() is not None:
        return item.mapToScene(item.shape())
    if isinstance(item, QGraphicsLineItem):
        line = item.line()
        start = item.mapToScene(QPointF(line.x1(), line.y1()))
        end = item.mapToScene(QPointF(line.x2(), line.y2()))
        stroke_width = width if width is not None else default_width_for_pen(item.pen())
        return line_stroke_path(start, end, stroke_width)
    if isinstance(item, QGraphicsPolygonItem):
        bond_path = QPainterPath()
        bond_path.addPolygon(item.mapToScene(item.polygon()))
        return bond_path
    if isinstance(item, QGraphicsPathItem):
        mapped_path = item.sceneTransform().map(item.path())
        if (
            item.pen().style() == Qt.PenStyle.NoPen
            and item.brush().style() != Qt.BrushStyle.NoBrush
        ):
            return mapped_path
        stroker = QPainterPathStroker()
        stroker.setWidth(
            width if width is not None else default_width_for_pen(item.pen())
        )
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return stroker.createStroke(mapped_path)
    return QPainterPath()


def selection_path_for_object_item(
    item: QGraphicsItem,
    *,
    kind: object,
    pad: float,
    mark_center: QPointF | None = None,
    mark_radius: float | None = None,
    atom_pick_radius: float = 0.0,
    default_width_for_pen: PenWidthGetter = _default_width_for_pen,
    line_stroke_path: LineStrokePathBuilder = selection_line_stroke_path,
) -> QPainterPath:
    if kind == "mark":
        if mark_center is None or mark_radius is None:
            return QPainterPath()
        path = QPainterPath()
        path.addEllipse(mark_center, mark_radius, mark_radius)
        return path
    if kind in ARROW_OBJECT_KINDS and isinstance(item, QGraphicsPathItem):
        return selection_path_for_bond_item(
            item,
            width=selection_arrow_overlay_width(
                item.pen().widthF(), pad, atom_pick_radius
            ),
            default_width_for_pen=default_width_for_pen,
            line_stroke_path=line_stroke_path,
        )
    if isinstance(item, QGraphicsTextItem):
        rect = item.sceneBoundingRect().adjusted(-pad, -pad, pad, pad)
        path = QPainterPath()
        path.addRoundedRect(rect, pad * 0.7, pad * 0.7)
        return path
    shape = item.mapToScene(item.shape())
    if shape.isEmpty():
        rect = item.sceneBoundingRect().adjusted(-pad, -pad, pad, pad)
        path = QPainterPath()
        path.addRoundedRect(rect, pad * 0.7, pad * 0.7)
        return path
    stroker = QPainterPathStroker()
    stroker.setWidth(pad * 2.0)
    stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
    stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    overlay = QPainterPath(shape)
    if kind == "shape":
        overlay.setFillRule(Qt.FillRule.WindingFill)
    overlay.addPath(stroker.createStroke(shape))
    return simplified_outline_path(overlay)


__all__ = [
    "ARROW_OBJECT_KINDS",
    "LineStrokePathBuilder",
    "PenWidthGetter",
    "atom_outline_path",
    "note_outline_rect",
    "selection_line_stroke_path",
    "selection_path_for_bond_item",
    "selection_path_for_object_item",
    "simplified_outline_path",
]
