"""Reject new caption contacts with visible molecular and page artwork."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING

from chemvas.domain.document import Bond
from chemvas.domain.points import point_bounds
from chemvas.features.cdxml_artwork_geometry import (
    arrow_head,
    arrow_paths,
    bold_graphic,
    ellipse_axes,
    ellipse_bounds,
)
from chemvas.features.cdxml_bond_metrics import resolve_bond_dimensions
from chemvas.features.graph import build_ring_edge_index

from .cdxml_bond_geometry import (
    EMPTY_BOND_LAYOUT,
    BondFill,
    BondLayout,
    BondStroke,
    Points,
    bold_joins,
    iter_painted_bond,
)
from .cdxml_consumer_scene import _Scene, number_fields, numbers
from .cdxml_paint_order import polygon_overlaps_box, stroke_polygon
from .cdxml_text_geometry import TextGeometry

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Iterator

    from chemvas.features.rendering import DotRow

    from .cdxml_text_geometry import Rect


@dataclass(frozen=True)
class Obstacle:
    kind: str
    bounds: Rect
    stroke: float = 0.0
    polygon: tuple[tuple[float, float], ...] | None = None

    dots: DotRow | None = None

    def touches(self, box: Rect) -> bool:
        if self.dots is not None:
            return self.dots.touches(box, self.stroke / 2)
        if self.polygon is not None:
            return polygon_overlaps_box(self.polygon, box, bounds=self.bounds)
        left, top, right, bottom = self.bounds
        return left < box[2] and right > box[0] and top < box[3] and bottom > box[1]


def _rectangle_corners(
    x: float, y: float, u: float, v: float, stroke: float
) -> Iterator[Obstacle]:
    """Join squares flat caps leave outside each unfilled rectangle vertex."""
    half = stroke / 2
    left, right = sorted((x, u))
    top, bottom = sorted((y, v))
    for corner in (
        (left - half, top - half, left, top),
        (right, top - half, right + half, top),
        (right, bottom, right + half, bottom + half),
        (left - half, bottom, left, bottom + half),
    ):
        yield Obstacle("graphic", corner)


def _ellipse_graphic(obj: ET.Element) -> bool:
    kind = obj.get("GraphicType")
    if kind not in {"Oval", "Orbital"}:
        return False
    if "Center3D" not in obj.attrib and not obj.get("BoundingBox"):
        return False
    # Center3D ovals were already obstacles when a superseded copy remained.
    if obj.get("SupersededBy"):
        return kind == "Oval" and "Center3D" in obj.attrib
    return True


def _ellipse_obstacle(scene: _Scene, obj: ET.Element) -> Obstacle:
    def point3(name: str) -> tuple[float, float]:
        px, py, _ = numbers(obj.get(name, ""), 3)
        return px, py

    bounds = None
    if "Center3D" not in obj.attrib:
        x, y, u, v = numbers(obj.attrib["BoundingBox"], 4)
        bounds = ((x, y), (u, v))
    center, major, minor = ellipse_axes(obj, point3, bounds)
    return Obstacle(
        obj.get("GraphicType", "oval").lower(),
        ellipse_bounds(center, major, minor, _stroke_width(scene, obj) / 2),
    )


def _filled_obstacle(kind: str, points: Points) -> Obstacle:
    bounds = point_bounds(points)
    if bounds is None:
        raise ValueError("CDXML fill requires at least one point")
    return Obstacle(kind, bounds, polygon=points)


def _stroke_obstacles(kind: str, segment: Rect, width: float) -> Iterator[Obstacle]:
    """Build the flat-capped polygon and its bounds once for all caption lines."""
    polygon = stroke_polygon(*segment, width)
    if polygon is not None:
        yield _filled_obstacle(kind, tuple(polygon))


def _bond_obstacles(pieces: Iterator[BondStroke | BondFill]) -> Iterator[Obstacle]:
    for piece in pieces:
        if isinstance(piece, BondFill):
            yield _filled_obstacle("bond", piece.points)
        elif piece.dots is None:
            yield from _stroke_obstacles(
                "bond", (*piece.start, *piece.end), piece.width
            )
        elif piece.width > 0:
            yield Obstacle(
                "bond", (*piece.start, *piece.end), piece.width, dots=piece.dots
            )


def _stroke_width(
    scene: _Scene, item: ET.Element, line_width: float | None = None
) -> float:
    flags = int(item.get("CurveType", "0")) if item.tag == "curve" else 0
    if bold_graphic(item, curve_flags=flags):
        return numbers(scene.inherited(item, "BoldWidth", "2"), 1)[0]
    if line_width is not None:
        return line_width
    return numbers(scene.inherited(item, "LineWidth", "0.6"), 1)[0]


def _artwork(scene: _Scene, obj: ET.Element) -> Iterator[Obstacle]:
    def metric(name: str, default: str) -> float:
        return numbers(obj.get(name, default), 1)[0]

    def point3(name: str) -> tuple[float, float]:
        x, y, _ = numbers(obj.get(name, ""), 3)
        return x, y

    width = numbers(scene.inherited(obj, "LineWidth", "0.6"), 1)[0]
    stroke = _stroke_width(scene, obj, width)
    if obj.tag == "arrow":
        paths = arrow_paths(obj, width, metric, point3)
    else:
        x, y, u, v = numbers(obj.attrib["BoundingBox"], 4)
        if obj.get("GraphicType") == "Rectangle":
            if "Filled" in obj.get("RectangleType", ""):
                pad = width / 2
                yield Obstacle(
                    "graphic",
                    (
                        min(x, u) - pad,
                        min(y, v) - pad,
                        max(x, u) + pad,
                        max(y, v) + pad,
                    ),
                )
            elif stroke > 0:
                for a, b in pairwise([(x, y), (x, v), (u, v), (u, y), (x, y)]):
                    yield from _stroke_obstacles("graphic", (*a, *b), stroke)
                if "RoundEdge" not in obj.get("RectangleType", ""):
                    yield from _rectangle_corners(x, y, u, v, stroke)
            return
        if stroke:
            yield from _stroke_obstacles("line", (x, y, u, v), stroke)
        else:
            yield Obstacle("line", (x, y, u, v))
        if obj.get("ArrowType") != "FullHead":
            return
        paths = arrow_head(obj, width, metric, (x, y), (u, v))

    for points, filled in paths:
        if filled:
            yield _filled_obstacle("arrow", tuple(points))
            points = [*points, points[0]]
        pen = width if filled else stroke
        if pen > 0:
            for a, b in pairwise(points):
                yield from _stroke_obstacles("arrow", (*a, *b), pen)


def _obstacles(scene: _Scene) -> Iterator[Obstacle]:
    positions = {}
    labeled = set()
    for node in scene.root.iter("n"):
        if "p" in node.attrib:
            x, y = numbers(node.attrib["p"], 2)
            positions[node.get("id")] = (x, y)
            if scene.inherited(node, "Visible", "yes") != "no":
                yield Obstacle("atom", (x, y, x, y))
        labels = node.findall("t")
        if labels or node.get("Element", "6") != "6":
            labeled.add(node.get("id"))
        for label in labels:
            if scene.inherited(label, "Visible", "yes") == "no":
                continue
            if label.get("BoundingBox"):
                yield Obstacle("atom label", TextGeometry.measure(label).box)
            elif label.get("p"):
                x, y = numbers(label.attrib["p"], 2)
                yield Obstacle("atom label", (x, y, x, y))

    yield from _molecular_bonds(scene, positions, labeled)
    for obj in scene.root.iter():
        if (
            obj.tag not in {"arrow", "graphic", "curve", "embeddedobject"}
            or scene.inherited(obj, "Visible", "yes") == "no"
        ):
            continue
        if obj.tag == "arrow":
            yield from _artwork(scene, obj)
        elif obj.tag == "curve" and obj.get("CurvePoints"):
            points = number_fields(obj.attrib["CurvePoints"].split())
            xs, ys = points[::2], points[1::2]
            pad = _stroke_width(scene, obj) / 2
            yield Obstacle(
                "curve", (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
            )
        elif _ellipse_graphic(obj):
            yield _ellipse_obstacle(scene, obj)
        elif obj.get("BoundingBox") and not obj.get("SupersededBy"):
            if obj.get("GraphicType") in {"Line", "Rectangle"}:
                yield from _artwork(scene, obj)
            else:
                x, y, u, v = numbers(obj.attrib["BoundingBox"], 4)
                yield Obstacle(obj.tag, (min(x, u), min(y, v), max(x, u), max(y, v)))


def _molecular_bonds(
    scene: _Scene,
    positions: dict[str | None, tuple[float, float]],
    labeled: set[str | None],
) -> Iterator[Obstacle]:
    # Adjacency, optional ring discovery and painting use the same XML order.
    bonds = tuple(scene.root.iter("b"))
    if not bonds:
        return
    adjacent: dict[str, list[str]] = defaultdict(list)
    for bond in bonds:
        begin, end_id = bond.attrib["B"], bond.attrib["E"]
        adjacent[begin].append(end_id)
        adjacent[end_id].append(begin)
    ids: dict[str | None, int] = {}
    coordinates: list[tuple[float, float]] = []
    rings: dict[tuple[int, int], list[int]] | None = None

    def vectors(key: str, other: str) -> Points:
        if key in labeled:
            return ()
        x, y = positions[key]
        return tuple(
            (positions[k][0] - x, positions[k][1] - y)
            for k in adjacent[key]
            if k != other and k in positions
        )

    def ring_for(a: str, b: str) -> list[int] | None:
        nonlocal rings, ids, coordinates
        if len(adjacent[a]) < 2 or len(adjacent[b]) < 2:
            return None
        if rings is None:
            ids = {key: i for i, key in enumerate(positions)}
            coordinates = list(positions.values())
            edges = (
                Bond(
                    ids[e.attrib["B"]],
                    ids[e.attrib["E"]],
                    style="dotted"
                    if e.get("Display") == "Dash" and e.get("Order", "1") == "1"
                    else "single",
                )
                for e in bonds
                if e.attrib["B"] in ids and e.attrib["E"] in ids
            )
            rings = build_ring_edge_index(range(len(ids)), edges)
        return rings.get((min(ids[a], ids[b]), max(ids[a], ids[b])))

    def double_layout(item: ET.Element, a: str, b: str) -> BondLayout:
        display = item.get("Display")
        if display == "Wavy":
            return EMPTY_BOND_LAYOUT
        # Bold doubles need ring membership for stroke selection, but their
        # centered or explicit position never uses a target to pick a side.
        automatic = display != "Bold" and item.get("DoublePosition") not in {
            "Left",
            "Right",
            "Center",
        }
        ring = ring_for(a, b) if automatic or display == "Bold" else None
        targets: Points = ()
        if automatic:
            targets = (
                tuple(coordinates[i] for i in ring)
                if ring
                else tuple(
                    positions[k]
                    for k in adjacent[a] + adjacent[b]
                    if k not in (a, b) and k in positions
                )
            )
        return BondLayout(targets, vectors(a, b), vectors(b, a), bool(ring))

    bold: dict[str, list[tuple[tuple[float, float], float]]] = defaultdict(list)
    for obj in bonds:
        if scene.inherited(obj, "Visible", "yes") == "no":
            continue
        a, b = obj.attrib["B"], obj.attrib["E"]
        start, end = positions.get(a), positions.get(b)
        if start and end:
            order, display = obj.get("Order", "1"), obj.get("Display")
            if order in ("1.5", "2"):
                layout = double_layout(obj, a, b)
            elif display == "Dash" and order == "1":
                layout = BondLayout((), vectors(a, b), vectors(b, a))
            else:
                layout = EMPTY_BOND_LAYOUT
            dims = None
            if display == "Bold" and (
                order == "1" or (layout.is_ring and obj.get("DoublePosition") == "Left")
            ):
                dims = resolve_bond_dimensions(obj, scene.parents)
                if dims.bold_width > dims.line_width:
                    bold[a].append((end, dims.bold_width))
                    bold[b].append((start, dims.bold_width))
            pieces = iter_painted_bond(scene, obj, start, end, layout, dimensions=dims)
            yield from _bond_obstacles(pieces)
    for key, attached in bold.items():
        if len(attached) > 1 and key not in labeled:
            peers = tuple(point for point, _ in attached)
            for piece in bold_joins(
                positions[key], peers, max(width for _, width in attached)
            ):
                yield _filled_obstacle("bond", piece.points)


def require_clear_translation(
    root: ET.Element | _Scene,
    inks: dict[int, list[Rect]],
    offsets: dict[int, list[float]],
) -> None:
    """Compare each measured line independently, including pre-existing contacts."""
    if not any(dx or dy for dx, dy in offsets.values()):
        return
    scene = root if isinstance(root, _Scene) else _Scene(root)
    obstacles = list(_obstacles(scene))
    for index, (dx, dy) in offsets.items():
        if not (dx or dy):
            continue
        for before in inks[index]:
            left, top, right, bottom = before
            after = (left + dx, top + dy, right + dx, bottom + dy)
            for item in obstacles:
                if item.touches(after) and not item.touches(before):
                    raise ValueError(
                        f"CDXML caption reflow creates a new collision with {item.kind}"
                    )
