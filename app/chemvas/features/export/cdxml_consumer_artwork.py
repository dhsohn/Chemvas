"""CDXML line aliases, artwork geometry and occlusion."""

from __future__ import annotations

from typing import TYPE_CHECKING

from chemvas.features.export.cdxml_paint_order import (
    line_overlaps_filled_rectangle,
    validate_relative_order,
)

from .cdxml_consumer_scene import (
    _compare_points,
    _same_color,
    _Scene,
    numbers,
)

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET


def _line_fallbacks(scene: _Scene) -> dict[str, ET.Element]:
    """Resolve only native no-head line aliases, never match by nearby geometry."""
    arrows = {x.attrib["id"]: x for x in scene.objects("arrow").values()}
    aliases: dict[str, ET.Element] = {}
    targets: set[str] = set()
    for graphic in scene.objects("graphic").values():
        target = graphic.get("SupersededBy")
        if target is None:
            continue
        arrow = arrows.get(target)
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
        _compare_points(
            graphic.get("BoundingBox", ""),
            " ".join(map(str, (*head[:2], *tail[:2]))),
            4,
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


def _validate_arrows(
    source: _Scene, measured: _Scene, aliases: dict[str, ET.Element]
) -> dict[ET.Element, ET.Element]:
    matched: dict[ET.Element, ET.Element] = {}
    originals = {x.attrib["id"]: x for x in source.objects("arrow").values()}
    outputs = {x.attrib["id"]: x for x in measured.objects("arrow").values()}
    used: set[str] = set()
    for identity, x in originals.items():
        y = outputs.get(identity)
        if y is None:
            y = aliases.get(identity)
        if y is None or y.attrib["id"] in used:
            raise ValueError("CDXML consumer reference changed arrow inventory")
        used.add(y.attrib["id"])
        matched[x] = y
        if source.owner(x) != measured.owner(y):
            raise ValueError("CDXML consumer reference changed arrow ownership")
        # Only straight, unheaded line primitives are emitted by Chemvas.
        # A visible arrowhead remains separate line primitives in a group.
        for item in (x, y):
            allowed = {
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
            if set(item.attrib) - allowed:
                raise ValueError("CDXML consumer reference has unsupported arrow paint")
            if any(
                item.get(key, default) != default
                for key, default in {
                    "FillType": "None",
                    "ArrowheadType": "Solid",
                    "ArrowheadHead": "None",
                    "ArrowheadTail": "None",
                    "AngularSize": "0",
                    "NoGo": "None",
                }.items()
            ):
                raise ValueError("CDXML consumer reference changed arrow semantics")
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
    if used != set(outputs):
        raise ValueError("CDXML consumer reference changed arrow inventory")
    return matched


def validate_order(
    source: _Scene, measured: _Scene, matched_arrows: dict[ET.Element, ET.Element]
) -> None:
    fills = {
        key: item
        for key, item in source.objects("graphic").items()
        if item.get("GraphicType") == "Rectangle"
        and item.get("RectangleType") == "Filled"
    }
    native_graphics = measured.objects("graphic")
    for old_line, new_line in matched_arrows.items():
        for fill_identity, old_fill in fills.items():
            new_fill = native_graphics[fill_identity]
            if line_overlaps_filled_rectangle(
                old_line, old_fill, source.inherited(old_line, "LineWidth", "")
            ) or line_overlaps_filled_rectangle(
                new_line, new_fill, measured.inherited(new_line, "LineWidth", "")
            ):
                validate_relative_order(old_line, old_fill, new_line, new_fill)


def validate_artwork(
    source: _Scene, x: ET.Element, measured: _Scene, y: ET.Element
) -> None:
    if x.tag == "graphic":
        defaults = {
            "GraphicType": "",
            "LineType": "Solid",
            "RectangleType": "Plain",
            "OvalType": "Circle",
            "ArrowType": "NoHead",
        }
        if any(x.get(k, d) != y.get(k, d) for k, d in defaults.items()):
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
    separate = {"id", "color", "bgcolor"}
    if x.tag == "curve":
        separate.update({"CurvePoints", "LineWidth"})
        count = len(x.get("CurvePoints", "").split())
        if not count or count % 2:
            raise ValueError("CDXML consumer reference has invalid curve points")
        _compare_points(
            x.attrib["CurvePoints"], y.get("CurvePoints", ""), count, "curve geometry"
        )
        if "LineWidth" in x.attrib or "LineWidth" in y.attrib:
            _compare_points(
                source.inherited(x, "LineWidth", ""),
                measured.inherited(y, "LineWidth", ""),
                1,
                "curve stroke",
            )
    if (
        len(x)
        or len(y)
        or x.text != y.text
        or any(
            x.get(k) != y.get(k) for k in (x.attrib.keys() | y.attrib.keys()) - separate
        )
    ):
        raise ValueError(f"CDXML consumer reference changed {x.tag} data")
