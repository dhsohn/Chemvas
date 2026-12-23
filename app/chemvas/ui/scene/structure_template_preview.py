"""Skeletal chemical diagram of a structure template.

The drawing is computed from the template's own atom and bond data, so the
preview shows exactly what insertion will place on the canvas: the stored Kekulé
bond orders, every heteroatom and each explicit hydrogen. Carbon is left
unlabelled, bonds stop at atom labels, and a double bond puts its second line
inside the ring it belongs to (or centres it on a terminal bond such as C=O).

Painting goes through ``QPainter`` in device-independent coordinates, so the
widget and ``render_structure_template_pixmap`` stay sharp at any device pixel
ratio.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPen,
    QPixmap,
    QTextOption,
)
from PyQt6.QtWidgets import QSizePolicy, QWidget

from chemvas.shell.palette import PALETTE

if TYPE_CHECKING:
    from PyQt6.QtGui import QPaintEvent

    from chemvas.domain.structure_templates import StructureTemplate

# Heteroatom label colours, chosen to stay legible on white; on a dark
# background they are lightened.
_ELEMENT_COLORS = {
    "N": "#2f4fd6",
    "O": "#d6291f",
    "S": "#a8800a",
    "P": "#d46a00",
    "Cl": "#1b9a3c",
    "Br": "#a1352a",
    "Si": "#7a5c3e",
    "H": "#6b7280",
}
_DARK_BACKGROUND_LIGHTNESS = 128
_DARK_BACKGROUND_LIFT = 160

_MAX_BOND_PX = 64.0
# Template units kept clear around the atoms for label overhang.
_LABEL_MARGIN = 0.35
_LABEL_SIZE = 0.48
_LABEL_PADDING = 0.2
_LINE_WIDTH = 0.065
_MIN_LINE_WIDTH = 1.2
_MULTIPLE_BOND_GAP = 0.16
_MAX_RING_SIZE = 8
_FALLBACK_TRIM = 1.0 / math.tan(math.radians(60.0))

_CARD_PADDING = 18.0
_CARD_RADIUS = 10.0
_PIXMAP_PADDING = 6.0

Segment = tuple[QPointF, QPointF]


@dataclass(frozen=True, slots=True)
class _Label:
    text: str
    box: QRectF
    baseline: QPointF
    color: QColor


def _readable(color: QColor, background: QColor) -> QColor:
    if background.lightness() < _DARK_BACKGROUND_LIGHTNESS:
        return color.lighter(_DARK_BACKGROUND_LIFT)
    return color


def _along(start: QPointF, end: QPointF, fraction: float) -> QPointF:
    return QPointF(
        start.x() + (end.x() - start.x()) * fraction,
        start.y() + (end.y() - start.y()) * fraction,
    )


def _entry_fraction(outer: QPointF, inner: QPointF, box: QRectF) -> float:
    """Fraction of ``outer``→``inner`` at which the segment enters ``box``.

    ``1.0`` when the segment misses the box, so nothing is trimmed.
    """
    first, last = 0.0, 1.0
    for origin, delta, low, high in (
        (outer.x(), inner.x() - outer.x(), box.left(), box.right()),
        (outer.y(), inner.y() - outer.y(), box.top(), box.bottom()),
    ):
        if abs(delta) < 1e-9:
            if not low <= origin <= high:
                return 1.0
            continue
        near, far = (low - origin) / delta, (high - origin) / delta
        first = max(first, min(near, far))
        last = min(last, max(near, far))
        if first > last:
            return 1.0
    return first


def _trim_to_labels(
    segment: Segment, start_box: QRectF | None, end_box: QRectF | None
) -> Segment | None:
    """Cut the segment where it meets an atom label; ``None`` if nothing is left."""
    start, end = segment
    first = 0.0 if start_box is None else 1.0 - _entry_fraction(end, start, start_box)
    last = 1.0 if end_box is None else _entry_fraction(start, end, end_box)
    if last - first <= 1e-6:
        return None
    return _along(start, end, first), _along(start, end, last)


def _neighbours(template: StructureTemplate) -> list[list[int]]:
    neighbours: list[list[int]] = [[] for _ in template.atoms]
    for bond in template.bonds:
        neighbours[bond.a].append(bond.b)
        neighbours[bond.b].append(bond.a)
    return neighbours


def _smallest_ring(
    template: StructureTemplate, bond_index: int, neighbours: list[list[int]]
) -> list[int] | None:
    """Atoms of the shortest cycle through the bond, if it is a small ring."""
    bond = template.bonds[bond_index]
    came_from: dict[int, int | None] = {bond.a: None}
    queue = deque([bond.a])
    while queue:
        atom = queue.popleft()
        for other in neighbours[atom]:
            if other in came_from or (atom == bond.a and other == bond.b):
                continue
            came_from[other] = atom
            if other == bond.b:
                ring: list[int] = []
                walker: int | None = other
                while walker is not None:
                    ring.append(walker)
                    walker = came_from[walker]
                return ring if len(ring) <= _MAX_RING_SIZE else None
            queue.append(other)
    return None


def _shifted(segment: Segment, normal: QPointF, distance: float) -> Segment:
    dx, dy = normal.x() * distance, normal.y() * distance
    start, end = segment
    return QPointF(start.x() + dx, start.y() + dy), QPointF(end.x() + dx, end.y() + dy)


def _shortened(segment: Segment, distance: float) -> Segment:
    start, end = segment
    length = math.hypot(end.x() - start.x(), end.y() - start.y())
    if length <= 2.0 * distance:
        return segment
    fraction = distance / length
    return _along(start, end, fraction), _along(start, end, 1.0 - fraction)


def _side_of(normal: QPointF, origin: QPointF, point: QPointF) -> float:
    return normal.x() * (point.x() - origin.x()) + normal.y() * (point.y() - origin.y())


def _double_bond_side(
    template: StructureTemplate,
    bond_index: int,
    points: list[QPointF],
    neighbours: list[list[int]],
    normal: QPointF,
) -> tuple[float, float]:
    """Side (±1, or 0 for centred) of the second line and its end trim factor."""
    bond = template.bonds[bond_index]
    middle = _along(points[bond.a], points[bond.b], 0.5)
    ring = _smallest_ring(template, bond_index, neighbours)
    if ring is not None:
        center = QPointF(
            sum(points[atom].x() for atom in ring) / len(ring),
            sum(points[atom].y() for atom in ring) / len(ring),
        )
        interior = math.pi * (len(ring) - 2) / len(ring)
        side = 1.0 if _side_of(normal, middle, center) > 0 else -1.0
        return side, 1.0 / math.tan(interior / 2.0)
    others = [
        [atom for atom in neighbours[end] if atom not in (bond.a, bond.b)]
        for end in (bond.a, bond.b)
    ]
    if not all(others):
        return 0.0, 0.0
    sides = [
        _side_of(normal, middle, points[atom]) for group in others for atom in group
    ]
    if all(side > 0 for side in sides):
        return 1.0, _FALLBACK_TRIM
    if all(side < 0 for side in sides):
        return -1.0, _FALLBACK_TRIM
    return 0.0, 0.0


def _bond_segments(
    template: StructureTemplate,
    bond_index: int,
    points: list[QPointF],
    neighbours: list[list[int]],
    gap: float,
) -> list[Segment]:
    bond = template.bonds[bond_index]
    main = (points[bond.a], points[bond.b])
    length = math.hypot(main[1].x() - main[0].x(), main[1].y() - main[0].y())
    if bond.order <= 1 or length == 0.0:
        return [main]
    normal = QPointF(
        -(main[1].y() - main[0].y()) / length, (main[1].x() - main[0].x()) / length
    )
    if bond.order == 2:
        side, trim = _double_bond_side(template, bond_index, points, neighbours, normal)
        if side != 0.0:
            inner = _shortened(_shifted(main, normal, side * gap), gap * trim)
            return [main, inner]
        return [_shifted(main, normal, -gap / 2.0), _shifted(main, normal, gap / 2.0)]
    count = bond.order
    return [
        _shifted(main, normal, (index - (count - 1) / 2.0) * gap)
        for index in range(count)
    ]


def _labels(
    template: StructureTemplate,
    points: list[QPointF],
    font: QFont,
    background: QColor,
    ink: QColor,
) -> dict[int, _Label]:
    metrics = QFontMetricsF(font)
    cap = metrics.capHeight()
    padding = _LABEL_PADDING * font.pixelSize()
    labels: dict[int, _Label] = {}
    for index, atom in enumerate(template.atoms):
        if atom.element == "C":
            continue
        width = metrics.horizontalAdvance(atom.element)
        point = points[index]
        color = _ELEMENT_COLORS.get(atom.element)
        labels[index] = _Label(
            atom.element,
            QRectF(
                point.x() - width / 2.0 - padding,
                point.y() - cap / 2.0 - padding,
                width + 2.0 * padding,
                cap + 2.0 * padding,
            ),
            QPointF(point.x() - width / 2.0, point.y() + cap / 2.0),
            ink if color is None else _readable(QColor(color), background),
        )
    return labels


def paint_structure_template(
    painter: QPainter,
    template: StructureTemplate,
    target: QRectF,
    *,
    ink: QColor,
    background: QColor,
    font: QFont | None = None,
    minimum_stroke: float = _MIN_LINE_WIDTH,
) -> None:
    """Draw ``template`` fitted and centred inside ``target``.

    ``background`` only picks label contrast; the caller fills it.
    """
    left, top, right, bottom = template.bounds()
    scale = min(
        target.width() / (right - left + 2.0 * _LABEL_MARGIN),
        target.height() / (bottom - top + 2.0 * _LABEL_MARGIN),
        _MAX_BOND_PX,
    )
    if scale <= 0.0:
        return
    center = target.center()
    middle_x, middle_y = (left + right) / 2.0, (top + bottom) / 2.0
    points = [
        QPointF(
            center.x() + (atom.x - middle_x) * scale,
            center.y() + (atom.y - middle_y) * scale,
        )
        for atom in template.atoms
    ]
    label_font = QFont(font) if font is not None else QFont()
    label_font.setPixelSize(max(round(scale * _LABEL_SIZE), 7))
    label_font.setWeight(QFont.Weight.DemiBold)
    labels = _labels(template, points, label_font, background, ink)
    neighbours = _neighbours(template)

    painter.save()
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        pen = QPen(
            ink,
            max(scale * _LINE_WIDTH, minimum_stroke),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        for bond_index, bond in enumerate(template.bonds):
            start_label = labels.get(bond.a)
            end_label = labels.get(bond.b)
            for segment in _bond_segments(
                template, bond_index, points, neighbours, scale * _MULTIPLE_BOND_GAP
            ):
                trimmed = _trim_to_labels(
                    segment,
                    None if start_label is None else start_label.box,
                    None if end_label is None else end_label.box,
                )
                if trimmed is not None:
                    painter.drawLine(trimmed[0], trimmed[1])
        painter.setFont(label_font)
        for label in labels.values():
            painter.setPen(label.color)
            painter.drawText(label.baseline, label.text)
    finally:
        painter.restore()


def render_structure_template_pixmap(
    template: StructureTemplate,
    size: QSize,
    *,
    device_pixel_ratio: float = 1.0,
    ink: QColor | None = None,
    background: QColor | None = None,
) -> QPixmap:
    """Thumbnail of ``size`` logical pixels, backed by ``size * ratio`` pixels."""
    ink_color = QColor("#232322") if ink is None else ink
    background_color = QColor("#ffffff") if background is None else background
    pixmap = QPixmap(
        max(round(size.width() * device_pixel_ratio), 1),
        max(round(size.height() * device_pixel_ratio), 1),
    )
    pixmap.setDevicePixelRatio(device_pixel_ratio)
    pixmap.fill(background_color)
    painter = QPainter(pixmap)
    try:
        # Lay out labels before shrinking the drawing. At list-icon sizes a
        # minimum-size font would otherwise mask bonds between heteroatoms.
        factor = max(1.0, 160.0 / max(1, min(size.width(), size.height())))
        painter.scale(1 / factor, 1 / factor)
        padding = _PIXMAP_PADDING * factor
        paint_structure_template(
            painter,
            template,
            QRectF(0.0, 0.0, size.width() * factor, size.height() * factor).adjusted(
                padding, padding, -padding, -padding
            ),
            minimum_stroke=max(_MIN_LINE_WIDTH, 0.7 * factor),
            ink=ink_color,
            background=background_color,
        )
    finally:
        painter.end()
    return pixmap


class StructureTemplatePreview(QWidget):
    """Card that draws the template currently chosen in the dialog."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._template: StructureTemplate | None = None
        self.setMinimumSize(200, 190)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Structure preview")
        self._describe()

    def template(self) -> StructureTemplate | None:
        return self._template

    def set_template(self, template: StructureTemplate | None) -> None:
        if template == self._template:
            return
        self._template = template
        self._describe()
        self.update()

    def _describe(self) -> None:
        template = self._template
        self.setAccessibleDescription(
            "No structure selected."
            if template is None
            else f"{template.name}, {template.formula}"
        )

    @override
    def sizeHint(self) -> QSize:
        return QSize(260, 240)

    @override
    def paintEvent(self, a0: QPaintEvent | None) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            background = QColor(PALETTE["surface_input"])
            card = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            painter.setPen(QPen(QColor(PALETTE["border_strong"]), 1.0))
            painter.setBrush(background)
            painter.drawRoundedRect(card, _CARD_RADIUS, _CARD_RADIUS)
            if self._template is None:
                painter.setPen(QColor(PALETTE["text_muted"]))
                option = QTextOption(Qt.AlignmentFlag.AlignCenter)
                option.setWrapMode(QTextOption.WrapMode.WordWrap)
                painter.drawText(card, "Select a structure to preview it", option)
                return
            paint_structure_template(
                painter,
                self._template,
                card.adjusted(
                    _CARD_PADDING, _CARD_PADDING, -_CARD_PADDING, -_CARD_PADDING
                ),
                ink=QColor(PALETTE["text"]),
                background=background,
                font=self.font(),
            )
        finally:
            painter.end()


__all__ = [
    "StructureTemplatePreview",
    "paint_structure_template",
    "render_structure_template_pixmap",
]
