"""The outlines of the orbitals, as path commands around a center."""

from __future__ import annotations

import math
from typing import NamedTuple

PathCommand = tuple[str, tuple[float, ...]]

# Where a lobe is widest, as a share of its length from the nucleus.
_WIDEST = 0.64
# The control distance that makes a cubic follow a quarter of an ellipse.
_QUARTER = 0.5523


class _Lobe(NamedTuple):
    """A drop from the nucleus outward, in units of the base radius.

    Angles run clockwise from the right, as they do on the canvas.
    """

    angle: float
    length: float
    half_width: float
    positive: bool = True


# mo_antibonding also has a nodal line between its two halves.
_LOBES: dict[str, tuple[_Lobe, ...]] = {
    "p": (_Lobe(180.0, 2.0, 0.7), _Lobe(0.0, 2.0, 0.7, positive=False)),
    "sp": (_Lobe(180.0, 2.4, 0.7), _Lobe(0.0, 1.2, 0.4, positive=False)),
    "sp2": tuple(_Lobe(angle, 1.85, 0.5) for angle in (0.0, 120.0, 240.0)),
    # Two lobes in the plane of the page, and the pair in front and behind.
    "sp3": tuple(_Lobe(angle, 1.8, 0.4) for angle in (270.0, 155.0, 85.0, 20.0)),
    "d": tuple(
        _Lobe(angle, 1.8, 0.45, positive)
        for angle, positive in (
            (45.0, True),
            (135.0, False),
            (225.0, True),
            (315.0, False),
        )
    ),
}

# Round outlines as (dx, dy, rx, ry, positive).
_ELLIPSES: dict[str, tuple[tuple[float, float, float, float, bool], ...]] = {
    "s": ((0.0, 0.0, 1.0, 1.0, True),),
    "mo_bonding": ((-1.0, 0.0, 1.0, 0.7, True), (1.0, 0.0, 1.0, 0.7, True)),
    "mo_antibonding": ((-1.0, 0.0, 1.0, 0.7, True), (1.0, 0.0, 1.0, 0.7, False)),
}


def _lobe_commands(length: float, half_width: float) -> list[PathCommand]:
    widest = length * _WIDEST
    shoulder = widest + (length - widest) * _QUARTER
    side = half_width * _QUARTER
    return [
        ("M", (0.0, 0.0)),
        (
            "C",
            (widest * 0.3, -half_width * 0.5)
            + (widest * 0.62, -half_width)
            + (widest, -half_width),
        ),
        ("C", (shoulder, -half_width, length, -side, length, 0.0)),
        ("C", (length, side, shoulder, half_width, widest, half_width)),
        (
            "C",
            (widest * 0.62, half_width, widest * 0.3, half_width * 0.5, 0.0, 0.0),
        ),
    ]


def _ellipse_commands(dx: float, dy: float, rx: float, ry: float) -> list[PathCommand]:
    kx, ky = rx * _QUARTER, ry * _QUARTER
    left, right, top, bottom = dx - rx, dx + rx, dy - ry, dy + ry
    return [
        ("M", (right, dy)),
        ("C", (right, dy + ky, dx + kx, bottom, dx, bottom)),
        ("C", (dx - kx, bottom, left, dy + ky, left, dy)),
        ("C", (left, dy - ky, dx - kx, top, dx, top)),
        ("C", (dx + kx, top, right, dy - ky, right, dy)),
    ]


def orbital_geometry(
    center: tuple[float, float], kind: str, bond_length: float
) -> tuple[
    list[tuple[list[PathCommand], bool]], tuple[float, float, float, float] | None
]:
    """Closed outlines with their phase, and the nodal line if there is one."""
    radius = bond_length * 0.35

    def placed(commands: list[PathCommand], angle: float) -> list[PathCommand]:
        cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        return [
            (
                command,
                tuple(
                    value
                    for x, y in zip(points[::2], points[1::2], strict=True)
                    for value in (
                        center[0] + (x * cos - y * sin) * radius,
                        center[1] + (x * sin + y * cos) * radius,
                    )
                ),
            )
            for command, points in commands
        ]

    outlines = [
        (
            placed(_lobe_commands(lobe.length, lobe.half_width), lobe.angle),
            lobe.positive,
        )
        for lobe in _LOBES.get(kind, ())
    ]
    outlines += [
        (placed(_ellipse_commands(dx, dy, rx, ry), 0.0), positive)
        for dx, dy, rx, ry, positive in _ELLIPSES.get(kind, ())
    ]
    node = (
        (center[0], center[1] - radius * 0.8, center[0], center[1] + radius * 0.8)
        if kind == "mo_antibonding"
        else None
    )
    return outlines, node


__all__ = ["orbital_geometry"]
