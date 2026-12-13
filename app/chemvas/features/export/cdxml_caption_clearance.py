"""Reject new caption contacts with visible molecular and page artwork."""

from __future__ import annotations

from dataclasses import dataclass
from math import hypot
from typing import TYPE_CHECKING

from .cdxml_consumer_scene import _Scene, numbers
from .cdxml_paint_order import stroke_overlaps_box
from .cdxml_text_geometry import TextGeometry

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Iterator

    from .cdxml_text_geometry import Rect


@dataclass(frozen=True)
class Obstacle:
    kind: str
    bounds: Rect
    stroke: float = 0.0

    def touches(self, box: Rect) -> bool:
        if self.stroke:
            return stroke_overlaps_box(*self.bounds, self.stroke, box)
        left, top, right, bottom = self.bounds
        return left < box[2] and right > box[0] and top < box[3] and bottom > box[1]


def _obstacles(scene: _Scene) -> Iterator[Obstacle]:
    def width(item: ET.Element) -> float:
        return numbers(scene.inherited(item, "LineWidth", "1"), 1)[0]

    positions = {}
    for node in scene.root.iter("n"):
        if "p" in node.attrib:
            x, y = numbers(node.attrib["p"], 2)
            positions[node.get("id")] = (x, y)
            if scene.inherited(node, "Visible", "yes") != "no":
                yield Obstacle("atom", (x, y, x, y))
        for label in node.findall("t"):
            if scene.inherited(label, "Visible", "yes") == "no":
                continue
            if label.get("BoundingBox"):
                yield Obstacle("atom label", TextGeometry.measure(label).box)
            elif label.get("p"):
                x, y = numbers(label.attrib["p"], 2)
                yield Obstacle("atom label", (x, y, x, y))

    for obj in scene.root.iter():
        if (
            obj.tag not in {"b", "arrow", "graphic", "curve", "embeddedobject"}
            or scene.inherited(obj, "Visible", "yes") == "no"
        ):
            continue
        if obj.tag == "b":
            start, end = positions.get(obj.attrib["B"]), positions.get(obj.attrib["E"])
            if start and end:
                yield Obstacle("bond", (*start, *end), width(obj))
        elif obj.tag == "arrow":
            x, y, _ = numbers(obj.get("Tail3D", ""), 3)
            u, v, _ = numbers(obj.get("Head3D", ""), 3)
            yield Obstacle("arrow", (x, y, u, v), width(obj))
        elif obj.tag == "curve" and obj.get("CurvePoints"):
            raw = obj.attrib["CurvePoints"]
            points = numbers(raw, len(raw.split()))
            xs, ys = points[::2], points[1::2]
            pad = width(obj) / 2
            yield Obstacle(
                "curve", (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
            )
        elif obj.get("GraphicType") == "Oval" and obj.get("Center3D"):
            # Chemvas stores a radius, not opposing corners, in BoundingBox.
            x, y, _ = numbers(obj.attrib["Center3D"], 3)
            u, v, _ = numbers(obj.get("MajorAxisEnd3D", ""), 3)
            i, j, _ = numbers(obj.get("MinorAxisEnd3D", ""), 3)
            dx = hypot(u - x, i - x) + width(obj) / 2
            dy = hypot(v - y, j - y) + width(obj) / 2
            yield Obstacle("oval", (x - dx, y - dy, x + dx, y + dy))
        elif obj.get("BoundingBox") and not obj.get("SupersededBy"):
            x, y, u, v = numbers(obj.attrib["BoundingBox"], 4)
            if obj.get("GraphicType") == "Line":
                yield Obstacle("line", (x, y, u, v), width(obj))
            else:
                yield Obstacle(obj.tag, (min(x, u), min(y, v), max(x, u), max(y, v)))


def require_clear_translation(
    root: ET.Element, inks: dict[int, list[Rect]], offsets: dict[int, list[float]]
) -> None:
    """Compare each measured line independently, including pre-existing contacts."""
    if not any(dx or dy for dx, dy in offsets.values()):
        return
    obstacles = list(_obstacles(_Scene(root)))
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
