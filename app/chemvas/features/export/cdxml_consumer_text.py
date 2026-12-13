"""Consumer caption and label content, typography and paint."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .cdxml_consumer_scene import (
    COORDINATE_TOLERANCE_PT,
    _compare_points,
    _same_color,
    _Scene,
    compare_layout_properties,
    numbers,
)
from .cdxml_text_geometry import Sizes, TextGeometry

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET

# Coordinate rounding, and the twentieth-point step used for native text sizes.
_WRAP_TOLERANCE_PT = max(COORDINATE_TOLERANCE_PT, 0.025)


def _text_content(text: ET.Element) -> str:
    return "".join(run.text or "" for run in text.findall("s"))


def _validate_all_text(
    source: _Scene,
    measured: _Scene,
    font_map: dict[str, str],
    sizes: Sizes | None = None,
) -> None:
    a, b = source.texts(), measured.texts()
    if set(a) != set(b):
        raise ValueError("CDXML consumer reference changed text object inventory")
    remaining = dict(sizes or {})
    used_fonts: set[str] = set()
    for key, x in a.items():
        y = b[key]
        compare_layout_properties(source, x, measured, y)
        if _text_content(x) != _text_content(y):
            raise ValueError("CDXML consumer reference changed caption text")
        if source.owner(x) != measured.owner(y):
            raise ValueError("CDXML consumer reference changed text ownership")
        if x.get("InterpretChemically", "yes") != y.get("InterpretChemically", "yes"):
            raise ValueError("CDXML consumer reference changed text interpretation")
        if "LineStarts" in y.attrib:
            raise ValueError("CDXML consumer reference rewrapped a caption line")

        if source.alignment(x) != measured.alignment(y):
            raise ValueError("CDXML consumer reference changed text justification")
        _compare_points(x.get("p", ""), y.get("p", ""), 2, "caption position")
        try:
            if int(x.get("RotationAngle", "0")) % (360 * 65536) != int(
                y.get("RotationAngle", "0")
            ) % (360 * 65536):
                raise ValueError("CDXML consumer reference changed caption rotation")
        except ValueError as exc:
            raise ValueError(
                "CDXML consumer reference changed caption rotation"
            ) from exc
        _validate_word_wrap(
            source, x, measured, y, remaining.pop(y.get("id", ""), None)
        )
        xr, yr = source.runs(x), measured.runs(y)
        if len(xr) != len(yr):
            raise ValueError("CDXML consumer reference changed text runs")
        for (xf, xs, xb, xc), (yf, ys, yb, yc) in zip(xr, yr, strict=True):
            used_fonts.add(xf)
            if font_map.get(xf) != yf:
                raise ValueError(
                    "CDXML consumer reference changed expected font mapping"
                )
            # Consumer text sizes are quantized to twentieths of a point. Record
            # this as consumer precision; never describe it as exact preservation.
            size_same = abs(xs - ys) <= 1e-8
            size_quantized = (
                abs(xs - ys) <= 0.0250001 and abs(ys * 20 - round(ys * 20)) < 1e-7
            )
            if not (size_same or size_quantized) or xb != yb:
                raise ValueError(
                    "CDXML consumer reference changed caption size or face"
                )
            if not _same_color(xc, yc):
                raise ValueError("CDXML consumer reference changed text color")
    if remaining:
        raise ValueError("Unknown text ID in unrotated_text_sizes")
    if used_fonts != set(font_map):
        raise ValueError("CDXML expected font mapping does not match source fonts")


def _effective_wrap(scene: _Scene, text: ET.Element) -> float | None:
    """Resolved wrap limit in points. Explicit zero is unconstrained text."""
    raw = scene.inherited(text, "WordWrapWidth", "")
    if not raw:
        return None
    try:
        value = numbers(raw, 1)[0]
    except ValueError as exc:
        raise ValueError(
            "CDXML consumer reference has an incompatible WordWrapWidth"
        ) from exc
    if value < 0:
        raise ValueError("CDXML consumer reference has an incompatible WordWrapWidth")
    if value == 0:
        return None
    return value


def _validate_word_wrap(
    source: _Scene,
    original: ET.Element,
    measured: _Scene,
    consumer: ET.Element,
    size: tuple[float, float] | None = None,
) -> None:
    """A changed positive limit needs evidence that the line still fits."""
    old = _effective_wrap(source, original)
    new = _effective_wrap(measured, consumer)
    extent = (
        TextGeometry.measure(consumer).baseline_width(size)
        if size is not None
        else None
    )
    if old == new:
        return
    if old is not None and new is not None and abs(old - new) <= _WRAP_TOLERANCE_PT:
        return
    if new is not None and "BoundingBox" in consumer.attrib:
        if extent is None:
            extent = TextGeometry.measure(consumer).baseline_width()
        if new + _WRAP_TOLERANCE_PT >= extent and (
            old is None or old + _WRAP_TOLERANCE_PT >= extent
        ):
            return
    raise ValueError("CDXML consumer reference has an incompatible WordWrapWidth")


def validate_text_colors(source: _Scene, measured: _Scene) -> None:
    before_text, after_text = source.texts(), measured.texts()
    if before_text.keys() != after_text.keys():
        raise ValueError("CDXML palette recovery changed text inventory")
    for key, text in before_text.items():
        other = after_text[key]
        if _text_content(text) != _text_content(other):
            raise ValueError("CDXML palette recovery changed text content")
        before_runs, after_runs = source.runs(text), measured.runs(other)
        if len(before_runs) != len(after_runs) or any(
            not _same_color(a[3], b[3])
            for a, b in zip(before_runs, after_runs, strict=True)
        ):
            raise ValueError("CDXML palette recovery changed text color")
