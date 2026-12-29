"""Measured CDXML text geometry in page points."""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from .cdxml_consumer_scene import COORDINATE_TOLERANCE_PT, numbers

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET

type Rect = tuple[float, float, float, float]
type Sizes = dict[str, tuple[float, float]]


def _dimension(value: Any) -> float:
    """Check the input bound before conversion and reject float underflow."""
    if type(value) not in (float, int, Decimal) or not 0 < value < 1e12:
        raise ValueError("Invalid unrotated_text_sizes entry")
    dimension = float(value)
    if dimension == 0:
        raise ValueError("Invalid unrotated_text_sizes entry")
    return dimension


def unrotated_sizes(raw: Any) -> Sizes:
    """Optional independent measurements indexed by consumer text ID."""
    if not isinstance(raw, dict):
        raise ValueError("Expected unrotated_text_sizes by text ID")
    result = {}
    for key, pair in raw.items():
        if (
            not isinstance(key, str)
            or not key
            or not isinstance(pair, list)
            or len(pair) != 2
        ):
            raise ValueError("Invalid unrotated_text_sizes entry")
        result[key] = (_dimension(pair[0]), _dimension(pair[1]))
    return result


def measured_text_box(text: ET.Element) -> Rect:
    left, top, right, bottom = numbers(text.get("BoundingBox", ""), 4)
    if right <= left or bottom <= top:
        raise ValueError("CDXML consumer text has an empty bounding box")
    return left, top, right, bottom


@dataclass(frozen=True)
class TextGeometry:
    box: Rect
    cosine: float
    sine: float

    @classmethod
    def measure(cls, text: ET.Element) -> TextGeometry:
        box = measured_text_box(text)
        angle = math.radians(
            (int(text.get("RotationAngle", "0")) % (360 * 65536)) / 65536
        )
        return cls(box, abs(math.cos(angle)), abs(math.sin(angle)))

    def baseline_width(self, size: tuple[float, float] | None = None) -> float:
        left, top, right, bottom = self.box
        w, h = right - left, bottom - top
        c, s = self.cosine, self.sine
        if size is not None:
            length, height = size
            if (
                max(abs(c * length + s * height - w), abs(s * length + c * height - h))
                > COORDINATE_TOLERANCE_PT
            ):
                raise ValueError(
                    "CDXML unrotated_text_sizes disagree with measured bounds"
                )
            return length
        # Solve the two rotated-rectangle spans together. Near a diagonal
        # the system loses rank and rounding dominates the inverse.
        if min(c, s) < 1e-12:
            return w if c > s else h
        if abs(c - s) > 0.05:
            det = c * c - s * s
            length, height = (c * w - s * h) / det, (c * h - s * w) / det
            if length > 0 and height > 0:
                # Each span subtracts two rounded coordinates. Account for
                # the inverse matrix amplifying their possible errors.
                return length + 2 * COORDINATE_TOLERANCE_PT / abs(c - s)
        # An orthogonal projection of the measured ink cannot exceed
        # the projection of the entire enclosing box.
        return c * w + s * h
