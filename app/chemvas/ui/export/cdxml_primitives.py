"""Colors, fonts, coordinates, and the CDXML unsupported-object error."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING

from chemvas.ui.export.export_scope import item_export_bounds

if TYPE_CHECKING:
    from PyQt6.QtCore import QRectF
    from PyQt6.QtWidgets import QGraphicsItem

    from chemvas.features.export import ExportPlan

# CDXML face bits shared by atom labels and note runs.
_FACE_BOLD = 1
_FACE_SUBSCRIPT = 32
_FACE_SUPERSCRIPT = 64
_NATIVE_SCRIPT_SCALE = 0.75

# XML 1.0 illegal character pattern.
_XML_ILLEGAL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")


class CdxmlUnsupportedObjectError(ValueError):
    """An object or style cannot be faithfully serialized to CDXML."""

    def __init__(self, object_kind: str, object_id: str, reason: str) -> None:
        self.object_kind = object_kind
        self.object_id = object_id
        self.reason = reason
        super().__init__(
            f"CDXML export does not support {object_kind} {object_id}: "
            f"{reason}. Use SVG or PDF export instead."
        )


class _IdAllocator:
    def __init__(self) -> None:
        self._next = 1

    def next(self) -> int:
        v = self._next
        self._next += 1
        return v


def _color_rgb(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r / 255.0, g / 255.0, b / 255.0


class _ColorTable:
    def __init__(self) -> None:
        self._entries: list[tuple[float, float, float]] = []
        self._index: dict[tuple[float, float, float], int] = {}

    def index_for(self, hex_color: str) -> int:
        rgb = _color_rgb(hex_color)
        if rgb in self._index:
            return self._index[rgb]
        pos = len(self._entries)
        self._entries.append(rgb)
        self._index[rgb] = pos
        return pos

    def reference(self, hex_color: str) -> int:
        return self.index_for(hex_color) + 2

    def to_element(self) -> ET.Element:
        el = ET.SubElement(ET.Element("_"), "colortable")
        for r, g, b in self._entries:
            c = ET.SubElement(el, "color")
            c.set("r", f"{r:.17g}")
            c.set("g", f"{g:.17g}")
            c.set("b", f"{b:.17g}")
        return el

    def __len__(self) -> int:
        return len(self._entries)


class _FontTable:
    def __init__(self) -> None:
        self._entries: list[str] = []
        self._index: dict[str, int] = {}

    def id_for(self, family: str) -> int:
        if family in self._index:
            return self._index[family]
        font_id = len(self._entries)
        self._entries.append(family)
        self._index[family] = font_id
        return font_id

    def to_element(self) -> ET.Element:
        el = ET.SubElement(ET.Element("_"), "fonttable")
        for font_id, name in enumerate(self._entries):
            f = ET.SubElement(el, "font")
            f.set("id", str(font_id))
            f.set("charset", "utf-8")
            f.set("name", name)
        return el

    def __len__(self) -> int:
        return len(self._entries)


def _uniform_scale(plan: ExportPlan) -> float:
    return plan.out_w_pt / plan.source_w


def _scale_coord(
    value: float,
    origin: float,
    scale: float,
) -> float:
    return (value - origin) * scale


def _pt_attr(x: float, y: float) -> str:
    return f"{x:.12g} {y:.12g}"


def _pt3_attr(x: float, y: float) -> str:
    return f"{x:.12g} {y:.12g} 0"


def _bbox_attr(x1: float, y1: float, x2: float, y2: float) -> str:
    return f"{x1:.12g} {y1:.12g} {x2:.12g} {y2:.12g}"


def _validate_xml_text(
    text: str,
    object_kind: str,
    object_id: str,
) -> str:
    if _XML_ILLEGAL_RE.search(text):
        raise CdxmlUnsupportedObjectError(
            object_kind,
            object_id,
            "text contains characters illegal in XML 1.0",
        )
    return text


def _text_ink_bounds(item: QGraphicsItem) -> QRectF:
    from PyQt6.QtWidgets import QGraphicsTextItem

    from chemvas.ui.canvas.graphics_items import AtomLabelItem, note_paint_scene_path

    if isinstance(item, AtomLabelItem):
        return item.export_scene_bounding_rect()
    if isinstance(item, QGraphicsTextItem):
        return note_paint_scene_path(item).boundingRect()
    return item_export_bounds(item)


def _indent_preserving_text(root: ET.Element, level: int = 0) -> None:
    indent = "\n" + "  " * level
    child_indent = "\n" + "  " * (level + 1)
    if root.tag in ("t", "s"):
        return
    children = list(root)
    if children:
        if root.text is None or not root.text.strip():
            root.text = child_indent
        for i, child in enumerate(children):
            _indent_preserving_text(child, level + 1)
            if child.tail is None or not child.tail.strip():
                child.tail = child_indent if i < len(children) - 1 else indent
    if not children and root.text is None:
        root.text = None


def _font_size_attr(points: float) -> str:
    """Encode the nearest native twentieth-point size, never biased truncation."""
    if not math.isfinite(points) or points <= 0:
        raise CdxmlUnsupportedObjectError("font", "size", "invalid font size")
    twentieths = math.floor(points * 20.0 + 0.5)
    if twentieths <= 0 or twentieths > 65535:
        raise CdxmlUnsupportedObjectError(
            "font", "size", "font size is outside native twentieth-point precision"
        )
    return f"{twentieths / 20:.12g}"


def _font_pixel_size(font: object) -> float:
    from PyQt6.QtGui import QFont, QRawFont

    if not isinstance(font, QFont):
        raise CdxmlUnsupportedObjectError("font", "unknown", "expected QFont instance")
    raw = QRawFont.fromFont(font)
    ps = raw.pixelSize()
    if ps > 0:
        return float(ps)
    raise CdxmlUnsupportedObjectError(
        "font",
        font.family(),
        "raw font pixel size is not available; cannot determine label size",
    )


def _check_glyph_font_consistency(
    font: object,
    primary_family: str,
    text: str,
    object_kind: str,
    object_id: str,
) -> None:
    from PyQt6.QtGui import QFont, QTextLayout

    if not isinstance(font, QFont):
        return
    layout = QTextLayout(text, font)
    layout.beginLayout()
    line = layout.createLine()
    if line.isValid():
        line.setLineWidth(1e6)
    layout.endLayout()
    for run in layout.glyphRuns():
        raw = run.rawFont()
        run_family = raw.familyName()
        if run_family and run_family != primary_family:
            raise CdxmlUnsupportedObjectError(
                object_kind,
                object_id,
                f"text requires glyph fallback font '{run_family}' "
                f"instead of primary font '{primary_family}'; "
                "mixed/fallback fonts cannot be faithfully represented",
            )
        for glyph_index in run.glyphIndexes():
            if glyph_index == 0:
                raise CdxmlUnsupportedObjectError(
                    object_kind,
                    object_id,
                    "text contains glyphs that map to index 0 (.notdef); "
                    f"font '{run_family or primary_family}' is missing "
                    "required glyph outlines and would render as tofu",
                )
