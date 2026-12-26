"""Geometry edits on document annotation records, independent of Qt items."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import overload

from chemvas.domain.document import (
    VALID_ARC_KINDS,
    VALID_EQUILIBRIUM_KINDS,
    Arrow,
    Shape,
    TSBracket,
    mirrored_arc_kind,
)
from chemvas.domain.document.notes import Note
from chemvas.domain.document.orbitals import Orbital

from .arrow_label import arrow_label_normal


def arrow_labels_for_endpoints(
    record: Arrow,
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    reflected: bool = False,
) -> tuple[tuple[str, str], ...]:
    """Keep equilibrium labels attached to their respective harpoons."""
    if not record.labels or record.kind not in VALID_EQUILIBRIUM_KINDS:
        return record.labels

    def above_side(a: tuple[float, float], b: tuple[float, float]) -> float:
        # Above is screen-relative (left for vertical arrows). The cross
        # product tells which side of the directed shaft that puts it on.
        dx, dy = b[0] - a[0], b[1] - a[1]
        nx, ny = arrow_label_normal(dx, dy)
        return dx * ny - dy * nx

    previous = above_side(record.start, record.end)
    if reflected:
        previous = -previous
    if previous * above_side(start, end) < 0:
        return tuple(
            ("below" if side == "above" else "above", text)
            for side, text in record.labels
        )
    return record.labels


@overload
def rotate_annotation(
    record: Shape, *, center: tuple[float, float], angle_degrees: float
) -> Shape: ...


@overload
def rotate_annotation(
    record: TSBracket, *, center: tuple[float, float], angle_degrees: float
) -> TSBracket: ...


@overload
def rotate_annotation(
    record: Arrow, *, center: tuple[float, float], angle_degrees: float
) -> Arrow: ...


@overload
def rotate_annotation(
    record: Orbital, *, center: tuple[float, float], angle_degrees: float
) -> Orbital: ...


@overload
def rotate_annotation(
    record: Note, *, center: tuple[float, float], angle_degrees: float
) -> Note: ...


def rotate_annotation(
    record: Shape | TSBracket | Arrow | Orbital | Note,
    *,
    center: tuple[float, float],
    angle_degrees: float,
) -> Shape | TSBracket | Arrow | Orbital | Note:
    angle = math.radians(angle_degrees)
    cos_a, sin_a = math.cos(angle), math.sin(angle)

    def rotate(point: tuple[float, float]) -> tuple[float, float]:
        dx, dy = point[0] - center[0], point[1] - center[1]
        return center[0] + dx * cos_a - dy * sin_a, center[1] + dx * sin_a + dy * cos_a

    if isinstance(record, Orbital):
        return replace(
            record,
            center=rotate(record.center),
            rotation=(record.rotation + angle_degrees) % 360.0,
        )
    if isinstance(record, Note):
        # A note turns about its position, its QGraphicsItem transform origin.
        x, y = rotate((record.x, record.y))
        return replace(
            record, x=x, y=y, rotation=(record.rotation + angle_degrees) % 360.0
        )
    if isinstance(record, Arrow):
        start, end = rotate(record.start), rotate(record.end)
        return replace(
            record,
            start=start,
            end=end,
            control=None if record.control is None else rotate(record.control),
            labels=arrow_labels_for_endpoints(record, start, end),
        )
    # Shapes and brackets stay axis-aligned; their centers orbit the pivot.
    width, height = record.right - record.left, record.bottom - record.top
    x, y = rotate((record.left + width * 0.5, record.top + height * 0.5))
    left, top = x - width * 0.5, y - height * 0.5
    return replace(record, left=left, top=top, right=left + width, bottom=top + height)


@overload
def flip_annotation(
    record: Shape, *, center: tuple[float, float], horizontal: bool
) -> Shape: ...


@overload
def flip_annotation(
    record: TSBracket, *, center: tuple[float, float], horizontal: bool
) -> TSBracket: ...


@overload
def flip_annotation(
    record: Arrow, *, center: tuple[float, float], horizontal: bool
) -> Arrow: ...


@overload
def flip_annotation(
    record: Orbital, *, center: tuple[float, float], horizontal: bool
) -> Orbital: ...


def flip_annotation(
    record: Shape | TSBracket | Arrow | Orbital,
    *,
    center: tuple[float, float],
    horizontal: bool,
) -> Shape | TSBracket | Arrow | Orbital:
    def flip(point: tuple[float, float]) -> tuple[float, float]:
        return (
            (2 * center[0] - point[0], point[1])
            if horizontal
            else (point[0], 2 * center[1] - point[1])
        )

    if isinstance(record, Orbital):
        x, y = record.center
        return replace(
            record,
            center=(center[0] - (x - center[0]), y)
            if horizontal
            else (x, center[1] - (y - center[1])),
            rotation=180.0 - record.rotation if horizontal else -record.rotation,
        )
    if not isinstance(record, Arrow):
        first = flip((record.left, record.top))
        second = flip((record.right, record.bottom))
        return replace(
            record,
            left=min(first[0], second[0]),
            top=min(first[1], second[1]),
            right=max(first[0], second[0]),
            bottom=max(first[1], second[1]),
        )
    start, end = flip(record.start), flip(record.end)
    equilibrium = record.kind in VALID_EQUILIBRIUM_KINDS
    return replace(
        record,
        kind=mirrored_arc_kind(record.kind)
        if record.kind in VALID_ARC_KINDS
        else record.kind,
        start=start,
        end=end,
        control=None if record.control is None else flip(record.control),
        mirrored=not record.mirrored if equilibrium else record.mirrored,
        labels=arrow_labels_for_endpoints(record, start, end, reflected=True),
    )


def orbited_box_position(
    position: tuple[float, float],
    size: tuple[float, float],
    *,
    center: tuple[float, float],
    angle_degrees: float,
) -> tuple[float, float]:
    """Images stay upright: their box's center orbits the pivot."""
    x, y = position
    box_x, box_y = x + size[0] * 0.5, y + size[1] * 0.5
    radians = math.radians(angle_degrees)
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    dx, dy = box_x - center[0], box_y - center[1]
    return (
        x + center[0] + dx * cos_a - dy * sin_a - box_x,
        y + center[1] + dx * sin_a + dy * cos_a - box_y,
    )


def mirrored_box_position(
    position: tuple[float, float],
    bounds: tuple[float, float, float, float],
    *,
    center: tuple[float, float],
    horizontal: bool,
) -> tuple[float, float]:
    """Notes and images stay upright: only their scene box's center mirrors."""
    x, y = position
    left, top, width, height = bounds
    if horizontal:
        return x + 2 * (center[0] - (left + width * 0.5)), y
    return x, y + 2 * (center[1] - (top + height * 0.5))
