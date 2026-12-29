"""Visible ink bands for Qt-free reaction assembly packing."""

from __future__ import annotations

import math
from dataclasses import dataclass
from heapq import heappop, heappush
from itertools import pairwise
from typing import TYPE_CHECKING

from chemvas.features.reaction_assembly.geometry import (
    _numbers,
    fragment_atom_bounds,
    parse_point,
    unattached_text_size,
)

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET
    from collections.abc import Sequence

Rect = tuple[float, float, float, float]
READABLE_CLEARANCE_PT = 4.0


@dataclass(frozen=True, slots=True)
class ContourBand:
    y_bottom: float
    y_top: float
    left: float
    right: float

    def shifted(self, *, dx: float = 0.0, dy: float = 0.0) -> ContourBand:
        return ContourBand(
            self.y_bottom + dy,
            self.y_top + dy,
            self.left + dx,
            self.right + dx,
        )


def _parse_bbox(value: str) -> Rect:
    left, top, right, bottom = _numbers(value, count=4)
    return left, top, right, bottom


def _append_rect(bands: list[ContourBand], rect: Rect) -> None:
    left, top, right, bottom = rect
    if right > left and bottom > top:
        bands.append(ContourBand(top, bottom, left, right))


def _union_bands(bands: list[ContourBand]) -> list[ContourBand]:
    """Sweep vertical boundaries, retaining the outermost active edges."""
    starts: dict[float, list[int]] = {}
    for index, band in enumerate(bands):
        starts.setdefault(band.y_bottom, []).append(index)
    events = sorted(starts.keys() | {band.y_top for band in bands})
    left_edges: list[tuple[float, int]] = []
    right_edges: list[tuple[float, int]] = []
    merged: list[ContourBand] = []
    for y0, y1 in pairwise(events):
        for index in starts.get(y0, ()):
            band = bands[index]
            heappush(left_edges, (band.left, index))
            heappush(right_edges, (-band.right, index))
        # An expired edge only matters once it reaches the front of its heap.
        for edges in (left_edges, right_edges):
            while edges and bands[edges[0][1]].y_top <= y0:
                heappop(edges)
        if left_edges:
            left, right = left_edges[0][0], -right_edges[0][0]
            if left < right:
                merged.append(ContourBand(y0, y1, left, right))
    return merged


def _stroke_bounds(
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    half_width: float,
) -> Rect:
    x0, y0 = start
    x1, y1 = end
    left = min(x0, x1) - half_width
    right = max(x0, x1) + half_width
    top = min(y0, y1) - half_width
    bottom = max(y0, y1) + half_width
    return left, top, right, bottom


def fragment_contour_bands(
    fragment: ET.Element, *, half_bond_width: float
) -> list[ContourBand]:
    """Bands from direct atoms, visible labels and bond strokes only."""
    bands: list[ContourBand] = []
    positions: dict[str, tuple[float, float]] = {}
    contracted: list[ET.Element] = []
    for atom in fragment.iterfind("n"):
        if not (identity := atom.get("id")):
            continue
        text = atom.find("t")
        box = text.get("BoundingBox") if text is not None else None
        if box and atom.get("NodeType") in {"Nickname", "Fragment"}:
            # Only the label contributes ink. Validate bond anchors after labels.
            contracted.append(atom)
        else:
            x, y = parse_point(atom.attrib["p"])
            positions[identity] = (x, y)
            _append_rect(bands, (x - 1, y - 1, x + 1, y + 1))
        if box:
            _append_rect(bands, _parse_bbox(box))

    for atom in contracted:
        positions[atom.attrib["id"]] = parse_point(atom.attrib["p"])
    for bond in fragment.iterfind("b"):
        start_id = bond.get("B")
        end_id = bond.get("E")
        if start_id not in positions or end_id not in positions:
            continue
        stroke = _stroke_bounds(
            positions[start_id], positions[end_id], half_width=half_bond_width
        )
        _append_rect(bands, stroke)
    return _union_bands(bands)


def fragment_contour_bands_in_placement_coords(
    fragment: ET.Element, *, half_bond_width: float
) -> list[ContourBand]:
    left, top, _, _ = fragment_atom_bounds(fragment)
    return [
        band.shifted(dx=-left, dy=-top)
        for band in fragment_contour_bands(fragment, half_bond_width=half_bond_width)
    ]


def text_contour_bands_in_placement_coords(text: ET.Element) -> list[ContourBand]:
    size = unattached_text_size(text)
    return [ContourBand(0.0, size.height, 0.0, size.width)]


def arrow_contour_bands_in_placement_coords(*, width: float) -> list[ContourBand]:
    return [ContourBand(-2.0, 2.0, 0.0, width)]


def painted_horizontal_extent(bands: Sequence[ContourBand]) -> tuple[float, float]:
    if not bands:
        return 0.0, 0.0
    return min(band.left for band in bands), max(band.right for band in bands)


def line_width_half(root: ET.Element) -> float:
    try:
        width = float(root.get("LineWidth", "1"))
    except ValueError as exc:
        raise ValueError("invalid LineWidth") from exc
    if not math.isfinite(width) or width <= 0:
        raise ValueError("invalid LineWidth")
    return width * 0.5
