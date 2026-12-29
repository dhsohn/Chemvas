"""Validate a measured CDXML against the actual uncorrected producer objects.

Consumer font mappings are explicit declarations, not proof that the same font
files will be installed during a later consumer run.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .cdxml_consumer_artwork import (
    _line_fallbacks,
    _validate_arrows,
    validate_artwork,
    validate_order,
)
from .cdxml_consumer_chemistry import validate_chemistry
from .cdxml_consumer_scene import (
    COORDINATE_TOLERANCE_PT,
    PAIRED_TAGS,
    _compare_points,
    _same_color,
    _Scene,
    compare_layout_properties,
    numbers,
    object_pairs,
    parse_consumer_xml,
    validate_records,
)
from .cdxml_consumer_text import _text_content, _validate_all_text, validate_text_colors

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET

    from .cdxml_text_geometry import Sizes


__all__ = [
    "COORDINATE_TOLERANCE_PT",
    "_Scene",
    "_text_content",
    "numbers",
    "parse_consumer_xml",
    "validate_consumer_objects",
    "validate_consumer_paint_colors",
]


def _validate_canvas_colors(source: _Scene, measured: _Scene, *, layout: bool) -> None:
    context = "CDXML consumer reference" if layout else "CDXML palette recovery"
    for scope, left, right in (
        ("document", source.root, measured.root),
        ("page", source.root.find("page"), measured.root.find("page")),
    ):
        if left is None or right is None:
            raise ValueError(f"{context} requires a page")
        for attribute in ("color", "bgcolor"):
            if not _same_color(
                source.color(left, attribute), measured.color(right, attribute)
            ):
                raise ValueError(f"{context} changed {scope} color ({attribute})")


def _validate_objects(source: _Scene, measured: _Scene, *, layout: bool) -> None:
    validate_records(source)
    validate_records(measured)
    old_aliases, new_aliases = _line_fallbacks(source), _line_fallbacks(measured)
    matched_arrows = _validate_arrows(source, measured, new_aliases)

    if layout:
        for key in (
            "BondLength",
            "LineWidth",
            "BoldWidth",
            "BondSpacing",
            "HashSpacing",
        ):
            if key in source.root.attrib:
                _compare_points(
                    source.root.attrib[key],
                    measured.root.get(key, ""),
                    1,
                    "drawing scale or stroke defaults",
                )
        for page, other in zip(
            source.root.findall("page"), measured.root.findall("page"), strict=True
        ):
            compare_layout_properties(source, page, measured, other)

    for tag in PAIRED_TAGS:
        for x, y in object_pairs(source, measured, tag, old_aliases, new_aliases):
            if tag in {"curve", "embeddedobject"} or (layout and tag == "graphic"):
                validate_artwork(source, x, measured, y)
            if not layout:
                continue
            if tag in {"n", "b", "fragment"}:
                validate_chemistry(source, x, measured, y)
            compare_layout_properties(source, x, measured, y)
            if "BondSpacingAbs" in x.attrib:
                _compare_points(
                    x.attrib["BondSpacingAbs"],
                    measured.inherited(y, "BondSpacingAbs", ""),
                    1,
                    "object stroke size",
                )

    _validate_canvas_colors(source, measured, layout=layout)
    if layout:
        validate_order(source, measured, matched_arrows)


def validate_consumer_paint_colors(
    producer: ET.Element | _Scene, native: ET.Element | _Scene
) -> None:
    """Verify corresponding logical paint colors without accepting other fidelity.

    Native line aliases retain the existing strict arrow checks. Text content,
    object inventory and ownership are required so palette recovery cannot hide
    an intentional recoloring or assign a producer color to a different object.
    """
    source = producer if isinstance(producer, _Scene) else _Scene(producer)
    measured = native if isinstance(native, _Scene) else _Scene(native)

    _validate_objects(source, measured, layout=False)
    validate_text_colors(source, measured)


def validate_consumer_objects(
    source: ET.Element,
    measured: ET.Element,
    font_map: dict[str, str],
    sizes: Sizes | None = None,
) -> None:
    """Reject changed graph, object geometry and every text, including no-ID labels."""
    validated_consumer_scene(source, measured, font_map, sizes)


def validated_consumer_scene(
    source: ET.Element,
    measured: ET.Element,
    font_map: dict[str, str],
    sizes: Sizes | None = None,
) -> _Scene:
    """Keep the read-only measured scene available for subsequent clearance checks."""
    a, b = _Scene(source), _Scene(measured)
    _validate_objects(a, b, layout=True)
    _validate_all_text(a, b, font_map, sizes)
    return b
