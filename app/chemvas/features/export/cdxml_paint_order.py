"""Relative paint order for straight strokes overlapping opaque filled rectangles."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from chemvas.domain.points import point_bounds

from .cdxml_consumer_scene import numbers

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET


_MIN_EDGE_LENGTH = 1e-12
_OVERLAP_TOLERANCE = 1e-8


def line_overlaps_filled_rectangle(
    arrow: ET.Element, rectangle: ET.Element, width: str
) -> bool:
    """Positive-area overlap of the flat-capped stroke and the rectangle fill."""
    return polygon_overlaps_box(line_polygon(arrow, width), fill_bounds(rectangle))


def fill_bounds(rectangle: ET.Element) -> tuple[float, ...]:
    return numbers(rectangle.get("BoundingBox", ""), 4, context="paint")


def line_polygon(arrow: ET.Element, width: str) -> list[tuple[float, float]]:
    """Painted shaft, empty for a degenerate line."""
    tx, ty, _ = numbers(arrow.get("Tail3D", ""), 3, context="paint")
    hx, hy, _ = numbers(arrow.get("Head3D", ""), 3, context="paint")
    stroke = numbers(width, 1, context="paint")[0]
    return _stroke_polygon(tx, ty, hx, hy, stroke) or []


def _stroke_polygon(
    tx: float, ty: float, hx: float, hy: float, stroke: float
) -> list[tuple[float, float]] | None:
    """Flat-capped shaft used for arrow lines and centered bond strokes."""
    length = math.hypot(hx - tx, hy - ty)
    if stroke <= 0 or length <= _MIN_EDGE_LENGTH:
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
    *,
    bounds: tuple[float, float, float, float] | None = None,
) -> bool:
    """Positive-area overlap of a convex polygon and an axis-aligned rectangle."""
    if len(polygon) < 3:
        return False
    left, top, right, bottom = rect
    if left > right:
        left, right = right, left
    if top > bottom:
        top, bottom = bottom, top
    if right <= left or bottom <= top:
        return False
    # The box edge normals are the coordinate axes. Test each once before
    # projecting onto polygon normals, preserving the short-edge cutoff.
    if bounds is None:
        bounds = point_bounds(polygon)
        assert bounds is not None
    x_min, y_min, x_max, y_max = bounds
    if (
        bottom - top > _MIN_EDGE_LENGTH
        and min(right, x_max) - max(left, x_min) <= _OVERLAP_TOLERANCE
    ):
        return False
    if (
        right - left > _MIN_EDGE_LENGTH
        and min(bottom, y_max) - max(top, y_min) <= _OVERLAP_TOLERANCE
    ):
        return False
    for index, q in enumerate(polygon):
        p = polygon[index - 1]
        ax, ay = -(q[1] - p[1]), q[0] - p[0]
        size = math.hypot(ax, ay)
        if size <= _MIN_EDGE_LENGTH:
            continue
        ax, ay = ax / size, ay / size
        # The signs of the normal select opposite corners at the two
        # extremes of the box projection.
        near_x, far_x = (left, right) if ax >= 0 else (right, left)
        near_y, far_y = (top, bottom) if ay >= 0 else (bottom, top)
        box_min = near_x * ax + near_y * ay
        box_max = far_x * ax + far_y * ay
        projections = [x * ax + y * ay for x, y in polygon]
        if (
            min(max(projections), box_max) - max(min(projections), box_min)
            <= _OVERLAP_TOLERANCE
        ):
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
