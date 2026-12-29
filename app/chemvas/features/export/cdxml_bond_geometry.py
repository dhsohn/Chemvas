"""Painted CDXML bond ink: bold strips, multiple-bond offsets, and wedges.

BondSpacing is the finished gap between adjacent lines, as a percentage of
that bond's B–E length. BondSpacingAbs is that gap in points when the bond
element does not set BondSpacing. Both come from
``chemvas.features.cdxml_bond_metrics``. Positive page-normal ``(-dy, dx)``
is CDXML Left, the same normal the flat arrow shaft uses. Wedges are
triangles, narrow at the Begin or End atom; the envelope includes the
outline and covers hash gaps.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from chemvas.domain.document.bond_line_offsets import bond_line_offsets
from chemvas.features.cdxml_bond_metrics import (
    resolve_bond_dimensions,
)
from chemvas.features.rendering import (
    DotRow,
    bold_stroke_index,
    directed_normal,
    dotted_radius,
    dotted_row,
    dotted_spacing,
    dotted_trim,
    inset_segment,
    line_intersection,
    offset_segment,
    wedge_triangle_from_segment,
)

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Iterator

    from chemvas.features.cdxml_bond_metrics import BondDimensions

    from .cdxml_consumer_scene import _Scene

_NARROW_AT_BEGIN = frozenset({"WedgeBegin", "WedgedHashBegin"})
_NARROW_AT_END = frozenset({"WedgeEnd", "WedgedHashEnd"})


@dataclass(frozen=True)
class BondStroke:
    start: tuple[float, float]
    end: tuple[float, float]
    width: float
    dots: DotRow | None = None


@dataclass(frozen=True)
class BondFill:
    points: tuple[tuple[float, float], ...]


Points = tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class BondLayout:
    targets: Points = ()
    begin_vectors: Points = ()
    end_vectors: Points = ()
    is_ring: bool = False


def _line_count(bond: ET.Element) -> int:
    """Painted lines; fractional 1.5 and 2.5 draw as double and triple."""
    try:
        value = float(bond.get("Order", "1"))
    except ValueError:
        return 1
    if value in (1.5, 2.0):
        return 2
    if value in (2.5, 3.0):
        return 3
    return 1


def iter_painted_bond(
    scene: _Scene,
    bond: ET.Element,
    start: tuple[float, float],
    end: tuple[float, float],
    layout: BondLayout | None = None,
    *,
    dimensions: BondDimensions | None = None,
) -> Iterator[BondStroke | BondFill]:
    """Centerlines and wedge triangles a consumer paints for ``bond``."""
    bx, by = start
    ex, ey = end
    dx, dy = ex - bx, ey - by
    length = math.hypot(dx, dy)
    if length <= 1e-12:
        return
    normal = directed_normal(dx, dy)
    display = bond.get("Display", "Solid")
    dims = dimensions or resolve_bond_dimensions(bond, scene.parents)
    line = dims.line_width
    if display in _NARROW_AT_BEGIN or display in _NARROW_AT_END:
        bold = dims.bold_width
        apex, base = (end, start) if display in _NARROW_AT_END else (start, end)
        yield BondFill(
            wedge_triangle_from_segment((*apex, *base), max_width=bold + line)
        )
        return
    width = line
    if display == "Bold":
        width = max(line, dims.bold_width)
    count = _line_count(bond)
    separation = dims.separation(length) if count > 1 else 0.0
    position = bond.get("DoublePosition")
    if display == "Bold" and position not in {"Left", "Right"}:
        position = "Center"
    layout = layout or BondLayout()
    neighbors = layout.targets
    if count == 2 and neighbors and position not in {"Left", "Right", "Center"}:
        normal = directed_normal(
            dx,
            dy,
            (
                math.fsum(x - bx for x, _ in neighbors) / len(neighbors),
                math.fsum(y - by for _, y in neighbors) / len(neighbors),
            ),
        )
    crossed = count == 2 and display == "Wavy"
    if crossed:
        position = "Center"
        normal = directed_normal(dx, dy)
    bold_index = bold_stroke_index(is_ring=layout.is_ring, outward=position == "Right")
    for index, offset in enumerate(bond_line_offsets(count, separation, position)):
        if crossed:
            x1, y1, _, _ = offset_segment((*start, *end), *normal, offset)
            _, _, x2, y2 = offset_segment((*start, *end), *normal, -offset)
        elif count == 2:
            x1, y1, x2, y2 = inset_segment(
                (*start, *end),
                normal,
                offset,
                layout.begin_vectors,
                layout.end_vectors,
                meeting=position == "Center",
            )
        else:
            x1, y1, x2, y2 = offset_segment((*start, *end), *normal, offset)
        dotted = display == "Dash" or (
            display == "Solid" and bond.get("Order") == "1.5"
        )
        if dotted and index == (1 if count == 2 and position != "Right" else 0):
            radius = dotted_radius(line)
            trim = dotted_trim(dims.hash_spacing, radius)
            row = dotted_row(
                x1,
                y1,
                x2,
                y2,
                start_trim=trim if layout.begin_vectors else 0,
                end_trim=trim if layout.end_vectors else 0,
                target_spacing=dotted_spacing(dims.hash_spacing, radius),
            )
            yield BondStroke((x1, y1), (x2, y2), 2 * radius, row)
        else:
            yield BondStroke((x1, y1), (x2, y2), width if index == bold_index else line)


def bold_joins(
    vertex: tuple[float, float], peers: Points, width: float
) -> Iterator[BondFill]:
    "Outer mitres of centered bold strips sharing an atom."
    x, y = vertex
    units = []
    for u, v in peers:
        size = math.hypot(u - x, v - y)
        if size > 1e-9:
            units.append(((u - x) / size, (v - y) / size))
    if len(units) < 2:
        return
    for i, (dx, dy) in enumerate(units):
        ex, ey = min(
            (p for j, p in enumerate(units) if j != i),
            key=lambda p: p[0] * dx + p[1] * dy,
        )
        off = math.copysign(width / 2, dy * ex - dx * ey)
        a = (x - dy * off, y + dx * off)
        b = (x + ey * off, y - ex * off)
        corner = line_intersection(*a, dx, dy, *b, ex, ey)
        if corner and math.dist(corner, vertex) <= 6 * width:
            yield BondFill((vertex, a, corner, b))
