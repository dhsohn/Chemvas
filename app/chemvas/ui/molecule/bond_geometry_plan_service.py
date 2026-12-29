from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from chemvas.features.cdxml_preservation import SPECIAL_BOND_STYLES
from chemvas.features.rendering import (
    BOLD_BOND_STYLES,
    DOUBLE_STYLE_OUTER,
    LineSegment,
    base_plain_double_style_for_dotted_variant,
    bold_double_strip_geometry,
    double_position_for_style,
    is_dotted_double_bond_style,
    is_plain_double_bond_style,
    normalized_plain_double_style,
)

if TYPE_CHECKING:
    from PyQt6.QtGui import QPainterPath, QPolygonF

    from chemvas.ui.scene.scene_render_context import SceneRenderContext


@dataclass(frozen=True, slots=True)
class _DisplayPoint:
    x: float
    y: float


@dataclass(frozen=True)
class BondLinePrimitive:
    segment: LineSegment
    outline: QPolygonF | None = None


@dataclass(frozen=True)
class BondPathPrimitive:
    path: QPainterPath


@dataclass(frozen=True)
class BondPolygonPrimitive:
    polygon: QPolygonF
    outlined: bool = False


BondPrimitive = BondLinePrimitive | BondPathPrimitive | BondPolygonPrimitive


class BondGeometryPlanService:
    """Compute the ordered graphics primitives for one model bond.

    Build materializes this plan as scene items. In-place updates apply a new
    plan to those same item objects, so style/ring dispatch and geometry cannot
    drift between the two paths.
    """

    def __init__(self, context: SceneRenderContext, *, renderer) -> None:
        self.context = context
        self.renderer = renderer

    def _line(self, segment: LineSegment) -> BondLinePrimitive:
        return BondLinePrimitive(segment)

    def _native_line(self, segment, bond, a, b) -> BondLinePrimitive:
        drawer = self.renderer.graphics_drawer
        return BondLinePrimitive(
            segment,
            drawer.polygon_factory(
                [
                    drawer.point_factory(x, y)
                    for x, y in self.renderer.line_geometry.bond_stroke_corners(
                        segment, a, b, bond.a, bond.b
                    )
                ]
            ),
        )

    def _bold_strip(
        self,
        segment: LineSegment,
        normal: tuple[float, float],
        *,
        endpoint_ids: tuple[int, int] | None = None,
    ) -> BondPrimitive:
        base_width = self.context.renderer.bond_line_width()
        bold_width = self.context.renderer.bold_bond_width()
        if bold_width <= base_width + 1e-6:
            return self._line(segment)
        a_id, b_id = endpoint_ids if endpoint_ids is not None else (None, None)
        half = bold_width / 2.0
        offsets = (
            (-normal[0] * half, -normal[1] * half),
            (normal[0] * half, normal[1] * half),
        )
        t0, t1 = self.renderer.trim_line_for_labels(a_id, b_id, *segment, offsets)
        x1, y1, x2, y2 = segment
        segment = (
            x1 + (x2 - x1) * t0,
            y1 + (y2 - y1) * t0,
            x1 + (x2 - x1) * t1,
            y1 + (y2 - y1) * t1,
        )
        return BondPolygonPrimitive(
            self.renderer.graphics_drawer.bold_strip_polygon(
                *segment,
                *normal,
                base_width,
                bold_width,
                a_id,
                b_id,
            )
        )

    def _double_segments(self, bond, a, b, *, style: str):
        ring_center = self.renderer.ring_center_for_bond(bond)
        if ring_center is not None:
            ring_center_3d = self.renderer.ring_center_3d_for_bond(bond)
            segments = self.renderer.ring_double_segments(
                a,
                b,
                ring_center,
                bond.a,
                bond.b,
                center_3d=ring_center_3d,
                style=style,
            )
        else:
            segments = self.renderer.plain_double_segments(
                a.x,
                a.y,
                b.x,
                b.y,
                style=style,
                a_id=bond.a,
                b_id=bond.b,
            )
        return ring_center, segments

    def _wedge_primitives(self, bond, a, b) -> tuple[BondPrimitive, ...]:
        polygon = self.renderer.wedge_polygon(a.x, a.y, b.x, b.y, bond.a, bond.b)
        return (BondPolygonPrimitive(polygon, outlined=True),)

    def _hash_primitives(
        self,
        bond,
        a,
        b,
        *,
        topology_count: int | None,
    ) -> tuple[BondPrimitive, ...]:
        if topology_count is None:
            topology_count = self.renderer.hash_topology_count(
                a.x, a.y, b.x, b.y, bond.a, bond.b
            )
        elif topology_count < 3:
            raise ValueError("hash bond graphics topology requires at least 3 items")
        segments = self.renderer.hash_segments(
            a.x,
            a.y,
            b.x,
            b.y,
            topology_count,
            bond.a,
            bond.b,
        )
        return tuple(self._line(segment) for segment in segments)

    def _dotted_primitives(self, bond, a, b) -> tuple[BondPrimitive, ...]:
        t0, t1 = self.renderer.trim_line_for_labels(bond.a, bond.b, a.x, a.y, b.x, b.y)
        segment = (
            a.x + (b.x - a.x) * t0,
            a.y + (b.y - a.y) * t0,
            a.x + (b.x - a.x) * t1,
            a.y + (b.y - a.y) * t1,
        )
        return (
            BondPathPrimitive(self.renderer.dotted_bond_path(*segment, bond.a, bond.b)),
        )

    def _dotted_double_primitives(self, bond, a, b) -> tuple[BondPrimitive, ...]:
        base_style = base_plain_double_style_for_dotted_variant(bond.style, bond.order)
        _, (outer_segment, inner_segment, _) = self._double_segments(
            bond, a, b, style=base_style
        )
        if base_style == DOUBLE_STYLE_OUTER:
            return (
                BondPathPrimitive(
                    self.renderer.dotted_bond_path(*outer_segment, bond.a, bond.b)
                ),
                self._line(inner_segment),
            )
        return (
            self._line(outer_segment),
            BondPathPrimitive(
                self.renderer.dotted_bond_path(*inner_segment, bond.a, bond.b)
            ),
        )

    def _bold_double_primitives(self, bond, a, b) -> tuple[BondPrimitive, ...]:
        variant = double_position_for_style(bond.style, bond.order)
        ring_center, (outer_segment, inner_segment, normal) = self._double_segments(
            bond, a, b, style=variant
        )
        bold_index, bold_segment, other_segment, bold_normal = (
            bold_double_strip_geometry(
                outer_segment,
                inner_segment,
                normal,
                is_ring=ring_center is not None,
                position_style=variant,
            )
        )
        endpoint_ids = (
            (bond.a, bond.b) if ring_center is not None and bold_index == 0 else None
        )
        return (
            self._bold_strip(
                bold_segment,
                bold_normal,
                endpoint_ids=endpoint_ids,
            ),
            self._line(other_segment),
        )

    def _bold_primitives(self, bond, a, b) -> tuple[BondPrimitive, ...]:
        bold_outward = bond.style == "bold_out"
        if bond.order == 2:
            return self._bold_double_primitives(bond, a, b)
        if bond.order >= 2:
            segments = self.renderer.parallel_bond_segments(
                a.x, a.y, b.x, b.y, bond.order, bond.a, bond.b
            )
            first_segment = segments[0]
            normal = self.renderer.line_normal(*first_segment, None)
            if bold_outward:
                normal = (-normal[0], -normal[1])
            return (
                self._bold_strip(first_segment, normal),
                *(self._line(segment) for segment in segments[1:]),
            )

        segment = (a.x, a.y, b.x, b.y)
        ring_center = self.renderer.ring_center_for_bond(bond)
        normal = self.renderer.line_normal(*segment, ring_center)
        if bold_outward:
            normal = (-normal[0], -normal[1])
        return (
            self._bold_strip(
                segment,
                normal,
                endpoint_ids=(bond.a, bond.b),
            ),
        )

    def _plain_double_primitives(self, bond, a, b) -> tuple[BondPrimitive, ...]:
        variant = normalized_plain_double_style(bond.style, bond.order)
        _, (outer_segment, inner_segment, _) = self._double_segments(
            bond, a, b, style=variant
        )
        return tuple(
            self._native_line(segment, bond, a, b)
            for segment in (outer_segment, inner_segment)
        )

    def _parallel_primitives(self, bond, a, b) -> tuple[BondPrimitive, ...]:
        segments = self.renderer.parallel_bond_segments(
            a.x, a.y, b.x, b.y, bond.order, bond.a, bond.b
        )
        return tuple(self._line(segment) for segment in segments)

    def _either_double_primitives(self, bond, a, b) -> tuple[BondPrimitive, ...]:
        # Reuse the centered double's spacing, perspective and label clearance.
        # Crossing its endpoints makes explicit unknown stereo visible without
        # changing the atom coordinates or relying on a ring's inner/outer side.
        first, second = self.renderer.parallel_bond_segments(
            a.x, a.y, b.x, b.y, 2, bond.a, bond.b
        )
        if first[:2] == first[2:]:
            # Labels consumed the whole visible span. Swapping these endpoints
            # would join the two collapsed lines into a new bar through a label.
            return self._line(first), self._line(second)
        return (
            self._line((*first[:2], *second[2:])),
            self._line((*second[:2], *first[2:])),
        )

    def _single_primitives(self, bond, a, b) -> tuple[BondPrimitive, ...]:
        t0, t1 = self.renderer.trim_line_for_labels(bond.a, bond.b, a.x, a.y, b.x, b.y)
        return (
            self._native_line(
                (
                    a.x + (b.x - a.x) * t0,
                    a.y + (b.y - a.y) * t0,
                    a.x + (b.x - a.x) * t1,
                    a.y + (b.y - a.y) * t1,
                ),
                bond,
                a,
                b,
            ),
        )

    def _native_uncertain_primitives(
        self, bond, a, b, *, topology_count: int | None = None
    ) -> tuple[BondPrimitive, ...]:
        t0, t1 = self.renderer.trim_line_for_labels(bond.a, bond.b, a.x, a.y, b.x, b.y)
        dx, dy = b.x - a.x, b.y - a.y
        length = math.hypot(dx, dy)
        if length <= 1e-9 or t1 <= t0:
            return ()
        nx, ny = -dy / length, dx / length
        amplitude = min(length * 0.08, 1.4)
        if bond.style == "hash_plain":
            count = (
                topology_count - 1
                if topology_count is not None and topology_count > 1
                else max(2, math.ceil(length * (t1 - t0) / 2.5))
            )
            return tuple(
                self._line(
                    (
                        a.x + dx * t - nx * amplitude,
                        a.y + dy * t - ny * amplitude,
                        a.x + dx * t + nx * amplitude,
                        a.y + dy * t + ny * amplitude,
                    )
                )
                for t in (t0 + (t1 - t0) * i / count for i in range(count + 1))
            )
        left, right = [], []
        half_width = self.context.renderer.bond_line_width() / 2
        cycles = max(1, round(length * (t1 - t0) / 5))
        steps = cycles * 20
        for i in range(steps + 1):
            fraction = i / steps
            t = t0 + (t1 - t0) * fraction
            displacement = amplitude * math.sin(fraction * cycles * 2 * math.pi)
            x, y = a.x + dx * t + nx * displacement, a.y + dy * t + ny * displacement
            slope = (
                amplitude
                * cycles
                * 2
                * math.pi
                * math.cos(fraction * cycles * 2 * math.pi)
            )
            tx, ty = dx * (t1 - t0) + nx * slope, dy * (t1 - t0) + ny * slope
            tangent_length = math.hypot(tx, ty)
            ox, oy = -ty / tangent_length * half_width, tx / tangent_length * half_width
            left.append((x + ox, y + oy))
            right.append((x - ox, y - oy))
        drawer = self.renderer.graphics_drawer
        return (
            BondPolygonPrimitive(
                drawer.polygon_factory(
                    [drawer.point_factory(x, y) for x, y in left + right[::-1]]
                )
            ),
        )

    def _native_order_path(self, bond, a, b, order: str) -> BondPathPrimitive:
        """Draw a retained order along the trimmed bond, including on drag."""
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QPainterPath, QTransform

        start, end = self.renderer.trim_line_for_labels(
            bond.a, bond.b, a.x, a.y, b.x, b.y
        )
        dx, dy = b.x - a.x, b.y - a.y
        length = math.hypot(dx, dy) * (end - start)
        path = QPainterPath()
        if length <= 0:
            return BondPathPrimitive(path)
        path.setFillRule(Qt.FillRule.WindingFill)
        width = self.context.renderer.bond_line_width()
        gap = 1.6 * width

        def stroke(x: float, y: float, span: float) -> None:
            path.addRect(x, y - width / 2, span, width)

        if order == "dative":
            head = min(5 * width, length * 0.45)
            stroke(0, 0, length - head)
            path.moveTo(length - head, -head * 0.42)
            path.lineTo(length, 0)
            path.lineTo(length - head, head * 0.42)
            path.closeSubpath()
        elif order == "5":
            for index in range(-2, 3):
                stroke(0, index * gap, length)
        else:
            # A query shows its two allowed orders on successive half-bonds.
            half = length / 2
            for i, value in enumerate(order.split()):
                x = i * half
                if value == "1":
                    stroke(x, 0, half)
                else:
                    stroke(x, -gap / 2, half)
                    if value == "2":
                        stroke(x, gap / 2, half)
                    else:
                        for j in range(3):
                            stroke(x + j * half / 3, gap / 2, half / 6)
        matrix = QTransform()
        matrix.translate(a.x + dx * start, a.y + dy * start)
        matrix.rotateRadians(math.atan2(dy, dx))
        return BondPathPrimitive(matrix.map(path))

    def _display_endpoints(self, bond, a, b):
        positions = getattr(self.context.state, "display_atom_positions", None)
        if not positions:
            return a, b
        override_a = positions.get(bond.a)
        override_b = positions.get(bond.b)
        if override_a is not None:
            a = _DisplayPoint(override_a[0], override_a[1])
        if override_b is not None:
            b = _DisplayPoint(override_b[0], override_b[1])
        return a, b

    def primitives_for_bond(
        self,
        bond,
        a,
        b,
        *,
        topology_count: int | None = None,
    ) -> tuple[BondPrimitive, ...]:
        a, b = self._display_endpoints(bond, a, b)
        graphics = getattr(self.context.state, "bond_graphics_state", None)
        native = getattr(graphics, "native_orders", {}).get((bond.a, bond.b))
        if (
            native
            and native not in {"any", "hydrogen"}
            and bond.order == 1
            and bond.style == SPECIAL_BOND_STYLES.get(native)
        ):
            return (self._native_order_path(bond, a, b, native),)
        if bond.style in {"wavy", "hash_plain"}:
            return self._native_uncertain_primitives(
                bond, a, b, topology_count=topology_count
            )
        if bond.style == "wedge":
            return self._wedge_primitives(bond, a, b)
        if bond.style == "hash":
            return self._hash_primitives(
                bond,
                a,
                b,
                topology_count=topology_count,
            )
        if bond.style == "dotted":
            return self._dotted_primitives(bond, a, b)
        if bond.style == "double_either" and bond.order == 2:
            return self._either_double_primitives(bond, a, b)
        if is_dotted_double_bond_style(bond.style, bond.order):
            return self._dotted_double_primitives(bond, a, b)
        if bond.style in BOLD_BOND_STYLES:
            return self._bold_primitives(bond, a, b)
        if is_plain_double_bond_style(bond.style, bond.order):
            return self._plain_double_primitives(bond, a, b)
        if bond.order >= 2:
            return self._parallel_primitives(bond, a, b)
        return self._single_primitives(bond, a, b)


__all__ = [
    "BondGeometryPlanService",
    "BondLinePrimitive",
    "BondPathPrimitive",
    "BondPolygonPrimitive",
    "BondPrimitive",
]
