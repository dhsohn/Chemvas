"""CDXML arrows, lines, shapes, and transition-state brackets."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from itertools import pairwise
from typing import TYPE_CHECKING

from chemvas.features.annotations import (
    BRACKET_SYMBOLS,
    bracket_path_commands,
    bracket_stroke_width,
    bracket_symbol_layout,
)
from chemvas.features.rendering import arrow_path_commands
from chemvas.ui.annotations.shape_geometry import shape_outline
from chemvas.ui.export.cdxml_primitives import (
    CdxmlUnsupportedObjectError,
    _bbox_attr,
    _check_glyph_font_consistency,
    _font_size_attr,
    _pt3_attr,
    _pt_attr,
    _scale_coord,
    _validate_xml_text,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QFont, QTransform
    from PyQt6.QtWidgets import QGraphicsItem, QGraphicsPathItem

    from chemvas.domain.document import Arrow, Shape
    from chemvas.domain.document.ts_brackets import TSBracket
    from chemvas.ui.export.cdxml_primitives import _ColorTable, _FontTable, _IdAllocator
    from chemvas.ui.scene.scene_render_context import SceneRenderContext

# ── Supported arrow/line kinds ─────────────────────────────────────────

_SUPPORTED_LINE_KINDS = frozenset({"line", "line_dashed", "line_bold"})
# CDXML LineType for each supported line kind. LineType has no dash length
# or gap property, so a consumer draws ``Dashed`` in its own dash pattern;
# what is kept is that the line is dashed, at its endpoints, width and colour.
_LINE_TYPE_FOR_KIND = {"line": "Solid", "line_dashed": "Dashed", "line_bold": "Solid"}
_SUPPORTED_ARROW_KINDS = frozenset({"arrow"})
# TS bracket kinds whose drawn strokes are straight M/L polylines. The curved
# kinds (parentheses, braces) use cubic segments and stay refused.
_SQUARE_BRACKET_KINDS = frozenset({"square_pair", "square_left"})


def _check_arrow(record: Arrow, index: int) -> None:
    if record.labels:
        raise CdxmlUnsupportedObjectError(
            "arrow",
            str(index),
            "arrow labels are not yet emitted in CDXML export",
        )
    kind = record.kind
    if kind in _SUPPORTED_LINE_KINDS:
        if record.mirrored:
            raise CdxmlUnsupportedObjectError(
                "arrow",
                str(index),
                "mirrored property is not supported for lines in CDXML export",
            )
        return
    if kind in _SUPPORTED_ARROW_KINDS:
        if record.control is not None:
            raise CdxmlUnsupportedObjectError(
                "arrow",
                str(index),
                "curved arrows have no proved CurvePoints encoding",
            )
        if record.double:
            raise CdxmlUnsupportedObjectError(
                "arrow",
                str(index),
                "double arrow shafts are not supported",
            )
        if record.mirrored:
            raise CdxmlUnsupportedObjectError(
                "arrow",
                str(index),
                "mirrored property is not supported for arrows in CDXML export",
            )
        return
    raise CdxmlUnsupportedObjectError(
        "arrow",
        str(index),
        f"kind '{kind}' has no proved CDXML mapping",
    )


def _check_shape(
    shape: Shape,
    index: int,
    *,
    stroke_color: str = "#000000",
) -> None:
    kind = shape.shape_kind
    if kind not in ("rect", "circle"):
        raise CdxmlUnsupportedObjectError(
            "shape",
            str(index),
            f"shape_kind '{kind}' has no proved CDXML mapping",
        )
    if shape.fill_alpha is not None and shape.fill_alpha < 1.0:
        if shape.fill is not None:
            raise CdxmlUnsupportedObjectError(
                "shape",
                str(index),
                "translucent fill has no proved CDXML encoding",
            )
    stroke = shape.stroke_style
    if stroke == "none" and shape.fill is not None:
        pass
    elif stroke == "solid":
        if shape.fill is not None and shape.fill != stroke_color:
            raise CdxmlUnsupportedObjectError(
                "shape",
                str(index),
                "shape has different stroke and fill colours; "
                "CDXML supports one color attribute per graphic",
            )
    else:
        raise CdxmlUnsupportedObjectError(
            "shape",
            str(index),
            f"stroke_style '{stroke}' has no proved CDXML mapping",
        )


# ── TS bracket contact geometry ─────────────────────────────────────
# A square TS bracket item paints the outline QPainterPathStroker builds from
# ``bracket_path_commands``: width ``bracket_stroke_width(bond_line_width)``,
# flat caps and mitre joins. Its segments are axis-aligned and each join is a
# right angle, so the painted area is exactly a union of axis-aligned
# rectangles (a join adds the half-width square the mitre fills). The
# fragment-interleave rule compares these rectangles, not the bracket's
# bounding rect, with each fragment item's bounding rect. A CDXML Line leaves
# its end caps to the consumer, so every free end is also lengthened by half
# the width (a square cap, the widest a consumer draws). Touching counts as
# contact. Whatever cannot be fixed exactly returns None and the bracket keeps
# the bounding-rect rule.

_Rect = tuple[float, float, float, float]  # left, top, right, bottom


def _polyline_stroke_rects(
    points: Sequence[tuple[float, float]], half: float, *, consumer_caps: bool
) -> list[_Rect] | None:
    last = len(points) - 2
    rects: list[_Rect] = []
    previous_vertical: bool | None = None
    for i, ((x1, y1), (x2, y2)) in enumerate(pairwise(points)):
        vertical = x1 == x2
        if vertical == (y1 == y2) or vertical == previous_vertical:
            # Zero-length, diagonal or not a right-angle join.
            return None
        previous_vertical = vertical
        start = half if i > 0 or consumer_caps else 0.0
        end = half if i < last or consumer_caps else 0.0
        a, b, c = (y1, y2, x1) if vertical else (x1, x2, y1)
        lo, hi = (a - start, b + end) if a < b else (b - end, a + start)
        if vertical:
            rects.append((c - half, lo, c + half, hi))
        else:
            rects.append((lo, c - half, hi, c + half))
    return rects or None


def _square_bracket_stroke_rects(
    commands: Sequence[tuple[str, tuple[float, ...]]],
    width: float,
    *,
    consumer_caps: bool,
) -> list[_Rect] | None:
    half = width / 2.0
    if not math.isfinite(half) or half <= 0.0:
        return None
    polylines: list[list[tuple[float, float]]] = []
    for cmd, args in commands:
        if cmd not in ("M", "L") or len(args) != 2:
            return None
        if not all(math.isfinite(v) for v in args):
            return None
        if cmd == "M":
            polylines.append([])
        elif not polylines:
            return None
        polylines[-1].append((args[0], args[1]))
    rects: list[_Rect] = []
    for points in polylines:
        piece = _polyline_stroke_rects(points, half, consumer_caps=consumer_caps)
        if piece is None:
            return None
        rects.extend(piece)
    return rects or None


def _uniform_scale_offset(transform: QTransform) -> tuple[float, float, float] | None:
    k = transform.m11()
    values = (
        k,
        transform.m12(),
        transform.m13(),
        transform.m21(),
        transform.m22(),
        transform.m23(),
        transform.m31(),
        transform.m32(),
        transform.m33(),
    )
    if not all(math.isfinite(v) for v in values):
        return None
    if values[1:4] != (0.0, 0.0, 0.0) or values[5] != 0.0 or values[8] != 1.0:
        return None
    if k <= 0.0 or values[4] != k:
        return None
    return k, values[6], values[7]


def _finite_rect(rect: QRectF) -> _Rect | None:
    values = (rect.left(), rect.top(), rect.right(), rect.bottom())
    if not all(math.isfinite(v) for v in values):
        return None
    if values[2] < values[0] or values[3] < values[1]:
        return None
    return values


def _closed_rects_touch(a: _Rect, b: _Rect) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _rects_span_matches(rects: Sequence[_Rect], bounds: _Rect) -> bool:
    span = (
        min(r[0] for r in rects),
        min(r[1] for r in rects),
        max(r[2] for r in rects),
        max(r[3] for r in rects),
    )
    tol = 1e-6 * max(1.0, *(abs(v) for v in bounds))
    return all(abs(p - q) <= tol for p, q in zip(span, bounds, strict=True))


def _ts_bracket_contact_rects(
    context: SceneRenderContext, item: QGraphicsItem
) -> list[_Rect] | None:
    from PyQt6.QtWidgets import QGraphicsPathItem

    rec_id = item.data(3)
    records = context.state.ts_bracket_state.records
    record = records.get(rec_id) if type(rec_id) is int else None
    if record is None or record.bracket_kind not in _SQUARE_BRACKET_KINDS:
        return None
    if not isinstance(item, QGraphicsPathItem):
        return None
    mapping = _uniform_scale_offset(item.sceneTransform())
    painted_bounds = _finite_rect(item.sceneBoundingRect())
    if mapping is None or painted_bounds is None:
        return None
    style = context.renderer.style
    commands = bracket_path_commands(
        _ts_bracket_bounds(record), record.bracket_kind, style.bond_length_px
    )
    width = bracket_stroke_width(style.bond_line_width)
    painted = _square_bracket_stroke_rects(commands, width, consumer_caps=False)
    reach = _square_bracket_stroke_rects(commands, width, consumer_caps=True)
    if painted is None or reach is None:
        return None
    k, dx, dy = mapping

    def to_scene(rects: list[_Rect]) -> list[_Rect]:
        return [
            (k * a + dx, k * b + dy, k * c + dx, k * d + dy) for a, b, c, d in rects
        ]

    # The rectangles must span exactly what the item paints in the scene.
    if not _rects_span_matches(to_scene(painted), painted_bounds):
        return None
    return to_scene(reach)


def _ts_bracket_reach(
    context: SceneRenderContext, export_items: list[QGraphicsItem]
) -> dict[int, list[_Rect]]:
    reach: dict[int, list[_Rect]] = {}
    for item in export_items:
        if item.data(0) == "ts_bracket" and item.isVisible():
            rects = _ts_bracket_contact_rects(context, item)
            if rects is not None:
                reach[id(item)] = rects
    return reach


def _item_touches(
    item_bounds: QRectF, reach: list[_Rect] | None, frag_bounds: QRectF
) -> bool:
    if reach is None:
        return item_bounds.intersects(frag_bounds)
    frag = _finite_rect(frag_bounds)
    return frag is None or any(_closed_rects_touch(r, frag) for r in reach)


def _line_element(
    ids: _IdAllocator,
    start_x: float,
    start_y: float,
    end_x: float,
    end_y: float,
    width: float,
    line_type: str = "Solid",
) -> ET.Element:
    """A native no-head arrow preserves local width across ChemDraw SaveAs."""
    return ET.Element(
        "arrow",
        id=str(ids.next()),
        FillType="None",
        ArrowheadType="Solid",
        LineType=line_type,
        Tail3D=_pt3_attr(start_x, start_y),
        Head3D=_pt3_attr(end_x, end_y),
        LineWidth=f"{width:.12g}",
    )


def _emit_arrow_or_line(
    record: Arrow,
    ids: _IdAllocator,
    colors: _ColorTable,
    s: float,
    ox: float,
    oy: float,
    arrow_lw_scaled: float,
    context: SceneRenderContext,
    *,
    bond_color_hex: str = "#000000",
) -> ET.Element:
    kind = record.kind

    sx = _scale_coord(record.start[0], ox, s)
    sy = _scale_coord(record.start[1], oy, s)
    ex = _scale_coord(record.end[0], ox, s)
    ey = _scale_coord(record.end[1], oy, s)

    if kind in _SUPPORTED_LINE_KINDS:
        g = _line_element(
            ids,
            sx,
            sy,
            ex,
            ey,
            context.renderer.bold_bond_width() * s
            if kind == "line_bold"
            else arrow_lw_scaled,
            _LINE_TYPE_FOR_KIND[kind],
        )
        effective_color = record.color or bond_color_hex
        if effective_color != "#000000":
            g.set("color", str(colors.reference(effective_color)))
        return g

    renderer = context.renderer
    settings = context.state.tool_settings_state
    commands = arrow_path_commands(
        start=record.start,
        end=record.end,
        kind="arrow",
        bond_length=renderer.style.bond_length_px,
        bond_spacing=renderer.bond_spacing(),
        wave_spacing=0.0,
        line_width=settings.arrow_line_width,
        head_scale=settings.arrow_head_scale,
    )

    for cmd, _args in commands:
        if cmd not in ("M", "L"):
            raise CdxmlUnsupportedObjectError(
                "arrow",
                str(record.kind),
                f"arrow path contains unsupported command '{cmd}'; "
                "only M and L commands can be exported",
            )

    segments: list[tuple[tuple[float, float], tuple[float, float]]] = []
    current: tuple[float, float] = (0.0, 0.0)
    for cmd, args in commands:
        if cmd == "M":
            current = (args[0], args[1])
        elif cmd == "L":
            segments.append((current, (args[0], args[1])))
            current = (args[0], args[1])

    group = ET.Element("group")
    group.set("id", str(ids.next()))

    for seg_start, seg_end in segments:
        seg_sx = _scale_coord(seg_start[0], ox, s)
        seg_sy = _scale_coord(seg_start[1], oy, s)
        seg_ex = _scale_coord(seg_end[0], ox, s)
        seg_ey = _scale_coord(seg_end[1], oy, s)

        group.append(
            _line_element(ids, seg_sx, seg_sy, seg_ex, seg_ey, arrow_lw_scaled)
        )

    effective_color = record.color or bond_color_hex
    if effective_color != "#000000":
        color_ref = str(colors.reference(effective_color))
        for child in group:
            child.set("color", color_ref)

    return group


# ── TS bracket check and emission ─────────────────────────────────────
#
# A TS bracket is a filled path item drawn from its record: the square kinds
# stroke the M/L commands of ``bracket_path_commands`` and the dagger kinds
# outline one glyph laid out by ``bracket_symbol_layout``. The exporter reads
# the same record and the same pure functions, checks that the item still
# paints exactly that path, and writes the strokes as unheaded arrows (the
# polyline vertices, not the filled outline) or the glyph as one text run.


def _ts_bracket_record(
    context: SceneRenderContext, item: QGraphicsItem, index: int
) -> TSBracket:
    rec_id = item.data(3)
    record = (
        context.state.ts_bracket_state.records.get(rec_id)
        if type(rec_id) is int
        else None
    )
    if record is None:
        raise CdxmlUnsupportedObjectError(
            "ts_bracket", str(index), "bracket item has no document record"
        )
    return record


def _ts_bracket_bounds(record: TSBracket) -> tuple[float, float, float, float]:
    left, right = sorted((record.left, record.right))
    top, bottom = sorted((record.top, record.bottom))
    return left, top, right - left, bottom - top


def _check_ts_bracket_paint(item: QGraphicsItem, object_id: str) -> QGraphicsPathItem:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QGraphicsPathItem

    if not isinstance(item, QGraphicsPathItem):
        raise CdxmlUnsupportedObjectError(
            "ts_bracket", object_id, "bracket item is not a path item"
        )
    if not item.sceneTransform().isIdentity():
        raise CdxmlUnsupportedObjectError(
            "ts_bracket",
            object_id,
            "moved, scaled or rotated bracket item has no proved encoding",
        )
    if item.effectiveOpacity() != 1.0:
        raise CdxmlUnsupportedObjectError(
            "ts_bracket", object_id, "translucent bracket cannot be represented"
        )
    if item.pen().style() != Qt.PenStyle.NoPen:
        raise CdxmlUnsupportedObjectError(
            "ts_bracket", object_id, "bracket item has an outline pen"
        )
    brush = item.brush()
    if brush.style() != Qt.BrushStyle.SolidPattern or brush.color().alpha() != 255:
        raise CdxmlUnsupportedObjectError(
            "ts_bracket",
            object_id,
            "bracket paint is not one opaque solid colour",
        )
    return item


def _ts_bracket_glyph_run(item: QGraphicsItem, object_id: str) -> tuple[str, QFont]:
    from PyQt6.QtGui import QFont

    glyph_run = getattr(item, "export_glyph_run", None)
    run = glyph_run() if callable(glyph_run) else None
    if (
        not isinstance(run, tuple)
        or len(run) != 2
        or not isinstance(run[0], str)
        or not isinstance(run[1], QFont)
    ):
        raise CdxmlUnsupportedObjectError(
            "ts_bracket", object_id, "dagger glyph run is not available"
        )
    return run[0], run[1]


def _ts_bracket_color(item: QGraphicsItem) -> str:
    from PyQt6.QtWidgets import QGraphicsPathItem

    if not isinstance(item, QGraphicsPathItem):
        raise CdxmlUnsupportedObjectError(
            "ts_bracket", str(item.data(3) or "?"), "bracket item is not a path item"
        )
    return item.brush().color().name()


def _check_ts_bracket_glyph(
    item: QGraphicsItem,
    kind: str,
    pixels: int,
    object_id: str,
) -> None:
    from PyQt6.QtGui import QFont, QFontInfo

    text, font = _ts_bracket_glyph_run(item, object_id)
    if text != BRACKET_SYMBOLS[kind]:
        raise CdxmlUnsupportedObjectError(
            "ts_bracket", object_id, "dagger glyph text does not match its kind"
        )
    if font.italic() or font.weight() != QFont.Weight.Normal:
        raise CdxmlUnsupportedObjectError(
            "ts_bracket", object_id, "dagger glyph is not in the plain document font"
        )
    if font.pixelSize() != pixels:
        raise CdxmlUnsupportedObjectError(
            "ts_bracket",
            object_id,
            "dagger glyph size does not match its bracket layout",
        )
    _check_glyph_font_consistency(
        font, QFontInfo(font).family(), text, "ts_bracket", object_id
    )


def _check_ts_bracket(
    context: SceneRenderContext, item: QGraphicsItem, index: int
) -> None:
    from PyQt6.QtWidgets import QGraphicsPathItem

    from chemvas.ui.annotations.records import render_ts_bracket_item

    record = _ts_bracket_record(context, item, index)
    kind = record.bracket_kind
    object_id = str(index)
    if kind not in _SQUARE_BRACKET_KINDS and kind not in BRACKET_SYMBOLS:
        raise CdxmlUnsupportedObjectError(
            "ts_bracket",
            object_id,
            f"bracket kind '{kind}' is drawn with curves that have no "
            "proved CDXML encoding",
        )
    path_item = _check_ts_bracket_paint(item, object_id)
    bounds = _ts_bracket_bounds(record)
    bond_length = context.renderer.style.bond_length_px
    # The record's path comes from its single painter, drawn onto a detached
    # item so the scene item is only read.
    expected = QGraphicsPathItem()
    render_ts_bracket_item(context, expected, record)
    if path_item.path() != expected.path():
        raise CdxmlUnsupportedObjectError(
            "ts_bracket",
            object_id,
            "bracket item does not paint the path of its record",
        )
    if kind in BRACKET_SYMBOLS:
        pixels, _x, _y = bracket_symbol_layout(bounds, bond_length)
        _check_ts_bracket_glyph(item, kind, pixels, object_id)
        return
    commands = bracket_path_commands(bounds, kind, bond_length)
    if not commands or any(cmd not in ("M", "L") for cmd, _ in commands):
        raise CdxmlUnsupportedObjectError(
            "ts_bracket",
            object_id,
            "bracket path has commands other than M and L",
        )


def _check_ts_brackets(
    context: SceneRenderContext,
    export_items: list[QGraphicsItem],
    export_set: set[QGraphicsItem],
) -> None:
    listed: set[QGraphicsItem] = set()
    for idx, bracket_item in enumerate(context.state.ts_bracket_items()):
        if bracket_item is None:
            continue
        listed.add(bracket_item)
        if bracket_item in export_set and bracket_item.isVisible():
            _check_ts_bracket(context, bracket_item, idx)
    for item in export_items:
        if item.data(0) == "ts_bracket" and item.isVisible() and item not in listed:
            raise CdxmlUnsupportedObjectError(
                "ts_bracket",
                str(item.data(3) or "?"),
                "bracket item is not a document bracket",
            )


def _emit_ts_bracket_glyph(
    item: QGraphicsItem,
    bounds: tuple[float, float, float, float],
    bond_length: float,
    color_ref: str,
    ids: _IdAllocator,
    fonts: _FontTable,
    s: float,
    origin: tuple[float, float],
) -> ET.Element:
    from PyQt6.QtGui import QFontInfo

    text, font = _ts_bracket_glyph_run(item, str(item.data(3) or "?"))
    pixels, x, y = bracket_symbol_layout(bounds, bond_length)
    t_el = ET.Element("t")
    t_el.set("id", str(ids.next()))
    t_el.set(
        "p",
        _pt_attr(_scale_coord(x, origin[0], s), _scale_coord(y, origin[1], s)),
    )
    t_el.set("Justification", "Left")
    t_el.set("InterpretChemically", "no")
    t_el.set("CaptionLineHeight", "1")
    s_el = ET.SubElement(t_el, "s")
    s_el.set("font", str(fonts.id_for(QFontInfo(font).family())))
    s_el.set("size", _font_size_attr(pixels * s))
    s_el.set("color", color_ref)
    s_el.text = _validate_xml_text(text, "ts_bracket", str(item.data(3) or "?"))
    return t_el


def _emit_ts_bracket(
    context: SceneRenderContext,
    item: QGraphicsItem,
    record: TSBracket,
    ids: _IdAllocator,
    colors: _ColorTable,
    fonts: _FontTable,
    s: float,
    origin: tuple[float, float],
) -> ET.Element:
    style = context.renderer.style
    bounds = _ts_bracket_bounds(record)
    color_hex = _ts_bracket_color(item)
    if record.bracket_kind in BRACKET_SYMBOLS:
        color_ref = str(colors.reference(color_hex)) if color_hex != "#000000" else "3"
        return _emit_ts_bracket_glyph(
            item, bounds, style.bond_length_px, color_ref, ids, fonts, s, origin
        )

    width = bracket_stroke_width(style.bond_line_width) * s
    group = ET.Element("group")
    group.set("id", str(ids.next()))
    current = (0.0, 0.0)
    for cmd, args in bracket_path_commands(
        bounds, record.bracket_kind, style.bond_length_px
    ):
        point = (args[0], args[1])
        if cmd == "L":
            g = _line_element(
                ids,
                _scale_coord(current[0], origin[0], s),
                _scale_coord(current[1], origin[1], s),
                _scale_coord(point[0], origin[0], s),
                _scale_coord(point[1], origin[1], s),
                width,
            )
            group.append(g)
            if color_hex != "#000000":
                g.set("color", str(colors.reference(color_hex)))
        current = point
    return group


def _serialize_ts_brackets(
    context: SceneRenderContext,
    export_set: set[QGraphicsItem],
    scene_rank: dict[int, int],
    ids: _IdAllocator,
    colors: _ColorTable,
    fonts: _FontTable,
    s: float,
    ox: float,
    oy: float,
) -> list[tuple[int, ET.Element]]:
    result: list[tuple[int, ET.Element]] = []
    for idx, item in enumerate(context.state.ts_bracket_items()):
        if item is None or item not in export_set or not item.isVisible():
            continue
        record = _ts_bracket_record(context, item, idx)
        el = _emit_ts_bracket(context, item, record, ids, colors, fonts, s, (ox, oy))
        result.append((scene_rank.get(id(item), 0), el))
    return result


def _emit_shape(
    shape: Shape,
    ids: _IdAllocator,
    colors: _ColorTable,
    s: float,
    ox: float,
    oy: float,
    stroke_width_scaled: float,
    *,
    bond_color_hex: str = "#000000",
) -> ET.Element:
    left = _scale_coord(shape.left, ox, s)
    top = _scale_coord(shape.top, oy, s)
    right = _scale_coord(shape.right, ox, s)
    bottom = _scale_coord(shape.bottom, oy, s)

    _kind, geo_x, geo_y, geo_w, geo_h, _ = shape_outline(
        left,
        top,
        right - left,
        bottom - top,
        shape.shape_kind,
    )

    g = ET.Element("graphic")
    g.set("id", str(ids.next()))

    if shape.shape_kind == "circle":
        g.set("GraphicType", "Oval")
        cx = geo_x + geo_w / 2
        cy = geo_y + geo_h / 2
        r = geo_w / 2
        g.set("Center3D", _pt3_attr(cx, cy))
        g.set("MajorAxisEnd3D", _pt3_attr(cx + r, cy))
        g.set("MinorAxisEnd3D", _pt3_attr(cx, cy + r))
        g.set("BoundingBox", _bbox_attr(cx + r, cy, cx, cy))

        if shape.fill is not None:
            g.set("OvalType", "Circle Filled")
        else:
            g.set("OvalType", "Circle")

    elif shape.shape_kind == "rect":
        g.set("GraphicType", "Rectangle")
        g.set(
            "BoundingBox",
            _bbox_attr(geo_x + geo_w, geo_y + geo_h, geo_x, geo_y),
        )
        g.set(
            "Center3D",
            _pt3_attr(geo_x + geo_w / 2, geo_y + geo_h / 2),
        )
        g.set(
            "MajorAxisEnd3D",
            _pt3_attr(geo_x + geo_w, geo_y + geo_h / 2),
        )
        g.set(
            "MinorAxisEnd3D",
            _pt3_attr(geo_x + geo_w / 2, geo_y + geo_h),
        )

        if shape.fill is not None:
            g.set("RectangleType", "Filled")
        else:
            g.set("RectangleType", "Plain")

    if shape.fill is not None:
        g.set("color", str(colors.reference(shape.fill)))
    elif shape.stroke_style != "none" and bond_color_hex != "#000000":
        g.set("color", str(colors.reference(bond_color_hex)))

    if shape.stroke_style == "none":
        g.set("LineWidth", "0")
    else:
        g.set("LineWidth", f"{stroke_width_scaled:.12g}")

    return g
