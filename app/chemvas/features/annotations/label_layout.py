"""Pure typographic layout for atom labels.

This module is the single source of truth for how a raw atom-label string is
split into typographic runs (normal / subscript / superscript) and how those
runs are positioned. It is intentionally free of any Qt dependency so the rules
can be unit-tested without a running QApplication, and so that both on-screen
painting and (later) vector export can consume the exact same geometry.

Display-only: callers pass the raw label text that is already stored on the
model (e.g. ``"CH3"``, ``"CO2Me"``, ``"NH4+"``). Parsing never mutates that
stored text; it only decides how to draw it.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from chemvas.domain.isotopes import parse_isotope_label
from chemvas.features.graph import connected_atom_unit_vectors

from .label_groups import (
    attachment_anchor_token,
    attachment_at_end,
    facing_display_text,
    is_abbreviation,
    reversed_display_text,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from chemvas.domain.document import MoleculeModel

# A label like "NH", "OH", "NH2", "CH3": one element symbol followed by an
# optional run of hydrogens. These get directional layout so the element sits on
# the atom and the hydrogens point away from the bonds (H outside a ring).
_HYDRIDE_RE = re.compile(r"^([A-Z][a-z]?)(?:H(\d*))?$")


ATOM_LABEL_DOCUMENT_MARGIN = 4.0
ATOM_LABEL_HIT_PADDING_RATIO = 0.12


def atom_label_baseline_offset(em_size: float, descent: float) -> float:
    """Center the em above its descender using the actual painted face metrics.

    Native 96-case GDI/SaveAs measurements confirm this placement rule; no
    platform, family, size or document-specific correction is applied.
    """
    return (em_size - descent) / 2.0


def label_bounding_rect(
    base: tuple[float, float, float, float],
    hit_padding: float,
    hit_radius: float | None,
) -> tuple[float, float, float, float]:
    """The native layout rectangle united with its circular or padded hit box."""
    x, y, width, height = base
    if hit_radius is not None and hit_radius > 0:
        px, py = max(0.0, hit_radius - width / 2), max(0.0, hit_radius - height / 2)
    else:
        px = py = max(0.0, hit_padding)
    return x - px, y - py, width + 2 * px, height + 2 * py


def uses_compact_label_hit_shape(text: str) -> bool:
    text = text.strip()
    if len(text) == 1:
        return text.isalpha() and text.upper() == text
    if len(text) == 2:
        return (
            text[0].isalpha()
            and text[0].upper() == text[0]
            and text[1].isalpha()
            and text[1].lower() == text[1]
        )
    return False


def split_hydride_label(text: str) -> tuple[str, int] | None:
    """Split ``"NH2"`` -> ``("N", 2)``; return ``None`` if not element+hydrogens.

    A bare element (``"O"``, ``"Cl"``) yields hydrogen count 0. Multi-part
    labels (``"CO2Me"``) return ``None`` and keep their plain centred layout.
    """
    match = _HYDRIDE_RE.match(text or "")
    if match is None:
        return None
    element = match.group(1)
    digits = match.group(2)
    if digits is None:
        h_count = 0
    elif digits == "":
        h_count = 1
    else:
        h_count = int(digits)
    return element, h_count


def hydride_display_text(element: str, h_count: int, *, face_left: bool) -> str:
    """Order the element and its hydrogens so the element is nearest the bonds.

    ``face_left`` puts the hydrogens on the left (``"HN"``/``"H2N"``), used when
    the bonds approach from the right; otherwise they trail the element
    (``"NH"``/``"NH2"``).
    """
    if h_count <= 0:
        return element
    return (
        hydride_hydrogen_text(h_count) + element
        if face_left
        else element + hydride_hydrogen_text(h_count)
    )


def hydride_hydrogen_text(h_count: int) -> str:
    """The hydrogen part of a hydride label: ``"H"``, ``"H2"``, ..."""
    return "H" if h_count == 1 else f"H{h_count}"


# A subscript/superscript glyph is drawn at this fraction of the base font size.
SUB_SCALE = 0.72
_SUPERSCRIPT_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_SUPERSCRIPT_TRANSLATION = str.maketrans(_SUPERSCRIPT_DIGITS, "0123456789")
_ISOTOPE_PREFIX_RE = re.compile(rf"^([{_SUPERSCRIPT_DIGITS}]+)(?=[A-Z])")
_SUBSCRIPT_DIGITS = dict(zip("₀₁₂₃₄₅₆₇₈₉", "0123456789", strict=True))
# Vertical offsets, expressed as a fraction of the base em (ascent + descent).
SUB_DROP_RATIO = 0.20
SUPER_RISE_RATIO = 0.34
# Air between the two lines of a stacked hydride ("N" over "H"), as a
# fraction of the capital height. Lines are pitched from glyph ink, not from
# the font's ascent/descent box, so the hydrogen sits close under the element.
STACK_GAP_RATIO = 0.25


@dataclass(frozen=True)
class LabelRun:
    """A contiguous slice of the label with a single typographic role."""

    text: str
    role: str  # "normal" | "sub" | "super"


@dataclass(frozen=True)
class PlacedRun:
    """A run positioned relative to the content box top-left (pre-margin)."""

    text: str
    role: str
    point_size: float
    x: float  # left edge advance from content origin
    baseline: float  # baseline y measured down from content top


@dataclass(frozen=True)
class LabelLayout:
    runs: tuple[PlacedRun, ...]
    width: float
    height: float
    has_typography: bool


def parse_atom_label(text: str) -> list[LabelRun]:
    """Split a display label into normal, subscript and superscript runs.

    Exact isotope labels and explicit superscript mass prefixes use ordinary
    digit glyphs. Other leading ASCII digits and charge signs stay normal.
    """
    source = text or ""
    if not source:
        return []

    runs: list[LabelRun] = []
    prefix = _ISOTOPE_PREFIX_RE.match(source)
    if prefix is not None:
        mass = prefix.group(1).translate(_SUPERSCRIPT_TRANSLATION)
        runs.append(LabelRun(mass, "super"))
        source = source[prefix.end() :]
    elif source not in {"D", "T"}:
        isotope = parse_isotope_label(source)
        if isotope is not None:
            element, mass_number = isotope
            return [LabelRun(str(mass_number), "super"), LabelRun(element, "normal")]

    buf = ""
    buf_role = "normal"
    prev = ""

    def flush() -> None:
        nonlocal buf
        if buf:
            runs.append(LabelRun(buf, buf_role))
            buf = ""

    for ch in source:
        if ch in _SUBSCRIPT_DIGITS:
            ch = _SUBSCRIPT_DIGITS[ch]
            role = "sub"
        elif ch.isdigit() and prev and (prev.isalpha() or prev in (")", "]")):
            role = "sub"
        elif ch.isdigit() and prev.isdigit() and buf_role == "sub":
            role = "sub"
        else:
            role = "normal"
        if role != buf_role:
            flush()
            buf_role = role
        buf += ch
        prev = ch
    flush()

    return runs


def place_runs(
    runs: list[LabelRun],
    *,
    measure: Callable[[str, float], float],
    ascent: float,
    descent: float,
    base_point_size: float,
    sub_scale: float = SUB_SCALE,
    sub_drop_ratio: float = SUB_DROP_RATIO,
    super_rise_ratio: float = SUPER_RISE_RATIO,
) -> LabelLayout:
    """Position ``runs`` into a content box.

    ``measure(text, point_size)`` returns the advance width of ``text`` at the
    given point size; injecting it keeps this function Qt-free and testable.
    Coordinates are relative to the content box top-left (caller adds any margin).
    """
    if not runs:
        return LabelLayout(runs=(), width=0.0, height=0.0, has_typography=False)

    em = ascent + descent
    sub_drop = em * sub_drop_ratio
    super_rise = em * super_rise_ratio
    sub_ascent = ascent * sub_scale
    sub_descent = descent * sub_scale

    # First pass: advances and vertical extents relative to a baseline at y=0.
    widths: list[float] = []
    tops: list[float] = []
    bottoms: list[float] = []
    sizes: list[float] = []
    offsets: list[float] = []
    for run in runs:
        if run.role == "normal":
            size = base_point_size
            top, bottom, offset = -ascent, descent, 0.0
        elif run.role == "sub":
            size = base_point_size * sub_scale
            top, bottom, offset = (
                sub_drop - sub_ascent,
                sub_drop + sub_descent,
                sub_drop,
            )
        else:  # super
            size = base_point_size * sub_scale
            top = -super_rise - sub_ascent
            bottom = -super_rise + sub_descent
            offset = -super_rise
        sizes.append(size)
        offsets.append(offset)
        widths.append(measure(run.text, size))
        tops.append(top)
        bottoms.append(bottom)

    content_top = min(tops)
    content_bottom = max(bottoms)
    height = content_bottom - content_top
    baseline_from_top = -content_top

    placed: list[PlacedRun] = []
    x = 0.0
    for run, width, size, offset in zip(runs, widths, sizes, offsets, strict=False):
        placed.append(
            PlacedRun(
                text=run.text,
                role=run.role,
                point_size=size,
                x=x,
                baseline=baseline_from_top + offset,
            )
        )
        x += width

    has_typography = any(run.role != "normal" for run in runs)
    return LabelLayout(
        runs=tuple(placed),
        width=x,
        height=height,
        has_typography=has_typography,
    )


def place_hydride_stack(
    element: str,
    h_count: int,
    *,
    hydrogens_below: bool,
    measure: Callable[[str, float], float],
    ascent: float,
    descent: float,
    base_point_size: float,
    cap_height: float | None = None,
    gap_ratio: float = STACK_GAP_RATIO,
) -> tuple[LabelLayout, tuple[float, float, float, float]]:
    """Stack the hydrogens on their own line under (or over) the element.

    Used when the open side around an atom is vertical, matching ChemDraw's
    "N over H" rendering at a two-bond vertex. Each line is centred on the
    other. The lower line's capitals start ``gap_ratio`` capital heights below
    the upper line's lowest ink (its baseline, or a subscript's baseline), so
    the stack is as tight as the glyphs allow rather than one font box per
    line; ``cap_height`` defaults to ``ascent`` when the caller cannot measure
    it. Returns the combined layout plus the element glyph box
    ``(x, y, width, height)`` inside it, so callers can keep anchoring the atom
    and trimming bonds to the element exactly like the horizontal layouts do.
    """
    element_line = place_runs(
        parse_atom_label(element),
        measure=measure,
        ascent=ascent,
        descent=descent,
        base_point_size=base_point_size,
    )
    hydrogen_line = place_runs(
        parse_atom_label(hydride_hydrogen_text(h_count)),
        measure=measure,
        ascent=ascent,
        descent=descent,
        base_point_size=base_point_size,
    )

    width = max(element_line.width, hydrogen_line.width)
    element_x = (width - element_line.width) / 2.0
    hydrogen_x = (width - hydrogen_line.width) / 2.0
    # Qt reports a zero capital height for a few fonts; fall back to the
    # ascent rather than collapsing both lines onto one baseline.
    cap = ascent if cap_height is None or cap_height <= 0.0 else cap_height
    upper, lower = (
        (element_line, hydrogen_line)
        if hydrogens_below
        else (hydrogen_line, element_line)
    )
    pitch = cap + cap * gap_ratio + _ink_below_baseline(upper)
    upper_baseline = _line_baseline(upper)
    lower_y = upper_baseline + pitch - _line_baseline(lower)
    element_y = 0.0 if hydrogens_below else lower_y
    hydrogen_y = lower_y if hydrogens_below else 0.0

    runs: list[PlacedRun] = []
    for line, line_x, line_y in (
        (element_line, element_x, element_y),
        (hydrogen_line, hydrogen_x, hydrogen_y),
    ):
        for run in line.runs:
            runs.append(
                PlacedRun(
                    text=run.text,
                    role=run.role,
                    point_size=run.point_size,
                    x=run.x + line_x,
                    baseline=run.baseline + line_y,
                )
            )
    layout = LabelLayout(
        runs=tuple(runs),
        width=width,
        height=max(element_y + element_line.height, hydrogen_y + hydrogen_line.height),
        # Even a subscript-free stack ("N" over "H") needs custom run painting.
        has_typography=True,
    )
    element_box = (element_x, element_y, element_line.width, element_line.height)
    return layout, element_box


def _line_baseline(line: LabelLayout) -> float:
    """The baseline shared by a line's normal runs, measured from its top."""
    return next(run.baseline for run in line.runs if run.role == "normal")


def _ink_below_baseline(line: LabelLayout) -> float:
    """How far a line's ink reaches below its baseline.

    Capitals and hydrogens sit on the baseline; a subscript digit sits on its
    own dropped baseline, so only that drop counts.
    """
    baseline = _line_baseline(line)
    return max(
        (run.baseline - baseline for run in line.runs if run.role == "sub"),
        default=0.0,
    )


# Sideways part of a unit bond vector below which a bond reads as upright
# (about 3 degrees).
_UPRIGHT_BOND_LEAN = 0.05


def _open_direction(vectors: list[tuple[float, float]]) -> tuple[float, float]:
    """Direction toward the open side of an atom, for hydride label placement.

    Opposite the vector sum of the bonds (the same negative-sum rule the bond
    sprout uses at a two-bond vertex). When the bonds cancel out (a straight
    C-NH-C), fall back to the perpendicular of the first bond, flipped so its
    dominant component is positive -- a flat chain stacks its H underneath
    regardless of bond insertion order, like ChemDraw.
    """
    sum_x = sum(dx for dx, _ in vectors)
    sum_y = sum(dy for _, dy in vectors)
    if math.hypot(sum_x, sum_y) > 1e-6:
        return -sum_x, -sum_y
    if vectors:
        perp_x, perp_y = vectors[0][1], -vectors[0][0]
        if (perp_y if abs(perp_y) >= abs(perp_x) else perp_x) < 0.0:
            perp_x, perp_y = -perp_x, -perp_y
        return perp_x, perp_y
    return 1.0, 0.0


def atom_label_presentation(
    model: MoleculeModel, atom_id: int, text: str
) -> tuple[str, str | None, bool, bool | None]:
    # Element+hydrogen labels ("NH", "OH", "NH2", "CH3") anchor on the element
    # with the hydrogens pointing away from the bonds; other multi-part
    # labels ("CF3", "Ph3P") anchor on the token facing the bonds. Returns
    # (display_text, anchor_element, anchor_at_end, hydrogens_below);
    # hydrogens_below is None for the horizontal layouts and picks the
    # stacked line side otherwise.
    # Mass numbers always precede the element, independent of bond direction,
    # explicit display, or the number of incident bonds.
    if text not in {"D", "T"}:
        isotope = parse_isotope_label(text)
        if isotope is not None:
            element, _ = isotope
            return text, element, True, None
    split = split_hydride_label(text)
    if split is None:
        return _token_anchor_layout(model, atom_id, text)
    element, h_count = split
    if h_count <= 0:
        return _token_anchor_layout(model, atom_id, text)
    atom = model.atoms.get(atom_id)
    if atom is not None and atom.explicit_label:
        return text, None, False, None
    # Put the hydrogens on the open side of the atom, quantised to the
    # dominant axis. A vertical open side (both bonds of a vertex rising,
    # or a flat C-NH-C chain) stacks the H on its own line under/over the
    # element, ChemDraw-style, instead of forcing a horizontal layout. At the
    # end of a single bond both sides are free, so the label stays on one line.
    vectors = connected_atom_unit_vectors(model, atom_id)
    open_x, open_y = _open_direction(vectors)
    if len(vectors) > 1 and abs(open_y) > abs(open_x):
        hydrogens_below = open_y > 0.0
        v_direction = 1.0 if hydrogens_below else -1.0
        # Mirror of the horizontal guard below: keep full-box clearance when
        # a bond runs almost straight along the hydrogen direction.
        if any(dy * v_direction > 0.95 for _, dy in vectors):
            return text, None, False, None
        return text, element, False, hydrogens_below
    # An upright bond leaves both sides open; the element then comes first even
    # if the stored coordinates lean a little to one side.
    upright = len(vectors) == 1 and abs(open_x) < _UPRIGHT_BOND_LEAN
    face_left = open_x < 0.0 and not upright
    # Only when a bond runs almost straight along that horizontal direction
    # (within ~18 degrees) would the hydrogens sit on top of it; keep the
    # label centred with full-box clearance there. Ordinary diagonal
    # ring/chain neighbours -- a regular hexagon N-H has bonds near
    # (+-0.866, 0.5) -- stay anchored.
    h_direction = -1.0 if face_left else 1.0
    if any(dx * h_direction > 0.95 for dx, _ in vectors):
        return text, None, False, None
    display = hydride_display_text(element, h_count, face_left=face_left)
    return display, element, face_left, None


def _token_anchor_layout(
    model: MoleculeModel, atom_id: int, text: str
) -> tuple[str, str | None, bool, bool | None]:
    # Multi-part labels ("CF3", "Ph3P", "OMe") anchor on their attachment
    # group, so that glyph sits on the atom and bonds trim to it instead of
    # clearing the whole label box. When the attachment group is typed on
    # the side away from the bonds ("CF3" or "OTs" approached from the
    # right), the display text reverses group-wise ("F3C", "TsO"),
    # ChemDraw-style, without touching the stored label. When the
    # attachment end is unknowable, the token facing the bonds anchors
    # as typed. Known reversible labels retain their attachment anchor
    # even on a vertical open side; an exactly vertical bond preserves the
    # typed order. Unknown or unreversible vertical labels, and a bond
    # running along the label body, keep the centred full-clearance layout.
    vectors = connected_atom_unit_vectors(model, atom_id)
    if not vectors:
        # With no attachment direction there is no chemical reason to
        # reverse the user's text or select one end as the bond anchor.
        return text, None, False, None
    open_x, open_y = _open_direction(vectors)
    # Compact aliases and two-letter element labels keep their spelling.
    # Align the facing terminal glyph rather than the whole word, using
    # the same layout for the canvas and exported document scene.
    compact = is_abbreviation(text) or (
        len(text) == 2 and text[0].isupper() and text[1].islower()
    )
    # The native Ar label uses its leading glyph for vertical attachments and
    # freezes that leading anchor when multiply attached. This is presentation
    # only: Ar's chemical meaning still requires an explicit export binding.
    if text == "Ar" and (len(vectors) > 1 or abs(open_x) < 1e-6):
        return text, "A", False, None
    if compact and abs(open_x) >= 1e-6:
        at_end = open_x < 0.0
        body_direction = -1.0 if at_end else 1.0
        if not any(dx * body_direction > 0.95 for dx, _ in vectors):
            return text, text[-1] if at_end else text[0], at_end, None
    bonded_at_end = attachment_at_end(text)
    if abs(open_y) > abs(open_x) and (
        bonded_at_end is None or reversed_display_text(text) is None
    ):
        return text, None, False, None
    anchor_at_end = (
        bonded_at_end
        if bonded_at_end is not None and abs(open_x) < 1e-6
        else open_x < 0.0
    )
    display = facing_display_text(text, at_end=anchor_at_end)
    token = attachment_anchor_token(
        display, at_end=anchor_at_end, counted=bonded_at_end is not None
    )
    if token is None:
        return display, None, False, None
    # Same guard as the horizontal hydride layout: a bond running almost
    # straight along the label body would sit under the text.
    body_direction = -1.0 if anchor_at_end else 1.0
    if any(dx * body_direction > 0.95 for dx, _ in vectors):
        return text, None, False, None
    return display, token, anchor_at_end, None


# The text a document stores for a plain charge mark.
CHARGE_MARK_TEXT = {"plus": "+", "minus": "-"}


def charge_mark_glyph(text: str) -> str:
    """The sign to paint: a minus as wide as the plus instead of a hyphen."""
    return "\u2212" if text == CHARGE_MARK_TEXT["minus"] else text


def mark_dimensions(
    kind: str, line_width: float, font_height: float
) -> tuple[float, float, float]:
    """Native radical radius or circled-charge radius, stroke and symbol extent."""
    if kind == "radical":
        return max(1.2, line_width * 0.7), 0.0, 0.0
    radius = max(4.0, font_height * 0.26)
    return radius, max(0.9, line_width * 0.65), radius * 0.48


__all__ = [
    "CHARGE_MARK_TEXT",
    "STACK_GAP_RATIO",
    "SUB_DROP_RATIO",
    "SUB_SCALE",
    "SUPER_RISE_RATIO",
    "LabelLayout",
    "LabelRun",
    "PlacedRun",
    "atom_label_baseline_offset",
    "atom_label_presentation",
    "charge_mark_glyph",
    "hydride_display_text",
    "hydride_hydrogen_text",
    "mark_dimensions",
    "parse_atom_label",
    "place_hydride_stack",
    "place_runs",
    "split_hydride_label",
]
