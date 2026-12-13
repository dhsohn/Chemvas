"""Write edited Qt rich text into an existing native CDXML caption."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QTextCharFormat, QTextDocument

from chemvas.features.cdxml_label_presentation import ensure_font_id
from chemvas.features.cdxml_native_palette import allocate_native_color_index

if TYPE_CHECKING:
    from collections.abc import Mapping


def write_native_caption(
    root: ET.Element,
    node: ET.Element,
    state: dict,
    text_defaults: Mapping[str, Any] | None = None,
) -> None:
    """Rewrite ``node``'s runs from the note record ``state``.

    ``text_defaults`` are the document's text settings. The record's HTML is
    exported relative to them (Qt drops a run's family, weight or italic when
    it equals the editor's default font), so they are the base the runs are
    resolved against; without them an omitted family would be saved as the
    toolkit's generic default instead of the font the caption shows.
    """
    defaults = text_defaults or {}
    document = QTextDocument()
    document.setDefaultFont(_default_font(document.defaultFont(), text_defaults))
    document.setHtml(state.get("html", ""))
    if not state.get("html"):
        document.setPlainText(state["text"])

    def append_run(font: QFont, fmt: QTextCharFormat, text: str) -> ET.Element:
        size = font.pointSizeF()
        if font.pixelSize() > 0:
            # Imported native captions use scene units, equal to CDXML points.
            size = float(font.pixelSize())
        if size <= 0:
            size = float(root.get("CaptionSize", "12"))
        face = (
            (1 if font.weight() >= QFont.Weight.Bold else 0)
            | (2 if font.italic() else 0)
            | (4 if font.underline() else 0)
        )
        if fmt.verticalAlignment() == QTextCharFormat.VerticalAlignment.AlignSubScript:
            face |= 32
        elif (
            fmt.verticalAlignment()
            == QTextCharFormat.VerticalAlignment.AlignSuperScript
        ):
            face |= 64
        run = ET.SubElement(
            node,
            "s",
            font=ensure_font_id(root, font.family()),
            size=f"{size:.12g}",
            face=str(face),
            color=allocate_native_color_index(
                root,
                fmt.foreground().color().name()
                if fmt.foreground().style() != Qt.BrushStyle.NoBrush
                else defaults.get("text_color", "#000000"),
            ),
        )
        run.text = text
        return run

    # objecttag and other non-text children stay. Only styled runs are rewritten.
    for child in list(node):
        if child.tag == "s":
            node.remove(child)
    block = document.begin()
    first = True
    pending = 0
    previous: ET.Element | None = None
    while block.isValid():
        block_format = block.blockFormat()
        alignment = block_format.alignment()
        if not block_format.hasProperty(QTextCharFormat.Property.BlockAlignment):
            alignment = {
                "center": Qt.AlignmentFlag.AlignHCenter,
                "right": Qt.AlignmentFlag.AlignRight,
            }.get(defaults.get("text_alignment", "left"), Qt.AlignmentFlag.AlignLeft)
        if first:
            node.set(
                "Justification",
                "Center"
                if alignment & Qt.AlignmentFlag.AlignHCenter
                else "Right"
                if alignment & Qt.AlignmentFlag.AlignRight
                else "Left",
            )
        elif previous is None:
            pending += 1
        else:
            previous.text = (previous.text or "") + "\n"
        it = block.begin()
        while not it.atEnd():
            fragment = it.fragment()
            if fragment.isValid():
                fmt = fragment.charFormat()
                font = fmt.font().resolve(document.defaultFont())
                # Qt stores an HTML line break as a Unicode line separator.
                text = fragment.text().replace("\u2028", "\n")
                previous = append_run(font, fmt, "\n" * pending + text)
                pending = 0
            it += 1
        first = False
        block = block.next()
    if pending:
        append_run(document.defaultFont(), QTextCharFormat(), "\n" * pending)
    # Bounds and wrap metrics are derived by the native consumer after an edit.
    for key in ("BoundingBox", "LineStarts", "WordWrapWidth"):
        node.attrib.pop(key, None)


def _default_font(base: QFont, text_defaults: Mapping[str, Any] | None) -> QFont:
    font = QFont(base)
    if not text_defaults:
        return font
    family = text_defaults.get("text_font_family")
    if isinstance(family, str) and family:
        font.setFamilies([family])
    size = text_defaults.get("text_font_size")
    if isinstance(size, int) and size > 0:
        font.setPointSizeF(size)
    weight = text_defaults.get("text_font_weight")
    if type(weight) is int and 1 <= weight <= 1000:
        font.setWeight(QFont.Weight(weight))
    italic = text_defaults.get("text_italic")
    if type(italic) is bool:
        font.setItalic(italic)
    return font
