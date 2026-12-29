"""Bounded display projections for retained native CDXML vector objects.

The PNG is an editor projection only. CDXML save transforms the original vector
object; it never substitutes this raster for native curves, arrows or graphics.
"""

from __future__ import annotations

import io
import math
from itertools import chain, pairwise
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET

    from chemvas.features.cdxml_preservation import PreservingImporter
from PIL import Image, ImageDraw

from chemvas.domain.document.cdxml_charge_edits import SYMBOL_CHARGES
from chemvas.domain.document.images import MAX_IMAGE_BYTES, image_state_from_bytes
from chemvas.domain.points import point_bounds
from chemvas.features.cdxml_artwork_geometry import (
    DegenerateArrowError,
    arrow_head,
    arrow_paths,
    bold_graphic,
    ellipse_axes,
)
from chemvas.features.cdxml_bond_metrics import bond_line_separation


def _native_incomplete_ring_curve(reader: Any, e: ET.Element) -> bool:
    """ChemDraw retains these incomplete closed ring paths without painting them."""
    if (
        e.get("CurveType") != "129"
        or e.get("Closed") != "yes"
        or e.get("FillType") != "Solid"
        or set(e.attrib)
        - {
            "id",
            "Z",
            "color",
            "FillType",
            "CurveType",
            "ArrowheadType",
            "Closed",
            "CurvePoints",
        }
        or len(e)
    ):
        return False
    words = e.get("CurvePoints", "").split()
    if len(words) != 40:
        return False
    coords = [reader.number(value, e) for value in words]
    points = list(zip(coords[::2], coords[1::2], strict=True))
    return points[:2] == points[-2:] and all(
        points[i] == points[i + 1] == points[i + 2] for i in range(0, 18, 3)
    )


def graphic_image(reader: Any, e: ET.Element) -> dict[str, object] | None:
    if e.tag == "curve" and (
        not e.get("CurvePoints", "").strip() or _native_incomplete_ring_curve(reader, e)
    ):
        # Native files can retain empty drawing records; keep their XML without ink.
        return None
    return _GraphicProjection(reader, e).render()


def native_dash_length(reader: Any, e: ET.Element) -> float:
    """HashSpacing supplies native dash and gap lengths in CDXML points."""
    spacing = reader.number(reader.inherited(e, "HashSpacing", "2.5"), e)
    if not 0 < spacing <= 1000:
        reader.unsupported(e, "hash spacing")
    return float(spacing)


def native_image_z(
    reader: Any,
    e: ET.Element,
    *,
    bounds: tuple[float, float, float, float] | None = None,
) -> float:
    """Choose an existing paint band, without changing retained native ranks.

    Raster projections supply their actual native-coordinate extent: an oval's
    BoundingBox, for example, can describe its axis and center, not its extent.
    Only overlapping chemistry can decide whether that projection is behind
    bonds. Editable arrows keep their established classification (no bounds).
    This is not a general cross-layer ordering solver; mixed foreground and
    background overlaps still use the conservative foreground band and the
    document writer's existing representability checks.
    """
    if e.tag == "ColoredMolecularArea":
        return -3.0
    if bounds is None:
        if not reader.nodes and not reader.native_bonds:
            return 1.0
        return (
            -3.0
            if reader.number(e.get("Z", "0"), e) < reader.minimum_chemistry_z
            else 1.0
        )
    chemical = reader.chemistry_geometry.overlapping(bounds)
    if chemical and reader.number(e.get("Z", "0"), e) < min(
        reader.number(node.get("Z", "0"), node) for node in chemical
    ):
        return -3.0
    return 1.0


def _segment_in_box(
    a: tuple[float, float],
    b: tuple[float, float],
    bounds: tuple[float, float, float, float],
    padding: float = 0.0,
) -> bool:
    """Clip a segment against a stroke-expanded box, including boundary contact."""
    start, end = 0.0, 1.0
    for axis in (0, 1):
        origin = a[axis]
        delta = b[axis] - origin
        low, high = bounds[axis] - padding, bounds[axis + 2] + padding
        if delta == 0:
            if not low <= origin <= high:
                return False
            continue
        near, far = (low - origin) / delta, (high - origin) / delta
        if near > far:
            near, far = far, near
        start, end = max(start, near), min(end, far)
        if start > end:
            return False
    return True


_Point = tuple[float, float]
_Box = tuple[float, float, float, float]


class ChemistryGeometry:
    """Native coordinates and stroke widths shared by artwork on one page."""

    def __init__(self, reader: PreservingImporter) -> None:
        self.nodes: list[tuple[ET.Element, float, float, _Box | None]] = []
        self.bonds: list[tuple[ET.Element, _Point, _Point, float | None]] = []
        positions = {}
        for node in reader.nodes:
            x, y = (reader.number(v, node) for v in node.get("p", "").split())
            positions[node.get("id")] = (x, y)
            text = node.find("t")
            if text is None and node.get("Element", "6") == "6":
                continue
            label = None
            if text is not None:
                box = text.get("BoundingBox", "").split()
                if len(box) == 4:
                    x1, y1, x2, y2 = (reader.number(v, text) for v in box)
                    label = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
            self.nodes.append((node, x, y, label))
        for bond in reader.native_bonds:
            a, b = positions[bond.get("B")], positions[bond.get("E")]
            try:
                padding = _bond_padding(reader, bond, a, b)
            except ValueError:
                # Invalid stroke metrics are rejected on scene creation.
                # Unknown bounds cannot prove separation.
                padding = None
            self.bonds.append((bond, a, b, padding))

    def overlapping(self, bounds: _Box) -> list[ET.Element]:
        """Keep boundary contact and label boxes, excluding invisible carbon targets."""
        left, top, right, bottom = bounds
        result = []
        for node, x, y, label in self.nodes:
            if left <= x <= right and top <= y <= bottom:
                result.append(node)
            elif label is not None and (
                label[2] >= left
                and label[0] <= right
                and label[3] >= top
                and label[1] <= bottom
            ):
                result.append(node)
        # A diagonal's bounding box alone does not establish overlap.
        for bond, a, b, padding in self.bonds:
            if padding is None or _segment_in_box(a, b, bounds, padding):
                result.append(bond)
        return result


def _bond_padding(
    reader: PreservingImporter, bond: ET.Element, a: _Point, b: _Point
) -> float:
    def number(name: str, default: str) -> float:
        return reader.number(reader.inherited(bond, name, default), bond)

    padding = number("LineWidth", "0.6") / 2
    display = bond.get("Display", "Solid")
    if display == "Bold":
        padding = max(padding, number("BoldWidth", "2") / 2)
    elif display in {"Wavy", "Hash"}:
        # The native uncertain-bond painter caps its transverse
        # displacement at 1.4 scene units, in addition to the stroke.
        padding += 1.4
    elif display not in {"Solid", "Dash"}:
        # Wedges and wedged hashes include the transverse width AND
        # the outline/hash pen, not just the larger of the two.
        padding += number("BoldWidth", "2") / 2
    if bond.get("Order", "1") != "1":
        padding += bond_line_separation(
            bond,
            reader.parents,
            math.dist(a, b),
        )
    return padding


def embedded_image(reader: Any, e: ET.Element) -> dict[str, object]:
    """Display a bounded PNG preview while retaining every native representation."""
    encoded = e.get("PNG", "")
    if not encoded or len(encoded) > 2 * MAX_IMAGE_BYTES:
        reader.unsupported(e, "missing or oversized embedded PNG preview")
    try:
        data = bytes.fromhex(encoded)
    except ValueError as exc:
        raise ValueError("Invalid embedded CDXML PNG encoding.") from exc
    bounds = e.get("BoundingBox", "").split()
    if len(bounds) != 4:
        reader.unsupported(e, "embedded image bounds")
    left, top, right, bottom = [reader.number(v, e) for v in bounds]
    return image_state_from_bytes(
        data,
        x=left - reader.offset[0],
        y=top - reader.offset[1],
        width=right - left,
        height=bottom - top,
        z=native_image_z(reader, e, bounds=(left, top, right, bottom)),
    )


def _curve_flags(reader: Any, e: ET.Element) -> int:
    """CurveType is a decimal bit field, unlike the named graphic types."""
    try:
        flags = int(e.get("CurveType", "0"))
    except ValueError:
        reader.unsupported(e, "invalid numeric CurveType")
    if flags < 0 or flags & ~0xFF:
        # Shaded/doubled curves need a different projection; never silently
        # draw these (or unknown flags) as ordinary solid outlines.
        reader.unsupported(e, "unsupported curve flags")
    return flags


def native_stroke_width(reader: Any, e: ET.Element, line_width: float) -> float:
    """Return the stroke width ChemDraw draws for a native graphic or arrow."""
    flags = _curve_flags(reader, e) if e.tag == "curve" else 0
    if not bold_graphic(e, curve_flags=flags):
        return line_width
    width = float(reader.number(reader.inherited(e, "BoldWidth", "2"), e))
    if not 0 < width <= 100:
        reader.unsupported(e, "bold width")
    return width


class _GraphicProjection:
    def __init__(self, reader: PreservingImporter, e: ET.Element) -> None:
        self.reader = reader
        self.e = e
        self.color = self.reader.color(self.e)
        self.width = self.reader.number(
            self.reader.inherited(self.e, "LineWidth", "0.6"), self.e
        )
        fill_only = self.e.tag == "curve" or (
            self.e.tag == "graphic"
            and self.e.get("GraphicType") == "Rectangle"
            and self.e.get("RectangleType") == "RoundEdge Filled"
            and self.e.get("LineType", "Solid") == "Solid"
        )
        if not 0 <= self.width <= 100 or (self.width == 0 and not fill_only):
            self.reader.unsupported(self.e, "line width")
        # ChemDraw strokes Bold lines, rectangles and ovals at BoldWidth, while
        # arrowheads, lips and corners stay proportional to LineWidth.
        self.stroke = native_stroke_width(reader, e, self.width)
        self.paths: list[tuple[list[tuple[float, float]], bool, str | None]] = []
        self.tag = self.e.tag
        self.kind = self.e.get("GraphicType", "")

    def points(self, value: str) -> list[tuple[float, float]]:
        coords = [self.reader.number(v, self.e) for v in value.split()]
        if len(coords) % 2:
            self.reader.unsupported(self.e, "point array")
        return list(zip(coords[::2], coords[1::2], strict=True))

    def point3(self, name: str) -> tuple[float, float]:
        values = [self.reader.number(v, self.e) for v in self.e.get(name, "").split()]
        if len(values) != 3 or values[2] != 0:
            self.reader.unsupported(self.e, "3D graphic")
        return (values[0], values[1])

    def ellipse(
        self,
        center: tuple[float, float],
        major: tuple[float, float],
        minor: tuple[float, float],
        filled: bool = False,
    ) -> None:
        cx, cy = center
        ux, uy = (major[0] - cx, major[1] - cy)
        vx, vy = (minor[0] - cx, minor[1] - cy)
        ps = [
            (
                cx + ux * math.cos(t) + vx * math.sin(t),
                cy + uy * math.cos(t) + vy * math.sin(t),
            )
            for t in [2 * math.pi * i / 96 for i in range(97)]
        ]
        self.paths.append((ps, True, self.color if filled else None))

    def metric(self, name: str, default: str) -> float:
        return float(self.reader.number(self.e.get(name, default), self.e))

    def head(
        self, tip: tuple[float, float], prev: tuple[float, float], kind: str = "Full"
    ) -> None:
        for points, solid in arrow_head(
            self.e, self.width, self.metric, tip, prev, kind
        ):
            self.paths.append((points, solid, self.color if solid else None))

    def curve(self) -> None:
        ps = self.points(self.e.get("CurvePoints", ""))
        if len(ps) < 6 or len(ps) % 3:
            self.reader.unsupported(self.e, "Bezier control points")
        curve = [ps[1]]
        for i in range(1, len(ps) - 3, 3):
            a, b, c, d = ps[i : i + 4]
            for step in range(1, 33):
                t = step / 32
                q = 1 - t
                curve.append(
                    (
                        q**3 * a[0]
                        + 3 * q * q * t * b[0]
                        + 3 * q * t * t * c[0]
                        + t**3 * d[0],
                        q**3 * a[1]
                        + 3 * q * q * t * b[1]
                        + 3 * q * t * t * c[1]
                        + t**3 * d[1],
                    )
                )
        flags = _curve_flags(self.reader, self.e)
        closed = self.e.get("Closed", "yes" if flags & 1 else "no") == "yes"
        fill = self.e.get("FillType", "Solid" if flags & 128 else "None")
        if fill not in {"None", "Solid"}:
            self.reader.unsupported(self.e, "unsupported curve fill")
        head_kind = self.e.get(
            "ArrowheadHead",
            "Full" if flags & 8 else "HalfLeft" if flags & 32 else "None",
        )
        tail_kind = self.e.get(
            "ArrowheadTail",
            "Full" if flags & 16 else "HalfLeft" if flags & 64 else "None",
        )
        # ChemDraw gives arrowheads priority over closure/fill. Dashed curves
        # cannot be filled either. Modern explicit properties override the
        # corresponding legacy bits when both are present.
        if head_kind != "None" or tail_kind != "None":
            closed, fill = False, "None"
        if flags & 2 or "Dashed" in self.e.get("LineType", ""):
            fill = "None"
        # ChemDraw saves filled polygons with no outline as LineWidth=0.
        # A zero-width curve still needs a fill after arrow/dash precedence.
        if self.width == 0 and fill != "Solid":
            self.reader.unsupported(self.e, "line width")
        self.paths.append((curve, closed, self.color if fill == "Solid" else None))
        if head_kind != "None":
            self.head(curve[-1], curve[-2], head_kind)
        if tail_kind != "None":
            self.head(curve[0], curve[1], tail_kind)

    def arrow(self) -> None:
        try:
            for points, solid in arrow_paths(
                self.e, self.width, self.metric, self.point3
            ):
                self.paths.append((points, solid, self.color if solid else None))
        except DegenerateArrowError as exc:
            self.reader.unsupported(self.e, str(exc))

    def area(self) -> None:
        ids = set(self.e.get("BasisObjects", "").split())
        atom_ids: set[str | None] = set(ids)
        for bond in self.reader.native_bonds:
            if bond.get("id") in ids:
                atom_ids.update((bond.get("B"), bond.get("E")))
        ps = []
        for identity in atom_ids:
            index = self.reader.node_ids.get(identity)
            if index is not None:
                node = self.reader.nodes[index]
                coordinates = node.get("p", "").split()
                ps.append((float(coordinates[0]), float(coordinates[1])))
        if ps:
            cx, cy = (
                sum(p[0] for p in ps) / len(ps),
                sum(p[1] for p in ps) / len(ps),
            )
            ps.sort(key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
        if len(ps) < 3:
            self.reader.unsupported(self.e, "colored molecular area")
        self.color = self.reader.color(self.e, "bgcolor", "2")
        self.paths.append((ps, True, self.color))

    def graphic(self) -> None:
        ps = self.points(self.e.get("BoundingBox", ""))
        if len(ps) != 2:
            self.reader.unsupported(self.e, "graphic bounds")
        a, b = ps
        if self.kind == "Line":
            self.paths.append(([a, b], False, None))
            arrow = self.e.get("ArrowType", "NoHead")
            if arrow == "FullHead":
                self.head(a, b)
            elif arrow != "NoHead":
                self.reader.unsupported(self.e, "legacy arrow style")
        elif self.kind == "Rectangle":
            rectangle = [a, (a[0], b[1]), b, (b[0], a[1])]
            if "RoundEdge" in self.e.get("RectangleType", ""):
                left, right = sorted((a[0], b[0]))
                top, bottom = sorted((a[1], b[1]))
                # ChemDraw reopens zero-width rounded fills using the document
                # line width for corner geometry. Zero still suppresses the
                # outline; it does not make the retained native corners square.
                corner_width = self.width or self.reader.number(
                    self.reader.root.get("LineWidth", "0.6"), self.e
                )
                radius = min(
                    (right - left) / 2,
                    (bottom - top) / 2,
                    self.reader.number(self.e.get("CornerRadius", "600"), self.e)
                    * corner_width
                    / 100,
                )
                rectangle = []
                for cx, cy, start in (
                    (right - radius, top + radius, -90),
                    (right - radius, bottom - radius, 0),
                    (left + radius, bottom - radius, 90),
                    (left + radius, top + radius, 180),
                ):
                    rectangle.extend(
                        (
                            cx + radius * math.cos(math.radians(start + i * 90 / 16)),
                            cy + radius * math.sin(math.radians(start + i * 90 / 16)),
                        )
                        for i in range(17)
                    )
            self.paths.append(
                (
                    rectangle,
                    True,
                    self.color if "Filled" in self.e.get("RectangleType", "") else None,
                )
            )
        elif self.kind in {"Oval", "Orbital"}:
            center, major, minor = ellipse_axes(self.e, self.point3, (a, b))
            if self.kind == "Orbital" and self.e.get("OrbitalType") not in {
                "s",
                "sFilled",
                "sShaded",
                "oval",
                "ovalFilled",
                "lobeShaded",
            }:
                self.reader.unsupported(self.e, "orbital shape")
            if self.kind == "Orbital" and self.e.get("OrbitalType") == "lobeShaded":
                # BoundingBox gives the rounded end and the pointed origin.
                dx, dy = a[0] - b[0], a[1] - b[1]
                points = []
                for i in range(65):
                    angle = i * math.pi / 32
                    u = (1 - math.cos(angle)) / 2
                    v = 0.3 * math.sin(angle) * u
                    points.append((b[0] + dx * u - dy * v, b[1] + dy * u + dx * v))
                self.paths.append((points, True, "#aaaaaa"))
                return
            self.ellipse(
                center,
                major,
                minor,
                "Filled" in self.e.get("OvalType", "")
                or "Filled" in self.e.get("OrbitalType", ""),
            )
        elif self.kind == "Bracket":
            dx, dy = (b[0] - a[0], b[1] - a[1])
            length = math.hypot(dx, dy)
            if not length:
                self.reader.unsupported(self.e, "zero bracket")
            lip = max(3, self.width * 5)
            ux, uy = (-dy / length * lip, dx / length * lip)
            self.paths.append(
                ([(a[0] + ux, a[1] + uy), a, b, (b[0] + ux, b[1] + uy)], False, None)
            )
        elif self.kind == "Symbol":
            symbol = self.e.get("SymbolType", "")
            center = a
            radius = max(math.dist(a, b) * 0.4, 1.5)
            if symbol in SYMBOL_CHARGES:
                cx, cy = center
                self.paths.append(([(cx - radius, cy), (cx + radius, cy)], False, None))
                if SYMBOL_CHARGES[symbol] > 0:
                    self.paths.append(
                        ([(cx, cy - radius), (cx, cy + radius)], False, None)
                    )
                if symbol.startswith("Circle"):
                    self.ellipse(
                        center,
                        (center[0] + radius * 1.5, center[1]),
                        (center[0], center[1] + radius * 1.5),
                    )
            elif symbol in {"Electron", "LonePair", "Radical"}:
                offsets = [-radius / 2, radius / 2] if symbol == "LonePair" else [0]
                for dx in offsets:
                    self.ellipse(
                        (center[0] + dx, center[1]),
                        (center[0] + dx + 0.7, center[1]),
                        (center[0] + dx, center[1] + 0.7),
                        True,
                    )
            else:
                self.reader.unsupported(self.e, "symbol " + symbol)
        else:
            self.reader.unsupported(self.e, "native graphic " + self.kind)

    def render(self) -> dict[str, object]:
        if self.tag == "curve":
            self.curve()
        elif self.tag == "arrow":
            self.arrow()
        elif self.tag == "ColoredMolecularArea":
            self.area()
        elif self.tag == "graphic":
            self.graphic()
        else:
            self.reader.unsupported(self.e, "native display object")
        bounds = point_bounds(chain.from_iterable(ps for ps, _, _ in self.paths))
        if bounds is None:
            self.reader.unsupported(self.e, "empty native graphic")
        left, top, right, bottom = bounds
        padding = max(self.stroke, 1.5)
        left -= padding
        top -= padding
        right += padding
        bottom += padding
        w, h = (right - left, bottom - top)
        # Raster strokes are whole pixels. Pick the scale so the main stroke is
        # an exact pixel count near eight per point; a fixed 4 px/pt rounded a
        # 0.6 pt stroke down to 0.5 pt. Large graphics keep the 4 px/pt budget.
        scale = max(1, round(self.stroke * 8)) / self.stroke if self.stroke else 8.0

        # Subtracting fractional page coordinates can put the same local
        # edge just below or above an integer pixel after translation. Pillow
        # truncates path coordinates while the raster dimensions round up.
        def pixels_at(value: float, factor: float) -> float:
            return round(value * factor, 8)

        for candidate in (scale, 4.0):
            pixels = (
                max(1, math.ceil(pixels_at(w, candidate))),
                max(1, math.ceil(pixels_at(h, candidate))),
            )
            if pixels[0] * pixels[1] <= 8000000:
                scale = candidate
                break
        else:
            self.reader.unsupported(self.e, "oversized graphic")
        raster = Image.new("RGBA", pixels, (0, 0, 0, 0))
        draw = ImageDraw.Draw(raster)
        for ps, closed, fill in self.paths:
            # Filled heads keep their LineWidth outline; Bold widens strokes only.
            stroke = self.width if fill else self.stroke
            coords = [
                (pixels_at(x - left, scale), pixels_at(y - top, scale)) for x, y in ps
            ]
            if fill:
                draw.polygon(coords, fill=fill)
            if closed:
                coords.append(coords[0])
            if self.tag != "ColoredMolecularArea" and stroke > 0:
                dashed = "Dashed" in self.e.get(
                    "RectangleType", ""
                ) or "Dashed" in self.e.get("LineType", "")
                if self.tag == "curve" and _curve_flags(self.reader, self.e) & 2:
                    dashed = True
                if dashed and not fill:
                    phase = 0.0
                    # The bounded raster projection cannot resolve subpixel
                    # dashes; retain its one-pixel minimum traversal step.
                    dash = max(1.0, native_dash_length(self.reader, self.e) * scale)
                    for p, q in pairwise(coords):
                        length = math.dist(p, q)
                        position = 0.0
                        while position < length:
                            dash_index = int((phase + 1e-9) // dash)
                            step = min(
                                length - position, (dash_index + 1) * dash - phase
                            )
                            if dash_index % 2 == 0:
                                endpoints = [
                                    (
                                        p[0] + (q[0] - p[0]) * t / length,
                                        p[1] + (q[1] - p[1]) * t / length,
                                    )
                                    for t in (position, position + step)
                                ]
                                draw.line(
                                    endpoints,
                                    fill=self.color,
                                    width=max(1, round(stroke * scale)),
                                )
                            position += step
                            phase = (phase + step) % (2 * dash)
                else:
                    draw.line(
                        coords,
                        fill=self.color,
                        width=max(1, round(stroke * scale)),
                        joint="curve",
                    )
        output = io.BytesIO()
        raster.save(output, format="PNG")
        z = native_image_z(self.reader, self.e, bounds=(left, top, right, bottom))
        return image_state_from_bytes(
            output.getvalue(),
            x=left - self.reader.offset[0],
            y=top - self.reader.offset[1],
            width=w,
            height=h,
            z=z,
        )
