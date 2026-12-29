from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QFontMetricsF,
    QPainterPath,
    QPainterPathStroker,
    QPolygonF,
    QTransform,
)
from PyQt6.QtWidgets import QGraphicsTextItem

from chemvas.domain.document.perspective import (
    bond_offset_unit,
    current_atom_coords_3d,
    project_point_3d,
    ring_center_3d,
)
from chemvas.features.annotations import CHARGE_MARK_TEXT, charge_mark_glyph
from chemvas.features.graph import build_ring_edge_index, ring_atom_ids_for_bond
from chemvas.features.rendering import line_normal
from chemvas.ui.canvas.canvas_geometry_logic import (
    Rect,
    farthest_corner_distance,
    glyph_clearance_radius,
    glyph_contour_clip_t,
    mark_clearance,
    mark_click_offset,
    mark_target_distance,
    shortcut_mark_offset,
)
from chemvas.ui.canvas.canvas_geometry_logic import (
    line_rect_clip_t as line_rect_clip_t_helper,
)
from chemvas.ui.canvas.graphics_items import AtomLabelItem
from chemvas.ui.canvas.graphics_items import (
    glyph_clearance_path as _glyph_clearance_path,
)

if TYPE_CHECKING:
    from chemvas.domain.document import MoleculeModel
    from chemvas.ui.scene.scene_render_context import SceneRenderContext


def _xy(point: QPointF) -> tuple[float, float]:
    return point.x(), point.y()


def _bounds(rect: QRectF) -> tuple[float, float, float, float]:
    return rect.left(), rect.top(), rect.right(), rect.bottom()


@dataclass(frozen=True)
class _GlyphClipGeometry:
    path: QPainterPath
    stroke_width: float
    outlines: tuple[tuple[QPainterPath, tuple[QPolygonF, ...]], ...]


def _prepare_glyph_clip_geometry(
    path: QPainterPath, stroke_width: float
) -> _GlyphClipGeometry:
    original_path = path
    path = _glyph_clearance_path(path)
    # A disk enclosing a square cap also covers round/flat bond caps. Keep
    # the small flattening allowance separate from the visible clearance.
    radius = glyph_clearance_radius(stroke_width)
    stroker = QPainterPathStroker()
    stroker.setWidth(2.0 * radius)
    stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    stroker.setCurveThreshold(0.001)
    # Qt's default polygonization tolerance is in device coordinates. Flatten
    # at 64x to keep scene error below the 0.01 allowance, including curves.
    scale = 64.0
    transform = QTransform.fromScale(scale, scale)
    return _GlyphClipGeometry(
        original_path,
        stroke_width,
        tuple(
            (outline, tuple(outline.toSubpathPolygons(transform)))
            for outline in (path, stroker.createStroke(path))
        ),
    )


def _glyph_line_clip_t(
    p1: QPointF,
    p2: QPointF,
    path: QPainterPath,
    stroke_width: float,
    offsets: tuple[tuple[float, float], ...] = (),
    *,
    prepared: _GlyphClipGeometry | None = None,
) -> tuple[float, float] | None:
    """First/last glyph-envelope crossings with stroke extent and an air gap.

    Inspect every contour, not just the filled interval containing the atom:
    the atom may sit in O's counter, or between separate typographic runs.
    Never terminate there and leave another piece of the label on the bond.
    """
    if prepared is None:
        prepared = _prepare_glyph_clip_geometry(path, stroke_width)
    scale = 64.0
    return glyph_contour_clip_t(
        _xy(p1),
        _xy(p2),
        (
            tuple(
                (point.x() / scale, point.y() / scale)
                for point in (polygon.at(i) for i in range(polygon.size()))
            )
            for _outline, polygons in prepared.outlines
            for polygon in polygons
        ),
        offsets,
        start_inside=any(outline.contains(p1) for outline, _ in prepared.outlines),
        end_inside=any(outline.contains(p2) for outline, _ in prepared.outlines),
    )


@dataclass(frozen=True)
class _MarkSearch:
    """Geometry shared by all fallback directions of a single placement."""

    local_ink: QPainterPath
    label_path: QPainterPath
    layout_bounds: Rect | None
    clearance: float


class SceneGeometry:
    """Read-only molecular geometry shared by editing and document rendering."""

    def __init__(self, context: SceneRenderContext) -> None:
        self.context = context
        # One current geometry per live label, never a document/revision cache.
        self._glyph_clip_geometry: WeakKeyDictionary[
            AtomLabelItem, _GlyphClipGeometry
        ] = WeakKeyDictionary()
        self._ring_model: MoleculeModel | None = None
        self._ring_graph_neighbors: object | None = None
        self._ring_graph_version = -1
        self._rings_by_edge: dict[tuple[int, int], list[int]] = {}

    def current_atom_coords_3d(self, atom_id: int) -> tuple[float, float, float] | None:
        atom = self.context.model.atoms.get(atom_id)
        if atom is None:
            return None
        rotation = self.context.state.rotation_state
        return current_atom_coords_3d(
            (atom.x, atom.y),
            self.context.state.atom_coords_3d_state.atom_coords_3d.get(atom_id),
            bond_length_px=self.context.renderer.style.bond_length_px,
            center_3d=rotation.projection_center_3d,
            anchor_2d=rotation.projection_anchor_2d,
        )

    def project_point_3d(
        self, point: tuple[float, float, float]
    ) -> tuple[float, float]:
        rotation = self.context.state.rotation_state
        return project_point_3d(
            point,
            bond_length_px=self.context.renderer.style.bond_length_px,
            center_3d=rotation.projection_center_3d,
            anchor_2d=rotation.projection_anchor_2d,
        )

    def bond_offset_unit_3d(self, a_id: int, b_id: int, target=None):
        atom_a = self.context.model.atoms.get(a_id)
        atom_b = self.context.model.atoms.get(b_id)
        if atom_a is None or atom_b is None:
            return None
        rotation = self.context.state.rotation_state
        return bond_offset_unit(
            (atom_a.x, atom_a.y),
            (atom_b.x, atom_b.y),
            target,
            bond_length_px=self.context.renderer.style.bond_length_px,
            center_3d=rotation.projection_center_3d,
            anchor_2d=rotation.projection_anchor_2d,
        )

    line_normal = staticmethod(line_normal)

    def _clip_label_line(self, item, p1, p2, width, offsets):
        isotope = item.isotope_glyph_paths()
        if isotope is not None:
            # A shared hull would bridge the empty space below the raised mass.
            hits = []
            for path in isotope:
                hit = _glyph_line_clip_t(p1, p2, item.mapToScene(path), width, offsets)
                if hit is not None:
                    hits.append(hit)
            if not hits:
                return None
            return min(entry for entry, _ in hits), max(exit_t for _, exit_t in hits)
        transform = item.sceneTransform()
        if not transform.isAffine():
            return _glyph_line_clip_t(
                p1, p2, item.mapToScene(item.glyph_path()), width, offsets
            )
        linear = QTransform(
            transform.m11(), transform.m12(), transform.m21(), transform.m22(), 0, 0
        )
        path = linear.map(item.glyph_path())
        prepared = self._glyph_clip_geometry.get(item)
        if prepared is None or prepared.path != path or prepared.stroke_width != width:
            prepared = _prepare_glyph_clip_geometry(path, width)
            self._glyph_clip_geometry[item] = prepared
        origin = QPointF(transform.dx(), transform.dy())
        return _glyph_line_clip_t(
            p1 - origin, p2 - origin, path, width, offsets, prepared=prepared
        )

    def invalidate_ring_cache(self) -> None:
        self._ring_model = None
        self._ring_graph_neighbors = None
        self._ring_graph_version = -1
        self._rings_by_edge = {}

    def _ring_atom_ids_for_bond(self, bond) -> list[int] | None:
        document = self.context.state.ring_state
        # Coordinates remain live; only topology is cached. Neighbor-map identity
        # also changes on graph reset, whose version counter restarts at zero.
        model = self.context.model
        graph = self.context.state.graph_state
        if (
            self._ring_model is not model
            or self._ring_graph_neighbors is not graph.atom_neighbors
            or self._ring_graph_version != graph.graph_version
        ):
            self._rings_by_edge = build_ring_edge_index(model.atoms, model.bonds)
            self._ring_model = model
            self._ring_graph_neighbors = graph.atom_neighbors
            self._ring_graph_version = graph.graph_version
        return ring_atom_ids_for_bond(
            bond,
            (document.records[record_id].atom_ids for record_id in document.order),
            self._rings_by_edge,
        )

    def _padded_label_rect(self, rect: QRectF) -> QRectF:
        pad = max(0.05, self.context.renderer.style.bond_line_width * 0.05)
        return rect.adjusted(-pad, -pad, pad, pad)

    def ring_center_for_bond(self, bond) -> QPointF | None:
        ring_atom_ids = self._ring_atom_ids_for_bond(bond)
        if ring_atom_ids is not None:
            xs = []
            ys = []
            for atom_id in ring_atom_ids:
                atom = self.context.model.atoms.get(atom_id)
                if atom is None:
                    continue
                xs.append(atom.x)
                ys.append(atom.y)
            if xs and ys:
                return QPointF(sum(xs) / len(xs), sum(ys) / len(ys))
        return None

    def ring_center_3d_for_bond(
        self, bond, *, screen_delta: tuple[float, float] = (0.0, 0.0)
    ) -> tuple[float, float, float] | None:
        ring_atom_ids = self._ring_atom_ids_for_bond(bond)
        if ring_atom_ids is None:
            return None
        return ring_center_3d(
            (
                coords
                for coords in map(self.current_atom_coords_3d, ring_atom_ids)
                if coords is not None
            ),
            screen_delta=screen_delta,
            bond_length_px=self.context.renderer.style.bond_length_px,
            center_3d=self.context.state.rotation_state.projection_center_3d,
        )

    def label_rect_for_atom(self, atom_id: int) -> QRectF | None:
        item = self.context.state.atom_graphics_state.atom_items.get(atom_id)
        if item is None:
            return None
        return self._padded_label_rect(item.sceneBoundingRect())

    @staticmethod
    def visible_text_rect(item: QGraphicsTextItem) -> QRectF:
        # Prefer the item's own painted content box. For a stacked hydride
        # ("N" over "H") or any typographic label, the Qt document rect only
        # covers the one-line plain text set via setPlainText, so it under-
        # reports the vertical extent a mark (charge/radical) must clear and
        # can overlap the second line. AtomLabelItem exposes the real box via
        # layout_scene_bounding_rect; output-only glyph bounds must not change
        # existing mark placement. Plain text items retain the document rect.
        if isinstance(item, AtomLabelItem):
            return item.layout_scene_bounding_rect()
        return item.mapRectToScene(QGraphicsTextItem.boundingRect(item))

    def visible_label_rect_for_atom(self, atom_id: int) -> QRectF | None:
        item = self.context.state.atom_graphics_state.atom_items.get(atom_id)
        if item is None:
            return None
        return self._padded_label_rect(self.visible_text_rect(item))

    def label_cut_radius_for_atom(self, atom_id: int) -> float | None:
        item = self.context.state.atom_graphics_state.atom_items.get(atom_id)
        if item is None:
            return None
        # Trim bonds to the anchored element glyph only, so an "NH"/"OH" label
        # keeps a shallow cut around N/O instead of clearing the whole box.
        rect = None
        anchor_scene_rect = getattr(item, "anchor_scene_rect", None)
        if callable(anchor_scene_rect):
            rect = anchor_scene_rect()
        if rect is None:
            rect = item.sceneBoundingRect()
        atom = self.context.model.atoms.get(atom_id)
        if atom is None:
            return None
        max_dist = farthest_corner_distance((atom.x, atom.y), _bounds(rect))
        pad = max(0.02, self.context.renderer.style.bond_line_width * 0.03)
        return (max_dist + pad) * 0.6

    def line_rect_clip_t(
        self, p1: QPointF, p2: QPointF, rect: QRectF
    ) -> tuple[float, float] | None:
        return line_rect_clip_t_helper(_xy(p1), _xy(p2), _bounds(rect))

    def mark_clearance_for_kind(self, kind: str) -> float:
        font_height = symbol_width = symbol_height = 0.0
        if kind in {"plus", "minus", "circled_plus", "circled_minus"}:
            metrics = QFontMetricsF(self.context.renderer.atom_font())
            font_height = metrics.height()
            if kind in {"plus", "minus"}:
                rect = metrics.boundingRect(charge_mark_glyph(CHARGE_MARK_TEXT[kind]))
                symbol_width, symbol_height = rect.width(), rect.height()
        return mark_clearance(
            kind,
            bond_length=self.context.renderer.style.bond_length_px,
            line_width=self.context.renderer.style.bond_line_width,
            font_height=font_height,
            symbol_width=symbol_width,
            symbol_height=symbol_height,
        )

    def mark_target_distance_for_atom(
        self,
        atom_id: int,
        direction_x: float,
        direction_y: float,
        kind: str,
    ) -> float:
        atom = self.context.model.atoms.get(atom_id)
        label_rect = self.visible_label_rect_for_atom(atom_id)
        if atom is None or label_rect is None:
            return 0.0
        return mark_target_distance(
            (atom.x, atom.y),
            _bounds(label_rect),
            self.mark_clearance_for_kind(kind),
            direction_x,
            direction_y,
        )

    def mark_offset_from_click(
        self, atom_id: int, click_pos: QPointF, *, kind: str
    ) -> QPointF:
        return self._mark_offset(atom_id, _xy(click_pos), kind)

    def _mark_label_path(self, atom_id: int) -> QPainterPath:
        label = self.context.state.atom_graphics_state.atom_items.get(atom_id)
        return (
            label.export_scene_glyph_path()
            if isinstance(label, AtomLabelItem)
            else QPainterPath()
        )

    def _mark_offset(
        self,
        atom_id: int,
        click: tuple[float, float],
        kind: str,
        search: _MarkSearch | None = None,
    ) -> QPointF:
        atom = self.context.model.atoms.get(atom_id)
        if atom is None:
            return QPointF(0.0, 0.0)
        origin = (atom.x, atom.y)

        def target_distance(dx: float, dy: float) -> float:
            if search is None:
                return self.mark_target_distance_for_atom(atom_id, dx, dy, kind)
            return mark_target_distance(
                origin, search.layout_bounds, search.clearance, dx, dy
            )

        offset = QPointF(
            *mark_click_offset(
                origin,
                click,
                bond_length=self.context.renderer.style.bond_length_px,
                target_distance=target_distance,
            )
        )
        label_path = search.label_path if search else self._mark_label_path(atom_id)
        ink = label_path.boundingRect()
        if ink.isEmpty():
            return offset
        if kind in {"plus", "minus", "radical"}:
            # Preserve compact spacing when the actual glyphs fit, even if
            # their rectangles overlap. The pick halo is not painted.
            center = QPointF(atom.x, atom.y) + offset
            local_ink = (
                search.local_ink
                if search
                else self.context.decorations.plain_mark_ink(kind)
            )
            symbol = local_ink.translated(center)
            if not symbol.intersects(label_path):
                return offset
            shift = mark_clearance_shift(
                ink.adjusted(-1, -1, 1, 1),
                symbol.boundingRect(),
                offset.x(),
                offset.y(),
            )
            return offset + QPointF(*shift)
        if kind not in {"circled_plus", "circled_minus"}:
            return offset
        # The usual fractional clearance can put the circle through the label.
        # Using the offset as the ray vector gives the scale needed to clear it.
        scale = mark_target_distance(
            origin,
            _bounds(ink),
            search.clearance if search else self.mark_clearance_for_kind(kind),
            offset.x(),
            offset.y(),
        )
        return offset * max(1.0, scale)

    def free_mark_offset(
        self, atom_id: int, preferred: QPointF, *, kind: str
    ) -> QPointF:
        """Try the new sign's preferred position before searching for clear ink."""
        from chemvas.ui.export.export_scope import item_export_bounds

        context = self.context
        atom = context.model.atoms[atom_id]
        existing = context.state.mark_registry.get_for_atom(atom_id) or []
        local_ink = context.decorations.mark_footprint(kind)

        label_paths: dict[AtomLabelItem, QPainterPath] = {}

        def blocked(dx: float, dy: float) -> bool:
            ink = local_ink.translated(atom.x + dx, atom.y + dy)
            for other in context.scene.items(ink):
                item_kind = other.data(0)
                if item_kind == "bond":
                    return True
                if (
                    item_kind == "mark"
                    and other.data(1).get("atom_id") not in (None, atom_id)
                    and ink.intersects(item_export_bounds(other))
                ):
                    return True
                if (
                    item_kind == "atom"
                    and other.data(1) != atom_id
                    and isinstance(other, AtomLabelItem)
                ):
                    if other not in label_paths:
                        label_paths[other] = other.mapToScene(other.glyph_path())
                    if ink.intersects(label_paths[other]):
                        return True
            return False

        search = None

        def tuple_offset(x: float, y: float) -> tuple[float, float]:
            nonlocal search
            if search is None:
                layout = self.visible_label_rect_for_atom(atom_id)
                search = _MarkSearch(
                    local_ink,
                    self._mark_label_path(atom_id),
                    _bounds(layout) if layout is not None else None,
                    self.mark_clearance_for_kind(kind) if layout is not None else 0.0,
                )
            return _xy(self._mark_offset(atom_id, (x, y), kind, search))

        return QPointF(
            *shortcut_mark_offset(
                (atom.x, atom.y),
                _bounds(local_ink.boundingRect()),
                (_bounds(item_export_bounds(other)) for other in existing),
                bond_length=context.renderer.style.bond_length_px,
                click_offset=tuple_offset,
                preferred=_xy(preferred),
                blocked=blocked,
            )
        )

    def trim_line_for_labels(
        self,
        a_id: int | None,
        b_id: int | None,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        offsets: tuple[tuple[float, float], ...] = (),
        *,
        stroke_width: float | None = None,
    ) -> tuple[float, float]:
        """Trim the supplied scene-space segment to label ink.

        ``stroke_width`` is the painted width/envelope, not the hit width;
        omitted it uses the standard bond pen. Pass actual offset coordinates
        for parallel strokes. Equal parameters mean no clear span remains and
        callers must not paint it. Non-AtomLabelItem fallbacks stay unchanged.
        """
        dx = x2 - x1
        dy = y2 - y1
        length = math.hypot(dx, dy)
        if length == 0:
            return 0.0, 1.0
        p1 = QPointF(x1, y1)
        p2 = QPointF(x2, y2)
        t0 = 0.0
        t1 = 1.0
        hit_start = False
        hit_end = False
        glyph_hit = False
        for atom_id, is_start in ((a_id, True), (b_id, False)):
            if atom_id is None:
                continue
            item = self.context.state.atom_graphics_state.atom_items.get(atom_id)
            if isinstance(item, AtomLabelItem):
                width = (
                    self.context.renderer.bond_line_width()
                    if stroke_width is None
                    else stroke_width
                )
                clipped = self._clip_label_line(
                    item,
                    p1,
                    p2,
                    max(0.0, float(width)),
                    offsets,
                )
                if clipped is not None:
                    glyph_hit = True
                    entry_t, exit_t = clipped
                    if is_start:
                        t0 = max(t0, exit_t)
                    else:
                        t1 = min(t1, entry_t)
                # Empty glyphs and rays that miss their envelopes need no hit
                # rectangle/radius fallback. Picking must not move visible bonds.
                continue
            label_rect = self.visible_label_rect_for_atom(atom_id)
            if label_rect is not None:
                clipped = self.line_rect_clip_t(p1, p2, label_rect)
                if clipped is not None:
                    entry_t, exit_t = clipped
                    if is_start:
                        t0 = max(t0, min(1.0, exit_t))
                        hit_start = True
                    else:
                        t1 = min(t1, max(0.0, entry_t))
                        hit_end = True
                    continue
            radius = self.label_cut_radius_for_atom(atom_id)
            if radius is None:
                continue
            t_hit = min(1.0, radius / length)
            if is_start:
                t0 = max(t0, t_hit)
                hit_start = True
            else:
                t1 = min(t1, 1.0 - t_hit)
                hit_end = True
        if hit_start or hit_end:
            gap_t = (self.context.renderer.style.bond_line_width * 0.02) / length
            if hit_start:
                t0 = min(1.0, t0 + gap_t)
            if hit_end:
                t1 = max(0.0, t1 - gap_t)
        if glyph_hit:
            # A forced minimum span would put ink back inside a counter or
            # overlapping labels. Leave suppression to the painting caller.
            return t0, max(t0, t1)
        min_span = 0.02
        if t1 - t0 < min_span:
            if hit_start and not hit_end:
                t0 = max(0.0, t1 - min_span)
            elif hit_end and not hit_start:
                t1 = min(1.0, t0 + min_span)
            else:
                mid = (t0 + t1) / 2.0
                t0 = max(0.0, mid - min_span / 2.0)
                t1 = min(1.0, mid + min_span / 2.0)
        return t0, t1


def mark_clearance_shift(
    box: QRectF, symbol: QRectF, dx: float, dy: float
) -> tuple[float, float]:
    # The first separating axis gives the nearest clear position on this ray.
    exits = []
    if dx:
        left = box.left() - symbol.right()
        right = box.right() - symbol.left()
        exits.append((right if dx > 0 else left) / dx)
    if dy:
        top = box.top() - symbol.bottom()
        bottom = box.bottom() - symbol.top()
        exits.append((bottom if dy > 0 else top) / dy)
    shift = min(exits)
    return dx * shift, dy * shift


def superscript_shift(
    box: QRectF, ink: QRectF, symbol: QRectF, dx: float
) -> tuple[float, float]:
    """Set a sign beside the top of a one-letter label, on the side it is on."""
    side = box.left() - symbol.right() if dx < 0 else box.right() - symbol.left()
    return side, ink.top() - symbol.center().y()


def mark_is_clear_at(item, label, shift: tuple[float, float]) -> bool:
    """Whether a shifted sign touches nothing drawn but its own label.

    Its painted shape decides, as the empty corners of a plus sign can straddle
    diagonal bonds.
    """
    from PyQt6.QtGui import QPainterPathStroker
    from PyQt6.QtWidgets import QGraphicsTextItem

    from chemvas.ui.canvas.graphics_items import note_paint_scene_path

    # Signs are text; radical dots are plain shapes.
    glyph = (
        note_paint_scene_path(item)
        if isinstance(item, QGraphicsTextItem)
        else item.mapToScene(item.shape())
    ).translated(*shift)
    padding = QPainterPathStroker()
    padding.setWidth(1.0)
    return all(
        other is label or other is item
        for other in item.scene().items(glyph.united(padding.createStroke(glyph)))
    )


__all__ = [
    "SceneGeometry",
    "mark_clearance_shift",
    "mark_is_clear_at",
    "superscript_shift",
]
