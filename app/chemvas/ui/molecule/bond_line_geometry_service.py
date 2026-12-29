from __future__ import annotations

import math
from typing import TYPE_CHECKING

from chemvas.domain.document.bond_line_offsets import (
    CANVAS_DOUBLE_SPACING_FACTOR,
    bond_line_offsets,
)
from chemvas.domain.elements import ATOMIC_NUMBERS
from chemvas.features.graph import bond_matches_atoms
from chemvas.features.rendering import (
    DOUBLE_STYLE_CENTER,
    DOUBLE_STYLE_DEFAULT,
    LineSegment,
    base_plain_double_style_for_dotted_variant,
    dotted_bond_dot_centers,
    dotted_radius,
    dotted_spacing,
    dotted_trim,
    double_position_for_style,
    endpoint_cotangent,
    hash_segments_from_segment,
    inset_segment,
    is_dotted_double_bond_style,
    is_positionable_double_bond_style,
    meeting_cotangent,
    native_double_position,
    normalized_plain_double_style,
    trimmed_line_segment,
    wedge_triangle_from_segment,
)

if TYPE_CHECKING:
    from PyQt6.QtCore import QPointF

    from chemvas.ui.scene.scene_render_context import SceneRenderContext


class BondLineGeometryService:
    def __init__(self, context: SceneRenderContext, *, point_factory=None) -> None:
        self._point_factory = point_factory
        self.context = context
        self.graph = context.state.graph_state

    def _has_dotted_junction(self, atom_id: int | None, other_id: int | None) -> bool:
        if atom_id is None:
            return False
        bond_ids = self.graph.atom_bond_ids.get(atom_id, ())
        if other_id is None:
            return bool(bond_ids)
        # Only a confirmed match is excluded. Stale slots still reserve space.
        for bond_id in bond_ids:
            bond = self.context.model.bond_for_id(bond_id)
            if not bond_matches_atoms(bond, atom_id, other_id):
                return True
        return False

    def dotted_bond_dots(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        a_id: int | None = None,
        b_id: int | None = None,
    ) -> tuple[list[tuple[float, float]], float]:
        """Dot centres plus the radius to draw each of them at."""
        radius = dotted_radius(self.context.renderer.bond_line_width())
        # Label trimming can consume the entire visible segment. Keep the
        # path primitive, but do not turn its collapsed span into a painted dot.
        if x1 == x2 and y1 == y2 and (a_id is not None or b_id is not None):
            return [], radius
        interval = self.context.renderer.hash_spacing()
        trim = dotted_trim(interval, radius)
        centers = dotted_bond_dot_centers(
            x1,
            y1,
            x2,
            y2,
            start_trim=trim if self._has_dotted_junction(a_id, b_id) else 0.0,
            end_trim=trim if self._has_dotted_junction(b_id, a_id) else 0.0,
            target_spacing=dotted_spacing(interval, radius),
        )
        return centers, radius

    def parallel_bond_segments(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        count: int,
        a_id: int | None = None,
        b_id: int | None = None,
    ) -> list[tuple[float, float, float, float]]:
        positions = getattr(self.context.state, "display_atom_positions", None)
        has_display_override = bool(
            positions and (a_id in positions or b_id in positions)
        )
        offset_unit = None
        if a_id is not None and b_id is not None and not has_display_override:
            offset_unit = self.context.geometry.bond_offset_unit_3d(a_id, b_id)
        if offset_unit is not None:
            nx, ny = offset_unit[0], offset_unit[1]
        else:
            dx, dy = x2 - x1, y2 - y1
            length = math.hypot(dx, dy) or 1.0
            nx = -dy / length
            ny = dx / length
        # Pairs painted through this path are always centered.
        distances = bond_line_offsets(
            count, self.context.renderer.bond_spacing(), "Center"
        )
        offsets = tuple((nx * d, ny * d) for d in distances)
        ax, ay, bx, by = self.label_trimmed_segment(a_id, b_id, x1, y1, x2, y2, offsets)
        return [(ax + ox, ay + oy, bx + ox, by + oy) for ox, oy in offsets]

    def label_trimmed_segment(
        self,
        a_id: int | None,
        b_id: int | None,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        offsets: tuple[tuple[float, float], ...] = (),
    ) -> LineSegment:
        t0, t1 = self.context.geometry.trim_line_for_labels(
            a_id, b_id, x1, y1, x2, y2, offsets
        )
        return trimmed_line_segment(x1, y1, x2, y2, t0=t0, t1=t1)

    def _native_double_distances(self, style: str) -> tuple[float, float]:
        variant = normalized_plain_double_style(style, 2)
        first, second = bond_line_offsets(
            2,
            self.context.renderer.bond_spacing() * CANVAS_DOUBLE_SPACING_FACTOR,
            native_double_position(variant, 2),
        )
        return first, second

    def _source_bond_style(self, a_id: int, b_id: int) -> str | None:
        painting = self.context.state.bond_graphics_state.painting_style
        if painting and painting[:2] == (a_id, b_id):
            return painting[2]
        for bond_id in self.graph.atom_bond_ids.get(a_id, ()):
            if bond_id in self.graph.atom_bond_ids.get(b_id, ()):
                bond = self.context.model.bond_for_id(bond_id)
                return bond.style if bond is not None else None
        return None

    def _automatic_double_position(
        self, style: str, a_id: int | None, b_id: int | None
    ) -> str:
        """Resolve default placement for non-ring strokes and terminal labels."""
        if style != DOUBLE_STYLE_DEFAULT or a_id is None or b_id is None:
            return style
        # Bold and dotted variants also pass a normalized plain position here.
        # Keep the original family and explicit side tokens authoritative.
        if self._source_bond_style(a_id, b_id) not in ("single", DOUBLE_STYLE_DEFAULT):
            return style
        for atom_id in (a_id, b_id):
            atom = self.context.model.atoms.get(atom_id)
            if atom is None or atom.element in ("H", "C"):
                continue
            if atom.element in ATOMIC_NUMBERS:
                return DOUBLE_STYLE_CENTER
        return style

    def terminal_label_offset(self, atom_id: int) -> tuple[float, float]:
        """Center a terminal label between the same two painted bond axes."""
        return self.terminal_label_offset_for(atom_id)

    def terminal_label_offset_for(
        self,
        atom_id: int,
        *,
        display_positions: dict[int, tuple[float, float]] | None = None,
    ) -> tuple[float, float]:
        """Center a terminal label using canonical or candidate display coordinates."""
        bond_ids = self.graph.atom_bond_ids.get(atom_id, ())
        if len(bond_ids) != 1:
            return 0.0, 0.0
        bond = self.context.model.bond_for_id(next(iter(bond_ids)))
        if bond is None or not is_positionable_double_bond_style(
            bond.style, bond.order
        ):
            return 0.0, 0.0
        a = self.context.model.atoms.get(bond.a)
        b = self.context.model.atoms.get(bond.b)
        if a is None or b is None:
            return 0.0, 0.0
        positions = (
            getattr(self.context.state, "display_atom_positions", None)
            if display_positions is None
            else display_positions
        )
        ax, ay = positions.get(bond.a, (a.x, a.y)) if positions else (a.x, a.y)
        bx, by = positions.get(bond.b, (b.x, b.y)) if positions else (b.x, b.y)
        position, (nx, ny) = self._plain_double_layout(
            ax,
            ay,
            bx,
            by,
            bond.a,
            bond.b,
            style=double_position_for_style(bond.style, bond.order),
            display_positions=positions,
        )
        distances = self._native_double_distances(position)
        shift = sum(distances) / 2.0
        return nx * shift, ny * shift

    def _double_neighbor_target(
        self,
        a_id: int | None,
        b_id: int | None,
        origin_x: float,
        origin_y: float,
        *,
        display_positions: dict[int, tuple[float, float]] | None = None,
    ) -> QPointF | None:
        if a_id is None or b_id is None:
            return None
        positions = (
            getattr(self.context.state, "display_atom_positions", None)
            if display_positions is None
            else display_positions
        )
        points: list[tuple[float, float]] = []
        candidate_bond_ids = set(self.graph.atom_bond_ids.get(a_id, ())) | set(
            self.graph.atom_bond_ids.get(b_id, ())
        )
        for bond_id in candidate_bond_ids:
            bond = self.context.model.bond_for_id(bond_id)
            if bond is None:
                continue
            if bond.a == a_id and bond.b != b_id:
                other_id = bond.b
            elif bond.b == a_id and bond.a != b_id:
                other_id = bond.a
            elif bond.a == b_id and bond.b != a_id:
                other_id = bond.b
            elif bond.b == b_id and bond.a != a_id:
                other_id = bond.a
            else:
                continue
            other = self.context.model.atoms.get(other_id)
            if other is None:
                continue
            ox, oy = (
                positions.get(other_id, (other.x, other.y))
                if positions
                else (other.x, other.y)
            )
            points.append((ox - origin_x, oy - origin_y))
        if not points:
            return None
        point_factory = self._point_factory
        if point_factory is None:
            from PyQt6.QtCore import QPointF

            point_factory = QPointF
        return point_factory(
            math.fsum(point[0] for point in points) / len(points),
            math.fsum(point[1] for point in points) / len(points),
        )

    def _has_directed_side(self, a_id: int | None, b_id: int | None) -> bool:
        if a_id is None or b_id is None:
            return False
        entry = self.context.state.bond_graphics_state.metrics_for(
            a_id, b_id, self.graph.atom_neighbors
        )
        if entry is None:
            return False
        original = self.context.state.bond_graphics_state.automatic_sides.get(
            (a_id, b_id)
        )
        if original is None:
            return True
        source = self._source_bond_style(a_id, b_id)
        return source is not None and source != original

    def _plain_double_layout(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        a_id: int | None,
        b_id: int | None,
        *,
        style: str,
        display_positions: dict[int, tuple[float, float]] | None = None,
    ) -> tuple[str, tuple[float, float]]:
        """Resolve the stroke position and normal together for lines and labels."""
        if self._has_directed_side(a_id, b_id):
            return style, self.context.geometry.line_normal(x1, y1, x2, y2, None)
        return self._automatic_double_position(
            style, a_id, b_id
        ), self._automatic_double_normal(
            x1, y1, x2, y2, a_id, b_id, display_positions=display_positions
        )

    def _automatic_double_normal(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        a_id: int | None = None,
        b_id: int | None = None,
        *,
        display_positions: dict[int, tuple[float, float]] | None = None,
    ) -> tuple[float, float]:
        target = self._double_neighbor_target(
            a_id, b_id, x1, y1, display_positions=display_positions
        )
        if target is not None:
            return self.context.geometry.line_normal(0, 0, x2 - x1, y2 - y1, target)
        positions = (
            getattr(self.context.state, "display_atom_positions", None)
            if display_positions is None
            else display_positions
        )
        has_display_override = bool(
            positions and (a_id in positions or b_id in positions)
        )
        if a_id is not None and b_id is not None and not has_display_override:
            offset_unit = self.context.geometry.bond_offset_unit_3d(a_id, b_id)
            if offset_unit is not None:
                return offset_unit[0], offset_unit[1]
        return self.context.geometry.line_normal(x1, y1, x2, y2, None)

    def plain_double_segments(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        style: str,
        a_id: int | None = None,
        b_id: int | None = None,
    ) -> tuple[
        tuple[float, float, float, float],
        tuple[float, float, float, float],
        tuple[float, float],
    ]:
        position, normal = self._plain_double_layout(
            x1, y1, x2, y2, a_id, b_id, style=style
        )
        return self.native_double_segments(
            x1,
            y1,
            x2,
            y2,
            style=position,
            normal=normal,
            a_id=a_id,
            b_id=b_id,
        )

    def _double_endpoint_cotangent(
        self, atom_id, other_id, dx, dy, nx, ny, *, meeting: bool = False
    ) -> float | None:
        """Intersect a stroke with an adjacent bond, or with its bisector.

        Only neighbors on the stroke's side move its end. No neighbor means
        a square full-length end. Chemical coordinates are never adjusted.
        """
        return endpoint_cotangent(
            (dx, dy),
            (nx, ny),
            self._neighbor_vectors(atom_id, other_id),
            meeting=meeting,
        )

    def _leaves_vertex_open(self, bond) -> bool:
        """Whether a double bond has no stroke on its axis, so none at its atoms."""
        if bond.order != 2:
            return False
        if bond.style == "double_either":
            return True
        position = (
            base_plain_double_style_for_dotted_variant(bond.style, bond.order)
            if is_dotted_double_bond_style(bond.style, bond.order)
            else double_position_for_style(bond.style, bond.order)
        )
        if position == DOUBLE_STYLE_DEFAULT:
            if self.context.geometry.ring_center_for_bond(
                bond
            ) is not None or self._has_directed_side(bond.a, bond.b):
                return False
            position = self._automatic_double_position(position, bond.a, bond.b)
        return position == DOUBLE_STYLE_CENTER

    def _neighbor_vectors(self, atom_id, other_id, *, on_vertex: bool = False):
        """Vectors to the other neighbors of an atom that draws no label.

        ``on_vertex`` keeps those whose bond has a stroke through the atom.
        """
        if (
            atom_id is None
            or self.context.geometry.label_rect_for_atom(atom_id) is not None
        ):
            return ()
        atom = self.context.model.atoms.get(atom_id)
        if atom is None:
            return ()
        positions = getattr(self.context.state, "display_atom_positions", None)
        ax, ay = (
            positions.get(atom_id, (atom.x, atom.y)) if positions else (atom.x, atom.y)
        )
        values = []
        for bond_id in self.graph.atom_bond_ids.get(atom_id, ()):
            bond = self.context.model.bond_for_id(bond_id)
            if bond is None:
                continue
            peer_id = bond.b if bond.a == atom_id else bond.a
            if peer_id == other_id:
                continue
            peer = self.context.model.atoms.get(peer_id)
            if peer is None or (on_vertex and self._leaves_vertex_open(bond)):
                continue
            px, py = (
                positions.get(peer_id, (peer.x, peer.y))
                if positions
                else (peer.x, peer.y)
            )
            values.append((px - ax, py - ay))
        return tuple(values)

    def _stroke_endpoint_cotangent(
        self,
        atom_id: int | None,
        other_id: int | None,
        vx: float,
        vy: float,
        nx: float,
        ny: float,
    ) -> float:
        """Outer-perimeter miter cotangent at one stroke endpoint.

        Multi-bond junctions with neighbors on both sides of the stroke have no
        exposed reflex outer corner and end flat so acute pairs cannot shoot a
        spike past the vertex. When all neighbors lie on one side, the outer
        edge meets the furthest perimeter neighbor (smallest cotangent). A
        centered double bond leaves the vertex to its neighbors, so it is not one.
        """
        length = math.hypot(vx, vy)
        if length <= 1e-9:
            return 0.0
        vectors = self._neighbor_vectors(atom_id, other_id, on_vertex=True)
        if not vectors:
            return 0.0
        pos_min: float | None = None
        neg_min: float | None = None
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
            cot = math.sqrt((1.0 + cosine) / (1.0 - cosine))
            if side > 0.0:
                if pos_min is None or cot < pos_min:
                    pos_min = cot
            elif neg_min is None or cot < neg_min:
                neg_min = cot
            if pos_min is not None and neg_min is not None:
                return 0.0
        if pos_min is not None:
            return pos_min
        if neg_min is not None:
            return -neg_min
        return 0.0

    def native_double_segments(
        self, x1, y1, x2, y2, *, style, normal, a_id=None, b_id=None
    ):
        """Place both strokes using the resolved chain or ring normal."""
        inner_nx, inner_ny = normal
        distances = self._native_double_distances(style)
        offsets = tuple((inner_nx * d, inner_ny * d) for d in distances)
        base_segment = self.label_trimmed_segment(a_id, b_id, x1, y1, x2, y2, offsets)
        begin = self._neighbor_vectors(a_id, b_id)
        end = self._neighbor_vectors(b_id, a_id)
        # Neither stroke of a centered pair starts at the atom, so both run on
        # to the bonds beside them instead of leaving a gap around the atom.
        meeting = normalized_plain_double_style(style, 2) == DOUBLE_STYLE_CENTER
        segments = [
            inset_segment(base_segment, normal, offset, begin, end, meeting=meeting)
            for offset in distances
        ]
        return segments[0], segments[1], normal

    def bond_stroke_corners(self, segment, a, b, a_id, b_id):
        """Paint the native flat inset and bounded primary-axis end mitres."""
        x1, y1, x2, y2 = segment
        dx, dy = b.x - a.x, b.y - a.y
        length = math.hypot(dx, dy) or 1.0
        stroke_dx, stroke_dy = x2 - x1, y2 - y1
        stroke_length = math.hypot(stroke_dx, stroke_dy)
        nx, ny = (
            (-stroke_dy / stroke_length, stroke_dx / stroke_length)
            if stroke_length > 1e-9
            else (-dy / length, dx / length)
        )
        half = self.context.renderer.bond_line_width() / 2.0
        on_axis = abs((x1 - a.x) * nx + (y1 - a.y) * ny) < 1e-7
        max_shift = min(6.0 * half, 0.45 * length)
        cot_a = (
            self._stroke_endpoint_cotangent(a_id, b_id, dx, dy, nx, ny)
            if on_axis and math.hypot(x1 - a.x, y1 - a.y) < 1e-7
            else 0.0
        )
        cot_b = (
            self._stroke_endpoint_cotangent(b_id, a_id, -dx, -dy, nx, ny)
            if on_axis and math.hypot(x2 - b.x, y2 - b.y) < 1e-7
            else 0.0
        )
        ux, uy = dx / length, dy / length

        def endpoint(x, y, dir_x, dir_y, cot, off):
            shift = off * cot
            if abs(shift) > max_shift:
                shift = 0.0
            return (
                x + nx * off + dir_x * shift,
                y + ny * off + dir_y * shift,
            )

        return [
            endpoint(x1, y1, ux, uy, cot_a, -half),
            endpoint(x2, y2, -ux, -uy, cot_b, -half),
            endpoint(x2, y2, -ux, -uy, cot_b, half),
            endpoint(x1, y1, ux, uy, cot_a, half),
        ]

    def _stereo_stem(
        self, a_id, b_id, x1, y1, x2, y2
    ) -> tuple[tuple[float, float, float, float], float]:
        length = math.hypot(x2 - x1, y2 - y1) or 1.0
        width = self.context.renderer.bold_bond_pen().widthF()
        half_width = width / 2.0
        ox = -(y2 - y1) / length * half_width
        oy = (x2 - x1) / length * half_width
        stem = self.label_trimmed_segment(
            a_id, b_id, x1, y1, x2, y2, ((-ox, -oy), (ox, oy))
        )
        return stem, width

    def wedge_triangle(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        a_id: int | None = None,
        b_id: int | None = None,
    ) -> tuple[
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
    ]:
        stem, width = self._stereo_stem(a_id, b_id, x1, y1, x2, y2)
        return wedge_triangle_from_segment(
            stem,
            max_width=width,
            shifts=self._wedge_end_shifts(a_id, b_id, x1 - x2, y1 - y2),
        )

    def _wedge_end_shifts(self, a_id, b_id, dx, dy) -> tuple[float, float]:
        """Cut each wide corner of a wedge along the bond it meets.

        ``(dx, dy)`` runs from the wide end back to the tip. A corner ends on
        the nearest bond on its side; with none there, on the line of the bond
        across from it, carried on past the atom.
        """
        length = math.hypot(dx, dy)
        if length <= 1e-9:
            return 0.0, 0.0
        # The left corner of the wedge is on the right of the way back.
        nx, ny = dy / length, -dx / length
        # The cosine of the nearest neighbor on each side.
        left: float | None = None
        right: float | None = None
        for vx, vy in self._neighbor_vectors(b_id, a_id, on_vertex=True):
            distance = math.hypot(vx, vy)
            if distance <= 1e-9:
                continue
            side = (vx * nx + vy * ny) / distance
            if abs(side) <= 1e-9:
                continue
            cosine = (vx * dx + vy * dy) / (distance * length)
            if side > 0.0:
                left = cosine if left is None else max(left, cosine)
            else:
                right = cosine if right is None else max(right, cosine)
        # A corner with no bond on its side follows the other one's line.
        if left is None:
            if right is None:
                return 0.0, 0.0
            left = -right
        elif right is None:
            right = -left

        def shift(cosine: float) -> float:
            # Bounded both ways: neither a bond nearly in line with the wedge
            # nor one folded back on it may tear a corner off its end.
            reach = meeting_cotangent(-min(1.0, abs(cosine)))
            return math.copysign(reach, cosine)

        return shift(left), shift(right)

    def hash_topology_count(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        a_id: int | None = None,
        b_id: int | None = None,
    ) -> int:
        """Choose fresh hatch topology from the label-trimmed visible stem.

        Counting the full bond compresses too many strokes between large atom
        labels. Keep the established minimum of three items, including a fully
        clipped stem; in-place gesture updates deliberately retain their count.
        """
        stem, _ = self._stereo_stem(a_id, b_id, x1, y1, x2, y2)
        return self._hash_count_for_stem(stem)

    def _hash_count_for_stem(self, stem: tuple[float, float, float, float]) -> int:
        start_x, start_y, end_x, end_y = stem
        length = math.hypot(end_x - start_x, end_y - start_y)
        return max(3, int(length / max(self.context.renderer.hash_spacing(), 1e-6)))

    def hash_segments(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        count: int | None,
        a_id: int | None = None,
        b_id: int | None = None,
    ) -> list[tuple[float, float, float, float]]:
        stem, width = self._stereo_stem(a_id, b_id, x1, y1, x2, y2)
        if count is None:
            count = self._hash_count_for_stem(stem)
        return hash_segments_from_segment(
            stem,
            count=count,
            max_size=width,
        )


__all__ = ["BondLineGeometryService"]
