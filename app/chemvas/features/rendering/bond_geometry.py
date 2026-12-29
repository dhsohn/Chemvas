from __future__ import annotations

import math
from typing import Any

from .bond_style import DOUBLE_STYLE_OUTER

LineSegment = tuple[float, float, float, float]
Point2D = tuple[float, float]

# Puts the furthest meeting point where a neighbor at 150 degrees has it.
_FURTHEST_MEETING = 2.0 * math.sqrt(3.0)


def normalize_3d(dx: float, dy: float, dz: float) -> tuple[float, float, float] | None:
    """Unit vector of ``(dx, dy, dz)``, or ``None`` for a degenerate length.

    Bond geometry owns it so this module stays free of Qt: the selection
    package imports it from here, and nothing here imports selection.
    """
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length <= 1e-9:
        return None
    return (dx / length, dy / length, dz / length)


def offset_segment(
    segment: LineSegment, nx: float, ny: float, offset: float
) -> LineSegment:
    x1, y1, x2, y2 = segment
    ox = nx * offset
    oy = ny * offset
    return (x1 + ox, y1 + oy, x2 + ox, y2 + oy)


def meeting_cotangent(cosine: float) -> float:
    """How far a line beside the axis runs before it meets a neighbor's line.

    ``cosine`` is that of the angle between the bond, seen from the shared atom,
    and the neighbor. The result is in units of the line's distance from the
    axis; a negative one lies past the atom. It is exact up to 150 degrees and
    falls back to zero as the neighbor straightens out, where the crossing would
    run away along the bond.
    """
    sine = math.sqrt(max(0.0, 1.0 - cosine * cosine))
    if sine <= 1e-9:
        return 0.0
    return max(cosine / sine, -_FURTHEST_MEETING * sine)


def _bisector_cotangent(cosine: float) -> float:
    return math.sqrt((1.0 + cosine) / (1.0 - cosine))


def endpoint_cotangent(
    axis: Point2D,
    normal: Point2D,
    vectors: tuple[Point2D, ...],
    *,
    meeting: bool = False,
) -> float | None:
    """Where a stroke on this side ends, as a cotangent, among its neighbors.

    A stroke beside a full-length one stops at the bisector (the half-angle
    cotangent); one of a centered pair ends on the neighbor itself.
    """
    if not vectors:
        return None
    length = math.hypot(*axis)
    if length <= 1e-9:
        return None
    return _endpoint_cotangent(axis, length, normal, vectors, meeting=meeting)


def _endpoint_cotangent(
    axis: Point2D,
    length: float,
    normal: Point2D,
    vectors: tuple[Point2D, ...],
    *,
    meeting: bool,
) -> float | None:
    """Evaluate one endpoint with a known nondegenerate axis length."""
    dx, dy = axis
    nx, ny = normal
    # Both cotangents grow with the cosine, so the neighbor nearest the bond
    # decides. Choosing it first keeps the near-straight fallback of another
    # neighbor from overriding it.
    nearest: float | None = None
    for vx, vy in vectors:
        distance = math.hypot(vx, vy)
        if distance <= 1e-9 or vx * nx + vy * ny <= 1e-9:
            continue
        cosine = max(-1.0, min(1.0, (dx * vx + dy * vy) / (length * distance)))
        if cosine < 1.0 - 1e-9 and (nearest is None or cosine > nearest):
            nearest = cosine
    if nearest is None:
        return None
    if meeting:
        return meeting_cotangent(nearest)
    return _bisector_cotangent(nearest)


def miter_cotangent(
    axis: Point2D, normal: Point2D, vectors: tuple[Point2D, ...]
) -> float:
    """Outer-perimeter miter cotangent at one stroke endpoint.

    Multi-bond junctions with neighbors on both sides of the stroke have no
    exposed reflex outer corner and end flat so acute pairs cannot shoot a
    spike past the vertex. When all neighbors lie on one side, the outer
    edge meets the furthest perimeter neighbor (smallest cotangent). A
    centered double bond leaves the vertex to its neighbors, so it is not one.
    """
    vx, vy = axis
    nx, ny = normal
    length = math.hypot(vx, vy)
    if length <= 1e-9:
        return 0.0
    furthest: float | None = None
    sign = 0.0
    for ux, uy in vectors:
        dist = math.hypot(ux, uy)
        if dist <= 1e-9:
            continue
        side = ux * nx + uy * ny
        cosine = max(-1.0, min(1.0, (vx * ux + vy * uy) / (length * dist)))
        if abs(side) <= 1e-9 * dist:
            if cosine < 0.0:
                return 0.0
            continue
        if cosine >= 1.0 - 1e-9:
            continue
        current = 1.0 if side > 0.0 else -1.0
        if furthest is not None and current != sign:
            return 0.0
        sign = current
        if furthest is None or cosine < furthest:
            furthest = cosine
    return sign * _bisector_cotangent(furthest) if furthest is not None else 0.0


def inset_segment(
    segment: LineSegment,
    normal: Point2D,
    offset: float,
    begin: tuple[Point2D, ...],
    end: tuple[Point2D, ...],
    *,
    meeting: bool = False,
) -> LineSegment:
    """Offset a double stroke and end it at the adjacent bonds.

    It stops at their bisectors, or runs on to the bonds when ``meeting``.
    """
    shifted = offset_segment(segment, *normal, offset)
    if abs(offset) <= 1e-9 or not (begin or end):
        return shifted
    x1, y1, x2, y2 = shifted
    dx, dy = segment[2] - segment[0], segment[3] - segment[1]
    length = math.hypot(dx, dy)
    if length <= 1e-9:
        return shifted
    side = normal if offset > 0 else (-normal[0], -normal[1])
    left = _endpoint_cotangent((dx, dy), length, side, begin, meeting=meeting) or 0.0
    right = _endpoint_cotangent((-dx, -dy), length, side, end, meeting=meeting) or 0.0
    start = min(0.45, abs(offset) * left / length)
    stop = min(0.45, abs(offset) * right / length)
    return x1 + dx * start, y1 + dy * start, x2 - dx * stop, y2 - dy * stop


def trim_segment(segment: LineSegment, trim: float) -> LineSegment:
    if trim <= 1e-6:
        return segment
    x1, y1, x2, y2 = segment
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy) or 1.0
    ratio = min(0.45, trim / length)
    return (
        x1 + dx * ratio,
        y1 + dy * ratio,
        x2 - dx * ratio,
        y2 - dy * ratio,
    )


def normal_away_from_parallel_segment(
    segment: LineSegment,
    other: LineSegment,
    nx: float,
    ny: float,
) -> tuple[float, float]:
    """Orient a strip normal away from the other line of a multiple bond."""
    segment_mid_x = (segment[0] + segment[2]) * 0.5
    segment_mid_y = (segment[1] + segment[3]) * 0.5
    other_mid_x = (other[0] + other[2]) * 0.5
    other_mid_y = (other[1] + other[3]) * 0.5
    toward_other = (other_mid_x - segment_mid_x) * nx + (
        other_mid_y - segment_mid_y
    ) * ny
    if toward_other >= 0.0:
        return -nx, -ny
    return nx, ny


def bold_stroke_index(*, is_ring: bool, outward: bool) -> int:
    """Outward ring doubles put the bold stroke on the second axis."""
    return int(is_ring and outward)


def bold_double_strip_geometry(
    outer_segment: LineSegment,
    inner_segment: LineSegment,
    normal: tuple[float, float],
    *,
    is_ring: bool,
    position_style: str,
) -> tuple[int, LineSegment, LineSegment, tuple[float, float]]:
    """Choose the bold line and its one-sided strip normal for a double bond."""
    segments = (outer_segment, inner_segment)
    # Ring Outward makes the inward segment full length. Keep the bold
    # primitive in slot zero while assigning it that second segment so ring
    # attach/removal never has to replace or reorder scene items.
    bold_index = bold_stroke_index(
        is_ring=is_ring, outward=position_style == DOUBLE_STYLE_OUTER
    )
    bold_segment = segments[bold_index]
    other_segment = segments[1 - bold_index]
    if is_ring and bold_index == 0:
        # Ring normals point at the centre. Inward thickening matches bold
        # singles and lets neighboring strips meet at one sharp mitre.
        bold_normal = normal
    else:
        bold_normal = normal_away_from_parallel_segment(
            bold_segment,
            other_segment,
            *normal,
        )
    return bold_index, bold_segment, other_segment, bold_normal


def line_intersection(
    px: float,
    py: float,
    dx: float,
    dy: float,
    qx: float,
    qy: float,
    ex: float,
    ey: float,
) -> tuple[float, float] | None:
    """Intersection of infinite lines ``(px,py)+t*(dx,dy)`` and ``(qx,qy)+s*(ex,ey)``.

    Returns ``None`` when the directions are parallel (no unique crossing).
    """
    denom = dx * ey - dy * ex
    if abs(denom) < 1e-9:
        return None
    t = ((qx - px) * ey - (qy - py) * ex) / denom
    return (px + dx * t, py + dy * t)


def strip_corners(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    nx: float,
    ny: float,
    base_width: float,
    bold_width: float,
) -> tuple[Point2D, Point2D, Point2D, Point2D]:
    # Both persisted single-Bold tokens use the same centered native stroke.
    # Keep base_width only as the minimum width, not a one-sided anchor.
    inner_offset = max(base_width, bold_width) / 2.0
    outer_offset = -inner_offset
    return (
        (x1 + nx * outer_offset, y1 + ny * outer_offset),
        (x2 + nx * outer_offset, y2 + ny * outer_offset),
        (x2 + nx * inner_offset, y2 + ny * inner_offset),
        (x1 + nx * inner_offset, y1 + ny * inner_offset),
    )


def line_normal(
    x1: float, y1: float, x2: float, y2: float, target: Any = None
) -> tuple[float, float]:
    relative = None if target is None else (target.x() - x1, target.y() - y1)
    return directed_normal(x2 - x1, y2 - y1, relative)


def directed_normal(dx: float, dy: float, relative: Point2D | None = None) -> Point2D:
    """Directed left normal, optionally pointing toward a target relative to B."""
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return 0.0, 0.0
    nx, ny = -dy / length, dx / length
    if relative is not None:
        tx = relative[0] - dx * 0.5
        ty = relative[1] - dy * 0.5
        distance = math.fsum((nx * tx, ny * ty))
        # A collinear target keeps the directed left normal. Scale the tie
        # tolerance to local geometry, so translation noise cannot choose a side.
        tolerance = 1e-9 * max(length, math.hypot(tx, ty))
        if distance < -tolerance:
            return -nx, -ny
    return nx, ny


__all__ = [
    "LineSegment",
    "bold_double_strip_geometry",
    "bold_stroke_index",
    "directed_normal",
    "endpoint_cotangent",
    "inset_segment",
    "line_intersection",
    "line_normal",
    "meeting_cotangent",
    "normal_away_from_parallel_segment",
    "normalize_3d",
    "offset_segment",
    "strip_corners",
    "trim_segment",
]
