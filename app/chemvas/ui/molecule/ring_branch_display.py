"""Display-only rigid rotation for inward-pointing ring branches.

Identifies pendant branches attached to ring atoms via graph bridge bonds
(regardless of element, valence, bond order, chain length, branching, or
pendant ring systems) and rigidly rotates complete inward branches around their
pivot into open external sectors without reflections or model mutations.
"""

from __future__ import annotations

import math
from collections import ChainMap, deque
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, override

from PyQt6 import sip
from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import QPainterPath, QPainterPathStroker, QTransform

from chemvas.domain.document import Atom
from chemvas.domain.document.bond_line_offsets import CANVAS_DOUBLE_SPACING_FACTOR
from chemvas.features.annotations import atom_label_presentation
from chemvas.features.graph import reachable_component_without_edge
from chemvas.features.rendering import BOLD_BOND_STYLES, is_dotted_double_bond_style
from chemvas.ui.canvas.graphics_items import AtomLabelItem
from chemvas.ui.molecule.native_atom_labels import NativeAtomLabelItem

if TYPE_CHECKING:
    from chemvas.domain.document import Bond, MoleculeModel
    from chemvas.ui.scene.scene_render_context import SceneRenderContext

_Positions = dict[int, tuple[float, float]]
_Point = tuple[float, float]
_Sector = tuple[float, float]

_TWO_PI = 2.0 * math.pi
_MIN_BOND_LENGTH = 1e-6
_MIN_INTERIOR_SPAN_RAD = math.radians(15.0)
_MIN_EXTERIOR_SPAN_RAD = math.radians(45.0)
_MAX_HALF_SPREAD_RAD = math.radians(30.0)
_EDGE_MARGIN_RAD = math.radians(2.0)
_MIN_BRANCH_SEPARATION_RAD = math.radians(2.0)
_MAX_SHORTEST_RING_PATHS = 16

_PROTECTED_BOND_STYLES: frozenset[str] = frozenset(
    {
        "wedge",
        "hash",
        "wavy",
        "hash_plain",
        "double_either",
        "dotted",
        "bold",
        *BOLD_BOND_STYLES,
    }
)


class _DisplayAtomMap(Mapping[int, Atom]):
    """Read-only atom mapping overlaying display coordinates without mutating model."""

    __slots__ = ("_atoms", "_positions")

    def __init__(self, atoms: dict[int, Atom], positions: _Positions) -> None:
        self._atoms = atoms
        self._positions = positions

    @override
    def __getitem__(self, key: int) -> Atom:
        atom = self._atoms[key]
        pos = self._positions.get(key)
        if pos is None:
            return atom
        return replace(atom, x=pos[0], y=pos[1])

    @override
    def __iter__(self) -> Iterator[int]:
        return iter(self._atoms)

    @override
    def __len__(self) -> int:
        return len(self._atoms)

    @override
    def __contains__(self, key: object) -> bool:
        return key in self._atoms


class _DisplayModelView:
    """Lightweight read-only view of ``MoleculeModel`` using display coordinates."""

    __slots__ = ("_model", "atoms")

    def __init__(self, model: MoleculeModel, positions: _Positions) -> None:
        self._model = model
        self.atoms = _DisplayAtomMap(model.atoms, positions)

    def atom_for_id(self, atom_id: int | None) -> Atom | None:
        return None if atom_id is None else self.atoms.get(atom_id)

    def __getattr__(self, name: str):
        return getattr(self._model, name)


def display_model_view(model: MoleculeModel, positions: _Positions | None):
    """Overlay displayed coordinates lazily, without copying the entire molecule."""
    return _DisplayModelView(model, positions) if positions else model


def apply_label_presentation(item: AtomLabelItem, model, atom_id: int) -> None:
    text, element, at_end, below = atom_label_presentation(
        model, atom_id, model.atoms[atom_id].element
    )
    item.setPlainText(text)
    if below is None:
        item.set_anchor(element, at_end=at_end)
    else:
        item.set_stack_anchor(element, hydrogens_below=below)


def label_probe(
    item: AtomLabelItem, model, atom_id: int, state, positions
) -> AtomLabelItem:
    """Measure changed anchors without using stale geometry from a previous solve."""
    old = getattr(state, "display_atom_positions", {})
    if not any(
        aid in positions or aid in old
        for aid in (atom_id, *state.graph_state.atom_neighbors.get(atom_id, ()))
    ):
        return item
    probe = AtomLabelItem()
    probe.setFont(item.font())
    apply_label_presentation(probe, model, atom_id)
    probe.setScale(item.scale())
    return probe


def _is_deleted(item: object) -> bool:
    try:
        return bool(sip.isdeleted(item))  # type: ignore[arg-type]
    except TypeError:
        return False


def _is_protected_bond(bond: Bond) -> bool:
    return bond.style in _PROTECTED_BOND_STYLES or is_dotted_double_bond_style(
        bond.style, bond.order
    )


def _point_to_segment_distance(pt: QPointF, seg: QLineF) -> float:
    dx, dy = seg.dx(), seg.dy()
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-12:
        return QLineF(pt, seg.p1()).length()
    t = ((pt.x() - seg.x1()) * dx + (pt.y() - seg.y1()) * dy) / len_sq
    return QLineF(pt, seg.pointAt(max(0.0, min(1.0, t)))).length()


def _segments_cross(a: QLineF, b: QLineF) -> bool:
    return a.intersects(b)[0] == QLineF.IntersectionType.BoundedIntersection


def _segment_aabb(seg: QLineF, pad: float) -> QRectF:
    return QRectF(seg.p1(), seg.p2()).normalized().adjusted(-pad, -pad, pad, pad)


def _segment_distance(a: QLineF, b: QLineF) -> float:
    if _segments_cross(a, b):
        return 0.0
    return min(
        _point_to_segment_distance(a.p1(), b),
        _point_to_segment_distance(a.p2(), b),
        _point_to_segment_distance(b.p1(), a),
        _point_to_segment_distance(b.p2(), a),
    )


def _signed_area_twice(points: list[_Point]) -> float:
    return math.fsum(
        points[i - 1][0] * y - x * points[i - 1][1] for i, (x, y) in enumerate(points)
    )


def _polygon_is_self_intersecting(points: list[_Point]) -> bool:
    edges = [QLineF(*points[i - 1], *pt) for i, pt in enumerate(points)]
    bounds = [_segment_aabb(edge, 1e-9) for edge in edges]
    active: list[int] = []
    for i in sorted(range(len(edges)), key=lambda i: bounds[i].left()):
        active = [j for j in active if bounds[j].right() >= bounds[i].left()]
        for j in active:
            if abs(i - j) in (1, len(edges) - 1):
                continue
            if (
                bounds[i].intersects(bounds[j])
                and _segment_distance(edges[i], edges[j]) < 1e-9
            ):
                return True
        active.append(i)
    return False


def _find_bridge_bonds(adj: dict[int, list[tuple[int, int]]]) -> set[int]:
    """Iterative O(V + E) Tarjan bridge-finding over the full-bond graph."""
    disc: dict[int, int] = {}
    low: dict[int, int] = {}
    bridges: set[int] = set()
    timer = 0
    for start in adj:
        if start in disc:
            continue
        disc[start] = low[start] = timer
        timer += 1
        stack: list[list[int]] = [[start, -1, 0]]
        while stack:
            frame = stack[-1]
            u, parent_bond, idx = frame
            neighbors = adj[u]
            if idx < len(neighbors):
                frame[2] = idx + 1
                v, bond_id = neighbors[idx]
                if bond_id == parent_bond:
                    continue
                if v not in disc:
                    disc[v] = low[v] = timer
                    timer += 1
                    stack.append([v, bond_id, 0])
                elif disc[v] < low[u]:
                    low[u] = disc[v]
            else:
                stack.pop()
                if stack:
                    parent = stack[-1][0]
                    if low[u] < low[parent]:
                        low[parent] = low[u]
                    if low[u] > disc[parent]:
                        bridges.add(parent_bond)
    return bridges


def _bond_stroke_half_width(renderer, bond: Bond) -> float:
    if bond.style in ("wedge", "hash") or bond.style in BOLD_BOND_STYLES:
        return float(renderer.bold_bond_width()) / 2.0
    half_line = float(renderer.bond_line_width()) / 2.0
    if bond.order >= 2:
        return (
            float(renderer.bond_spacing()) * CANVAS_DOUBLE_SPACING_FACTOR / 2.0
            + half_line
        )
    return half_line


def _scene_transform(pos: QPointF, scale: float, origin: QPointF) -> QTransform:
    if abs(scale - 1.0) <= 1e-9:
        return QTransform.fromTranslate(pos.x(), pos.y())
    ox, oy = origin.x(), origin.y()
    return (
        QTransform()
        .translate(pos.x() + ox, pos.y() + oy)
        .scale(scale, scale)
        .translate(-ox, -oy)
    )


def _label_anchor_center(item: AtomLabelItem) -> QPointF:
    anchor = getattr(item, "label_position_center", None)
    if not callable(anchor):
        anchor = getattr(item, "anchor_center", None)
    center = anchor() if callable(anchor) else None
    return item.boundingRect().center() if center is None else center


def _stroke_path(path: QPainterPath, half_width: float) -> QPainterPath:
    if half_width <= 1e-9 or path.isEmpty():
        return QPainterPath()
    stroker = QPainterPathStroker()
    stroker.setWidth(2.0 * half_width)
    stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
    stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return stroker.createStroke(path)


def _segment_stroke_path(seg: QLineF, half_width: float) -> QPainterPath:
    if half_width <= 0.0 or seg.length() <= 1e-9:
        return QPainterPath()
    path = QPainterPath(seg.p1())
    path.lineTo(seg.p2())
    return _stroke_path(path, half_width)


@dataclass(slots=True)
class _LabelObstacle:
    atom_id: int
    rect: QRectF
    item: AtomLabelItem | None
    pos: QPointF | None
    gap: float
    _glyph_path: QPainterPath | None = None

    def glyph_path(self) -> QPainterPath | None:
        if self.item is None or self.pos is None:
            return None
        if self._glyph_path is None:
            local_path = self.item.glyph_path()
            scale = float(self.item.scale())
            self._glyph_path = (
                local_path.translated(self.pos)
                if abs(scale - 1.0) <= 1e-9
                else _scene_transform(
                    self.pos, scale, self.item.transformOriginPoint()
                ).map(local_path)
            )
        return self._glyph_path

    def intersects_segment(self, line: QLineF, bond_half: float) -> bool:
        pad = bond_half + self.gap
        if not self.rect.intersects(_segment_aabb(line, pad)):
            return False
        path = self.glyph_path()
        if path is None:
            return True
        if path.isEmpty():
            return False
        if line.isNull():
            return path.intersects(_segment_aabb(line, pad))
        stroke = _segment_stroke_path(line, pad)
        return not stroke.isEmpty() and path.intersects(stroke)

    def intersects_label(self, other: _LabelObstacle) -> bool:
        pad = max(self.gap, other.gap)
        if not self.rect.intersects(other.rect.adjusted(-pad, -pad, pad, pad)):
            return False
        path_a = self.glyph_path()
        path_b = other.glyph_path()
        if path_a is None or path_b is None:
            return True
        if path_a.isEmpty() or path_b.isEmpty():
            return False
        if path_a.intersects(path_b):
            return True
        stroke_b = _stroke_path(path_b, pad)
        return not stroke_b.isEmpty() and path_a.intersects(stroke_b)


@dataclass(frozen=True, slots=True)
class _RingGeometry:
    n1: int
    theta1: float
    theta2: float
    interior_span: float
    exterior_span: float
    abs_area2: float
    area_sign: int


@dataclass(frozen=True, slots=True)
class _Branch:
    root_id: int
    atoms: frozenset[int]
    bonds: frozenset[int]
    sector_idx: int
    rel_angle: float


@dataclass(frozen=True, slots=True)
class _CandidatePivot:
    pivot_id: int
    inward_branches: tuple[_Branch, ...]
    open_sectors: tuple[_Sector, ...]
    total_atoms: int


@dataclass(slots=True)
class _Stroke:
    ends: frozenset[int]
    line: QLineF
    half: float

    def conflicts(self, other: _Stroke | _LabelObstacle, width: float) -> bool:
        if isinstance(other, _LabelObstacle):
            return other.atom_id not in self.ends and other.intersects_segment(
                self.line, self.half
            )
        if not self.ends.isdisjoint(other.ends):
            # The shared join is intentional, a folded-back arm is not.
            if self.ends == other.ends:
                return True
            for line, peer in ((self.line, other.line), (other.line, self.line)):
                far = (
                    line.p1() if line.p1() not in (peer.p1(), peer.p2()) else line.p2()
                )
                if _point_to_segment_distance(far, peer) < self.half + other.half:
                    return True
            return False
        gap = max(width, 0.12 * min(self.line.length(), other.line.length()))
        return _segment_distance(self.line, other.line) < self.half + other.half + gap


# Index only once a real candidate exists. Each accepted rotation replaces the
# indexed geometry so later branches see the actual displayed obstacles.
_Key = tuple[str, int]
_Obstacle = _Stroke | _LabelObstacle
_Cells = list[tuple[int, int]] | None


class _ObstacleGrid:
    def __init__(self, size: float, width: float):
        self.size = max(1.0, size)
        self.width = width
        self.cells: dict[tuple[int, int], set[_Key]] = {}
        self.entries: dict[_Key, _Obstacle] = {}
        self.large: set[_Key] = set()

    def cells_for(self, obj: _Obstacle) -> _Cells:
        if isinstance(obj, _Stroke):
            rect = _segment_aabb(
                obj.line, obj.half + max(self.width, 0.12 * obj.line.length())
            )
        else:
            g = obj.gap
            rect = obj.rect.adjusted(-g, -g, g, g)
        x, y, r, b = (math.floor(v / self.size) for v in rect.getCoords())
        if (r - x + 1) * (b - y + 1) > 256:
            return None
        return [(i, j) for i in range(x, r + 1) for j in range(y, b + 1)]

    def update(self, entries: dict[_Key, _Obstacle]) -> None:
        for key, obj in entries.items():
            self.place(key, obj, self.cells_for(obj))

    def place(self, key: _Key, obj: _Obstacle, cells: _Cells) -> None:
        if key in self.entries:
            self.large.discard(key)
            for cell in self.cells_for(self.entries[key]) or ():
                self.cells[cell].discard(key)
        self.entries[key] = obj
        if cells is None:
            self.large.add(key)
        else:
            for cell in cells:
                self.cells.setdefault(cell, set()).add(key)

    def nearby(self, cells: _Cells):
        if cells is None:
            return self.entries.keys()
        keys = self.large.copy()
        for cell in cells:
            keys.update(self.cells.get(cell, ()))
        return keys


def _split_exterior_sectors(
    exterior_sectors: list[_Sector], outward_angles: list[float]
) -> list[_Sector]:
    open_sectors: list[_Sector] = []
    for start, span in exterior_sectors:
        cuts = sorted(
            rel
            for phi in outward_angles
            if _EDGE_MARGIN_RAD
            < (rel := (phi - start) % _TWO_PI)
            < span - _EDGE_MARGIN_RAD
        )
        prev = 0.0
        for cut in (*cuts, span):
            sub_span = cut - prev
            if sub_span >= _MIN_EXTERIOR_SPAN_RAD:
                open_sectors.append(((start + prev) % _TWO_PI, sub_span))
            prev = cut
    open_sectors.sort(key=lambda s: (-round(s[1], 6), s[0]))
    return open_sectors


def _angle_diff_rad(a: float, b: float) -> float:
    return abs((a - b + math.pi) % _TWO_PI - math.pi)


class _RingBranchDisplaySolver:
    """Topology-driven display-only solver for inward ring branches."""

    def __init__(self, context: SceneRenderContext) -> None:
        self.context = context
        self.model = context.model
        self._full_adj: dict[int, list[tuple[int, int]]] = {}
        self._ring_adj: dict[int, list[int]] = {}
        self._bridges: set[int] = set()
        self._fixed: set[int] = set()
        self._simple_neighbors: dict[int, tuple[int, int, float]] = {}

    def solve(self) -> _Positions:
        if len(self.model.atoms) < 4 or len(self.model.bonds) < 4:
            return {}
        if any(
            not (math.isfinite(a.x) and math.isfinite(a.y))
            for a in self.model.atoms.values()
        ):
            return {}
        self._build_graph_topology()
        if not self._ring_adj:
            return {}
        candidates = self._find_candidate_pivots()
        if not candidates:
            return {}
        self.bond_line_width = float(self.context.renderer.bond_line_width())
        self.grid = _ObstacleGrid(
            self.context.renderer.style.bond_length_px, self.bond_line_width
        )
        self.grid.update(
            self._obstacles(self.model.atoms, range(len(self.model.bonds)), {})
        )
        # Resolve smaller branches before enclosing pendant rings (bottom-up).
        candidates.sort(key=lambda c: (c.total_atoms, c.pivot_id))
        resolved: _Positions = {}
        for candidate in candidates:
            if candidate.pivot_id in resolved:
                continue
            placement = self._resolve_candidate(candidate, resolved)
            if placement is not None:
                resolved.update(placement)
        return resolved

    def _build_graph_topology(self) -> None:
        atoms = self.model.atoms
        adj: dict[int, list[tuple[int, int]]] = {}
        for bond_id, bond in enumerate(self.model.bonds):
            if bond is None:
                continue
            if bond.a == bond.b or bond.a not in atoms or bond.b not in atoms:
                self._fixed.update((bond.a, bond.b))
                continue
            a, b = atoms[bond.a], atoms[bond.b]
            if (
                _is_protected_bond(bond)
                or math.hypot(a.x - b.x, a.y - b.y) <= _MIN_BOND_LENGTH
                or (
                    bond.order >= 2
                    and self.context.bonds.line_geometry._has_directed_side(
                        bond.a, bond.b
                    )
                )
            ):
                self._fixed.update((bond.a, bond.b))
            if bond.style == "dotted":
                continue
            adj.setdefault(bond.a, []).append((bond.b, bond_id))
            adj.setdefault(bond.b, []).append((bond.a, bond_id))
        # A movable pivot needs two ring edges and at least one bridge.
        if not any(len(edges) >= 3 for edges in adj.values()):
            return
        self._full_adj = adj
        self._bridges = _find_bridge_bonds(adj)
        if not self._bridges:
            return
        ring_adj: dict[int, list[int]] = {}
        for u, edges in adj.items():
            r_nbs = [v for v, bid in edges if bid not in self._bridges]
            if len(r_nbs) >= 2:
                ring_adj[u] = r_nbs
        self._ring_adj = ring_adj

    def _fixed_atom(self, atom_id: int) -> bool:
        if atom_id in self._fixed:
            return True
        atom_state = self.context.state.atom_graphics_state
        item = atom_state.atom_items.get(atom_id)
        if isinstance(item, NativeAtomLabelItem) and not _is_deleted(item):
            return True
        atom = self.model.atoms.get(atom_id)
        native = atom_state.native_labels.get(atom_id)
        return atom is not None and native is not None and native.text == atom.element

    def _shortest_cycles_through_pair(
        self, pivot_id: int, n1: int, n2: int
    ) -> list[list[int]]:
        ring_adj = self._ring_adj
        dist: dict[int, int] = {n1: 0}
        parents: dict[int, list[int]] = {n1: []}
        queue: deque[int] = deque([n1])
        target_dist: int | None = None

        while queue:
            u = queue.popleft()
            du = dist[u]
            if target_dist is not None and du >= target_dist:
                continue
            for v in ring_adj.get(u, ()):
                if v == pivot_id:
                    continue
                nd = du + 1
                prev = dist.get(v)
                if prev is None:
                    dist[v] = nd
                    parents[v] = [u]
                    if v == n2:
                        target_dist = nd
                    else:
                        queue.append(v)
                elif prev == nd:
                    parents[v].append(u)

        if target_dist is None:
            return []

        cycles: list[list[int]] = []

        # Iterate the predecessor DAG without a recursion limit on macrocycles.
        path = [n2]
        stack = [iter(parents[n2])]
        while stack and len(cycles) < _MAX_SHORTEST_RING_PATHS:
            node = next(stack[-1], None)
            if node is None:
                stack.pop()
                path.pop()
            elif node == n1:
                cycles.append([pivot_id, n1, *reversed(path)])
            else:
                path.append(node)
                stack.append(iter(parents[node]))
        return cycles

    def _ring_geometry(self, cycle: list[int]) -> _RingGeometry | None:
        if len(cycle) < 3:
            return None
        atoms = self.model.atoms
        pts = [(atoms[aid].x, atoms[aid].y) for aid in cycle]
        edge_len_sum = 0.0
        count = len(pts)
        for idx in range(count):
            x1, y1 = pts[idx]
            x2, y2 = pts[(idx + 1) % count]
            edge_len = math.hypot(x2 - x1, y2 - y1)
            if edge_len <= _MIN_BOND_LENGTH:
                return None
            edge_len_sum += edge_len
        mean_edge = edge_len_sum / count
        area2 = _signed_area_twice(pts)
        abs_area2 = abs(area2)
        if abs_area2 <= 2e-4 * mean_edge * mean_edge:
            return None
        if _polygon_is_self_intersecting(pts):
            return None

        pivot_id = cycle[0]
        if all(len(self._ring_adj[aid]) == 2 for aid in cycle):
            # Every substituted vertex on a simple cycle uses this same winding.
            if area2 < 0:
                cycle.reverse()
            for i, aid in enumerate(cycle):
                self._simple_neighbors[aid] = (
                    cycle[(i + 1) % count],
                    cycle[i - 1],
                    abs_area2,
                )
            return self._corner(pivot_id, *self._simple_neighbors[pivot_id])
        n1, n2 = cycle[1], cycle[-1]
        if area2 < 0:
            n1, n2 = n2, n1
        return self._corner(cycle[0], n1, n2, area2)

    def _corner(self, pivot_id, n1, n2, area2) -> _RingGeometry | None:
        atoms = self.model.atoms
        px, py = atoms[pivot_id].x, atoms[pivot_id].y
        a1, a2 = atoms[n1], atoms[n2]
        theta1 = math.atan2(a1.y - py, a1.x - px)
        theta2 = math.atan2(a2.y - py, a2.x - px)
        interior_span = (theta2 - theta1) % _TWO_PI
        exterior_span = _TWO_PI - interior_span
        if (
            interior_span < _MIN_INTERIOR_SPAN_RAD
            or exterior_span < _MIN_EXTERIOR_SPAN_RAD
        ):
            return None
        return _RingGeometry(
            n1=n1,
            theta1=theta1,
            theta2=theta2,
            interior_span=interior_span,
            exterior_span=exterior_span,
            abs_area2=abs(area2),
            area_sign=1 if area2 > 0 else -1,
        )

    def _select_smaller_ring(
        self, pivot_id: int, n1: int, n2: int
    ) -> _RingGeometry | None:
        if pivot_id in self._simple_neighbors:
            return self._corner(pivot_id, *self._simple_neighbors[pivot_id])
        cycles = self._shortest_cycles_through_pair(pivot_id, n1, n2)
        if not cycles:
            return None
        geoms = [
            geom for cycle in cycles if (geom := self._ring_geometry(cycle)) is not None
        ]
        if not geoms:
            return None
        if len(geoms) == 1:
            return geoms[0]
        geoms.sort(key=lambda g: g.abs_area2)
        smallest = geoms[0]
        for other in geoms[1:]:
            if other.area_sign != smallest.area_sign and abs(
                other.abs_area2 - smallest.abs_area2
            ) <= 0.05 * max(other.abs_area2, smallest.abs_area2):
                return None
        return smallest

    def _sectors_for_pivot(
        self, pivot_id: int, ring_nbs: list[int]
    ) -> tuple[list[_Sector], list[_Sector]] | None:
        if len(ring_nbs) == 2:
            ring = self._select_smaller_ring(pivot_id, ring_nbs[0], ring_nbs[1])
            if ring is None:
                return None
            return [(ring.theta1, ring.interior_span)], [
                (ring.theta2, ring.exterior_span)
            ]

        atoms = self.model.atoms
        pivot = atoms[pivot_id]
        ordered = sorted(
            (
                (math.atan2(atoms[nb].y - pivot.y, atoms[nb].x - pivot.x) % _TWO_PI, nb)
                for nb in ring_nbs
            ),
            key=lambda entry: entry[0],
        )
        interior: list[_Sector] = []
        exterior: list[_Sector] = []
        count = len(ordered)
        for idx in range(count):
            ang_u, u = ordered[idx]
            ang_v, v = ordered[(idx + 1) % count]
            span = (ang_v - ang_u) % _TWO_PI
            if span < _MIN_INTERIOR_SPAN_RAD:
                return None
            ring = self._select_smaller_ring(pivot_id, u, v)
            if ring is not None and ring.n1 == u:
                interior.append((ang_u, span))
            else:
                exterior.append((ang_u, span))
        if not interior or not exterior:
            return None
        return interior, exterior

    def _find_candidate_pivots(self) -> list[_CandidatePivot]:
        atoms = self.model.atoms
        candidates: list[_CandidatePivot] = []
        adjacency: dict[int, list[int]] | None = None
        for pivot_id in sorted(self._ring_adj):
            bridge_edges = [
                (nb, bid)
                for nb, bid in self._full_adj[pivot_id]
                if bid in self._bridges
            ]
            if not bridge_edges or self._fixed_atom(pivot_id):
                continue
            sectors = self._sectors_for_pivot(pivot_id, self._ring_adj[pivot_id])
            if sectors is None:
                continue
            interior_sectors, exterior_sectors = sectors
            pivot = atoms[pivot_id]

            inward_specs = []
            outward_angles = []
            for root_id, bid in bridge_edges:
                root = atoms[root_id]
                phi = math.atan2(root.y - pivot.y, root.x - pivot.x)
                for idx, (start, span) in enumerate(interior_sectors):
                    rel = (phi - start) % _TWO_PI
                    if _EDGE_MARGIN_RAD < rel < span - _EDGE_MARGIN_RAD:
                        inward_specs.append((root_id, bid, phi, idx, rel))
                        break
                else:
                    outward_angles.append(phi)

            if not inward_specs:
                continue
            # Reject coincident inward branches (degenerate overlap at pivot).
            if any(
                _angle_diff_rad(inward_specs[i][2], inward_specs[j][2])
                < _MIN_BRANCH_SEPARATION_RAD
                for i in range(len(inward_specs))
                for j in range(i + 1, len(inward_specs))
            ):
                continue

            open_sectors = _split_exterior_sectors(exterior_sectors, outward_angles)
            if not open_sectors:
                continue

            branches: list[_Branch] = []
            for root_id, bid, _, idx, rel in inward_specs:
                if len(self._full_adj[root_id]) == 1:
                    if self._fixed_atom(root_id):
                        break
                    group = frozenset((root_id,))
                    bonds = frozenset((bid,))
                else:
                    if adjacency is None:
                        adjacency = {
                            u: [v for v, _ in edges]
                            for u, edges in self._full_adj.items()
                        }
                    group = frozenset(
                        reachable_component_without_edge(
                            root_id, adjacency, blocked_edge=(pivot_id, root_id)
                        )
                    )
                    if any(self._fixed_atom(aid) for aid in group):
                        break
                    bonds = frozenset(
                        edge for u in group for _, edge in self._full_adj[u]
                    )
                branches.append(_Branch(root_id, group, bonds, idx, rel))
            if len(branches) != len(inward_specs):
                continue
            branches.sort(key=lambda b: (b.sector_idx, b.rel_angle, b.root_id))
            candidates.append(
                _CandidatePivot(
                    pivot_id=pivot_id,
                    inward_branches=tuple(branches),
                    open_sectors=tuple(open_sectors),
                    total_atoms=sum(len(b.atoms) for b in branches),
                )
            )
        return candidates

    def _candidate_assignments(
        self, candidate: _CandidatePivot
    ) -> Iterator[list[tuple[_Branch, float]]]:
        branches = candidate.inward_branches
        k = len(branches)
        for sec_start, sec_span in candidate.open_sectors:
            bisector = sec_start + 0.5 * sec_span
            step = min(sec_span / (k + 1), 2.0 * _MAX_HALF_SPREAD_RAD)
            if k > 1 and step < _MIN_BRANCH_SEPARATION_RAD:
                continue
            angles = [bisector + (0.5 * (k - 1) - j) * step for j in range(k)]
            yield list(zip(branches, angles, strict=True))
            if k == 2:
                yield [(branches[0], angles[1]), (branches[1], angles[0])]

        if k >= 2 and len(candidate.open_sectors) >= k:
            bisectors = [
                sec_start + 0.5 * sec_span
                for sec_start, sec_span in candidate.open_sectors[:k]
            ]
            yield list(zip(branches, bisectors, strict=True))
            if k == 2:
                yield [(branches[0], bisectors[1]), (branches[1], bisectors[0])]

    def _resolve_candidate(
        self, candidate: _CandidatePivot, resolved: _Positions
    ) -> _Positions | None:
        px, py = self._atom_xy(candidate.pivot_id, resolved)
        constraints = self._double_bond_constraints(candidate.pivot_id)
        for assignments in self._candidate_assignments(candidate):
            cand_positions: _Positions = {}
            for branch, target_angle in assignments:
                rx, ry = self._atom_xy(branch.root_id, resolved)
                if len(branch.atoms) == 1:
                    # Retain the original bisector projection for terminal pairs.
                    length = math.hypot(rx - px, ry - py)
                    cand_positions[branch.root_id] = (
                        px + length * math.cos(target_angle),
                        py + length * math.sin(target_angle),
                    )
                    continue
                delta = target_angle - math.atan2(ry - py, rx - px)
                cos_d = math.cos(delta)
                sin_d = math.sin(delta)
                for aid in branch.atoms:
                    ax, ay = self._atom_xy(aid, resolved)
                    dx, dy = ax - px, ay - py
                    cand_positions[aid] = (
                        px + dx * cos_d - dy * sin_d,
                        py + dx * sin_d + dy * cos_d,
                    )
            trial = ChainMap(cand_positions, resolved)
            if any(
                self._double_bond_side(candidate.pivot_id, other_id, trial) != stored
                for other_id, stored in constraints
            ):
                continue
            if self._placement_is_safe(candidate, cand_positions, trial):
                return cand_positions
        return None

    def _double_bond_constraints(self, pivot_id: int) -> list[tuple[int, int]]:
        """Collect the stored E/Z constraints shared by all placements at this pivot.

        A branch turned about its pivot can cross the axis of a ring double
        bond, or carry an exocyclic double bond to the other side of the ring.
        Geometry that the stored drawing leaves open may change.
        """
        constraints = []
        for other_id, bond_id in self._full_adj[pivot_id]:
            bond = self.model.bonds[bond_id]
            if (
                bond is None
                or bond.order != 2
                or self._has_equal_leaves(pivot_id, other_id)
                or self._has_equal_leaves(other_id, pivot_id)
            ):
                continue
            stored = self._double_bond_side(pivot_id, other_id, {})
            if stored:
                constraints.append((other_id, stored))
        return constraints

    def _has_equal_leaves(self, end_id: int, far_id: int) -> bool:
        """Whether a double-bond end holds two equal terminal atoms, as in C(CH3)2."""
        leaves = [
            (
                self.model.atoms[atom_id].element,
                self.model.atom_annotations.get(atom_id),
            )
            for atom_id, _ in self._full_adj[end_id]
            if atom_id != far_id and len(self._full_adj[atom_id]) == 1
        ]
        return len(leaves) == 2 and leaves[0] == leaves[1]

    def _double_bond_side(
        self, a_id: int, b_id: int, positions: Mapping[int, _Point]
    ) -> int:
        """Return 1 or -1 for the two geometries of a-b, or 0 when undefined.

        The first neighbour at each end is the reference. An end is undefined
        without neighbours, or when two lie on the same side or on the axis.
        """
        ax, ay = self._atom_xy(a_id, positions)
        bx, by = self._atom_xy(b_id, positions)
        geometry = 1
        for end_id, far_id in ((a_id, b_id), (b_id, a_id)):
            sides = []
            for atom_id, _ in self._full_adj[end_id]:
                if atom_id == far_id:
                    continue
                x, y = self._atom_xy(atom_id, positions)
                cross = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
                sides.append((cross > 1e-6) - (cross < -1e-6))
            if not sides or 0 in sides or len(set(sides)) != len(sides):
                return 0
            geometry *= sides[0]
        return geometry

    def _label_obstacle_for(
        self,
        atom_id: int,
        positions: _Positions,
        view,
    ) -> _LabelObstacle | None:
        scene = self.context.scene
        atom_state = self.context.state.atom_graphics_state
        item = atom_state.atom_items.get(atom_id)
        if (
            item is None
            or _is_deleted(item)
            or item.scene() is not scene
            or not item.isVisible()
        ):
            return None
        atom = self.model.atoms.get(atom_id)
        if atom is None:
            return None
        if isinstance(item, NativeAtomLabelItem):
            rect = item.sceneBoundingRect().normalized()
            if rect.isEmpty():
                return None
            span = max(rect.width(), rect.height())
            gap = min(self.bond_line_width, span * 0.12) if span > 0.0 else 0.0
            return _LabelObstacle(atom_id, rect, None, None, gap)
        if not isinstance(item, AtomLabelItem) or item.data(1) != atom_id:
            return None

        probe = label_probe(item, view, atom_id, self.context.state, positions)
        base_rect = probe._base_rect()
        if base_rect.isEmpty():
            return None
        ax, ay = positions.get(atom_id, (atom.x, atom.y))
        dx, dy = self.context.bonds.line_geometry.terminal_label_offset_for(
            atom_id, display_positions=positions
        )
        style_offset = float(self.context.renderer.style.atom_label_offset_px)
        center = _label_anchor_center(probe)
        pos = QPointF(
            ax + dx - center.x() + style_offset,
            ay + dy - center.y() - style_offset,
        )
        rect = (
            _scene_transform(pos, float(probe.scale()), probe.transformOriginPoint())
            .mapRect(base_rect)
            .normalized()
        )
        span = max(rect.width(), rect.height())
        gap = min(self.bond_line_width, span * 0.12) if span > 0.0 else 0.0
        return _LabelObstacle(atom_id, rect, probe, pos, gap)

    def _atom_xy(self, atom_id: int, positions: Mapping[int, _Point]) -> _Point:
        override = positions.get(atom_id)
        if override is not None:
            return override
        atom = self.model.atoms[atom_id]
        return atom.x, atom.y

    def _obstacles(self, atoms, bonds, positions) -> dict[_Key, _Obstacle]:
        view = display_model_view(self.model, positions)
        result: dict[_Key, _Obstacle] = {}
        for aid in atoms:
            label = self._label_obstacle_for(aid, positions, view)
            if label is not None:
                result["label", aid] = label
            if aid not in self._full_adj:
                xy = self._atom_xy(aid, positions)
                result["point", aid] = _Stroke(
                    frozenset({aid}), QLineF(*xy, *xy), self.bond_line_width
                )
        for bid in bonds:
            bond = self.model.bond_for_id(bid)
            if (
                bond is None
                or bond.a not in self.model.atoms
                or bond.b not in self.model.atoms
            ):
                continue
            line = QLineF(
                *self._atom_xy(bond.a, positions), *self._atom_xy(bond.b, positions)
            )
            result["bond", bid] = _Stroke(
                frozenset((bond.a, bond.b)),
                line,
                _bond_stroke_half_width(self.context.renderer, bond),
            )
        return result

    def _placement_is_safe(
        self,
        candidate: _CandidatePivot,
        cand_positions: _Positions,
        trial: Mapping[int, _Point],
    ) -> bool:
        bonds = {bid for branch in candidate.inward_branches for bid in branch.bonds}
        moved = self._obstacles([*cand_positions, candidate.pivot_id], bonds, trial)
        local = _ObstacleGrid(self.grid.size, self.bond_line_width)
        for key, obj in moved.items():
            # Both grids use the same cell size and stroke padding.
            cells = self.grid.cells_for(obj)
            for grid in (self.grid, local):
                for other_key in grid.nearby(cells):
                    if grid is self.grid and other_key in moved:
                        continue
                    other = grid.entries[other_key]
                    if isinstance(obj, _Stroke):
                        hit = obj.conflicts(other, self.bond_line_width)
                    elif isinstance(other, _Stroke):
                        hit = other.conflicts(obj, self.bond_line_width)
                    else:
                        hit = obj.intersects_label(other)
                    if hit:
                        return False
            local.place(key, obj, cells)
        self.grid.update(moved)
        return True


def compute_ring_branch_display_positions(
    context: SceneRenderContext,
) -> dict[int, tuple[float, float]]:
    """Compute display-only rigidly rotated positions for inward ring branches."""
    return _RingBranchDisplaySolver(context).solve()


__all__ = ["compute_ring_branch_display_positions", "display_model_view"]
