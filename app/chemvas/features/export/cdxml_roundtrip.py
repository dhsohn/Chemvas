"""Bounded native CDXML diagnostics and exact eight-bit palette recovery."""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from io import BytesIO
from typing import Any
from xml.parsers import expat

from .cdxml_consumer_scene import _Scene
from .cdxml_consumer_text import paired_spans, text_runs
from .cdxml_consumer_validation import (
    parse_consumer_xml,
    validate_consumer_paint_colors,
)
from .cdxml_text_layout import MAX_CDXML_CONSUMER_BYTES

NATIVE_COLOR_PROFILE = "ChemDraw 25.0.2.14"
_FOUR_PLACES = Decimal("0.0001")
_SOURCE_LIMIT = Decimal("1e-15")
_STABLE_CHANNELS = tuple(
    n for n in range(256) if int((Decimal(n) / 255).quantize(_FOUR_PLACES) * 255) == n
)
_TAG_END = re.compile(rb"\s*/?>")
_ATTRIBUTE = re.compile(rb"""\s+([^\s=/>]+)\s*=\s*(["'])(.*?)\2""", re.DOTALL)
RGB = tuple[int, int, int]
_CHANNEL_INDEX = {b"r": 0, b"g": 1, b"b": 2}
_CHANNEL_BYTES = tuple(format(n / 255, ".17g").encode("ascii") for n in range(256))


def _root(raw: bytes) -> ET.Element:
    if len(raw) > MAX_CDXML_CONSUMER_BYTES:
        raise ValueError("CDXML input exceeds the byte limit")
    return parse_consumer_xml(raw)


def _components(row: ET.Element) -> tuple[Decimal, Decimal, Decimal]:
    try:
        values = tuple(Decimal(row.attrib[key]) for key in "rgb")
    except (InvalidOperation, KeyError) as exc:
        raise ValueError("CDXML palette requires numeric RGB components") from exc
    if any(not n.is_finite() or not 0 <= n <= 1 for n in values):
        raise ValueError("CDXML palette components must be finite and within 0..1")
    return values[0], values[1], values[2]


def _rgb8(values: tuple[Decimal, Decimal, Decimal]) -> RGB:
    return round(values[0] * 255), round(values[1] * 255), round(values[2] * 255)


def _palette_color_starts(raw: bytes) -> list[int]:
    """Locate real direct palette children, excluding comments and CDATA."""
    parser = expat.ParserCreate()
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    stack: list[str] = []
    starts: list[int] = []

    def start(name: str, _attributes: dict[str, str]) -> None:
        if name == "color" and stack == ["CDXML", "colortable"]:
            starts.append(parser.CurrentByteIndex)
        stack.append(name)

    parser.StartElementHandler = start
    parser.EndElementHandler = lambda _name: stack.pop()
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as exc:
        raise ValueError("Native CDXML byte parsing failed") from exc
    finally:
        # The start callback closes over the parser to read byte positions.
        # Release the cycle and its offsets before processing the next document.
        parser.StartElementHandler = None
    return starts


def _component_spans(raw: bytes, start: int) -> list[tuple[int, int, int]]:
    """Return RGB indices and byte ranges in the original attribute order."""
    # Expat supplied the start of a real color element. Match consecutive
    # attributes in place, so quoted delimiters remain inside their values.
    if not raw.startswith(b"<color", start):
        raise ValueError("Native palette color tag cannot be located")
    cursor = start + len(b"<color")
    result = []
    while _TAG_END.match(raw, cursor) is None:
        attribute = _ATTRIBUTE.match(raw, cursor)
        if attribute is None:
            raise ValueError("Native color attributes cannot be located")
        channel = _CHANNEL_INDEX.get(attribute[1])
        if channel is not None:
            result.append((channel, attribute.start(3), attribute.end(3)))
        cursor = attribute.end()
    if sorted(channel for channel, _, _ in result) != [0, 1, 2]:
        raise ValueError("Native color components cannot be located unambiguously")
    return result


def _source_palette(root: ET.Element) -> list[RGB]:
    rows = root.findall("./colortable/color")
    if len(root.findall("colortable")) != 1 or len(rows) < 2:
        raise ValueError("Producer requires one explicit background/foreground palette")
    result = []
    for row in rows:
        values = _components(row)
        rgb = _rgb8(values)
        if any(
            abs(value - Decimal(n) / 255) > _SOURCE_LIMIT
            for value, n in zip(values, rgb, strict=True)
        ):
            raise ValueError("Producer palette must contain canonical eight-bit RGB")
        result.append(rgb)
    return result


@lru_cache(maxsize=256)
def _nearest_stable_channel(channel: int) -> int:
    """Prefer the higher stable channel when two values are equally close."""
    return min(_STABLE_CHANNELS, key=lambda value: (abs(value - channel), -value))


def _palette_analysis(colors: list[RGB]) -> list[dict[str, Any]]:
    rows = []
    for index, rgb in enumerate(colors, 2):
        native = tuple(
            int((Decimal(n) / 255).quantize(_FOUR_PLACES) * 255) for n in rgb
        )
        stable = [_nearest_stable_channel(n) for n in rgb]
        rows.append(
            {
                "index": index,
                "authored_rgb8": list(rgb),
                "modeled_native_reopen_rgb8": list(native),
                "modeled_native_delta": [
                    b - a for a, b in zip(rgb, native, strict=True)
                ],
                "nearest_stable_rgb8": stable,
                "nearest_stable_delta": [
                    b - a for a, b in zip(rgb, stable, strict=True)
                ],
                "stable_without_changing_rgb": native == rgb,
            }
        )
    return rows


def _font_analysis(source: _Scene, target: _Scene) -> dict[str, Any]:
    left, right = source.texts(), target.texts()
    changes = []
    changed_text = []
    for key in sorted(left.keys() & right.keys()):
        a, b = left[key], right[key]
        text, runs = text_runs(a)
        other, other_runs = text_runs(b)
        if text != other:
            changed_text.append(list(key))
            continue
        # Validate both sets of runs before skipping identical typography.
        original_spans = source.style_spans(runs)
        measured_spans = target.style_spans(other_runs)
        if original_spans == measured_spans:
            continue
        fields = ("font", "size", "face")
        pairs: list[set[tuple[str | float, str | float]]] = [set() for _ in fields]
        counts = [0] * len(fields)
        for length, before, after in paired_spans(original_spans, measured_spans):
            original: tuple[str | float, ...] = before[:3]
            measured: tuple[str | float, ...] = after[:3]
            for i, pair in enumerate(zip(original, measured, strict=True)):
                pairs[i].add(pair)
                if pair[0] != pair[1]:
                    counts[i] += length
        if not any(counts):
            continue
        change: dict[str, Any] = {"path": list(key), "text": text}
        for field, values, count in zip(fields, pairs, counts, strict=True):
            change[f"{field}_pairs"] = [list(pair) for pair in sorted(values)]
            change[f"changed_{field}_characters"] = count
        changes.append(change)
    return {
        "changed_text_objects": changes,
        "changed_text_content": changed_text,
        "missing_text_paths": [list(k) for k in sorted(left.keys() - right.keys())],
        "extra_text_paths": [list(k) for k in sorted(right.keys() - left.keys())],
        "physical_face_identity_verified": False,
        "meaning": "Logical font/style diagnostics; matching names do not prove matching glyphs.",
    }


def _inspect_producer(producer: bytes) -> tuple[ET.Element, list[RGB], dict[str, Any]]:
    source = _root(producer)
    colors = _source_palette(source)
    result: dict[str, Any] = {
        "version": 1,
        "scope": "font metadata and eight-bit palette only",
        "source_sha256": hashlib.sha256(producer).hexdigest(),
        "writer_profile": NATIVE_COLOR_PROFILE,
        "palette": _palette_analysis(colors),
        "nearest_stable_colors_applied": False,
        "full_fidelity_accepted": False,
    }
    return source, colors, result


def _inspect_native(
    source: ET.Element, native: bytes, report: dict[str, Any], *, recover: bool = False
) -> ET.Element:
    target = _root(native)
    report["native_sha256"] = hashlib.sha256(native).hexdigest()
    report["native_creation_program"] = target.get("CreationProgram", "")
    producer_scene, native_scene = _Scene(source), _Scene(target)
    report["fonts"] = _font_analysis(producer_scene, native_scene)
    if recover:
        if target.get("CreationProgram") != NATIVE_COLOR_PROFILE:
            raise ValueError(
                "Palette recovery requires the measured ChemDraw 25.0.2.14 profile"
            )
        validate_consumer_paint_colors(producer_scene, native_scene)
    return target


def inspect_cdxml_roundtrip(
    producer: bytes, native: bytes | None = None
) -> dict[str, Any]:
    """Inspect the measured writer profile without changing RGB or font requests."""
    source, _, report = _inspect_producer(producer)
    if native is not None:
        _inspect_native(source, native, report)
    return report


def recover_native_cdxml_palette(
    producer: bytes, native: bytes
) -> tuple[bytes, dict[str, Any]]:
    """Recover a known first native SaveAs, retaining all non-palette bytes.

    The caller must supply the original producer and its first native save, not
    an arbitrary edited or repeatedly degraded document. This operation does not
    certify provenance, fonts, geometry, chemistry, or whole-document fidelity.
    Matching measured writer values cannot reveal byte-identical intentional
    edits or prove save history; it only rejects nonmatching palette numbers.
    """
    source, colors, report = _inspect_producer(producer)
    target = _inspect_native(source, native, report, recover=True)
    authorized = set(colors)
    if len(target.findall("colortable")) != 1:
        raise ValueError("Palette recovery requires one explicit native color table")
    rows = target.findall("./colortable/color")
    starts = _palette_color_starts(native)
    if len(rows) < 2 or len(rows) != len(starts):
        raise ValueError("Native palette structure cannot be recovered unambiguously")
    # Both the parser and attribute scanner yield increasing byte offsets.
    # Copy each untouched span once, retaining the original XML spelling.
    raw = memoryview(native)
    output = BytesIO()
    cursor = 0
    recovered = []
    expected_colors = []
    for index, (row, start) in enumerate(zip(rows, starts, strict=True), 2):
        values = _components(row)
        rgb = _rgb8(values)
        if rgb not in authorized:
            raise ValueError("Native palette contains a color absent from the producer")
        if any(
            value != (Decimal(n) / 255).quantize(_FOUR_PLACES)
            for value, n in zip(values, rgb, strict=True)
        ):
            raise ValueError(
                "Native color is not the exact measured native serialization"
            )
        for channel, begin, end in _component_spans(native, start):
            output.write(raw[cursor:begin])
            output.write(_CHANNEL_BYTES[rgb[channel]])
            cursor = end
        expected_colors.append(rgb)
        recovered.append(
            {"index": index, "rgb8": list(rgb), "authored_rgb_delta": [0, 0, 0]}
        )
    output.write(raw[cursor:])
    content = output.getvalue()
    output_root = _root(content)
    if _source_palette(output_root) != expected_colors:
        raise ValueError("Recovered XML palette does not match the reported RGB")
    original_table = target.find("colortable")
    output_table = output_root.find("colortable")
    assert original_table is not None and output_table is not None
    target.remove(original_table)
    output_root.remove(output_table)
    if ET.tostring(target) != ET.tostring(output_root):
        raise ValueError("Palette recovery changed non-palette document data")
    report["recovery"] = {
        "output_sha256": hashlib.sha256(content).hexdigest(),
        "colors": recovered,
        "output_format": "CDXML",
        "non_palette_bytes_preserved": True,
        "paired_logical_paint_colors_match_producer": True,
        "exact_native_serialization_verified": True,
        "output_palette_verified": True,
        "required_after_each_native_save": True,
        "provenance_runtime_verified": False,
        "scope": "Known first native SaveAs only; cannot recover arbitrary edits or prior loss.",
    }
    return content, report
