from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainterPath, QPainterPathStroker, QPen
from PyQt6.QtWidgets import (
    QAbstractGraphicsShapeItem,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsTextItem,
)

from chemvas.features.hover import (
    ATOM_HOVER_BRUSH_RGBA,
    ATOM_HOVER_PEN_RGBA,
    ATOM_HOVER_Z,
    BOND_HOVER_Z,
    HOVER_PREVIEW_OPACITY,
    HOVER_PREVIEW_Z,
)
from chemvas.ui.insert.preview_scene_renderer import clear_scene_items, preview_color
from chemvas.ui.selection.selection_outline_paths import atom_outline_path

if TYPE_CHECKING:
    from collections.abc import Sequence


def clear_hover_items(
    scene: QGraphicsScene,
    items: Sequence[QGraphicsItem],
) -> None:
    clear_scene_items(scene, items)


def build_atom_hover_indicator(
    center: QPointF,
    radius: float,
    *,
    pen_color: QColor | None = None,
    brush_color: QColor | None = None,
    z_value: float = ATOM_HOVER_Z,
) -> QGraphicsEllipseItem:
    circle = QGraphicsEllipseItem(
        center.x() - radius,
        center.y() - radius,
        radius * 2.0,
        radius * 2.0,
    )
    _apply_indicator_style(circle, pen_color, brush_color)
    circle.setZValue(z_value)
    return circle


def build_label_hover_indicator(rect: QRectF) -> QGraphicsPathItem:
    """The hover mark of a labelled atom, in the shape selecting it draws."""
    capsule = QGraphicsPathItem(atom_outline_path(rect))
    _apply_indicator_style(capsule)
    capsule.setZValue(ATOM_HOVER_Z)
    return capsule


def build_bond_hover_indicator(
    start: QPointF,
    end: QPointF,
    radius: float,
    *,
    pen_color: QColor | None = None,
    brush_color: QColor | None = None,
    z_value: float = BOND_HOVER_Z,
) -> QGraphicsEllipseItem:
    midpoint = QPointF((start.x() + end.x()) / 2.0, (start.y() + end.y()) / 2.0)
    return build_atom_hover_indicator(
        midpoint,
        radius,
        pen_color=pen_color,
        brush_color=brush_color,
        z_value=z_value,
    )


def build_delete_hover_indicator(parts: Sequence[QGraphicsItem]) -> QGraphicsPathItem:
    """Outline the scene geometry of one erase target, including its labels."""
    outline = QPainterPath()
    stroker = QPainterPathStroker()
    stroker.setWidth(4.0)
    stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
    stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    z = ATOM_HOVER_Z
    for part in parts:
        z = max(z, part.zValue() + 1.0)
        # Trace orbital lobes directly, skipping the group's rectangular bounds.
        children = part.childItems()
        if part.data(0) != "orbital" or not children:
            children.append(part)
        for item in children:
            if not item.isVisible():
                continue
            if (
                isinstance(item, QGraphicsPathItem)
                and item.brush().style() == Qt.BrushStyle.NoBrush
            ):
                # Filling an open curve implicitly closes it with a chord.
                path = item.mapToScene(item.path())
                shape = stroker.createStroke(path)
            else:
                path = item.mapToScene(item.shape())
                shape = path.united(stroker.createStroke(path))
            outline = outline.united(shape)

    indicator = QGraphicsPathItem(outline)
    _apply_indicator_style(indicator, QColor(220, 38, 38), QColor(220, 38, 38, 0))
    indicator.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
    indicator.setZValue(z)
    return indicator


def add_hover_preview_items(
    scene: QGraphicsScene,
    items: Sequence[QGraphicsItem],
    *,
    color: QColor | None = None,
    opacity: float = HOVER_PREVIEW_OPACITY,
    z_value: float = HOVER_PREVIEW_Z,
) -> list[QGraphicsItem]:
    fill_color = preview_color() if color is None else QColor(color)
    added_items: list[QGraphicsItem] = []
    for item in items:
        _apply_preview_style(item, fill_color)
        item.setOpacity(opacity)
        item.setZValue(z_value)
        scene.addItem(item)
        added_items.append(item)
    return added_items


def _apply_preview_style(item: QGraphicsItem, color: QColor) -> None:
    if isinstance(item, QGraphicsTextItem):
        item.setDefaultTextColor(color)
    styleable: Any = item
    if hasattr(item, "pen"):
        pen = QPen(styleable.pen())
        pen.setColor(color)
        styleable.setPen(pen)
    if hasattr(item, "brush"):
        brush = styleable.brush()
        if brush.style() != Qt.BrushStyle.NoBrush:
            brush.setColor(color)
            styleable.setBrush(brush)


def _apply_indicator_style(
    item: QAbstractGraphicsShapeItem,
    pen_color: QColor | None = None,
    brush_color: QColor | None = None,
) -> None:
    pen = QPen(_indicator_pen_color() if pen_color is None else QColor(pen_color))
    pen.setWidthF(1.0)
    pen.setCosmetic(True)
    item.setPen(pen)
    item.setBrush(
        _indicator_brush_color() if brush_color is None else QColor(brush_color)
    )


# The hover mark speaks the selection's language at a lighter weight: the
# same accent, faint, so what the pointer would pick previews what picking
# it will show.
def _indicator_pen_color() -> QColor:
    return QColor(*ATOM_HOVER_PEN_RGBA)


def _indicator_brush_color() -> QColor:
    return QColor(*ATOM_HOVER_BRUSH_RGBA)


__all__ = [
    "add_hover_preview_items",
    "build_atom_hover_indicator",
    "build_bond_hover_indicator",
    "build_delete_hover_indicator",
    "build_label_hover_indicator",
    "clear_hover_items",
]
