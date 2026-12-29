"""Consumer caption and label content, typography and paint."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .cdxml_consumer_scene import (
    COORDINATE_TOLERANCE_PT,
    _compare_points,
    _same_color,
    _Scene,
    compare_layout_properties,
)
from .cdxml_text_geometry import Sizes, TextGeometry

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Iterator

    from .cdxml_consumer_scene import RunStyle

# Coordinate rounding, and the twentieth-point step used for native text sizes.
_WRAP_TOLERANCE_PT = max(COORDINATE_TOLERANCE_PT, 0.025)


def text_runs(text: ET.Element) -> tuple[str, list[ET.Element]]:
    """Read content and retain the same runs for subsequent style validation."""
    runs = text.findall("s")
    if len(runs) == 1:
        return runs[0].text or "", runs
    return "".join(run.text or "" for run in runs), runs


def _text_content(text: ET.Element) -> str:
    """Content-only entry point re-exported by consumer validation."""
    return text_runs(text)[0]


def paired_styles(
    source: _Scene, left: list[ET.Element], measured: _Scene, right: list[ET.Element]
) -> Iterator[tuple[int, RunStyle, RunStyle]]:
    """Split equal text at either document's style boundaries."""
    return paired_spans(source.style_spans(left), measured.style_spans(right))


def paired_spans[T](
    left: list[tuple[int, T]], right: list[tuple[int, T]]
) -> Iterator[tuple[int, T, T]]:
    """Pair styles by cumulative end offset, yielding each shared interval's length."""
    i = j = start = 0
    while i < len(left) and j < len(right):
        x_end, before = left[i]
        y_end, after = right[j]
        end = min(x_end, y_end)
        yield end - start, before, after
        start = end
        if x_end == end:
            i += 1
        if y_end == end:
            j += 1
    if i != len(left) or j != len(right):
        raise ValueError("CDXML consumer reference changed text runs")


def _validate_all_text(
    source: _Scene,
    measured: _Scene,
    font_map: dict[str, str],
    sizes: Sizes | None = None,
) -> None:
    a, b = source.texts(), measured.texts()
    if a.keys() != b.keys():
        raise ValueError("CDXML consumer reference changed text object inventory")
    remaining = dict(sizes or {})
    used_fonts: set[str] = set()
    for key, x in a.items():
        y = b[key]
        compare_layout_properties(source, x, measured, y)
        before, left = text_runs(x)
        after, right = text_runs(y)
        if before != after:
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
        for _, (xf, xs, xb, xc), (yf, ys, yb, yc) in paired_styles(
            source, left, measured, right
        ):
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
    if used_fonts != font_map.keys():
        raise ValueError("CDXML expected font mapping does not match source fonts")


def _effective_wrap(scene: _Scene, text: ET.Element) -> float | None:
    """Resolved wrap limit in points. Explicit zero is unconstrained text."""
    raw = scene.inherited(text, "WordWrapWidth", "")
    if not raw:
        return None
    try:
        value = scene.scalar(raw)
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
        before, left = text_runs(text)
        after, right = text_runs(other)
        if before != after:
            raise ValueError("CDXML palette recovery changed text content")
        if any(
            not _same_color(a[3], b[3])
            for _, a, b in paired_styles(source, left, measured, right)
        ):
            raise ValueError("CDXML palette recovery changed text color")
