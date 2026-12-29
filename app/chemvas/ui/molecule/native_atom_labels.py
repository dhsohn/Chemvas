"""Source-derived CDXML atom typography shared by live and detached scenes."""

from __future__ import annotations

import math
from typing import cast, override

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontInfo,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
)

from chemvas.features.annotations import (
    attachment_at_end,
    facing_display_text,
    parse_atom_label,
    reversed_display_text,
    split_hydride_label,
)
from chemvas.features.cdxml_label_presentation import (
    NativeAtomLabel,
    native_atom_labels,
)
from chemvas.ui.canvas.graphics_items import AtomLabelItem

__all__ = ["NativeAtomLabel", "NativeAtomLabelItem", "native_atom_labels"]


class NativeAtomLabelItem(AtomLabelItem):
    """Editable atom identity with source text runs and a native baseline anchor."""

    def __init__(
        self, *, hit_padding: float = 0.0, hit_radius: float | None = None
    ) -> None:
        # Shape at 100x resolution so fractional native sizes such as 4.9 pt
        # survive Qt's integer pixel font resolution; map back to scene units.
        super().__init__(
            hit_padding=hit_padding * 100,
            hit_radius=None if hit_radius is None else hit_radius * 100,
        )
        self.setScale(0.01)
        self._marks: list[NativeAtomLabelItem] = []

    @override
    def set_hit_padding(self, hit_padding: float) -> None:
        super().set_hit_padding(hit_padding * 100)

    @override
    def set_hit_radius(self, hit_radius: float | None) -> None:
        super().set_hit_radius(None if hit_radius is None else hit_radius * 100)

    @override
    def _relayout(self) -> None:
        self.prepareGeometryChange()
        self._layout = None
        self._typographic = False
        self._stack_element_rect = None

    @override
    def paint(self, painter, option, widget=None) -> None:
        # Transformed text rasterization can thicken the same Regular
        # face that exports correctly as outlines. Use the shaped glyphs in
        # the canvas too; atom editing does not use a QTextDocument caret.
        self._paint_outlined(painter)

    def apply_native(self, label: NativeAtomLabel, color: str) -> None:
        signature = (label, color)
        if getattr(self, "_native_signature", None) == signature:
            return
        self._native_signature = signature
        self._raw_text = label.text
        document = self.document()
        assert document is not None
        document.clear()
        document.setDocumentMargin(0)
        cursor = QTextCursor(document)
        # Drop any fixed stack pitch left by a previously applied native label.
        cursor.setBlockFormat(QTextBlockFormat())
        runs = label.runs
        if (
            label.automatic_display
            and len(runs) == 1
            and (label.chemvas_formula or runs[0][3] & 0x60 == 0x60)
        ):
            text, family, size, face = runs[0]
            if label.alignment == "Right" or (
                label.chemvas_formula and label.justification == "Right"
            ):
                # A label already typed towards its bond ("TBSO") stays.
                text = (
                    facing_display_text(text, at_end=True)
                    if attachment_at_end(text)
                    else reversed_display_text(text) or text
                )
            elif label.alignment in {"Above", "Below"}:
                hydride = split_hydride_label(text)
                # A bare element ("P") splits with zero hydrogens and keeps
                # its literal one-line source text.
                if hydride is not None and hydride[1] > 0:
                    element, count = hydride
                    hydrogen = "H" + (str(count) if count > 1 else "")
                    text = "\n".join(
                        (element, hydrogen)
                        if label.alignment == "Below"
                        else (hydrogen, element)
                    )
            runs = ((text, family, size, face),)
        for text, family, size, face in runs:
            font = QFont(family, 12)
            # CDXML coordinates and sizes are both points; scene units are
            # device-independent coordinates, so cancel Qt's point-to-pixel factor.
            font.setPointSizeF(size * 100 * 12 / QFontInfo(font).pixelSize())
            font.setKerning(False)
            font.setBold(bool(face & 1))
            font.setItalic(bool(face & 2))
            font.setUnderline(bool(face & 4))
            if cursor.position() == 0:
                self.setFont(font)
            if label.chemvas_formula or face & 0x60 == 0x60:
                pieces = [(r.text, r.role) for r in parse_atom_label(text)]
            else:
                role = {0x20: "sub", 0x40: "super"}.get(face & 0x60, "normal")
                pieces = [(text, role)]
            for value, role in pieces:
                fmt = QTextCharFormat()
                fmt.setFont(font)
                fmt.setForeground(QColor(color))
                fmt.setVerticalAlignment(
                    {
                        "normal": QTextCharFormat.VerticalAlignment.AlignNormal,
                        "sub": QTextCharFormat.VerticalAlignment.AlignSubScript,
                        "super": QTextCharFormat.VerticalAlignment.AlignSuperScript,
                    }[role]
                )
                cursor.insertText(value, fmt)
        # The source box spans every stacked line, so its halved height is a
        # stack pitch; a single line keeps its natural height unclipped.
        if (
            label.line_height is not None
            and label.line_height > 0
            and document.blockCount() > 1
        ):
            cursor.select(QTextCursor.SelectionType.Document)
            block = QTextBlockFormat()
            block.setLineHeight(
                label.line_height * 100,
                cast("int", QTextBlockFormat.LineHeightTypes.FixedHeight.value),
            )
            cursor.mergeBlockFormat(block)
        while len(self._marks) > len(label.marks):
            old = self._marks.pop()
            old.setParentItem(None)
            if (scene := old.scene()) is not None:
                scene.removeItem(old)
        for index, (mark, mark_color) in enumerate(label.marks):
            if index == len(self._marks):
                child = NativeAtomLabelItem()
                child.setData(0, "native_charge_mark")
                child.setParentItem(self)
                child.setScale(1.0)
                child.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                self._marks.append(child)
            self._marks[index].apply_native(mark, mark_color)
        self.update()

    def position_native(self, label: NativeAtomLabel, x: float, y: float) -> None:
        self._position_baseline(
            label, QPointF(x + label.offset[0], y + label.offset[1])
        )
        for child, (mark, _) in zip(self._marks, label.marks, strict=True):
            anchor = self.mapFromScene(QPointF(x + mark.offset[0], y + mark.offset[1]))
            child._position_baseline(mark, anchor)

    def _position_baseline(self, label: NativeAtomLabel, anchor: QPointF) -> None:
        self.boundingRect()
        document = self.document()
        assert document is not None
        layout = document.begin().layout()
        assert layout is not None and layout.lineCount()
        line = layout.lineAt(0)
        baseline = layout.position().y() + line.y() + line.ascent()
        horizontal = 0.0
        if label.justification == "Right":
            horizontal = line.naturalTextWidth()
        elif label.justification == "Center":
            horizontal = line.naturalTextWidth() / 2
        radians = math.radians(label.rotation)
        anchor_x = horizontal * math.cos(radians) - baseline * math.sin(radians)
        anchor_y = horizontal * math.sin(radians) + baseline * math.cos(radians)
        self.setPos(anchor - QPointF(anchor_x, anchor_y) * self.scale())
        self.setRotation(label.rotation)
