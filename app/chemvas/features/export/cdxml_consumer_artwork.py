"""CDXML line aliases, artwork geometry and occlusion."""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

from chemvas.domain.points import point_bounds
from chemvas.features.export.cdxml_paint_order import (
    fill_bounds,
    line_polygon,
    polygon_overlaps_box,
    validate_relative_order,
)

from .cdxml_consumer_scene import (
    _compare_coordinates,
    _compare_points,
    _same_color,
    _Scene,
    number_fields,
    numbers,
)

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET


def _line_fallbacks(scene: _Scene) -> dict[str, ET.Element]:
    """Resolve only native no-head line aliases, never match by nearby geometry."""
    arrows = scene.objects("arrow")
    aliases: dict[str, ET.Element] = {}
    targets: set[str] = set()
    for graphic in scene.objects("graphic").values():
        target = graphic.get("SupersededBy")
        if target is None:
            continue
        arrow = arrows.get(("arrow", target))
        if (
            arrow is None
            or target in targets
            or graphic.get("GraphicType") != "Line"
            or graphic.get("ArrowType", "NoHead") != "NoHead"
            or scene.owner(graphic) != scene.owner(arrow)
            or graphic.get("LineType", "Solid") != arrow.get("LineType", "Solid")
            or not _same_color(scene.color(graphic), scene.color(arrow))
        ):
            raise ValueError("CDXML consumer reference has invalid line alias")
        head = numbers(arrow.get("Head3D", ""), 3)
        tail = numbers(arrow.get("Tail3D", ""), 3)
        _compare_coordinates(
            numbers(graphic.get("BoundingBox", ""), 4),
            (*head[:2], *tail[:2]),
            "line alias geometry",
        )
        _compare_points(
            scene.inherited(graphic, "LineWidth", ""),
            scene.inherited(arrow, "LineWidth", ""),
            1,
            "line alias stroke",
        )
        aliases[graphic.attrib["id"]] = arrow
        targets.add(target)
    return aliases


_ARROW_ATTRIBUTES = frozenset(
    {
        "id",
        "Z",
        "BoundingBox",
        "Head3D",
        "Tail3D",
        "Center3D",
        "MajorAxisEnd3D",
        "MinorAxisEnd3D",
        "LineWidth",
        "LineType",
        "FillType",
        "ArrowheadType",
        "ArrowheadHead",
        "ArrowheadTail",
        "HeadSize",
        "ArrowheadCenterSize",
        "ArrowheadWidth",
        "color",
        "AngularSize",
        "NoGo",
    }
)
_ARROW_DEFAULTS = {
    "FillType": "None",
    "ArrowheadType": "Solid",
    "ArrowheadHead": "None",
    "ArrowheadTail": "None",
    "AngularSize": "0",
    "NoGo": "None",
}


def _validate_arrow_paint(item: ET.Element) -> None:
    # Visible arrowheads are separate line primitives in a group.
    if not item.attrib.keys() <= _ARROW_ATTRIBUTES:
        raise ValueError("CDXML consumer reference has unsupported arrow paint")
    if any(
        item.get(key, default) != default for key, default in _ARROW_DEFAULTS.items()
    ):
        raise ValueError("CDXML consumer reference changed arrow semantics")


def _validate_arrows(
    source: _Scene, measured: _Scene, aliases: dict[str, ET.Element]
) -> dict[ET.Element, ET.Element]:
    # Key by native arrow so a direct ID and a fallback cannot claim the
    # same line. Insertion order still follows the source document.
    matched: dict[ET.Element, ET.Element] = {}
    native = measured.objects("arrow")
    for path, x in source.objects("arrow").items():
        y = native.get(path)
        if y is None:
            y = aliases.get(x.attrib["id"])
        if y is None or y in matched:
            raise ValueError("CDXML consumer reference changed arrow inventory")
        matched[y] = x
        if source.owner(x) != measured.owner(y):
            raise ValueError("CDXML consumer reference changed arrow ownership")
        _validate_arrow_paint(x)
        _validate_arrow_paint(y)
        if x.get("LineType", "Solid") != y.get("LineType", "Solid"):
            raise ValueError("CDXML consumer reference changed arrow line type")
        for key in ("Head3D", "Tail3D"):
            _compare_points(x.get(key, ""), y.get(key, ""), 3, "arrow endpoint")
        _compare_points(
            source.inherited(x, "LineWidth", ""),
            measured.inherited(y, "LineWidth", ""),
            1,
            "arrow stroke size",
        )
        if not _same_color(source.color(x), measured.color(y)):
            raise ValueError("CDXML consumer reference changed arrow color")
    if len(matched) != len(native):
        raise ValueError("CDXML consumer reference changed arrow inventory")
    return matched


def validate_order(
    source: _Scene, measured: _Scene, matched_arrows: dict[ET.Element, ET.Element]
) -> None:
    if not matched_arrows:
        return
    native_graphics = measured.objects("graphic")
    fills = [
        (item, native_graphics[key])
        for key, item in source.objects("graphic").items()
        if item.get("GraphicType") == "Rectangle"
        and item.get("RectangleType") == "Filled"
    ]
    if not fills:
        return
    # Cache only for this validation. A native shape is needed only if the
    # original pair did not already overlap.
    bounds = cache(fill_bounds)
    for new_line, old_line in matched_arrows.items():
        original = line_polygon(old_line, source.inherited(old_line, "LineWidth", ""))
        original_bounds = point_bounds(original)
        native = native_bounds = None
        for old_fill, new_fill in fills:
            if not polygon_overlaps_box(
                original, bounds(old_fill), bounds=original_bounds
            ):
                if native is None:
                    native = line_polygon(
                        new_line, measured.inherited(new_line, "LineWidth", "")
                    )
                    native_bounds = point_bounds(native)
                if not polygon_overlaps_box(
                    native, bounds(new_fill), bounds=native_bounds
                ):
                    continue
            validate_relative_order(old_line, old_fill, new_line, new_fill)


def _curve_coordinates(raw: str) -> tuple[float, ...]:
    fields = raw.split()
    if not fields or len(fields) % 2:
        raise ValueError("CDXML consumer reference has invalid curve points")
    return number_fields(fields)


_GRAPHIC_DEFAULTS = {
    "GraphicType": "",
    "LineType": "Solid",
    "RectangleType": "Plain",
    "OvalType": "Circle",
    "ArrowType": "NoHead",
}
_EMBEDDED_SEPARATE = frozenset({"id", "color", "bgcolor"})
_CURVE_SEPARATE = _EMBEDDED_SEPARATE | {"CurvePoints", "LineWidth"}


def validate_artwork(
    source: _Scene, x: ET.Element, measured: _Scene, y: ET.Element
) -> None:
    if x.tag == "graphic":
        if any(x.get(k, d) != y.get(k, d) for k, d in _GRAPHIC_DEFAULTS.items()):
            raise ValueError(
                "CDXML consumer reference changed graphic semantics or topology"
            )
        for key, count in (
            ("p", 2),
            ("BoundingBox", 4),
            ("Center3D", 3),
            ("MajorAxisEnd3D", 3),
            ("MinorAxisEnd3D", 3),
        ):
            if key in x.attrib:
                _compare_points(
                    x.attrib[key], y.get(key, ""), count, "graphic geometry"
                )
        return

    # No native rewrite is established for opaque embedded data. Require
    # matching payload and attributes, allowing palette index remapping.
    separate = _EMBEDDED_SEPARATE
    if x.tag == "curve":
        separate = _CURVE_SEPARATE
        raw = x.get("CurvePoints", "")
        original = _curve_coordinates(raw)
        measured_points = y.get("CurvePoints", "")
        if raw != measured_points:
            _compare_coordinates(
                original, numbers(measured_points, len(original)), "curve geometry"
            )
        if "LineWidth" in x.attrib or "LineWidth" in y.attrib:
            _compare_points(
                source.inherited(x, "LineWidth", ""),
                measured.inherited(y, "LineWidth", ""),
                1,
                "curve stroke",
            )
    if len(x) or len(y) or x.text != y.text:
        raise ValueError(f"CDXML consumer reference changed {x.tag} data")
    # Equal attributes still require the geometry and payload checks above.
    if x.attrib == y.attrib:
        return
    if any(
        x.get(k) != y.get(k) for k in (x.attrib.keys() | y.attrib.keys()) - separate
    ):
        raise ValueError(f"CDXML consumer reference changed {x.tag} data")
