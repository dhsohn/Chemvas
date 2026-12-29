"""Display-only terminal bond rotation to clear colliding atom label glyphs.

All adjusted endpoints are derived from canonical model coordinates so repeated
relayouts cannot drift and stale adjustments clear automatically when the model
changes. The underlying ``MoleculeModel`` is never mutated.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from PyQt6.QtCore import QLineF, QPointF, QRectF
from PyQt6.QtGui import QPainterPath, QTransform

from chemvas.domain.elements import ATOMIC_NUMBERS
from chemvas.features.rendering import BOLD_BOND_STYLES
from chemvas.ui.canvas.graphics_items import AtomLabelItem
from chemvas.ui.molecule.native_atom_labels import NativeAtomLabelItem
from chemvas.ui.molecule.ring_branch_display import (
    _bond_stroke_half_width,
    _is_deleted,
    _label_anchor_center,
    _point_to_segment_distance,
    _scene_transform,
    _segment_aabb,
    _segment_stroke_path,
    _segments_cross,
    _stroke_path,
    compute_ring_branch_display_positions,
    display_model_view,
    label_probe,
)

if TYPE_CHECKING:
    from chemvas.ui.scene.scene_render_context import SceneRenderContext

_Positions = dict[int, tuple[float, float]]

_MAX_ROTATION_DEG = 30.0
_SCAN_STEP_DEG = 1.0
_MAX_SCAN_STEPS = round(_MAX_ROTATION_DEG / _SCAN_STEP_DEG)
_BISECT_ITERATIONS = 10
_MIN_SIBLING_ANGLE_DEG = 25.0
_SIBLING_ANGLE_PRESERVE_RATIO = 0.75
_ZERO_POINT = QPointF(0.0, 0.0)

_NON_ROTATABLE_BOND_STYLES: frozenset[str] = frozenset(
    {"wedge", "hash", "wavy", "hash_plain", "double_either", *BOLD_BOND_STYLES}
)


def _rotate_point(pivot: QPointF, point: QPointF, angle_deg: float) -> QPointF:
    px, py = pivot.x(), pivot.y()
    return (
        QTransform().translate(px, py).rotate(angle_deg).translate(-px, -py).map(point)
    )


def _angle_between_deg(a: QLineF, b: QLineF) -> float:
    if a.length() <= 1e-9 or b.length() <= 1e-9:
        return 180.0
    angle = a.angleTo(b)
    return min(angle, 360.0 - angle)


@dataclass(slots=True)
class _Label:
    atom_id: int
    item: AtomLabelItem
    center: QPointF
    pos: QPointF
    base_rect: QRectF


@dataclass(slots=True)
class _Glyph:
    path: QPainterPath
    rect: QRectF
    gap: float
    inscribed_radius: float
    _stroke: QPainterPath | None = None

    def path_shifted(self, delta: QPointF) -> QPainterPath:
        return self.path if delta.isNull() else self.path.translated(delta)

    def rect_shifted(self, delta: QPointF) -> QRectF:
        return self.rect if delta.isNull() else self.rect.translated(delta)

    def stroke_shifted(self, delta: QPointF) -> QPainterPath:
        if self._stroke is None:
            self._stroke = _stroke_path(self.path, self.gap)
        return self._stroke if delta.isNull() else self._stroke.translated(delta)


@dataclass(frozen=True, slots=True)
class _Terminal:
    atom_id: int
    pivot_id: int
    bond_id: int
    pivot: QPointF
    canonical: QPointF
    sibling_limits: tuple[tuple[QLineF, float], ...]


@dataclass(frozen=True, slots=True)
class _Bond:
    bond_id: int
    a_id: int
    b_id: int
    half_width: float
    canonical_seg: QLineF | None


_Pair = tuple[int, int, _Terminal | None, _Terminal | None]


def _within_gap(
    path_a: QPainterPath,
    rect_a: QRectF,
    glyph_b: _Glyph,
    delta_b: QPointF,
    rect_b: QRectF,
) -> bool:
    gap = glyph_b.gap
    padded = rect_b.adjusted(-gap, -gap, gap, gap)
    if not rect_a.intersects(padded):
        return False
    if path_a.intersects(glyph_b.path_shifted(delta_b)):
        return True
    stroke_b = glyph_b.stroke_shifted(delta_b)
    return not stroke_b.isEmpty() and path_a.intersects(stroke_b)


def _worsens_segment_hit(
    glyph: _Glyph, delta: QPointF, seg: QLineF, canon_seg: QLineF | None, pad: float
) -> bool:
    stroke = _segment_stroke_path(seg, pad)
    if stroke.isEmpty() or not glyph.path_shifted(delta).intersects(stroke):
        return False
    if canon_seg is None:
        return True
    old_stroke = _segment_stroke_path(canon_seg, pad)
    if old_stroke.isEmpty() or not glyph.path.intersects(old_stroke):
        return True
    new_dist = _point_to_segment_distance(glyph.rect_shifted(delta).center(), seg)
    return new_dist < _point_to_segment_distance(glyph.rect.center(), canon_seg) - 1e-6


def _pair_cost_key(angles: tuple[float, float]) -> tuple[float, float, int, int]:
    tu, tv = angles
    return (
        round(tu * tu + tv * tv, 6),
        round(abs(tu) + abs(tv), 6),
        int(tu < 0.0),
        int(tv < 0.0),
    )


class _TerminalLabelCollisionSolver:
    """Resolve actual glyph collisions via minimal terminal bond rotation."""

    def __init__(
        self,
        context: SceneRenderContext,
        *,
        initial_positions: _Positions | None = None,
    ) -> None:
        self.context = context
        self.model = display_model_view(context.model, initial_positions)
        self.graph = context.state.graph_state
        self.style_offset = float(context.renderer.style.atom_label_offset_px)
        self.bond_line_width = float(context.renderer.bond_line_width())
        self._initial_positions: _Positions = (
            dict(initial_positions) if initial_positions else {}
        )
        self.records: dict[int, _Label] = {}
        self._glyphs: dict[int, _Glyph] = {}
        self._terminals: dict[int, _Terminal | None] = {}
        self._bonds: dict[int, _Bond] = {}

    def solve(self) -> _Positions:
        resolved: _Positions = dict(self._initial_positions)
        self._collect_labels()
        if len(self.records) < 2:
            return resolved
        colliding_pairs = self._find_canonical_collisions()
        if not colliding_pairs:
            return resolved
        self._collect_bonds()
        colliding_pairs.sort(key=self._pair_sort_key)
        for _ in range(2):
            if not self._resolve_pass(colliding_pairs, resolved):
                break
        return resolved

    def _resolve_pass(self, colliding_pairs: list[_Pair], resolved: _Positions) -> bool:
        changed = False
        for pair in colliding_pairs:
            u, v, term_u, term_v = pair
            if not self._currently_colliding(u, v, resolved):
                continue
            choice = self._solve_pair(pair, resolved)
            if choice is None:
                continue
            changed |= self._apply_rotation(term_u, choice[0], resolved) is not None
            changed |= self._apply_rotation(term_v, choice[1], resolved) is not None
        return changed

    def _collect_labels(self) -> None:
        scene = self.context.scene
        atom_state = self.context.state.atom_graphics_state
        line_geometry = self.context.bonds.line_geometry
        for atom_id, item in atom_state.atom_items.items():
            if (
                not isinstance(item, AtomLabelItem)
                or isinstance(item, NativeAtomLabelItem)
                or _is_deleted(item)
                or item.scene() is not scene
                or not item.isVisible()
                or item.data(1) != atom_id
            ):
                continue
            atom = self.model.atoms.get(atom_id)
            native = atom_state.native_labels.get(atom_id)
            if atom is None or (native is not None and native.text == atom.element):
                continue
            item = label_probe(
                item, self.model, atom_id, self.context.state, self._initial_positions
            )
            base_rect = item._base_rect()
            if base_rect.isEmpty():
                continue
            center = _label_anchor_center(item)
            dx, dy = line_geometry.terminal_label_offset_for(
                atom_id, display_positions=self._initial_positions
            )
            pos = QPointF(
                atom.x + dx - center.x() + self.style_offset,
                atom.y + dy - center.y() - self.style_offset,
            )
            xform = _scene_transform(
                pos, float(item.scale()), item.transformOriginPoint()
            )
            self.records[atom_id] = _Label(
                atom_id, item, center, pos, xform.mapRect(base_rect).normalized()
            )

    def _collect_bonds(self) -> None:
        renderer = self.context.renderer
        for bond_id, bond in enumerate(self.model.bonds):
            if (
                bond is None
                or bond.a not in self.model.atoms
                or bond.b not in self.model.atoms
            ):
                continue
            self._bonds[bond_id] = _Bond(
                bond_id,
                bond.a,
                bond.b,
                _bond_stroke_half_width(renderer, bond),
                self._trimmed_bond_segment(bond.a, bond.b, self._initial_positions),
            )

    def _glyph(self, atom_id: int) -> _Glyph:
        cached = self._glyphs.get(atom_id)
        if cached is not None:
            return cached
        rec = self.records[atom_id]
        local_path = rec.item.glyph_path()
        scale = float(rec.item.scale())
        path = (
            local_path.translated(rec.pos)
            if abs(scale - 1.0) <= 1e-9
            else _scene_transform(rec.pos, scale, rec.item.transformOriginPoint()).map(
                local_path
            )
        )
        rect = path.boundingRect()
        span = max(rect.width(), rect.height())
        gap = min(self.bond_line_width, span * 0.12) if span > 0.0 else 0.0
        data = _Glyph(path, rect, gap, 0.5 * min(rect.width(), rect.height()))
        self._glyphs[atom_id] = data
        return data

    def _find_canonical_collisions(self) -> list[_Pair]:
        """Only movable pairs require collecting and trimming the scene's bonds."""
        ordered = sorted(
            self.records.values(),
            key=lambda rec: (rec.base_rect.left(), rec.atom_id),
        )
        neighbors_map = self.graph.atom_neighbors
        pairs: list[_Pair] = []
        for idx, rec_u in enumerate(ordered):
            right_u = rec_u.base_rect.right()
            neighbors_u = neighbors_map.get(rec_u.atom_id, ())
            for j in range(idx + 1, len(ordered)):
                rec_v = ordered[j]
                if rec_v.base_rect.left() > right_u:
                    break
                if rec_v.atom_id in neighbors_u or not rec_u.base_rect.intersects(
                    rec_v.base_rect
                ):
                    continue
                gu, gv = self._glyph(rec_u.atom_id), self._glyph(rec_v.atom_id)
                if (
                    not gu.rect.isEmpty()
                    and not gv.rect.isEmpty()
                    and gu.rect.intersects(gv.rect)
                    and gu.path.intersects(gv.path)
                ):
                    u, v = sorted((rec_u.atom_id, rec_v.atom_id))
                    term_u, term_v = self._terminal_info(u), self._terminal_info(v)
                    if term_u is not None or term_v is not None:
                        pairs.append((u, v, term_u, term_v))
        return pairs

    def _pair_sort_key(self, pair: _Pair) -> tuple[float, ...]:
        cu, cv = self._glyph(pair[0]).rect.center(), self._glyph(pair[1]).rect.center()
        return (
            round(min(cu.y(), cv.y()), 3),
            round(min(cu.x(), cv.x()), 3),
            round(max(cu.y(), cv.y()), 3),
            round(max(cu.x(), cv.x()), 3),
            float(pair[0]),
            float(pair[1]),
        )

    def _terminal_info(self, atom_id: int) -> _Terminal | None:
        if atom_id not in self._terminals:
            self._terminals[atom_id] = self._compute_terminal_info(atom_id)
        return self._terminals[atom_id]

    def _sibling_limits(
        self, pivot_id: int, canonical: QLineF, skip_bond_id: int
    ) -> tuple[tuple[QLineF, float], ...]:
        """Minimum angles relative to the original stem, fixed across trials."""
        limits: list[tuple[QLineF, float]] = []
        for sib_id in self.graph.atom_bond_ids.get(pivot_id, ()):
            if sib_id == skip_bond_id:
                continue
            bond = self.model.bond_for_id(sib_id)
            other = (
                None
                if bond is None
                else self.model.atoms.get(bond.b if bond.a == pivot_id else bond.a)
            )
            if other is not None:
                line = QLineF(canonical.p1(), QPointF(other.x, other.y))
                if line.length() > 1e-6:
                    angle = _angle_between_deg(canonical, line)
                    minimum = min(
                        _MIN_SIBLING_ANGLE_DEG, angle * _SIBLING_ANGLE_PRESERVE_RATIO
                    )
                    limits.append((line, minimum))
        return tuple(limits)

    def _compute_terminal_info(self, atom_id: int) -> _Terminal | None:
        # Ring placement already checked this whole rigid component.
        if atom_id in self._initial_positions:
            return None
        rec, atom = self.records.get(atom_id), self.model.atoms.get(atom_id)
        if (
            rec is None
            or atom is None
            or atom.element not in ATOMIC_NUMBERS
            or rec.item.toPlainText() != atom.element
            or rec.item._typographic
            or rec.item._stack is not None
            or abs(rec.item.scale() - 1.0) > 1e-9
        ):
            return None
        bond_ids = self.graph.atom_bond_ids.get(atom_id, ())
        if len(bond_ids) != 1:
            return None
        bond_id = next(iter(bond_ids))
        bond = self.model.bond_for_id(bond_id)
        if bond is None or bond.style in _NON_ROTATABLE_BOND_STYLES:
            return None
        pivot_id = bond.b if bond.a == atom_id else bond.a
        pivot = None if pivot_id == atom_id else self.model.atoms.get(pivot_id)
        if pivot is None:
            return None
        pivot_pt, canon_pt = QPointF(pivot.x, pivot.y), QPointF(atom.x, atom.y)
        canonical = QLineF(pivot_pt, canon_pt)
        if canonical.length() <= 1e-6:
            return None
        return _Terminal(
            atom_id,
            pivot_id,
            bond_id,
            pivot_pt,
            canon_pt,
            self._sibling_limits(pivot_id, canonical, bond_id),
        )

    def _atom_point(self, atom_id: int, positions: _Positions) -> QPointF:
        xy = positions.get(atom_id)
        if xy is not None:
            return QPointF(xy[0], xy[1])
        atom = self.model.atoms[atom_id]
        return QPointF(atom.x, atom.y)

    def _delta(self, atom_id: int, positions: _Positions) -> QPointF:
        if atom_id not in positions:
            return _ZERO_POINT
        rec = self.records[atom_id]
        x, y = positions[atom_id]
        dx, dy = self.context.bonds.line_geometry.terminal_label_offset_for(
            atom_id, display_positions=positions
        )
        return QPointF(
            x + dx - rec.center.x() + self.style_offset - rec.pos.x(),
            y + dy - rec.center.y() - self.style_offset - rec.pos.y(),
        )

    def _currently_colliding(self, u: int, v: int, positions: _Positions) -> bool:
        gu, gv = self._glyph(u), self._glyph(v)
        du, dv = self._delta(u, positions), self._delta(v, positions)
        return gu.rect_shifted(du).intersects(gv.rect_shifted(dv)) and gu.path_shifted(
            du
        ).intersects(gv.path_shifted(dv))

    def _trimmed_bond_segment(
        self, a_id: int, b_id: int, positions: _Positions
    ) -> QLineF | None:
        seg = QLineF(
            self._atom_point(a_id, positions), self._atom_point(b_id, positions)
        )
        length = seg.length()
        if length <= 1e-9:
            return None
        t0 = (
            min(0.45, self._glyph(a_id).inscribed_radius / length)
            if a_id in self.records
            else 0.0
        )
        t1 = (
            max(t0, 1.0 - min(0.45, self._glyph(b_id).inscribed_radius / length))
            if b_id in self.records
            else 1.0
        )
        return None if t1 - t0 <= 1e-6 else QLineF(seg.pointAt(t0), seg.pointAt(t1))

    @staticmethod
    def _preserves_sibling_angles(term: _Terminal, moved_pt: QPointF) -> bool:
        if not term.sibling_limits:
            return True
        moved_line = QLineF(term.pivot, moved_pt)
        for sibling, minimum in term.sibling_limits:
            if _angle_between_deg(moved_line, sibling) < minimum:
                return False
        return True

    def _hits_other_labels(
        self,
        term: _Terminal,
        cand_delta: QPointF,
        positions: _Positions,
        skip_id: int,
    ) -> bool:
        gu = self._glyph(term.atom_id)
        cand_path, cand_rect = gu.path_shifted(cand_delta), gu.rect_shifted(cand_delta)
        for other_id in self.records:
            if other_id in (term.atom_id, skip_id):
                continue
            og = self._glyph(other_id)
            od = self._delta(other_id, positions)
            other_rect = og.rect_shifted(od)
            if other_rect.isEmpty() or not _within_gap(
                cand_path, cand_rect, og, od, other_rect
            ):
                continue
            if not _within_gap(gu.path, gu.rect, og, _ZERO_POINT, og.rect):
                return True
            if QLineF(cand_rect.center(), other_rect.center()).length() < (
                QLineF(gu.rect.center(), og.rect.center()).length() - 1e-6
            ):
                return True
        return False

    def _hits_other_bonds(
        self,
        term: _Terminal,
        cand_delta: QPointF,
        rot_seg: QLineF | None,
        canon_seg: QLineF | None,
        positions: _Positions,
    ) -> bool:
        gu = self._glyph(term.atom_id)
        cand_rect = gu.rect_shifted(cand_delta)
        for entry in self._bonds.values():
            if entry.bond_id == term.bond_id or term.atom_id in (
                entry.a_id,
                entry.b_id,
            ):
                continue
            seg = (
                entry.canonical_seg
                if entry.a_id not in positions and entry.b_id not in positions
                else self._trimmed_bond_segment(entry.a_id, entry.b_id, positions)
            )
            if seg is None:
                continue
            pad = entry.half_width + gu.gap
            if cand_rect.intersects(_segment_aabb(seg, pad)) and _worsens_segment_hit(
                gu, cand_delta, seg, entry.canonical_seg, pad
            ):
                return True
            if (
                rot_seg is not None
                and term.pivot_id not in (entry.a_id, entry.b_id)
                and _segments_cross(rot_seg, seg)
                and not (
                    canon_seg is not None
                    and entry.canonical_seg is not None
                    and _segments_cross(canon_seg, entry.canonical_seg)
                )
            ):
                return True
        return False

    def _stem_hits_labels(
        self,
        term: _Terminal,
        rot_seg: QLineF,
        term_bond: _Bond,
        positions: _Positions,
    ) -> bool:
        for other_id in self.records:
            if other_id in (term.atom_id, term.pivot_id):
                continue
            og = self._glyph(other_id)
            od = self._delta(other_id, positions)
            other_rect = og.rect_shifted(od)
            pad = term_bond.half_width + og.gap
            if (
                not other_rect.isEmpty()
                and other_rect.intersects(_segment_aabb(rot_seg, pad))
                and _worsens_segment_hit(og, od, rot_seg, term_bond.canonical_seg, pad)
            ):
                return True
        return False

    def _check_moved_terminal(
        self,
        term: _Terminal,
        moved_pt: QPointF,
        cand_delta: QPointF,
        positions: _Positions,
        skip_id: int,
    ) -> bool:
        """Return whether one rotated terminal introduces a new obstruction."""
        if not self._preserves_sibling_angles(term, moved_pt):
            return True
        if self._hits_other_labels(term, cand_delta, positions, skip_id):
            return True
        rot_seg = self._trimmed_bond_segment(term.pivot_id, term.atom_id, positions)
        term_bond = self._bonds.get(term.bond_id)
        canon_seg = None if term_bond is None else term_bond.canonical_seg
        if self._hits_other_bonds(term, cand_delta, rot_seg, canon_seg, positions):
            return True
        return (
            rot_seg is not None
            and term_bond is not None
            and self._stem_hits_labels(term, rot_seg, term_bond, positions)
        )

    @staticmethod
    def _apply_rotation(
        term: _Terminal | None, angle_deg: float, positions: _Positions
    ) -> QPointF | None:
        if angle_deg == 0.0 or term is None:
            return None
        rotated = _rotate_point(term.pivot, term.canonical, angle_deg)
        positions[term.atom_id] = (rotated.x(), rotated.y())
        return rotated

    def _evaluate_pair(
        self, pair: _Pair, angles: tuple[float, float], resolved: _Positions
    ) -> tuple[bool, bool]:
        u, v, term_u, term_v = pair
        trial = dict(resolved)
        moved_u = self._apply_rotation(term_u, angles[0], trial)
        moved_v = self._apply_rotation(term_v, angles[1], trial)
        gu, gv = self._glyph(u), self._glyph(v)
        du, dv = self._delta(u, trial), self._delta(v, trial)
        cleared = not _within_gap(
            gu.path_shifted(du), gu.rect_shifted(du), gv, dv, gv.rect_shifted(dv)
        )
        for term, moved_pt, delta, other_id in (
            (term_u, moved_u, du, v),
            (term_v, moved_v, dv, u),
        ):
            if (
                term is not None
                and moved_pt is not None
                and self._check_moved_terminal(term, moved_pt, delta, trial, other_id)
            ):
                return cleared, True
        return cleared, False

    def _bisect_pair(
        self,
        pair: _Pair,
        dirs: tuple[int, int],
        bounds: tuple[float, float],
        resolved: _Positions,
    ) -> tuple[float, float]:
        su, sv = dirs
        low, high = bounds
        for _ in range(_BISECT_ITERATIONS):
            mid = 0.5 * (low + high)
            cleared, blocked = self._evaluate_pair(pair, (su * mid, sv * mid), resolved)
            if cleared and not blocked:
                high = mid
            else:
                low = mid
        return su * high, sv * high

    def _search_direction(
        self,
        pair: _Pair,
        dirs: tuple[int, int],
        resolved: _Positions,
        best_sq: float | None,
    ) -> tuple[float, float] | None:
        su, sv = dirs
        weight = abs(su) + abs(sv)
        for step in range(1, _MAX_SCAN_STEPS + 1):
            prev_a = (step - 1) * _SCAN_STEP_DEG
            if best_sq is not None and round(weight * prev_a * prev_a, 6) > best_sq:
                return None
            alpha = step * _SCAN_STEP_DEG
            cleared, blocked = self._evaluate_pair(
                pair, (su * alpha, sv * alpha), resolved
            )
            if blocked:
                mid = (step - 0.5) * _SCAN_STEP_DEG
                c_mid, b_mid = self._evaluate_pair(pair, (su * mid, sv * mid), resolved)
                if c_mid and not b_mid:
                    return self._bisect_pair(pair, dirs, (prev_a, mid), resolved)
                return None
            if cleared:
                return self._bisect_pair(pair, dirs, (prev_a, alpha), resolved)
        return None

    def _solve_pair(
        self, pair: _Pair, resolved: _Positions
    ) -> tuple[float, float] | None:
        _, _, term_u, term_v = pair
        modes: list[tuple[int, int]] = []
        if term_u is not None and term_v is not None:
            modes.extend(((1, -1), (-1, 1), (1, 1), (-1, -1)))
        if term_u is not None:
            modes.extend(((1, 0), (-1, 0)))
        if term_v is not None:
            modes.extend(((0, 1), (0, -1)))
        best_key: tuple[float, float, int, int] | None = None
        best_angles: tuple[float, float] | None = None
        for dirs in modes:
            best_sq = None if best_key is None else best_key[0]
            angles = self._search_direction(pair, dirs, resolved, best_sq)
            if angles is None:
                continue
            key = _pair_cost_key(angles)
            if best_key is None or key < best_key:
                best_key = key
                best_angles = angles
        return best_angles


def compute_terminal_label_display_positions(
    context: SceneRenderContext,
) -> dict[int, tuple[float, float]]:
    """Compute display-only endpoints for inward ring branches and colliding labels."""
    branch_positions = compute_ring_branch_display_positions(context)
    if len(context.state.atom_graphics_state.atom_items) < 2:
        return branch_positions
    return _TerminalLabelCollisionSolver(
        context, initial_positions=branch_positions
    ).solve()


__all__ = ["compute_terminal_label_display_positions"]
