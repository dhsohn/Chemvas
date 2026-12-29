from __future__ import annotations

import math
from dataclasses import replace
from typing import TYPE_CHECKING, override

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QAbstractTextDocumentLayout,
    QFont,
    QFontMetricsF,
    QPainterPath,
    QPainterPathStroker,
    QPalette,
    QPen,
    QPolygonF,
    QRawFont,
    QTextBlock,
    QTextCharFormat,
    QTextCursor,
    QTextLayout,
    QTextListFormat,
    QTransform,
)
from PyQt6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPolygonItem,
    QGraphicsRectItem,
    QGraphicsTextItem,
    QStyle,
    QStyleOptionGraphicsItem,
)

from chemvas.features.annotations import (
    ATOM_LABEL_DOCUMENT_MARGIN,
    SUB_SCALE,
    LabelLayout,
    atom_label_baseline_offset,
    label_bounding_rect,
    parse_atom_label,
    place_hydride_stack,
    place_runs,
    split_hydride_label,
)
from chemvas.ui.canvas.canvas_geometry_logic import glyph_convex_hull

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from PyQt6.QtGui import QColor, QTextFragment


def glyph_clearance_path(path: QPainterPath) -> QPainterPath:
    """Keep bonds outside the label silhouette, including inter-letter gaps.

    A convex envelope closes letter counters and the narrow gap between P and h:
    a vertical bond must not end halfway inside the label merely because it
    misses the ink. Use glyph geometry, never the padded editing/hit rectangle.
    The exterior retains curved glyph edges and follows scene transforms.
    """
    result = QPainterPath()
    result.setFillRule(Qt.FillRule.WindingFill)
    scale = 64.0
    hulls = glyph_convex_hull(
        (point.x() / scale, point.y() / scale)
        for polygon in path.toSubpathPolygons(QTransform.fromScale(scale, scale))
        for point in (polygon.at(i) for i in range(polygon.size()))
    )
    if not hulls:
        return result
    result.addPolygon(QPolygonF([QPointF(x, y) for x, y in hulls]))
    result.closeSubpath()
    return result


def _scaled_font(base: QFont, scale: float) -> QFont:
    """Return a copy of ``base`` scaled by ``scale`` for sub/superscript runs."""
    font = QFont(base)
    size_pt = base.pointSizeF()
    if size_pt > 0:
        font.setPointSizeF(max(1.0, size_pt * scale))
    else:
        px = base.pixelSize()
        if px > 0:
            font.setPixelSize(max(1, round(px * scale)))
    return font


class _NoSelectPaintMixin:
    """Paint without the dashed selection rectangle Qt draws for selected items."""

    def paint(self, painter, option, widget=None) -> None:
        option = QStyleOptionGraphicsItem(option)
        option.state &= ~QStyle.StateFlag.State_Selected
        super().paint(painter, option, widget)  # type: ignore[misc]


class NoSelectLineItem(_NoSelectPaintMixin, QGraphicsLineItem):
    pass


class NoSelectPathItem(_NoSelectPaintMixin, QGraphicsPathItem):
    pass


def drawn_element_count(path: QPainterPath) -> int:
    """Elements that stay when another path is added.

    Qt drops a zero-length line, and then the move that has nothing after it.
    """
    count = path.elementCount()
    return count - 1 if count and path.elementAt(count - 1).isMoveTo() else count


def _path_slice(path: QPainterPath, start: int, end: int) -> QPainterPath:
    part = QPainterPath()
    index = start
    while index < end:
        element = path.elementAt(index)
        if element.isMoveTo():
            part.moveTo(element.x, element.y)
        elif element.isCurveTo():
            second, last = path.elementAt(index + 1), path.elementAt(index + 2)
            part.cubicTo(element.x, element.y, second.x, second.y, last.x, last.y)
            index += 2
        else:
            part.lineTo(element.x, element.y)
        index += 1
    return part


class ArrowPathItem(NoSelectPathItem):
    """Pick the stroke, not the implicit fill of an open arrow/line path.

    A dashed arrow has dashes along its shaft only. Its path holds the shafts
    first; ``head_start`` is the element its heads begin at.
    """

    head_start: int | None = None
    head_width: float | None = None

    @override
    def paint(self, painter, option, widget=None) -> None:
        if painter is None or self.pen().style() == Qt.PenStyle.SolidLine:
            super().paint(painter, option, widget)
            return
        shafts, heads, head_pen = self.dashed_parts()
        painter.setPen(self.pen())
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(shafts)
        painter.setPen(head_pen)
        painter.setBrush(self.brush())
        painter.drawPath(heads)

    def dashed_parts(self) -> tuple[QPainterPath, QPainterPath, QPen]:
        """The shafts, and the heads with the solid pen that draws them."""
        path = self.path()
        end = path.elementCount()
        split = end if self.head_start is None else self.head_start
        pen = self.pen()
        pen.setStyle(Qt.PenStyle.SolidLine)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if self.head_width is not None:
            pen.setWidthF(self.head_width)
        return _path_slice(path, 0, split), _path_slice(path, split, end), pen

    @override
    def shape(self) -> QPainterPath:
        # Qt's original path bounds use a continuous stroke even for dashes.
        # Keep those bounds and the gaps pickable without closing the curve.
        pen = self.pen()
        pen.setStyle(Qt.PenStyle.SolidLine)
        return QPainterPathStroker(pen).createStroke(self.path())


class NoSelectPolygonItem(_NoSelectPaintMixin, QGraphicsPolygonItem):
    pass


# Ring fills paint behind bonds and atom labels (z 0/3) so an opaque pastel
# fill never covers the structure, but above decorative shape panels (z -10)
# so a ring highlight stays visible on top of a background panel.
RING_FILL_Z_VALUE = -5.0


class NoSelectRectItem(_NoSelectPaintMixin, QGraphicsRectItem):
    pass


class NoSelectEllipseItem(_NoSelectPaintMixin, QGraphicsEllipseItem):
    pass


class AtomDotItem(NoSelectEllipseItem):
    def __init__(self, *args, hit_padding: float = 0.0) -> None:
        super().__init__(*args)
        self._hit_padding = max(0.0, float(hit_padding))

    def set_hit_padding(self, hit_padding: float) -> None:
        self.prepareGeometryChange()
        self._hit_padding = max(0.0, float(hit_padding))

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
        path = QPainterPath()
        rect = self.rect()
        if self._hit_padding > 0.0:
            rect = rect.adjusted(
                -self._hit_padding,
                -self._hit_padding,
                self._hit_padding,
                self._hit_padding,
            )
        path.addEllipse(rect)
        return path

    def export_scene_bounding_rect(self) -> QRectF:
        pen = self.pen()
        brush = self.brush()
        has_pen = pen.style() != Qt.PenStyle.NoPen and pen.color().alpha() > 0
        has_brush = brush.style() != Qt.BrushStyle.NoBrush and brush.color().alpha() > 0
        if not has_pen and not has_brush:
            return QRectF()
        return self.mapRectToScene(super().boundingRect())


class NoSelectTextItem(_NoSelectPaintMixin, QGraphicsTextItem):
    pass


def note_paint_scene_path(item: QGraphicsTextItem) -> QPainterPath:
    """Use the shaped text that Qt paints, not its rectangular hit target."""
    return item.mapToScene(_text_document_paint_path(item))


def _text_document_paint_path(item: QGraphicsTextItem) -> QPainterPath:
    """Read native document glyph positions in the item's local coordinates."""
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    document = item.document()
    if document is None:
        return path
    # Force layout before reading block/run positions, including fresh notes.
    item.boundingRect()
    block = document.begin()
    while block.isValid():
        layout = block.layout()
        if layout is not None:
            background = block.blockFormat().background()
            if (
                background.style() != Qt.BrushStyle.NoBrush
                and background.color().alpha()
            ):
                document_layout = document.documentLayout()
                assert document_layout is not None
                bounds = document_layout.blockBoundingRect(block)
                frame = document.rootFrame()
                if (
                    frame is not None
                    and QTextCursor(block).currentFrame() == frame
                    and document.pageSize().width() <= 0
                ):
                    bounds.setRight(
                        document_layout.frameBoundingRect(frame).right()
                        - frame.frameFormat().rightMargin()
                    )
                path.addRect(bounds)
            fragment_iterator = block.begin()
            while not fragment_iterator.atEnd():
                fragment = fragment_iterator.fragment()
                brush = fragment.charFormat().foreground()
                color = (
                    item.defaultTextColor()
                    if brush.style() == Qt.BrushStyle.NoBrush
                    else brush.color()
                )
                path.addPath(
                    _fragment_decoration_path(block, fragment, color.alpha() > 0)
                )
                if color.alpha() > 0:
                    runs = layout.glyphRuns(
                        fragment.position() - block.position(), fragment.length()
                    )
                    for run in runs:
                        font = run.rawFont()
                        baseline_shift = note_fragment_baseline_shift(
                            fragment.charFormat(), font
                        )
                        for glyph, position in zip(
                            run.glyphIndexes(), run.positions(), strict=True
                        ):
                            offset = layout.position() + position
                            transform = QTransform.fromTranslate(
                                offset.x(), offset.y() + baseline_shift
                            )
                            path.addPath(transform.map(font.pathForGlyph(glyph)))
                fragment_iterator += 1
        block = block.next()
    return path


def note_fragment_baseline_shift(format_: QTextCharFormat, font: QRawFont) -> float:
    if (
        format_.verticalAlignment()
        == QTextCharFormat.VerticalAlignment.AlignSuperScript
    ):
        percent = -format_.superScriptBaseline()
    elif (
        format_.verticalAlignment() == QTextCharFormat.VerticalAlignment.AlignSubScript
    ):
        percent = format_.subScriptBaseline()
    else:
        return 0.0
    # QTextLine::draw_internal uses QFixed: truncate each operand to 1/64,
    # then round their product to 1/64. A float product displaces subscripts.
    product = int((font.ascent() + font.descent()) * 64) * int(percent / 100 * 64)
    return math.copysign(((abs(product) + 32) // 64) / 64, product)


def _fragment_decoration_path(
    block: QTextBlock, fragment: QTextFragment, visible_text: bool
) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    format_ = fragment.charFormat()
    background = format_.background()
    visible_background = (
        background.style() != Qt.BrushStyle.NoBrush and background.color().alpha() > 0
    )
    layout = block.layout()
    assert layout is not None
    format_font = format_.font().resolve(layout.font())
    if not visible_background and (
        not visible_text
        or not (
            format_font.underline() or format_font.overline() or format_font.strikeOut()
        )
    ):
        return path
    start = fragment.position() - block.position()
    end = start + fragment.length()
    first_line = layout.lineForTextPosition(start).lineNumber()
    last_line = layout.lineForTextPosition(end - 1).lineNumber()
    for index in range(first_line, last_line + 1):
        line = layout.lineAt(index)
        first = max(start, line.textStart())
        last = min(end, line.textStart() + line.textLength())
        if first >= last:
            continue
        top = layout.position().y() + line.y()
        # Visual runs preserve bidi gaps and omit trailing wrap whitespace.
        for run in line.glyphRuns(first, last - first):
            bounds = run.boundingRect()
            left = layout.position().x() + bounds.left()
            right = layout.position().x() + bounds.right()
            if visible_background:
                path.addRect(QRectF(left, top, right - left, line.height()))
            if not visible_text:
                continue
            font = run.rawFont()
            thickness = font.lineThickness()
            offsets = []
            if run.underline():
                offset = math.ceil(font.underlinePosition()) + thickness / 2
                if font.underlinePosition() <= font.descent():
                    offset = min(offset, font.descent() - thickness / 2)
                offsets.append(offset)
            if run.overline():
                offsets.append(-font.ascent())
            if run.strikeOut():
                offsets.append(-font.ascent() / 3)
            baseline = top + line.ascent() + note_fragment_baseline_shift(format_, font)
            for offset in offsets:
                path.addRect(
                    QRectF(
                        math.floor(left),
                        baseline + offset - thickness / 2,
                        math.floor(right) - math.floor(left),
                        thickness,
                    )
                )
    return path


class ExportTextItem(QGraphicsTextItem):
    """Use Qt's shaped rich-text outlines for export; preserve normal editing."""

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self._outline_mode = False

    def export_scene_bounding_rect(self) -> QRectF:
        if not self.isVisible() or self.effectiveOpacity() <= 0.0:
            return QRectF()
        document = self.document()
        assert document is not None
        self.boundingRect()
        frame = document.rootFrame()
        if frame is not None and frame.childFrames():
            return self.sceneBoundingRect()
        block = document.begin()
        while block.isValid():
            # Native list markers are painted outside glyph runs. Retain their
            # complete layout until they have a dedicated measurement path.
            if block.textList() is not None:
                return self.sceneBoundingRect()
            layout = block.layout()
            if layout is not None:
                fragments = block.begin()
                while not fragments.atEnd():
                    fragment = fragments.fragment()
                    format_ = fragment.charFormat()
                    font = format_.font().resolve(layout.font())
                    background = format_.background()
                    if any(char.isspace() for char in fragment.text()) and (
                        (
                            background.style() != Qt.BrushStyle.NoBrush
                            and background.color().alpha() > 0
                        )
                        or font.underline()
                        or font.overline()
                        or font.strikeOut()
                    ):
                        # Glyph ink does not guarantee whitespace advances for
                        # backgrounds/decorations. Keep Qt's native layout bound.
                        return self.sceneBoundingRect()
                    fragments += 1
                # QTextDocument owns the text; layout.text() can be empty.
                # Give Qt the block's explicit UTF-16 range, sans separator.
                for run in layout.glyphRuns(0, block.length() - 1):
                    # Bitmap/color fonts need their old layout extent. Asking
                    # Qt for an absent outline can also poison native glyph
                    # painting; inspect tables before calling pathForGlyph.
                    # CBLC/EBLC/CPAL are indexes/palettes, not bitmap payloads.
                    if any(
                        run.rawFont().fontTable(tag)
                        for tag in ("CBLC", "EBLC", "CPAL", "sbix", "SVG ")
                    ):
                        return self.sceneBoundingRect()
            block = block.next()
        # Picking and editing continue to use the unchanged layout rectangle.
        return note_paint_scene_path(self).boundingRect()

    def set_outline_mode(self, enabled: bool) -> None:
        self._outline_mode = bool(enabled)
        self.update()

    def export_list_marker_runs(self) -> Iterator[tuple[str, QFont, QColor]]:
        """Expose native automatic numbering with the exact font used on export."""
        document = self.document()
        assert document is not None
        block = document.begin()
        while block.isValid():
            text_list = block.textList()
            if text_list is not None and text_list.format().style() not in {
                QTextListFormat.Style.ListDisc,
                QTextListFormat.Style.ListCircle,
                QTextListFormat.Style.ListSquare,
            }:
                brush = block.charFormat().foreground()
                color = (
                    self.defaultTextColor()
                    if brush.style() == Qt.BrushStyle.NoBrush
                    else brush.color()
                )
                yield (
                    text_list.itemText(block),
                    self._list_marker_font(block),
                    color,
                )
            block = block.next()

    def _list_marker_font(self, block: QTextBlock) -> QFont:
        document = self.document()
        assert document is not None
        font = block.charFormat().font().resolve(document.defaultFont())
        # Qt draws list numbers directly, without the text-outline format. A
        # resolved pixel font keeps its native em size on the 72-dpi SVG device
        # too; point fonts would otherwise be reinterpreted at the device DPI.
        font.setPixelSize(round(QRawFont.fromFont(font).pixelSize()))
        return font

    @override
    def paint(self, painter, option, widget=None) -> None:
        native_display = hasattr(self, "_native_caption_device") and not (
            self.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable
        )
        if not (self._outline_mode or native_display):
            super().paint(painter, option, widget)
            return
        # Let Qt outline the rich text itself so shaping and baseline offsets
        # follow the normal paint path. Apply the format to a temporary document
        # to leave the editable text, layout and undo history untouched.
        document = self.document()
        assert document is not None
        outlined = document.clone()
        assert outlined is not None
        # Native captions use a high-resolution layout device to retain
        # fractional point sizes. Cloning does not copy that device.
        device = getattr(self, "_native_caption_device", None)
        if device is not None:
            outlined_layout = outlined.documentLayout()
            assert outlined_layout is not None
            outlined_layout.setPaintDevice(device)
        block = outlined.begin()
        while block.isValid():
            if block.textList() is not None:
                marker_format = QTextCharFormat()
                marker_format.setFont(self._list_marker_font(block))
                QTextCursor(block).mergeBlockCharFormat(marker_format)
            block = block.next()
        cursor = QTextCursor(outlined)
        cursor.select(QTextCursor.SelectionType.Document)
        outline_format = QTextCharFormat()
        # A solid but transparent stroke enables Qt's glyph-path rendering
        # without thickening the visible text.
        outline_format.setTextOutline(QPen(Qt.GlobalColor.transparent))
        cursor.mergeCharFormat(outline_format)
        context = QAbstractTextDocumentLayout.PaintContext()
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Text, self.defaultTextColor())
        context.palette = palette
        layout = outlined.documentLayout()
        assert layout is not None
        painter.save()
        try:
            layout.draw(painter, context)
        finally:
            painter.restore()


class ArrowLabelItem(_NoSelectPaintMixin, ExportTextItem):
    """Export rich arrow labels without a dashed selection rectangle."""


class AtomLabelItem(NoSelectTextItem):
    """Atom label that renders subscripts/superscripts via a shared layout.

    Labels with no typographic runs (a single normal run, e.g. ``N`` or a bare
    charge mark ``+``) fall through to the default QGraphicsTextItem rendering so
    their geometry stays byte-identical to before. Only labels that actually need
    typography (``CH3``, ``CO2Me``, ``NH4+``) switch to custom run painting, with
    geometry sourced from :mod:`chemvas.features.annotations`.
    """

    def __init__(
        self, *args, hit_padding: float = 0.0, hit_radius: float | None = None
    ) -> None:
        super().__init__(*args)
        self._hit_padding = max(0.0, float(hit_padding))
        self._hit_radius = None if hit_radius is None else max(0.0, float(hit_radius))
        self._raw_text = self.toPlainText()
        self._layout: LabelLayout | None = None
        self._typographic = False
        self._outline_mode = False
        self._anchor_element: str | None = None
        self._anchor_at_end = False
        self._stack: tuple[str, int, bool] | None = None
        self._stack_element_rect: QRectF | None = None
        document = self.document()
        if document is not None:
            document.setDocumentMargin(ATOM_LABEL_DOCUMENT_MARGIN)
        self._relayout()

    def set_outline_mode(self, enabled: bool) -> None:
        """When enabled, paint glyphs as vector outlines (for vector export)."""
        enabled = bool(enabled)
        if enabled == self._outline_mode:
            return
        self._outline_mode = enabled
        self.update()

    def set_hit_padding(self, hit_padding: float) -> None:
        self.prepareGeometryChange()
        self._hit_padding = max(0.0, float(hit_padding))

    def set_hit_radius(self, hit_radius: float | None) -> None:
        self.prepareGeometryChange()
        self._hit_radius = None if hit_radius is None else max(0.0, float(hit_radius))

    def set_anchor(self, element: str | None, *, at_end: bool = False) -> None:
        """Anchor the bond attachment on one element glyph inside the label.

        The anchor rectangle describes the painted glyph cell for bond trimming.
        ``label_position_center`` supplies its horizontal center and the native
        baseline reference for positioning; the cell's vertical box center is
        not the atom position. ``at_end`` picks the trailing glyph ("HN").
        """
        self._anchor_element = element or None
        self._anchor_at_end = bool(at_end)
        if self._stack is not None:
            self._stack = None
            self._relayout()
            self.update()

    def set_stack_anchor(
        self, element: str | None, *, hydrogens_below: bool = True
    ) -> None:
        """Anchor on ``element`` and stack its hydrogens on their own line.

        Renders ChemDraw-style vertical hydrides ("N" over "H") for atoms whose
        open side is vertical. The raw text must be an element-first hydride
        label ("NH", "NH2"); anything else falls back to the plain anchor.
        """
        split = split_hydride_label(self._raw_text)
        if element is None or split is None or split[0] != element or split[1] <= 0:
            self.set_anchor(element)
            return
        self._anchor_element = None
        self._anchor_at_end = False
        self._stack = (element, split[1], bool(hydrogens_below))
        self._relayout()
        self.update()

    def _isotope_runs(self):
        if (
            not self._anchor_at_end
            or self._layout is None
            or len(self._layout.runs) != 2
        ):
            return None
        mass, symbol = self._layout.runs
        if (
            mass.role == "super"
            and mass.text.isdecimal()
            and symbol.role == "normal"
            and symbol.text == self._anchor_element
        ):
            return mass, symbol
        return None

    def _run_path(self, run) -> QPainterPath:
        font = self.font()
        if run.role != "normal":
            font = _scaled_font(font, SUB_SCALE)
        margin = self._doc_margin()
        path = QPainterPath()
        path.addText(QPointF(margin + run.x, margin + run.baseline), font, run.text)
        return path

    def isotope_glyph_paths(self) -> tuple[QPainterPath, QPainterPath] | None:
        runs = self._isotope_runs()
        if runs is None:
            return None
        mass, symbol = runs
        return self._run_path(mass), self._run_path(symbol)

    def _anchor_local_rect(self) -> QRectF | None:
        if self._stack_element_rect is not None:
            return QRectF(self._stack_element_rect)
        element = self._anchor_element
        if not element:
            return None
        runs = self._isotope_runs()
        if runs is not None:
            path = self._run_path(runs[1])
            if not path.isEmpty():
                return path.boundingRect()
        # The element always sits at one extreme of the display text ("N" + H, or
        # H + "N" when reversed), so locate it by position. Matching a parsed run
        # by text would miss it, since parse merges adjacent letters ("NH2" -> a
        # single "NH" run) and the element is only part of that run.
        base = self._base_rect()
        margin = self._doc_margin()
        text = self._raw_text
        run_x = 0.0
        if self._typographic and self._layout is not None:
            placed = self._layout.runs
            run = placed[-1 if self._anchor_at_end else 0]
            if self._anchor_at_end and run.role == "sub" and len(placed) > 1:
                # The count of the element itself, as in "H5C6".
                run = placed[-2]
            text, run_x = run.text, run.x
        if not (
            text.endswith(element) if self._anchor_at_end else text.startswith(element)
        ):
            return None
        # Shape the complete painted run: kerning (Ta, Te, Tc, Ts) changes
        # the facing character's advance cell relative to a standalone glyph.
        layout = QTextLayout(text, self.font())
        layout.beginLayout()
        line = layout.createLine()
        layout.endLayout()
        count = len(text.encode("utf-16-le")) // 2
        length = len(element.encode("utf-16-le")) // 2
        start = count - length if self._anchor_at_end else 0
        left = line.cursorToX(start)[0]
        right = line.cursorToX(start + length)[0]
        return QRectF(margin + run_x + left, base.top(), right - left, base.height())

    @property
    def anchor_at_end(self) -> bool:
        """Whether the shared presentation anchors the trailing glyph."""
        return self._anchor_at_end

    def clear_isotope_bond(
        self, dx: float, dy: float, radius: float, *, lift: bool
    ) -> None:
        """Keep the mass outside the terminal stroke envelope in local units."""
        layout = self._layout
        paths = self.isotope_glyph_paths()
        if layout is None or paths is None:
            return
        bounds = paths[0].boundingRect()
        center = paths[1].boundingRect().center()
        # Project both extremes onto the bond normal. A left-hand mass
        # may already clear the strokes on either side of the axis.
        delta = bounds.center() - center
        gap = dx * delta.y() - dy * delta.x()
        extent = (abs(dx) * bounds.height() + abs(dy) * bounds.width()) / 2
        required = radius + extent + 0.01
        if abs(gap) >= required:
            return
        rise = shift = 0.0
        if lift and dx < -0.25:
            rise = (required - gap) / -dx
        elif dy < -0.25:
            shift = (required + gap) / -dy
        else:
            return
        self._move_isotope_mass(-shift, rise)

    def clear_isotope_bonds(
        self, envelopes: list[QPainterPath], *, centered: bool
    ) -> None:
        """Find a small superscript adjustment that clears every incident bond."""
        paths = self.isotope_glyph_paths()
        if paths is None:
            return
        mass, element = paths
        center = element.boundingRect().center()
        ink = glyph_clearance_path(mass).translated(-center.x(), -center.y())
        if not any(path.intersects(ink) for path in envelopes):
            return

        # Only a stacked mass can slide right without crossing the element.
        # Search outward in fractions of a digit height, bounding displacement
        # in crowded sectors where normal bond trimming must take over.
        directions = [(-1.0, 0.0), (0.0, 1.0), (-0.707, 0.707)]
        if centered:
            directions.extend([(1.0, 0.0), (0.707, 0.707)])
        step = ink.boundingRect().height() / 24
        for index in range(1, 37):
            distance = index * step
            for dx, dy in directions:
                candidate = ink.translated(dx * distance, -dy * distance)
                if not any(path.intersects(candidate) for path in envelopes):
                    self._move_isotope_mass(dx * distance, dy * distance)
                    return

    def _move_isotope_mass(self, shift: float, rise: float) -> None:
        layout = self._layout
        if layout is None:
            return
        mass, element = layout.runs
        mass = replace(mass, x=mass.x + max(0.0, shift))
        element = replace(
            element, x=element.x - min(0.0, shift), baseline=element.baseline + rise
        )
        self.prepareGeometryChange()
        self._layout = replace(
            layout,
            width=layout.width + abs(shift),
            height=layout.height + rise,
            runs=(mass, element),
        )
        self.update()

    def raise_isotope_mass(self, *, centered: bool) -> None:
        """Move just the mass in a freshly laid out two-run isotope label."""
        runs = parse_atom_label(self._raw_text)
        if [run.role for run in runs] != ["super", "normal"]:
            return
        measure, ascent, descent, size_pt = self._measure_context()
        layout = place_runs(
            runs,
            measure=measure,
            ascent=ascent,
            descent=descent,
            base_point_size=size_pt,
            super_rise_ratio=0.88 if centered else 0.72,
        )
        if centered:
            mass, element = layout.runs
            mass_width = element.x
            element_width = layout.width - mass_width
            width = max(mass_width, element_width)
            layout = replace(
                layout,
                width=width,
                runs=(
                    replace(mass, x=(width - mass_width) / 2),
                    replace(element, x=(width - element_width) / 2),
                ),
            )
        self.prepareGeometryChange()
        self._layout = layout
        self.update()

    def painted_scene_rect(self) -> QRectF:
        """The text lines alone, without document margin or click padding."""
        margin = self._doc_margin()
        return self.mapRectToScene(
            self._base_rect().adjusted(margin, margin, -margin, -margin)
        )

    def label_advance(self) -> float:
        """Painted line advance in local coordinates, without document margins."""
        if self._typographic and self._layout is not None:
            return self._layout.width
        return QFontMetricsF(self.font()).horizontalAdvance(self._raw_text)

    def anchor_center(self) -> QPointF | None:
        rect = self._anchor_local_rect()
        return rect.center() if rect is not None else None

    def label_position_center(self) -> QPointF:
        """Common atom placement using the actual face's em/descent metrics.

        Native labels center the em above the descender: their baseline is
        (em - descent) / 2 below the atom, not the QTextDocument box center.
        Keep the painter's baseline intact and position the whole item.
        """
        anchor = self._anchor_local_rect()
        center = (anchor if anchor is not None else self._base_rect()).center()
        if anchor is not None and self._isotope_runs() is not None:
            return center
        if self._stack_element_rect is not None:
            baseline = (
                self._stack_element_rect.top() + QFontMetricsF(self.font()).ascent()
            )
        elif self._typographic and self._layout is not None:
            normal = next(
                (run for run in self._layout.runs if run.role == "normal"), None
            )
            if normal is None:
                return center
            baseline = self._doc_margin() + normal.baseline
        else:
            document = self.document()
            if document is None:
                return center
            block = document.begin()
            layout = block.layout()
            if layout is None or not layout.lineCount():
                return center
            line = layout.lineAt(0)
            baseline = layout.position().y() + line.y() + line.ascent()
        raw = QRawFont.fromFont(self.font())
        if raw.isValid() and raw.pixelSize() > 0:
            center.setY(
                baseline - atom_label_baseline_offset(raw.pixelSize(), raw.descent())
            )
        return center

    def anchor_scene_rect(self) -> QRectF | None:
        rect = self._anchor_local_rect()
        return self.mapRectToScene(rect) if rect is not None else None

    @override
    def setPlainText(self, text) -> None:
        self._raw_text = "" if text is None else str(text)
        super().setPlainText(self._raw_text)
        self._anchor_element = None
        self._stack = None
        self._relayout()

    @override
    def setFont(self, font) -> None:
        super().setFont(font)
        self._relayout()

    def _doc_margin(self) -> float:
        doc = self.document()
        return float(doc.documentMargin()) if doc is not None else 0.0

    def _measure_context(
        self,
    ) -> tuple[Callable[[str, float], float], float, float, float]:
        font = self.font()
        base_fm = QFontMetricsF(font)
        sub_fm = QFontMetricsF(_scaled_font(font, SUB_SCALE))
        size_pt = font.pointSizeF()
        if size_pt <= 0:
            px = font.pixelSize()
            size_pt = float(px) if px > 0 else 12.0

        def measure(text: str, point_size: float) -> float:
            metrics = sub_fm if point_size < size_pt else base_fm
            return metrics.horizontalAdvance(text)

        return measure, base_fm.ascent(), base_fm.descent(), size_pt

    def _relayout(self) -> None:
        self.prepareGeometryChange()
        self._stack_element_rect = None
        if self._stack is not None:
            element, h_count, hydrogens_below = self._stack
            measure, ascent, descent, size_pt = self._measure_context()
            layout, element_box = place_hydride_stack(
                element,
                h_count,
                hydrogens_below=hydrogens_below,
                measure=measure,
                ascent=ascent,
                descent=descent,
                base_point_size=size_pt,
                cap_height=QFontMetricsF(self.font()).capHeight(),
            )
            self._layout = layout
            self._typographic = True
            margin = self._doc_margin()
            box_x, box_y, box_w, box_h = element_box
            self._stack_element_rect = QRectF(
                margin + box_x, margin + box_y, box_w, box_h
            )
            return
        runs = parse_atom_label(self._raw_text)
        if not any(run.role != "normal" for run in runs):
            self._layout = None
            self._typographic = False
            return
        measure, ascent, descent, size_pt = self._measure_context()
        self._layout = place_runs(
            runs,
            measure=measure,
            ascent=ascent,
            descent=descent,
            base_point_size=size_pt,
        )
        self._typographic = True

    def _base_rect(self) -> QRectF:
        if self._typographic and self._layout is not None:
            margin = self._doc_margin()
            return QRectF(
                0.0,
                0.0,
                self._layout.width + 2.0 * margin,
                self._layout.height + 2.0 * margin,
            )
        return super().boundingRect()

    @override
    def boundingRect(self):
        return QRectF(
            *label_bounding_rect(
                self._base_rect().getRect(), self._hit_padding, self._hit_radius
            )
        )

    def layout_scene_bounding_rect(self) -> QRectF:
        """Text layout without the pick halo, retained for annotation placement."""
        return self.mapRectToScene(self._base_rect())

    def export_scene_glyph_path(self) -> QPainterPath:
        if (
            not self.isVisible()
            or self.effectiveOpacity() <= 0.0
            or self.defaultTextColor().alphaF() <= 0.0
        ):
            return QPainterPath()
        return self.mapToScene(self.glyph_path())

    def export_scene_bounding_rect(self) -> QRectF:
        return self.export_scene_glyph_path().boundingRect()

    @override
    def shape(self) -> QPainterPath:
        path = QPainterPath()
        # Document margins are paint/layout bounds, not a click target. Keep
        # every visible run (including long aliases and stacked hydrogens)
        # pickable without covering the neighbouring bond with that margin.
        ink = self.glyph_path()
        if not ink.isEmpty():
            path.addRect(ink.boundingRect())
        if self._hit_radius is not None and self._hit_radius > 0.0:
            center = self.anchor_center() or self._base_rect().center()
            path.addEllipse(center, self._hit_radius, self._hit_radius)
        path.setFillRule(Qt.FillRule.WindingFill)
        return path

    @override
    def contains(self, point: QPointF) -> bool:
        # QGraphicsTextItem tests its document rectangle instead of shape().
        return self.shape().contains(point)

    @override
    def paint(self, painter, option, widget=None) -> None:
        if self._outline_mode:
            self._paint_outlined(painter)
            return
        if not self._typographic or self._layout is None:
            super().paint(painter, option, widget)
            return
        option = QStyleOptionGraphicsItem(option)
        option.state &= ~QStyle.StateFlag.State_Selected
        painter.save()
        painter.setPen(QPen(self.defaultTextColor()))
        font = self.font()
        sub_font = _scaled_font(font, SUB_SCALE)
        margin = self._doc_margin()
        for run in self._layout.runs:
            painter.setFont(font if run.role == "normal" else sub_font)
            painter.drawText(QPointF(margin + run.x, margin + run.baseline), run.text)
        painter.restore()

    def glyph_path(self) -> QPainterPath:
        """Painted glyph outlines in local coordinates, excluding hit padding.

        Shared with outlined export; typography, anchors and stacked hydrides
        retain their existing layout. The caller may map this to scene space.
        """
        path = QPainterPath()
        text = self._raw_text
        if not text:
            return path
        if self._typographic and self._layout is not None:
            for run in self._layout.runs:
                path.addPath(self._run_path(run))
        else:
            # Plain labels paint via QTextDocument's device metrics. addText()
            # uses design metrics and can place native Windows glyphs differently.
            return _text_document_paint_path(self)
        return path

    def _paint_outlined(self, painter) -> None:
        path = self.glyph_path()
        if path.isEmpty():
            return
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.defaultTextColor())
        painter.drawPath(path)
        painter.restore()
