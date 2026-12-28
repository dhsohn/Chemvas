from __future__ import annotations

from typing import TYPE_CHECKING, override

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPainterPath,
    QPainterPathStroker,
    QPen,
)
from PyQt6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsTextItem,
)

from chemvas.domain.document import is_hex_color
from chemvas.features.annotations import (
    BRACKET_SYMBOLS,
    CHARGE_MARK_TEXT,
    DEFAULT_BRACKET_KIND,
    bracket_path_commands,
    bracket_rect_from_points,
    bracket_stroke_width,
    bracket_symbol_layout,
    charge_mark_glyph,
    mark_dimensions,
    normalized_bracket_kind,
    orbital_geometry,
)
from chemvas.ui.annotations.marks import MarkItem
from chemvas.ui.annotations.shape_geometry import (
    DEFAULT_SHAPE_KIND,
    DEFAULT_STROKE_STYLE,
    normalized_shape_kind,
    normalized_stroke_style,
    pen_style_for_stroke,
    shape_path,
    shape_rect_from_points,
    shape_stroke_width,
)
from chemvas.ui.canvas.graphics_items import (
    AtomDotItem,
    AtomLabelItem,
    NoSelectLineItem,
    NoSelectPathItem,
)
from chemvas.ui.canvas.pick_radius_access import atom_pick_radius

if TYPE_CHECKING:
    from chemvas.ui.scene.scene_render_context import SceneRenderContext


class _DotMarkItem(MarkItem, AtomDotItem):
    pass


class _TextMarkItem(MarkItem, AtomLabelItem):
    @override
    def setPlainText(self, text) -> None:
        super().setPlainText(charge_mark_glyph("" if text is None else str(text)))


class _ChargeCircleMarkItem(MarkItem, NoSelectPathItem):
    def __init__(self, path: QPainterPath, *, hit_padding: float = 0.0) -> None:
        super().__init__(path)
        self._hit_padding = max(0.0, float(hit_padding))

    def set_hit_padding(self, padding: float) -> None:
        self.prepareGeometryChange()
        self._hit_padding = max(0.0, float(padding))
        self.update()

    @override
    def boundingRect(self):
        rect = super().boundingRect()
        if self._hit_padding <= 0.0:
            return rect
        return rect.adjusted(
            -self._hit_padding,
            -self._hit_padding,
            self._hit_padding,
            self._hit_padding,
        )

    @override
    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(max(self.pen().widthF(), self._hit_padding * 2.0))
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return stroker.createStroke(self.path())

    def export_scene_bounding_rect(self) -> QRectF:
        if not self.isVisible() or self.effectiveOpacity() == 0:
            return QRectF()
        # QGraphicsPathItem uses the painted pen width, without our click padding.
        return self.mapToScene(super().shape()).boundingRect()


class _BracketGlyphPath(QPainterPath):
    """Carry the construction font through native bracket-path rebuilds."""

    def __init__(self, path: QPainterPath, font: QFont, text: str) -> None:
        super().__init__(path)
        self.font = QFont(font)
        self.text = text


class _BracketGlyphItem(NoSelectPathItem):
    """A TS bracket item; keeps the font of a dagger's outlined glyph."""

    def __init__(self, path: QPainterPath) -> None:
        super().__init__()
        self.setPath(path)

    def export_glyph_run(self) -> tuple[str, QFont] | None:
        if self._glyph_run is None:
            return None
        text, font = self._glyph_run
        return text, QFont(font)

    @override
    def setPath(self, path: QPainterPath) -> None:
        super().setPath(path)
        # Native rebuilds carry a fresh font; arbitrary replacement paths do not.
        self._glyph_run: tuple[str, QFont] | None = (
            (path.text, QFont(path.font))
            if isinstance(path, _BracketGlyphPath)
            else None
        )


def _painter_path(commands: list[tuple[str, tuple[float, ...]]]) -> QPainterPath:
    path = QPainterPath()
    for command, coordinates in commands:
        if command == "M":
            path.moveTo(*coordinates)
        elif command == "L":
            path.lineTo(*coordinates)
        else:
            path.cubicTo(*coordinates)
    return path


class AnnotationGraphics:
    def __init__(self, context: SceneRenderContext) -> None:
        self.context = context
        self._sign_ink: dict[str, tuple[str, QPainterPath]] = {}

    def mark_footprint(self, kind: str) -> QPainterPath:
        """Reserve the inside of a circled charge as well as its outline."""
        if kind in {"circled_plus", "circled_minus"}:
            radius, stroke, _ = mark_dimensions(
                kind,
                self.context.renderer.style.bond_line_width,
                QFontMetricsF(self.context.renderer.atom_font()).height(),
            )
            edge = radius + stroke / 2
            path = QPainterPath()
            path.addEllipse(QPointF(), edge, edge)
            return path
        return self.plain_mark_ink(kind)

    def plain_mark_ink(self, kind: str) -> QPainterPath:
        """Local ink about the mark center, without creating a scene record."""
        if kind == "radical":
            radius, _, _ = mark_dimensions(
                kind, self.context.renderer.style.bond_line_width, 0.0
            )
            path = QPainterPath()
            path.addEllipse(QPointF(), radius, radius)
            return path
        font = self.context.renderer.atom_font()
        cached = self._sign_ink.get(kind)
        if cached is None or cached[0] != font.key():
            sign = AtomLabelItem()
            sign.setFont(font)
            sign.setPlainText(charge_mark_glyph(CHARGE_MARK_TEXT[kind]))
            path = sign.glyph_path().translated(-sign.boundingRect().center())
            self._sign_ink[kind] = (font.key(), path)
        return self._sign_ink[kind][1]

    def apply_mark_color(self, item, color: str | None) -> None:
        """Apply an explicit mark override, or restore the document default."""
        if color is not None and not is_hex_color(color):
            raise ValueError("Mark color must be a hex color.")
        painted = QColor(
            color if color is not None else self.context.renderer.style.atom_color
        )
        if isinstance(item, QGraphicsTextItem):
            item.setDefaultTextColor(painted)
        elif isinstance(item, QGraphicsEllipseItem):
            item.setBrush(QBrush(painted))
        elif isinstance(item, _ChargeCircleMarkItem):
            pen = item.pen()
            pen.setColor(painted)
            item.setPen(pen)
        else:
            raise ValueError("Unsupported mark graphics item.")
        data = dict(item.data(1) or {})
        if color is None:
            data.pop("color", None)
        else:
            data["color"] = color
        item.setData(1, data)

    def build_mark_item(self, kind: str):
        if kind == "radical":
            item = _DotMarkItem(0.0, 0.0, 0.0, 0.0)
            self.refresh_mark_item_geometry(item, kind)
            item.setBrush(QColor(self.context.renderer.style.atom_color))
            item.setPen(QPen(Qt.PenStyle.NoPen))
            item.bind_mark(self.context.state.mark_state, kind)
            return item
        if kind in {"plus", "minus"}:
            text_item = _TextMarkItem()
            self.refresh_mark_item_geometry(text_item, kind)
            text_item.setDefaultTextColor(
                QColor(self.context.renderer.style.atom_color)
            )
            text_item.setPlainText(CHARGE_MARK_TEXT[kind])
            text_item.bind_mark(self.context.state.mark_state, kind)
            return text_item
        if kind in {"circled_plus", "circled_minus"}:
            circle_item = _ChargeCircleMarkItem(QPainterPath())
            self.refresh_mark_item_geometry(circle_item, kind)
            pen = circle_item.pen()
            pen.setColor(QColor(self.context.renderer.style.atom_color))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            circle_item.setPen(pen)
            circle_item.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            circle_item.bind_mark(self.context.state.mark_state, kind)
            return circle_item
        return None

    def refresh_mark_item_geometry(self, item, kind: str) -> None:
        """Use native mark dimensions without replacing identity, color or text."""
        selection_radius = atom_pick_radius(self.context.renderer)
        if kind == "radical" and isinstance(item, AtomDotItem):
            radius, _, _ = mark_dimensions(
                kind, self.context.renderer.style.bond_line_width, 0.0
            )
            rect = QRectF(-radius, -radius, radius * 2.0, radius * 2.0)
            item.setRect(rect)
            item.set_hit_padding(max(0.0, selection_radius - radius))
            if item.rect() != rect:
                raise RuntimeError(
                    "mark geometry setter did not apply the requested rect"
                )
            return
        if kind in {"plus", "minus"} and isinstance(item, AtomLabelItem):
            font = self.context.renderer.atom_font()
            item.setFont(font)
            item.set_hit_radius(selection_radius)
            if item.font() != font:
                raise RuntimeError(
                    "mark geometry setter did not apply the requested font"
                )
            return
        if kind not in {"circled_plus", "circled_minus"} or not isinstance(
            item, _ChargeCircleMarkItem
        ):
            raise ValueError(f"Cannot refresh mark geometry for {kind!r}")
        radius, stroke_width, symbol_extent = mark_dimensions(
            kind,
            self.context.renderer.style.bond_line_width,
            QFontMetricsF(self.context.renderer.atom_font()).height(),
        )
        path = QPainterPath()
        path.addEllipse(QRectF(-radius, -radius, radius * 2.0, radius * 2.0))
        path.moveTo(-symbol_extent, 0.0)
        path.lineTo(symbol_extent, 0.0)
        if kind == "circled_plus":
            path.moveTo(0.0, -symbol_extent)
            path.lineTo(0.0, symbol_extent)
        item.setPath(path)
        item.set_hit_padding(max(0.0, selection_radius - radius))
        pen = item.pen()
        pen.setWidthF(stroke_width)
        item.setPen(pen)
        if item.path() != path or item.pen() != pen:
            raise RuntimeError(
                "mark geometry setter did not apply the requested path/pen"
            )

    def mark_center(self, item) -> QPointF:
        if isinstance(item, QGraphicsTextItem):
            rect = item.boundingRect()
            return QPointF(
                item.pos().x() + rect.center().x(), item.pos().y() + rect.center().y()
            )
        return item.pos()

    def set_mark_center(self, item, center: QPointF) -> None:
        if isinstance(item, QGraphicsTextItem):
            rect = item.boundingRect()
            item.setPos(center.x() - rect.center().x(), center.y() - rect.center().y())
            return
        item.setPos(center)

    def ts_bracket_rect_from_points(self, start: QPointF, end: QPointF) -> QRectF:
        return QRectF(
            *bracket_rect_from_points(
                (start.x(), start.y()),
                (end.x(), end.y()),
                self.context.renderer.style.bond_length_px,
            )
        )

    def ts_bracket_stroke_width(self) -> float:
        return bracket_stroke_width(self.context.renderer.style.bond_line_width)

    def _stroked_bracket_lines(self, rect: QRectF, bracket_kind: str) -> QPainterPath:
        rect = QRectF(rect).normalized()
        bracket_lines = _painter_path(
            bracket_path_commands(
                rect.getRect(), bracket_kind, self.context.renderer.style.bond_length_px
            )
        )

        stroker = QPainterPathStroker()
        stroker.setWidth(self.ts_bracket_stroke_width())
        stroker.setCapStyle(Qt.PenCapStyle.FlatCap)
        stroker.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        return stroker.createStroke(bracket_lines)

    def _add_bracket_symbol(
        self, path: QPainterPath, rect: QRectF, symbol: str
    ) -> QPainterPath:
        pixels, x, y = bracket_symbol_layout(
            rect.getRect(), self.context.renderer.style.bond_length_px
        )
        font = QFont(self.context.renderer.style.font_family)
        font.setPixelSize(pixels)
        path.addText(
            x,
            y,
            font,
            symbol,
        )
        return _BracketGlyphPath(path, font, symbol)

    def ts_bracket_path(
        self, rect: QRectF, bracket_kind: str = DEFAULT_BRACKET_KIND
    ) -> QPainterPath:
        rect = QRectF(rect).normalized()
        bracket_kind = normalized_bracket_kind(bracket_kind)
        if bracket_kind in BRACKET_SYMBOLS:
            return self._add_bracket_symbol(
                QPainterPath(), rect, BRACKET_SYMBOLS[bracket_kind]
            )

        return self._stroked_bracket_lines(rect, bracket_kind)

    def build_ts_bracket_item(
        self,
        rect: QRectF,
        bracket_kind: str = DEFAULT_BRACKET_KIND,
    ) -> QGraphicsPathItem:
        normalized = QRectF(rect).normalized()
        bracket_kind = normalized_bracket_kind(bracket_kind)
        path = self.ts_bracket_path(normalized, bracket_kind)
        # Every bracket item can keep a glyph run: it is redrawn from its
        # record, whose kind may be a dagger after an undo or a paste.
        item = _BracketGlyphItem(path)
        item.setPen(QPen(Qt.PenStyle.NoPen))
        item.setBrush(QBrush(QColor(self.context.renderer.style.bond_color)))
        item.setData(0, "ts_bracket")
        return item

    def preview_ts_bracket(
        self,
        start: QPointF,
        end: QPointF,
        bracket_kind: str = DEFAULT_BRACKET_KIND,
    ):
        item = self.build_ts_bracket_item(
            self.ts_bracket_rect_from_points(start, end), bracket_kind
        )
        preview_color = QColor(120, 120, 120, 140)
        item.setBrush(QBrush(preview_color))
        self.context.scene.addItem(item)
        return item

    # --- Free decorative shapes (circle / ellipse / rounded rect / rect) ---
    # Shapes sit behind structures/arrows/text (default z 0) so a shape drawn
    # over existing content never obscures it.
    SHAPE_Z_VALUE = -10.0

    def shape_rect_from_points(self, start: QPointF, end: QPointF) -> QRectF:
        return QRectF(
            *shape_rect_from_points(
                (start.x(), start.y()),
                (end.x(), end.y()),
                self.context.renderer.style.bond_length_px,
            )
        )

    def shape_stroke_width(self) -> float:
        return shape_stroke_width(self.context.renderer.style.bond_line_width)

    def shape_pen(self, stroke_style: str = DEFAULT_STROKE_STYLE) -> QPen:
        pen = QPen(QColor(self.context.renderer.style.bond_color))
        pen.setWidthF(self.shape_stroke_width())
        pen.setStyle(pen_style_for_stroke(stroke_style))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def build_shape_item(
        self,
        rect: QRectF,
        shape_kind: str = DEFAULT_SHAPE_KIND,
        stroke_style: str = DEFAULT_STROKE_STYLE,
        *,
        fill: QColor | None = None,
    ) -> QGraphicsPathItem:
        normalized = QRectF(rect).normalized()
        shape_kind = normalized_shape_kind(shape_kind)
        stroke_style = normalized_stroke_style(stroke_style)
        item = NoSelectPathItem(shape_path(normalized, shape_kind))
        item.setPen(self.shape_pen(stroke_style))
        # A transparent solid fill keeps the whole interior clickable (so it can be
        # moved/coloured/deleted by clicking inside) while painting nothing.
        item.setBrush(
            QBrush(QColor(0, 0, 0, 0)) if fill is None else QBrush(QColor(fill))
        )
        # What the shape is lives in its record; the item only says it is a shape.
        item.setData(0, "shape")
        item.setZValue(self.SHAPE_Z_VALUE)
        return item

    def preview_shape(
        self,
        start: QPointF,
        end: QPointF,
        shape_kind: str = DEFAULT_SHAPE_KIND,
        stroke_style: str = DEFAULT_STROKE_STYLE,
    ):
        item = self.build_shape_item(
            self.shape_rect_from_points(start, end), shape_kind, stroke_style
        )
        pen = item.pen()
        pen.setColor(QColor(120, 120, 120, 180))
        if pen.style() == Qt.PenStyle.NoPen:
            # Borderless shapes still need drag feedback; the dashed guide
            # exists only in the preview and disappears on commit.
            pen.setStyle(Qt.PenStyle.DashLine)
        item.setPen(pen)
        self.context.scene.addItem(item)
        return item

    def build_orbital_items(self, center: QPointF, kind: str):
        outlines, node_line = orbital_geometry(
            (center.x(), center.y()), kind, self.context.renderer.style.bond_length_px
        )
        pen = self.context.renderer.bond_pen()
        pos_color = QColor(self.context.renderer.style.orbital_positive_color)
        neg_color = QColor(self.context.renderer.style.orbital_negative_color)
        pos_color.setAlphaF(self.context.renderer.style.orbital_alpha)
        neg_color.setAlphaF(self.context.renderer.style.orbital_alpha)
        phase_enabled = self.context.state.tool_settings_state.orbital_phase_enabled

        items: list[QGraphicsItem] = []
        for commands, positive in outlines:
            path = _painter_path(commands)
            path.closeSubpath()
            item = QGraphicsPathItem(path)
            item.setPen(pen)
            if phase_enabled:
                item.setBrush(pos_color if positive else neg_color)
            items.append(item)
        if node_line is not None:
            node = NoSelectLineItem(*node_line)
            node.setPen(pen)
            items.append(node)
        return items


__all__ = ["AnnotationGraphics"]
