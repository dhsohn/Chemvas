"""Experimental, explicitly bound consumer measurements for caption placement."""

from __future__ import annotations

import hashlib
import math
import re
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Iterable, Iterator

from .cdxml_caption_clearance import require_clear_translation
from .cdxml_consumer_scene import numbers
from .cdxml_consumer_text import paired_spans, text_runs
from .cdxml_consumer_validation import parse_consumer_xml, validated_consumer_scene
from .cdxml_text_geometry import Rect, Sizes, measured_text_box, unrotated_sizes

MAX_CDXML_CONSUMER_BYTES = 64 * 1024 * 1024
MIN_CDXML_TEXT_MARGIN_PT = 72.0 / 25.4
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_ROUNDING = 0.02
_PLACEMENT_MARGIN = MIN_CDXML_TEXT_MARGIN_PT + _ROUNDING


@dataclass(frozen=True)
class CdxmlTextLayoutReference:
    consumer_xml: bytes
    note_indices: tuple[int, ...]
    source_sha256: str
    consumer_sha256: str
    reference_sha256: str
    producer_sha256: str
    export_options: dict[str, Any]
    label_bindings_sha256: str | None
    producer_frame: Rect
    consumer_frame: Rect
    font_mapping: dict[str, str]
    consumer_environment: dict[str, str]
    unrotated_text_sizes: Sizes = field(default_factory=dict)

    def report(self) -> dict[str, object]:
        return {
            "experimental": True,
            "note_indices": list(self.note_indices),
            "source_sha256": self.source_sha256,
            "consumer_sha256": self.consumer_sha256,
            "reference_sha256": self.reference_sha256,
            "producer_sha256": self.producer_sha256,
            "export_options": self.export_options,
            "label_bindings_sha256": self.label_bindings_sha256,
            "producer_frame": list(self.producer_frame),
            "consumer_frame": list(self.consumer_frame),
            "expected_font_mapping": self.font_mapping,
            "font_substitution_declared": any(
                a != b for a, b in self.font_mapping.items()
            ),
            "consumer_environment_declaration": self.consumer_environment,
            "environment_runtime_verified": False,
            "minimum_text_margin_pt": MIN_CDXML_TEXT_MARGIN_PT,
            "font_size_quantization_tolerance_pt": 0.025,
        }


@dataclass(frozen=True)
class CaptionGeometry:
    note_index: int
    texts: tuple[ET.Element, ...]
    source_bounds: Rect


def _digest(value: object) -> bool:
    return isinstance(value, str) and _DIGEST.fullmatch(value) is not None


def _finite_number(value: Any) -> bool:
    if type(value) not in (int, float, Decimal):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        # A JSON integer can exceed the range of the layout engine's floats.
        return False


def _frame(value: Any) -> Rect:
    if (
        not isinstance(value, list)
        or len(value) != 4
        or not all(_finite_number(n) for n in value)
    ):
        raise ValueError(
            "CDXML layout reference frame must contain four finite numbers"
        )
    width, height = float(value[2]), float(value[3])
    if value[0] != 0 or value[1] != 0 or width <= 0 or height <= 0:
        raise ValueError(
            "CDXML layout reference frame must start at zero with positive size"
        )
    return 0.0, 0.0, width, height


def _same_options(actual: Any, expected: dict[str, Any]) -> bool:
    if not isinstance(actual, dict) or actual.keys() != expected.keys():
        return False
    for key, want in expected.items():
        got = actual[key]
        if type(want) in (int, float):
            if not _finite_number(got) or Decimal(str(got)) != Decimal(str(want)):
                return False
        elif type(got) is not type(want) or got != want:
            return False
    return True


_REFERENCE_FIELDS = frozenset(
    {
        "version",
        "source_sha256",
        "consumer_sha256",
        "consumer_file",
        "notes",
        "producer_sha256",
        "export_options",
        "label_bindings_sha256",
        "producer_frame",
        "consumer_frame",
        "font_mapping",
        "consumer_environment",
    }
)
_REFERENCE_FIELDS_WITH_SIZES = _REFERENCE_FIELDS | {"unrotated_text_sizes"}


def _note_indices(notes: Any) -> tuple[int, ...]:
    if not isinstance(notes, list) or not notes:
        raise ValueError("CDXML layout reference notes must be distinct note indices")
    seen: set[int] = set()
    for index in notes:
        if type(index) is not int or index < 0 or index in seen:
            raise ValueError(
                "CDXML layout reference notes must be distinct note indices"
            )
        seen.add(index)
    return tuple(notes)


def parse_cdxml_text_layout_reference(
    payload: Any,
    *,
    consumer_xml: bytes,
    source_sha256: str,
    reference_sha256: str,
    export_options: dict[str, Any],
    label_bindings_sha256: str | None,
) -> CdxmlTextLayoutReference:
    if not isinstance(payload, dict) or payload.keys() not in (
        _REFERENCE_FIELDS,
        _REFERENCE_FIELDS_WITH_SIZES,
    ):
        raise ValueError(
            "CDXML layout reference has invalid fields; version 2 is required"
        )
    if type(payload["version"]) is not int or payload["version"] != 2:
        raise ValueError("CDXML layout reference version must be 2")
    for key in ("source_sha256", "consumer_sha256", "producer_sha256"):
        if not _digest(payload[key]):
            raise ValueError(f"CDXML layout reference {key} is not a SHA-256 digest")
    if payload["source_sha256"] != source_sha256:
        raise ValueError("CDXML layout reference does not match the source document")
    if not isinstance(payload["consumer_file"], str) or not payload["consumer_file"]:
        raise ValueError("CDXML layout reference consumer_file must be a path")
    if not _same_options(payload["export_options"], export_options):
        raise ValueError("CDXML layout reference does not match export options")
    if payload["label_bindings_sha256"] != label_bindings_sha256:
        raise ValueError("CDXML layout reference does not match label bindings")
    notes = _note_indices(payload["notes"])
    if len(consumer_xml) > MAX_CDXML_CONSUMER_BYTES:
        raise ValueError("CDXML consumer reference exceeds the byte limit")
    if hashlib.sha256(consumer_xml).hexdigest() != payload["consumer_sha256"]:
        raise ValueError("CDXML layout reference does not match the consumer file")
    fonts = payload["font_mapping"]
    if (
        not isinstance(fonts, dict)
        or not fonts
        or any(
            not isinstance(k, str) or not k or not isinstance(v, str) or not v
            for k, v in fonts.items()
        )
    ):
        raise ValueError("CDXML layout reference requires an explicit font mapping")
    environment = payload["consumer_environment"]
    if (
        not isinstance(environment, dict)
        or environment.keys() != {"creation_program", "platform", "executable_sha256"}
        or any(not isinstance(v, str) or not v for v in environment.values())
        or not _digest(environment["executable_sha256"])
    ):
        raise ValueError("CDXML layout reference consumer environment is invalid")
    return CdxmlTextLayoutReference(
        consumer_xml,
        notes,
        source_sha256,
        payload["consumer_sha256"],
        reference_sha256,
        payload["producer_sha256"],
        dict(export_options),
        label_bindings_sha256,
        _frame(payload["producer_frame"]),
        _frame(payload["consumer_frame"]),
        dict(fonts),
        dict(environment),
        unrotated_sizes(payload.get("unrotated_text_sizes", {})),
    )


def _union(rects: list[Rect]) -> Rect:
    if len(rects) == 1:
        return rects[0]
    return (
        min(r[0] for r in rects),
        min(r[1] for r in rects),
        max(r[2] for r in rects),
        max(r[3] for r in rects),
    )


def _translated(rect: Rect, dx: float, dy: float) -> Rect:
    if dx == 0 and dy == 0:
        return rect
    return rect[0] + dx, rect[1] + dy, rect[2] + dx, rect[3] + dy


def _overlap(a: Rect, b: Rect) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _commit_caption_positions(
    captions: list[CaptionGeometry],
    offsets: dict[int, list[float]],
    width: float,
    height: float,
) -> None:
    """Check all final anchors inside both frames before changing any XML."""
    planned: list[tuple[ET.Element, str]] = []
    for caption in captions:
        dx, dy = offsets[caption.note_index]
        for element in caption.texts:
            x, y = numbers(element.get("p", ""), 2)
            position = f"{x + dx:.12g} {y + dy:.12g}"
            final_x, final_y = numbers(position, 2)
            if not (0 <= final_x <= width and 0 <= final_y <= height):
                raise ValueError("CDXML caption baseline falls outside the fixed page")
            planned.append((element, position))
    for element, position in planned:
        element.set("p", position)


type _CaptionStyle = tuple[float, str]


def _style_spans(runs: list[ET.Element]) -> list[tuple[int, _CaptionStyle]]:
    styles: list[tuple[int, _CaptionStyle]] = []
    end = 0
    for run in runs:
        size = numbers(run.get("size", ""), 1)[0]
        if size <= 0:
            raise ValueError("CDXML consumer font size must be positive")
        if run.text:
            end += len(run.text)
            styles.append((end, (size, run.get("face", "0"))))
    return styles


def _validate_text(source: ET.Element, measured: ET.Element) -> tuple[Rect, bool]:
    """Return the translated ink box and whether it meets the source anchor."""
    before, left = text_runs(source)
    after, right = text_runs(measured)
    if before != after:
        raise ValueError("CDXML consumer reference changed caption text")
    if "LineStarts" in measured.attrib:
        raise ValueError("CDXML consumer reference rewrapped a caption line")
    source_styles, measured_styles = _style_spans(left), _style_spans(right)
    if any(
        abs(sa - sb) > 0.051 or fa != fb
        for _, (sa, fa), (sb, fb) in paired_spans(source_styles, measured_styles)
    ):
        raise ValueError("CDXML consumer reference changed caption size or face")
    original = numbers(source.get("p", ""), 2)
    baseline = numbers(measured.get("p", ""), 2)
    if any(abs(a - b) > _ROUNDING for a, b in zip(original, baseline, strict=True)):
        raise ValueError("CDXML consumer reference changed caption position")
    rotation = 360 * 65536
    try:
        a_angle = int(source.get("RotationAngle", "0")) % rotation
        b_angle = int(measured.get("RotationAngle", "0")) % rotation
    except ValueError as exc:
        raise ValueError("CDXML consumer caption rotation is invalid") from exc
    if a_angle != b_angle:
        raise ValueError("CDXML consumer reference changed caption rotation")
    # Relate the measured box to the unrounded producer baseline.
    ink = _translated(
        measured_text_box(measured),
        original[0] - baseline[0],
        original[1] - baseline[1],
    )
    # Side bearings can leave the pen just outside tight glyph ink.
    largest = max((size for _, (size, _) in source_styles), default=0.0)
    pad = max(_ROUNDING, largest) + 1e-9
    x, y = original
    anchored = ink[0] - pad <= x <= ink[2] + pad and ink[1] - pad <= y <= ink[3] + pad
    return ink, anchored


def _new_caption_collisions(
    ordered: list[CaptionGeometry], selected: set[int], bounds: dict[int, Rect]
) -> Iterator[tuple[CaptionGeometry, CaptionGeometry]]:
    """Read live bounds in source order so each move affects subsequent pairs."""
    remaining = deque(
        i for i, item in enumerate(ordered) if item.note_index in selected
    )
    for i, left in enumerate(ordered):
        if not remaining:
            break
        # Selected left captions compare with every later caption. Others
        # need only the selected positions still ahead of them.
        candidates: Iterable[int]
        if remaining[0] == i:
            remaining.popleft()
            candidates = range(i + 1, len(ordered))
        else:
            candidates = remaining
        for j in candidates:
            right = ordered[j]
            if _overlap(
                bounds[left.note_index], bounds[right.note_index]
            ) and not _overlap(left.source_bounds, right.source_bounds):
                yield left, right


def reflow_cdxml_captions(
    captions: list[CaptionGeometry],
    reference: CdxmlTextLayoutReference,
    *,
    page_width: float,
    page_height: float,
    producer_xml: bytes,
) -> None:
    """Translate chosen note groups; retain page, molecular and font geometry.

    The caller supplies the source glyph bounds and the exact emitted text IDs.
    Validate measurements against producer objects before changing captions.
    """
    if hashlib.sha256(producer_xml).hexdigest() != reference.producer_sha256:
        raise ValueError(
            "CDXML layout reference does not match uncorrected producer output"
        )
    native = parse_consumer_xml(reference.consumer_xml)
    producer = parse_consumer_xml(producer_xml)
    frame = (0.0, 0.0, page_width, page_height)
    if any(
        abs(a - b) > 1e-8 for a, b in zip(frame, reference.producer_frame, strict=True)
    ):
        raise ValueError("CDXML layout reference changed producer frame")
    native_page = native.find("page")
    assert native_page is not None
    actual_frame = numbers(native_page.get("BoundingBox", ""), 4)
    if any(
        abs(a - b) > 1e-8
        for a, b in zip(actual_frame, reference.consumer_frame, strict=True)
    ):
        raise ValueError("CDXML layout reference changed consumer frame")
    if (
        native.get("CreationProgram", "")
        != reference.consumer_environment["creation_program"]
    ):
        raise ValueError("CDXML layout reference changed consumer environment")
    scene = validated_consumer_scene(
        producer, native, reference.font_mapping, reference.unrotated_text_sizes
    )
    inventory = scene.texts()
    caption_ids = (text.get("id", "") for caption in captions for text in caption.texts)
    by_id = {key: inventory.get(("caption", key)) for key in caption_ids}
    # Nested text is keyed by owner path. Fall back to matching IDs only
    # when a requested caption was not indexed directly under the page.
    if None in by_id.values():
        for element in inventory.values():
            identity = element.get("id")
            if identity is not None and identity in by_id:
                by_id[identity] = element
    selected = set(reference.note_indices)
    # Keep source order for clearance checks and final XML updates.
    moving = [c for c in captions if c.note_index in selected]
    if not selected <= {c.note_index for c in moving}:
        raise ValueError("CDXML layout reference selects a missing or hidden note")
    bounds: dict[int, Rect] = {}
    inks: dict[int, list[Rect]] = {}
    all_anchored = True
    for caption in captions:
        rects = []
        for source in caption.texts:
            measured = by_id[source.get("id", "")]
            if measured is None:
                raise ValueError("CDXML consumer reference is missing a caption")
            ink, anchored = _validate_text(source, measured)
            rects.append(ink)
            all_anchored = all_anchored and anchored
        if caption.note_index in selected:
            inks[caption.note_index] = rects
        bounds[caption.note_index] = _union(rects)
    layout_width = min(page_width, actual_frame[2])
    layout_height = min(page_height, actual_frame[3])
    # Only measured overflow consumes existing page margins. Never enlarge or
    # rescale the output, nor move the molecule to make room for a caption.
    for index in selected:
        box = bounds[index]
        if (
            box[2] - box[0] > layout_width - 2 * _PLACEMENT_MARGIN
            or box[3] - box[1] > layout_height - 2 * _PLACEMENT_MARGIN
        ):
            raise ValueError("CDXML consumer caption cannot fit the fixed page")
    # Over-wide boxes keep the fit error above. A merely distant box is not ink.
    if not all_anchored:
        raise ValueError(
            "CDXML consumer reference has a displaced caption bounding box"
        )
    offsets: dict[int, list[float]] = {}
    for index in inks:
        box = bounds[index]
        dx = max(
            _PLACEMENT_MARGIN - box[0],
            min(0.0, layout_width - _PLACEMENT_MARGIN - box[2]),
        )
        dy = max(
            _PLACEMENT_MARGIN - box[1],
            min(0.0, layout_height - _PLACEMENT_MARGIN - box[3]),
        )
        offsets[index] = [dx, dy]
        bounds[index] = _translated(box, dx, dy)
    ordered = sorted(captions, key=lambda c: (c.source_bounds[0], c.note_index))
    for left, right in _new_caption_collisions(ordered, selected, bounds):
        a, b = left.note_index, right.note_index
        gap = right.source_bounds[0] - left.source_bounds[2]
        if gap < 0 or b not in selected:
            raise ValueError("CDXML caption collision needs a different note selection")
        dx = bounds[a][2] + max(gap, _ROUNDING) - bounds[b][0]
        offsets[b][0] += dx
        bounds[b] = _translated(bounds[b], dx, 0)
    if next(_new_caption_collisions(ordered, selected, bounds), None) is not None:
        raise ValueError("CDXML caption reflow leaves a new collision")
    for index in selected:
        box = bounds[index]
        if (
            box[0] < _PLACEMENT_MARGIN - 1e-9
            or box[1] < _PLACEMENT_MARGIN - 1e-9
            or box[2] > layout_width - _PLACEMENT_MARGIN + 1e-9
            or box[3] > layout_height - _PLACEMENT_MARGIN + 1e-9
        ):
            raise ValueError("CDXML caption reflow cannot fit the fixed page")
    require_clear_translation(scene, inks, offsets)
    _commit_caption_positions(moving, offsets, layout_width, layout_height)
