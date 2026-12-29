"""Native CDXML arrow and ellipse geometry, shared by import and clearance."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Callable, Iterator

Point = tuple[float, float]


class DegenerateArrowError(ValueError):
    """An equilibrium arrow needs a nonzero direction."""


def ellipse_axes(
    element: ET.Element,
    point3: Callable[[str], Point],
    bounds: tuple[Point, Point] | None = None,
) -> tuple[Point, Point, Point]:
    """Return the center, major-axis end, and minor-axis end.

    Center3D stores the axes explicitly. Otherwise ``bounds`` is the
    BoundingBox pair (major-axis endpoint, center), and the minor axis is
    that offset turned a quarter turn. BoundingBox="20 10 10 10" is the
    circle covering [0, 20] squared.
    """
    if "Center3D" in element.attrib:
        return (
            point3("Center3D"),
            point3("MajorAxisEnd3D"),
            point3("MinorAxisEnd3D"),
        )
    if bounds is None:
        raise ValueError("legacy ellipse is missing BoundingBox")
    major, center = bounds
    dx, dy = major[0] - center[0], major[1] - center[1]
    return center, major, (center[0] - dy, center[1] + dx)


def ellipse_bounds(
    center: Point, major: Point, minor: Point, pad: float = 0.0
) -> tuple[float, float, float, float]:
    """Axis-aligned extent of the ellipse, expanded by ``pad``."""
    cx, cy = center
    ux, uy = major[0] - cx, major[1] - cy
    vx, vy = minor[0] - cx, minor[1] - cy
    dx = math.hypot(ux, vx) + pad
    dy = math.hypot(uy, vy) + pad
    return (cx - dx, cy - dy, cx + dx, cy + dy)


def bold_graphic(e: ET.Element, *, curve_flags: int = 0) -> bool:
    if curve_flags & 4:
        return True
    for key in ("LineType", "RectangleType", "OvalType"):
        value = e.get(key)
        if value and "Bold" in value.split():
            return True
    return False


def arrow_head(
    e: ET.Element,
    width: float,
    number: Callable[[str, str], float],
    tip: Point,
    prev: Point,
    kind: str = "Full",
) -> Iterator[tuple[list[Point], bool]]:
    dx, dy = tip[0] - prev[0], tip[1] - prev[1]
    length = math.hypot(dx, dy)
    if not length:
        return
    ux, uy = dx / length, dy / length
    size = number("HeadSize", "600") * width / 100
    spread = number("ArrowheadWidth", "200") * width / 100
    base = tip[0] - size * ux, tip[1] - size * uy
    left = base[0] + spread * uy, base[1] - spread * ux
    right = base[0] - spread * uy, base[1] + spread * ux
    solid = e.get("ArrowheadType", "Solid") == "Solid"
    if kind in ("HalfLeft", "HalfRight"):
        wing = left if kind == "HalfLeft" else right
        yield [tip, wing, base] if solid else [tip, wing], solid
    else:
        yield [left, tip, right], solid


def arrow_paths(
    e: ET.Element,
    width: float,
    number: Callable[[str, str], float],
    point3: Callable[[str], Point],
) -> Iterator[tuple[list[Point], bool]]:
    """Yield open strokes and closed filled heads in paint order."""
    tail, tip = (point3("Tail3D"), point3("Head3D"))
    angle = number("AngularSize", "0")
    if angle:
        center = point3("Center3D")
        radius = math.dist(tail, center)
        start = math.atan2(tail[1] - center[1], tail[0] - center[0])
        # CDXML angles are counterclockwise in Cartesian coordinates;
        # canvas y grows downward, so the visible sweep has the opposite sign.
        delta = -math.radians(angle)
        curve = [
            (
                center[0] + radius * math.cos(start + delta * i / 96),
                center[1] + radius * math.sin(start + delta * i / 96),
            )
            for i in range(97)
        ]
    else:
        curve = [tail, tip]
    head_kind = e.get("ArrowheadHead", "None")
    tail_kind = e.get("ArrowheadTail", "None")
    if head_kind.startswith("Half") and tail_kind.startswith("Half"):
        length = math.dist(tail, tip)
        if not length:
            raise DegenerateArrowError("zero-length equilibrium arrow")
        gap = max(
            width * 3,
            number("ArrowShaftSpacing", "300") * width / 100,
        )
        nx, ny = (
            -(tip[1] - tail[1]) / length * gap / 2,
            (tip[0] - tail[0]) / length * gap / 2,
        )
        upper, lower = [], []
        for i, p in enumerate(curve):
            if angle:
                prev, following = (
                    curve[max(0, i - 1)],
                    curve[min(len(curve) - 1, i + 1)],
                )
                distance = math.dist(prev, following)
                if not distance:
                    raise DegenerateArrowError("zero-length equilibrium tangent")
                nx = -(following[1] - prev[1]) / distance * gap / 2
                ny = (following[0] - prev[0]) / distance * gap / 2
            side = -1 if head_kind == "HalfLeft" else 1
            upper.append((p[0] + side * nx, p[1] + side * ny))
            lower.append((p[0] - side * nx, p[1] - side * ny))
        yield upper, False
        yield lower, False
        yield from arrow_head(e, width, number, upper[-1], upper[-2], head_kind)
        yield from arrow_head(e, width, number, lower[0], lower[1], tail_kind)
        return
    yield curve, False
    if head_kind != "None":
        yield from arrow_head(e, width, number, curve[-1], curve[-2], head_kind)
    if tail_kind != "None":
        yield from arrow_head(e, width, number, curve[0], curve[1], tail_kind)
