from __future__ import annotations

import math

from chemvas.domain.document.schema import VALID_TS_BRACKET_KINDS

DEFAULT_BRACKET_KIND = "square_pair"
# The dagger kinds are glyphs in the document font rather than strokes.
BRACKET_SYMBOLS = {"dagger": "\u2020", "double_dagger": "\u2021"}

# The control distance that makes a cubic follow a quarter of an ellipse.
_QUARTER = 0.5523

BRACKET_MENU_SPECS: list[tuple[str, str]] = [
    ("Square Brackets", "square_pair"),
    ("Parentheses", "parentheses_pair"),
    ("Braces", "braces_pair"),
    ("Left Square Bracket", "square_left"),
    ("Left Parenthesis", "parenthesis_left"),
    ("Left Brace", "brace_left"),
    ("Double Dagger", "double_dagger"),
    ("Dagger", "dagger"),
]


def normalized_bracket_kind(
    value: object, *, default: str = DEFAULT_BRACKET_KIND
) -> str:
    if isinstance(value, str) and value in VALID_TS_BRACKET_KINDS:
        return value
    return default


__all__ = [
    "BRACKET_MENU_SPECS",
    "BRACKET_SYMBOLS",
    "DEFAULT_BRACKET_KIND",
    "bracket_path_commands",
    "bracket_rect_from_points",
    "bracket_stroke_width",
    "bracket_symbol_layout",
    "normalized_bracket_kind",
]


def _arc_commands(
    outer_x: float, inner_x: float, top: float, bottom: float
) -> list[tuple[str, tuple[float, ...]]]:
    """A circular arc from the top end over ``outer_x`` to the bottom end.

    An arc deeper than half its height would curl back, so a low box gets half
    an ellipse.
    """
    half = (bottom - top) / 2
    middle = top + half
    depth = inner_x - outer_x
    if abs(depth) >= half:
        end_dx, end_dy = depth * _QUARTER, 0.0
        middle_dy = half * _QUARTER
    else:
        # Half the angle the arc spans; its sine cannot leave the valid range.
        angle = 2 * math.atan2(abs(depth), half)
        reach = (
            half / math.sin(angle) * 4 / 3 * math.tan(angle / 4) if depth else half / 3
        )
        end_dx = math.copysign(reach * math.sin(angle), depth)
        end_dy = reach * math.cos(angle)
        middle_dy = reach
    return [
        (
            "C",
            (inner_x - end_dx, top + end_dy)
            + (outer_x, middle - middle_dy)
            + (outer_x, middle),
        ),
        (
            "C",
            (outer_x, middle + middle_dy)
            + (inner_x - end_dx, bottom - end_dy)
            + (inner_x, bottom),
        ),
    ]


def _brace_commands(
    outer_x: float, inner_x: float, top: float, bottom: float
) -> list[tuple[str, tuple[float, ...]]]:
    """Two arms on a straight spine that meet in a point at ``outer_x``."""
    middle = (top + bottom) / 2
    spine_x = (outer_x + inner_x) / 2
    turn = min(abs(inner_x - outer_x) * 0.8, (bottom - top) / 4)
    bend = turn * _QUARTER
    side = (inner_x - spine_x) * _QUARTER
    # The arms come in at a slant, so the point stays sharp.
    point_x, slant = outer_x + side, turn * 0.2
    return [
        ("C", (inner_x - side, top, spine_x, top + turn - bend, spine_x, top + turn)),
        ("L", (spine_x, middle - turn)),
        (
            "C",
            (spine_x, middle - turn + bend, point_x, middle - slant, outer_x, middle),
        ),
        (
            "C",
            (point_x, middle + slant, spine_x, middle + turn - bend)
            + (spine_x, middle + turn),
        ),
        ("L", (spine_x, bottom - turn)),
        (
            "C",
            (spine_x, bottom - turn + bend, inner_x - side, bottom, inner_x, bottom),
        ),
    ]


def bracket_path_commands(
    bounds: tuple[float, float, float, float], kind: str, bond_length: float
) -> list[tuple[str, tuple[float, ...]]]:
    """Original bracket strokes; Qt and SVG materialize these same commands."""
    x, top, width, height = bounds
    bottom = top + height
    hook = min(width * 0.18, bond_length * 0.55)
    hook = max(hook, bond_length * 0.28)
    commands: list[tuple[str, tuple[float, ...]]] = []
    if kind not in {
        "square_pair",
        "square_left",
        "parentheses_pair",
        "parenthesis_left",
        "braces_pair",
        "brace_left",
    }:
        return commands
    for left in (True, False) if kind.endswith("_pair") else (True,):
        outer_x = x if left else x + width
        inner_x = outer_x + hook if left else outer_x - hook
        if kind in {"square_pair", "square_left"}:
            commands.extend(
                [
                    ("M", (inner_x, top)),
                    ("L", (outer_x, top)),
                    ("L", (outer_x, bottom)),
                    ("L", (inner_x, bottom)),
                ]
            )
        elif kind in {"parentheses_pair", "parenthesis_left"}:
            commands.append(("M", (inner_x, top)))
            commands.extend(_arc_commands(outer_x, inner_x, top, bottom))
        else:
            commands.append(("M", (inner_x, top)))
            commands.extend(_brace_commands(outer_x, inner_x, top, bottom))
    return commands


def bracket_stroke_width(bond_line_width: float) -> float:
    return max(0.8, bond_line_width * 0.58)


def bracket_symbol_layout(
    bounds: tuple[float, float, float, float], bond_length: float
) -> tuple[int, float, float]:
    """Pixel size and baseline anchor of a dagger glyph centred in ``bounds``."""
    x, y, width, height = bounds
    size = min(height * 0.62, bond_length * 1.35)
    # A box 25 tall asks for exactly 15.5 px. Moving a bracket is arithmetic
    # on its edges, which can leave the height one float step short of 25;
    # rounding that noise away first keeps the glyph the size it was.
    pixels = max(10, round(round(size, 6)))
    return pixels, x + width / 2 - pixels * 0.2, y + height / 2 + pixels * 0.36


def bracket_rect_from_points(
    start: tuple[float, float], end: tuple[float, float], bond_length: float
) -> tuple[float, float, float, float]:
    width, height = end[0] - start[0], end[1] - start[1]
    x, y = start
    if width < 0:
        x += width
        width = -width
    if height < 0:
        y += height
        height = -height
    min_width, min_height = bond_length * 1.8, bond_length * 2.4
    if width < 4.0 and height < 4.0:
        return (
            start[0] - min_width / 2,
            start[1] - min_height / 2,
            min_width,
            min_height,
        )
    cx, cy = x + width / 2, y + height / 2
    width, height = max(width, min_width), max(height, min_height)
    return cx - width / 2, cy - height / 2, width, height
