"""Relative paint order for straight strokes overlapping opaque filled rectangles."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET


def _coordinates(value: str, count: int) -> tuple[float, ...]:
    try:
        result = tuple(map(float, value.split()))
    except ValueError as exc:
        raise ValueError("CDXML paint geometry must be numeric") from exc
    if len(result) != count or not all(math.isfinite(n) for n in result):
        raise ValueError("CDXML paint geometry must be finite")
    return result


def line_overlaps_filled_rectangle(
    arrow: ET.Element, rectangle: ET.Element, width: str
) -> bool:
    """Positive-area overlap of the flat-capped stroke and the rectangle fill."""
    tx, ty, _ = _coordinates(arrow.get("Tail3D", ""), 3)
    hx, hy, _ = _coordinates(arrow.get("Head3D", ""), 3)
    stroke = _coordinates(width, 1)[0]
    return stroke_overlaps_box(
        tx, ty, hx, hy, stroke, _coordinates(rectangle.get("BoundingBox", ""), 4)
    )


def _stroke_polygon(
    tx: float, ty: float, hx: float, hy: float, stroke: float
) -> list[tuple[float, float]] | None:
    """Flat-capped shaft used for arrow lines and centered bond strokes."""
    length = math.hypot(hx - tx, hy - ty)
    if stroke <= 0 or length <= 1e-12:
        return None
    nx = -(hy - ty) * stroke / (2 * length)
    ny = (hx - tx) * stroke / (2 * length)
    return [
        (tx + nx, ty + ny),
        (hx + nx, hy + ny),
        (hx - nx, hy - ny),
        (tx - nx, ty - ny),
    ]


def polygon_overlaps_box(
    polygon: tuple[tuple[float, float], ...] | list[tuple[float, float]],
    rect: tuple[float, ...],
) -> bool:
    """Positive-area overlap of a convex polygon and an axis-aligned rectangle."""
    if len(polygon) < 3:
        return False
    x1, y1, x2, y2 = rect
    left, right = sorted((x1, x2))
    top, bottom = sorted((y1, y2))
    if right <= left or bottom <= top:
        return False
    box = [(left, top), (right, top), (right, bottom), (left, bottom)]
    # Separating-axis test avoids false overlap from a diagonal's bounding box.
    for shape in (polygon, box):
        for index, q in enumerate(shape):
            p = shape[index - 1]
            ax, ay = -(q[1] - p[1]), q[0] - p[0]
            size = math.hypot(ax, ay)
            if size <= 1e-12:
                continue
            ax, ay = ax / size, ay / size
            a = [x * ax + y * ay for x, y in polygon]
            b = [x * ax + y * ay for x, y in box]
            if min(max(a), max(b)) - max(min(a), min(b)) <= 1e-8:
                return False
    return True


def stroke_overlaps_box(
    tx: float, ty: float, hx: float, hy: float, stroke: float, rect: tuple[float, ...]
) -> bool:
    """A straight flat-capped stroke and an axis-aligned rectangle."""
    polygon = _stroke_polygon(tx, ty, hx, hy, stroke)
    if polygon is None:
        return False
    return polygon_overlaps_box(polygon, rect)


def validate_relative_order(
    source_line: ET.Element,
    source_fill: ET.Element,
    native_line: ET.Element,
    native_fill: ET.Element,
) -> None:
    """Z may be renumbered, but an overlapping pair cannot swap or become tied."""
    try:
        old = int(source_line.get("Z", "0")) - int(source_fill.get("Z", "0"))
        new = int(native_line.get("Z", "0")) - int(native_fill.get("Z", "0"))
    except ValueError as exc:
        raise ValueError("CDXML paint order must use integer Z values") from exc
    if old == 0 or new == 0 or (old > 0) != (new > 0):
        raise ValueError("CDXML consumer reference changed overlapping paint order")
