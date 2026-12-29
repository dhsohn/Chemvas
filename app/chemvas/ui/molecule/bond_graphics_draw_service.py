from __future__ import annotations

import math
from typing import TYPE_CHECKING

from chemvas.features.graph import bond_matches_atoms
from chemvas.features.rendering import (
    BOLD_BOND_STYLES,
    is_bold_double_bond_style,
    line_intersection,
    strip_corners,
)

# Cap the mitre extension so a very acute junction falls back to a flat end
# instead of shooting a long spike (Qt's "mitre limit" idea, in width units).
_MITER_LIMIT = 6.0


if TYPE_CHECKING:
    from PyQt6.QtCore import QPointF

    from chemvas.ui.scene.scene_render_context import SceneRenderContext


class BondGraphicsDrawService:
    def __init__(
        self,
        context: SceneRenderContext,
        *,
        renderer,
        point_factory=None,
        polygon_factory=None,
    ) -> None:
        if point_factory is None:
            from PyQt6.QtCore import QPointF

            point_factory = QPointF
        if polygon_factory is None:
            from PyQt6.QtGui import QPolygonF

            polygon_factory = QPolygonF
        self.point_factory = point_factory
        self.polygon_factory = polygon_factory
        self.context = context
        self.renderer = renderer

    def _line_item(
        self, x1: float, y1: float, x2: float, y2: float, *, dotted: bool = False
    ):
        return self.renderer.graphics.line(x1, y1, x2, y2, dotted=dotted)

    def one_sided_bond_strip(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        nx: float,
        ny: float,
        base_width: float,
        bold_width: float,
        a_id: int | None = None,
        b_id: int | None = None,
    ):
        if bold_width <= base_width + 1e-6:
            return self._line_item(x1, y1, x2, y2)
        polygon = self.bold_strip_polygon(
            x1, y1, x2, y2, nx, ny, base_width, bold_width, a_id, b_id
        )
        return self.renderer.graphics.filled_polygon(polygon)

    def bold_strip_polygon(
        self, x1, y1, x2, y2, nx, ny, base_width, bold_width, a_id, b_id
    ):
        # Center Bold on the chemical axis. Adjacent bold strokes retain their
        # bounded mitres; the in/out spelling never displaces a single bond.
        if a_id is None and b_id is None:
            corners = strip_corners(x1, y1, x2, y2, nx, ny, base_width, bold_width)
            return self.polygon_factory([self.point_factory(x, y) for x, y in corners])
        outer_off = -max(base_width, bold_width) / 2.0
        dx = x2 - x1
        dy = y2 - y1
        outer_start, inner_start = self._miter_corners(
            x1, y1, nx, ny, outer_off, dx, dy, a_id, b_id, bold_width
        )
        outer_end, inner_end = self._miter_corners(
            x2, y2, nx, ny, outer_off, -dx, -dy, b_id, a_id, bold_width
        )
        return self.polygon_factory([outer_start, outer_end, inner_end, inner_start])

    def _bold_strip_normal(self, bond, a, b) -> tuple[float, float]:
        if is_bold_double_bond_style(bond.style, bond.order):
            _, _, bold_normal, _ = self.renderer.geometry_planner.bold_double_layout(
                bond, a, b
            )
            return bold_normal
        ring_center = self.renderer.ring_center_for_bond(bond)
        nx, ny = self.renderer.line_normal(a.x, a.y, b.x, b.y, ring_center)
        if bond.style == "bold_out":
            nx, ny = -nx, -ny
        return nx, ny

    def _bold_neighbor(self, vertex_id, other_id, away_dx, away_dy):
        # Among bold bonds sharing this vertex (excluding this bond), pick the one
        # whose direction most nearly continues this bond in a straight line — the
        # natural perimeter partner to mitre against at higher-degree junctions.
        if vertex_id is None:
            return None
        length = math.hypot(away_dx, away_dy) or 1.0
        ax = away_dx / length
        ay = away_dy / length
        vertex = self.context.model.atoms.get(vertex_id)
        if vertex is None:
            return None
        best = None
        best_score = -2.0
        for bond_id in self.context.state.graph_state.atom_bond_ids.get(vertex_id, ()):
            neighbor = self.context.model.bond_for_id(bond_id)
            if neighbor is None or neighbor.style not in BOLD_BOND_STYLES:
                continue
            if bond_matches_atoms(neighbor, vertex_id, other_id):
                continue
            far_id = neighbor.b if neighbor.a == vertex_id else neighbor.a
            far = self.context.model.atoms.get(far_id)
            if far is None:
                continue
            fdx = far.x - vertex.x
            fdy = far.y - vertex.y
            flen = math.hypot(fdx, fdy) or 1.0
            score = -(ax * fdx / flen + ay * fdy / flen)
            if score > best_score:
                best_score = score
                best = neighbor, far
        if best is None:
            return None
        neighbor, far = best
        if neighbor.a == vertex_id:
            return neighbor, vertex, far
        if neighbor.b == vertex_id:
            return neighbor, far, vertex
        # A stale adjacency entry can point to an unrelated bond.
        other = self.context.model.atoms.get(neighbor.b)
        return (neighbor, far, other) if other is not None else None

    def _miter_corners(
        self, vx, vy, nx, ny, outer_off, dx, dy, vertex_id, other_id, bold_width
    ) -> tuple[QPointF, QPointF]:
        """Resolve the adjoining strip once for both corners at this vertex."""
        match = self._bold_neighbor(vertex_id, other_id, dx, dy)
        if match is None:
            return (
                self.point_factory(vx + nx * outer_off, vy + ny * outer_off),
                self.point_factory(vx - nx * outer_off, vy - ny * outer_off),
            )
        neighbor, nb_a, nb_b = match
        nbnx, nbny = self._bold_strip_normal(neighbor, nb_a, nb_b)
        far = nb_b if neighbor.a == vertex_id else nb_a
        fx, fy = far.x - vx, far.y - vy
        # Match the same boundary of two centered strips independently of B/E
        # direction or the legacy bold_in/out token.
        if (dx * ny - dy * nx) * (fx * nbny - fy * nbnx) > 0:
            nbnx, nbny = -nbnx, -nbny

        def corner(off):
            x, y = vx + nx * off, vy + ny * off
            point = line_intersection(
                x, y, dx, dy, vx + nbnx * off, vy + nbny * off, fx, fy
            )
            if (
                point is None
                or math.hypot(point[0] - vx, point[1] - vy) > _MITER_LIMIT * bold_width
            ):
                return self.point_factory(x, y)
            return self.point_factory(*point)

        return corner(outer_off), corner(-outer_off)

    def draw_parallel_bonds(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        count: int,
        a_id: int | None = None,
        b_id: int | None = None,
    ):
        segments = self.renderer.parallel_bond_segments(
            x1, y1, x2, y2, count, a_id, b_id
        )
        return [self._line_item(*segment) for segment in segments]

    def draw_dotted_bond(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        a_id: int | None = None,
        b_id: int | None = None,
    ):
        segment = self.renderer.line_geometry.label_trimmed_segment(
            a_id, b_id, x1, y1, x2, y2
        )
        path = self.renderer.dotted_bond_path(*segment, a_id, b_id)
        return [self.renderer.graphics.path_fill(path)]

    def draw_wedge_bond(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        a_id: int | None = None,
        b_id: int | None = None,
    ):
        polygon = self.renderer.wedge_polygon(x1, y1, x2, y2, a_id, b_id)
        return [
            self.renderer.graphics.filled_polygon(
                polygon, pen=self.context.renderer.bond_pen()
            )
        ]

    def draw_hash_bond(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        a_id: int | None = None,
        b_id: int | None = None,
    ):
        segments = self.renderer.hash_segments(x1, y1, x2, y2, None, a_id, b_id)
        return [self._line_item(*segment) for segment in segments]


__all__ = ["BondGraphicsDrawService"]
