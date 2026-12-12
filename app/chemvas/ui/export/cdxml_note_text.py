"""Validate and emit CDXML text for notes, including script runs."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING

from chemvas.features.export import CaptionGeometry
from chemvas.ui.export.cdxml_primitives import (
    _FACE_BOLD,
    _FACE_SUBSCRIPT,
    _FACE_SUPERSCRIPT,
    _NATIVE_SCRIPT_SCALE,
    CdxmlUnsupportedObjectError,
    _font_size_attr,
    _pt_attr,
    _scale_coord,
    _text_ink_bounds,
    _validate_xml_text,
)

if TYPE_CHECKING:
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import (
        QFont,
        QTextBlock,
        QTextDocument,
        QTextFragment,
        QTextLayout,
        QTransform,
    )
    from PyQt6.QtWidgets import QGraphicsItem, QGraphicsTextItem

    from chemvas.features.export import CdxmlTextLayoutReference
    from chemvas.ui.export.cdxml_primitives import _ColorTable, _FontTable, _IdAllocator
    from chemvas.ui.scene.scene_render_context import SceneRenderContext


def _note_rotation_angle(transform: QTransform, object_id: str) -> int:
    values = (transform.m11(), transform.m12(), transform.m21(), transform.m22())
    x_length = math.hypot(values[0], values[1])
    y_length = math.hypot(values[2], values[3])
    dot = values[0] * values[2] + values[1] * values[3]
    determinant = values[0] * values[3] - values[1] * values[2]
    if (
        not transform.isAffine()
        or not all(math.isfinite(value) for value in values)
        or x_length <= 0
        or determinant <= 0
        or not math.isclose(x_length, y_length, rel_tol=1e-6)
        or not math.isclose(dot / (x_length * y_length), 0.0, abs_tol=1e-6)
    ):
        raise CdxmlUnsupportedObjectError(
            "note",
            object_id,
            "non-conformal or projective transform is not supported",
        )
    return round(math.degrees(math.atan2(transform.m12(), transform.m11())) * 65536)


def _check_note_formatting(
    context: SceneRenderContext,
    item: object,
    index: int,
) -> None:
    from PyQt6.QtWidgets import QGraphicsTextItem

    if not isinstance(item, QGraphicsTextItem):
        raise CdxmlUnsupportedObjectError("note", str(index), "note is not a text item")

    transform = item.sceneTransform()
    _note_rotation_angle(transform, str(index))

    document = item.document()
    if document is None:
        return

    from PyQt6.QtGui import QFont

    default_font = document.defaultFont()
    if default_font is not None:
        if default_font.capitalization() != QFont.Capitalization.MixedCase:
            raise CdxmlUnsupportedObjectError(
                "note",
                str(index),
                f"default font capitalization "
                f"{default_font.capitalization().name} is not supported in CDXML",
            )
        if not math.isclose(default_font.wordSpacing(), 0.0, abs_tol=1e-9):
            raise CdxmlUnsupportedObjectError(
                "note",
                str(index),
                "default font word spacing is not supported in CDXML",
            )
        df_stretch = default_font.stretch()
        if df_stretch != 0 and df_stretch != 100:
            raise CdxmlUnsupportedObjectError(
                "note",
                str(index),
                f"default font stretch {df_stretch} is not supported in CDXML",
            )

    block = document.begin()
    while block.isValid():
        _check_note_block(block, document, index)
        block = block.next()


def _check_note_block(
    block: QTextBlock,
    document: QTextDocument,
    index: int,
) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QFont, QTextCharFormat, QTextFormat

    if block.textList() is not None:
        raise CdxmlUnsupportedObjectError(
            "note", str(index), "list formatting is not supported"
        )
    frame = document.rootFrame()
    if frame is not None and frame.childFrames():
        raise CdxmlUnsupportedObjectError(
            "note", str(index), "table/frame formatting is not supported"
        )
    bf = block.blockFormat()
    has_block_alignment = bf.hasProperty(QTextFormat.Property.BlockAlignment)
    if has_block_alignment:
        effective_alignment = bf.alignment()
    else:
        effective_alignment = document.defaultTextOption().alignment()
    if effective_alignment & (
        Qt.AlignmentFlag.AlignRight
        | Qt.AlignmentFlag.AlignHCenter
        | Qt.AlignmentFlag.AlignJustify
    ):
        raise CdxmlUnsupportedObjectError(
            "note",
            str(index),
            "non-left text alignment is not supported in CDXML",
        )

    default_font = document.defaultFont()

    frag_it = block.begin()
    while not frag_it.atEnd():
        fragment = frag_it.fragment()
        fmt = fragment.charFormat()
        font = fmt.font()
        if default_font is not None:
            font = font.resolve(default_font)
        if font.italic():
            raise CdxmlUnsupportedObjectError(
                "note",
                str(index),
                "italic text has no proved CDXML face bit",
            )
        weight = font.weight()
        if weight != QFont.Weight.Normal and weight != QFont.Weight.Bold:
            raise CdxmlUnsupportedObjectError(
                "note",
                str(index),
                f"font weight {int(weight)} is not supported; "
                "only Normal (400) and Bold (700) are mapped",
            )
        if font.underline():
            raise CdxmlUnsupportedObjectError(
                "note", str(index), "underline text is not supported"
            )
        if font.overline():
            raise CdxmlUnsupportedObjectError(
                "note", str(index), "overline text is not supported"
            )
        if font.strikeOut():
            raise CdxmlUnsupportedObjectError(
                "note", str(index), "strikeout text is not supported"
            )
        va = fmt.verticalAlignment()
        if va not in (
            QTextCharFormat.VerticalAlignment.AlignNormal,
            QTextCharFormat.VerticalAlignment.AlignSubScript,
            QTextCharFormat.VerticalAlignment.AlignSuperScript,
        ):
            raise CdxmlUnsupportedObjectError(
                "note", str(index), "text vertical alignment is not supported"
            )
        bg = fmt.background()
        if bg.style() != Qt.BrushStyle.NoBrush and bg.color().alpha() > 0:
            raise CdxmlUnsupportedObjectError(
                "note", str(index), "text background highlight is not supported"
            )
        spacing = fmt.fontLetterSpacing()
        if spacing != 0.0 and spacing != 100.0:
            raise CdxmlUnsupportedObjectError(
                "note",
                str(index),
                "custom letter spacing is not supported in CDXML",
            )
        if fmt.textOutline().style() != Qt.PenStyle.NoPen:
            raise CdxmlUnsupportedObjectError(
                "note", str(index), "text outline is not supported in CDXML"
            )
        if fmt.isImageFormat():
            raise CdxmlUnsupportedObjectError(
                "note",
                str(index),
                "embedded images in text are not supported in CDXML",
            )
        capitalization = font.capitalization()
        if capitalization != QFont.Capitalization.MixedCase:
            raise CdxmlUnsupportedObjectError(
                "note",
                str(index),
                f"font capitalization {capitalization.name} is not supported in CDXML",
            )
        if not math.isclose(font.wordSpacing(), 0.0, abs_tol=1e-9):
            raise CdxmlUnsupportedObjectError(
                "note",
                str(index),
                "custom word spacing is not supported in CDXML",
            )
        stretch = font.stretch()
        if stretch != 0 and stretch != 100:
            raise CdxmlUnsupportedObjectError(
                "note",
                str(index),
                f"font stretch {stretch} is not supported in CDXML",
            )
        underline_style = fmt.underlineStyle()
        if underline_style not in (
            QTextCharFormat.UnderlineStyle.NoUnderline,
            QTextCharFormat.UnderlineStyle.SingleUnderline,
        ):
            raise CdxmlUnsupportedObjectError(
                "note",
                str(index),
                f"underline style {underline_style.name} is not supported in CDXML",
            )
        frag_it += 1


def _check_note_box(
    context: SceneRenderContext,
    item: object,
    index: int,
) -> None:
    settings = context.state.text_style_state
    if settings.note_box_enabled or settings.note_border_enabled:
        raise CdxmlUnsupportedObjectError(
            "note_box",
            str(index),
            "note box background/border is not emitted in CDXML; "
            "disable note boxes and borders before exporting",
        )


def _emit_notes(
    context: SceneRenderContext,
    export_set: set[QGraphicsItem],
    ids: _IdAllocator,
    fonts: _FontTable,
    colors: _ColorTable,
    s: float,
    ox: float,
    oy: float,
    scene_rank: dict[int, int],
    layout_reference: CdxmlTextLayoutReference | None,
) -> tuple[list[tuple[int, ET.Element]], list[CaptionGeometry]]:
    captions: list[CaptionGeometry] = []
    z_elements: list[tuple[int, ET.Element]] = []
    for note_index, note_item in enumerate(context.state.note_items()):
        if note_item is None or note_item not in export_set:
            continue
        if not note_item.isVisible():
            continue
        t_elements = _emit_note(
            note_item,
            context,
            ids,
            fonts,
            colors,
            s,
            ox,
            oy,
        )
        if layout_reference is not None and t_elements:
            ink = _text_ink_bounds(note_item)
            captions.append(
                CaptionGeometry(
                    note_index,
                    tuple(t_elements),
                    (
                        (ink.left() - ox) * s,
                        (ink.top() - oy) * s,
                        (ink.right() - ox) * s,
                        (ink.bottom() - oy) * s,
                    ),
                )
            )
        note_rank = scene_rank.get(id(note_item), 0)
        for t_el in t_elements:
            z_elements.append((note_rank, t_el))

    return z_elements, captions


def _emit_note(
    item: object,
    context: SceneRenderContext,
    ids: _IdAllocator,
    fonts: _FontTable,
    colors: _ColorTable,
    s: float,
    ox: float,
    oy: float,
) -> list[ET.Element]:
    from PyQt6.QtWidgets import QGraphicsTextItem

    if not isinstance(item, QGraphicsTextItem):
        return []

    document = item.document()
    if document is None:
        return []

    item.boundingRect()

    item_transform = item.sceneTransform()
    rotation_angle = _note_rotation_angle(item_transform, "serialization")
    item_scale = math.hypot(item_transform.m11(), item_transform.m12())
    if item_scale <= 0:
        item_scale = 1.0

    result: list[ET.Element] = []

    block = document.begin()
    while block.isValid():
        layout = block.layout()
        if layout is None:
            block = block.next()
            continue

        block_text = block.text()
        block_utf16 = block_text.encode("utf-16-le")
        default_font = document.defaultFont()

        for li in range(layout.lineCount()):
            line = layout.lineAt(li)
            if line.textLength() <= 0:
                continue

            line_x = layout.position().x() + line.position().x()
            line_baseline_y = layout.position().y() + line.y() + line.ascent()

            scene_line_x = (
                item_transform.m11() * line_x
                + item_transform.m21() * line_baseline_y
                + item_transform.dx()
            )
            scene_line_y = (
                item_transform.m12() * line_x
                + item_transform.m22() * line_baseline_y
                + item_transform.dy()
            )

            cdxml_x = _scale_coord(scene_line_x, ox, s)
            cdxml_y = _scale_coord(scene_line_y, oy, s)

            t_el = ET.Element("t")
            t_el.set("id", str(ids.next()))
            t_el.set("p", _pt_attr(cdxml_x, cdxml_y))
            t_el.set("Justification", "Left")
            t_el.set("InterpretChemically", "no")
            t_el.set("CaptionLineHeight", "1")
            if rotation_angle:
                t_el.set("RotationAngle", str(rotation_angle))

            line_start = line.textStart()
            line_end = line_start + line.textLength()
            # Qt includes a forced line separator in its line range. This is
            # layout control already represented by the separate <t> baseline,
            # not a printable character for the consumer.
            if block_utf16[(line_end - 1) * 2 : line_end * 2] == "\u2028".encode(
                "utf-16-le"
            ):
                line_end -= 1

            positioned = _note_line_has_script(block, line_start, line_end)
            frag_it = block.begin()
            while not frag_it.atEnd():
                fragment = frag_it.fragment()
                frag_start = fragment.position() - block.position()
                frag_end = frag_start + fragment.length()

                overlap_start = max(frag_start, line_start)
                overlap_end = min(frag_end, line_end)

                if overlap_start < overlap_end:
                    text = block_utf16[overlap_start * 2 : overlap_end * 2].decode(
                        "utf-16-le"
                    )

                    if text:
                        run_parent = ET.Element("t") if positioned else t_el
                        _emit_note_run(
                            run_parent,
                            text,
                            overlap_start,
                            fragment,
                            layout,
                            default_font,
                            item,
                            item_scale,
                            s,
                            fonts,
                            colors,
                        )
                        if positioned:
                            result.extend(
                                _position_note_segments(
                                    t_el,
                                    run_parent,
                                    overlap_start,
                                    fragment,
                                    layout,
                                    item,
                                    ids,
                                    s,
                                    ox,
                                    oy,
                                )
                            )

                frag_it += 1

            if len(t_el) > 0:
                result.append(t_el)

        block = block.next()

    return result


def _note_line_has_script(block: QTextBlock, start: int, end: int) -> bool:
    from PyQt6.QtGui import QTextCharFormat

    fragments = block.begin()
    while not fragments.atEnd():
        fragment = fragments.fragment()
        position = fragment.position() - block.position()
        if position < end and position + fragment.length() > start:
            if fragment.charFormat().verticalAlignment() in (
                QTextCharFormat.VerticalAlignment.AlignSubScript,
                QTextCharFormat.VerticalAlignment.AlignSuperScript,
            ):
                return True
        fragments += 1
    return False


def _position_note_segments(
    template: ET.Element,
    parent: ET.Element,
    start: int,
    fragment: QTextFragment,
    layout: QTextLayout,
    item: QGraphicsTextItem,
    ids: _IdAllocator,
    scale: float,
    ox: float,
    oy: float,
) -> list[ET.Element]:
    """Keep editable script faces at the common renderer's shaped origins.

    Native script faces paint at 3/4 size. Subscript shifts by the full-size
    descent; superscript by -(em - descent)/2 (ADR 0053). Each run gets an
    explicit origin so a consumer cannot reflow the following normal text.
    """
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QGlyphRun

    from chemvas.features.annotations import atom_label_baseline_offset
    from chemvas.ui.canvas.graphics_items import note_fragment_baseline_shift

    elements: list[ET.Element] = []
    item_scale = math.hypot(item.sceneTransform().m11(), item.sceneTransform().m12())
    for segment in parent:
        length = len((segment.text or "").encode("utf-16-le")) // 2
        runs = layout.glyphRuns(start, length)
        positions = [p for run in runs for p in run.positions()]
        if not positions or any(
            run.flags()
            & (
                QGlyphRun.GlyphRunFlag.RightToLeft
                | QGlyphRun.GlyphRunFlag.SplitLigature
            )
            for run in runs
        ):
            raise CdxmlUnsupportedObjectError(
                "note", str(item.data(3) or "?"), "script glyph origin is ambiguous"
            )
        raw = runs[0].rawFont()
        if any(run.rawFont() != raw for run in runs) or any(
            not math.isclose(p.y(), positions[0].y(), abs_tol=1e-6) for p in positions
        ):
            raise CdxmlUnsupportedObjectError(
                "note", str(item.data(3) or "?"), "script glyph baseline is ambiguous"
            )
        native_size = float(segment.get("size", "0")) / (item_scale * scale)
        native_descent = raw.descent() * native_size / raw.pixelSize()
        face = int(segment.get("face", "0"))
        native_shift = 0.0
        if face & _FACE_SUBSCRIPT:
            native_shift = native_descent
        elif face & _FACE_SUPERSCRIPT:
            native_shift = -atom_label_baseline_offset(native_size, native_descent)
        point = layout.position() + QPointF(
            min(p.x() for p in positions),
            positions[0].y()
            + note_fragment_baseline_shift(fragment.charFormat(), raw)
            - native_shift,
        )
        scene_point = item.mapToScene(point)
        text = ET.Element("t", template.attrib)
        text.set("id", str(ids.next()))
        text.set(
            "p",
            _pt_attr(
                _scale_coord(scene_point.x(), ox, scale),
                _scale_coord(scene_point.y(), oy, scale),
            ),
        )
        text.append(segment)
        elements.append(text)
        start += length
    return elements


def _note_font_segments(
    layout: QTextLayout, start: int, text: str, object_id: str, weight: int
) -> list[tuple[str, str, float]]:
    from PyQt6.QtGui import QFont, QGlyphRun

    length = len(text.encode("utf-16-le")) // 2
    runs = layout.glyphRuns(start, length)
    keys: set[tuple[str, float]] = set()
    for run in runs:
        raw = run.rawFont()
        key = (raw.familyName(), float(raw.pixelSize()))
        if not key[0] or not math.isfinite(key[1]) or key[1] <= 0:
            raise CdxmlUnsupportedObjectError(
                "note", object_id, "painted glyph font is unavailable"
            )
        if raw.style() != QFont.Style.StyleNormal or int(raw.weight()) != weight:
            raise CdxmlUnsupportedObjectError(
                "note",
                object_id,
                "painted fallback font face differs from text formatting",
            )
        keys.add(key)
        for glyph in run.glyphIndexes():
            if glyph == 0:
                raise CdxmlUnsupportedObjectError(
                    "note", object_id, "painted glyph maps to index 0 (.notdef)"
                )
    if not keys:
        raise CdxmlUnsupportedObjectError(
            "note", object_id, "painted glyph runs are unavailable"
        )
    if len(keys) == 1:
        family, pixel_size = next(iter(keys))
        if not text.isspace() and all(
            run.rawFont().pathForGlyph(glyph).isEmpty()
            for run in runs
            for glyph in run.glyphIndexes()
        ):
            raise CdxmlUnsupportedObjectError(
                "note", object_id, "painted glyph outlines are unavailable"
            )
        return [(text, family, pixel_size)]
    if length != len(text):
        raise CdxmlUnsupportedObjectError(
            "note", object_id, "mixed fallback surrogates have no proved mapping"
        )
    result: list[tuple[str, str, float]] = []
    previous_position: QPointF | None = None
    for index, character in enumerate(text):
        character_runs = layout.glyphRuns(start + index, 1)
        if len(character_runs) != 1 or len(character_runs[0].glyphIndexes()) != 1:
            raise CdxmlUnsupportedObjectError(
                "note", object_id, "mixed fallback glyph cluster mapping is ambiguous"
            )
        run = character_runs[0]
        if run.flags() & QGlyphRun.GlyphRunFlag.SplitLigature:
            raise CdxmlUnsupportedObjectError(
                "note", object_id, "mixed fallback split ligature has no proved mapping"
            )
        raw = run.rawFont()
        position = run.positions()[0]
        if previous_position is not None and (
            position.x() <= previous_position.x()
            or not math.isclose(position.y(), previous_position.y(), abs_tol=1e-6)
        ):
            raise CdxmlUnsupportedObjectError(
                "note",
                object_id,
                "mixed fallback glyph positions have no proved mapping",
            )
        previous_position = position
        family, pixel_size = raw.familyName(), float(raw.pixelSize())
        if (
            not character.isspace()
            and raw.pathForGlyph(run.glyphIndexes()[0]).isEmpty()
        ):
            raise CdxmlUnsupportedObjectError(
                "note", object_id, "painted glyph outlines are unavailable"
            )
        if result and result[-1][1:] == (family, pixel_size):
            result[-1] = (result[-1][0] + character, family, pixel_size)
        else:
            result.append((character, family, pixel_size))
    return result


def _emit_note_run(
    t_el: ET.Element,
    text: str,
    text_start: int,
    fragment: QTextFragment,
    layout: QTextLayout,
    default_font: QFont,
    item: QGraphicsTextItem,
    item_scale: float,
    s: float,
    fonts: _FontTable,
    colors: _ColorTable,
) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QTextCharFormat

    fmt = fragment.charFormat()
    frag_font = fmt.font().resolve(default_font)

    segments = _note_font_segments(
        layout, text_start, text, str(item.data(3) or "?"), int(frag_font.weight())
    )

    brush = fmt.foreground()
    if brush.style() == Qt.BrushStyle.NoBrush:
        frag_color = item.defaultTextColor()
    else:
        frag_color = brush.color()

    if frag_color.alpha() < 255:
        raise CdxmlUnsupportedObjectError(
            "note",
            str(item.data(3) or "?"),
            "translucent text colour cannot be represented in CDXML",
        )

    color_hex = frag_color.name()
    # Text runs record their literal painted color. Native SaveAs elides the
    # default foreground index 3; absolute black/white indexes keep the authored
    # literal choice explicit without relying on the reader's default scope.
    color_ref = {"#000000": "0", "#ffffff": "1"}.get(color_hex)
    if color_ref is None:
        color_ref = str(colors.reference(color_hex))

    face = _FACE_BOLD if frag_font.bold() else 0
    alignment = fmt.verticalAlignment()
    if alignment == QTextCharFormat.VerticalAlignment.AlignSubScript:
        face |= _FACE_SUBSCRIPT
    elif alignment == QTextCharFormat.VerticalAlignment.AlignSuperScript:
        face |= _FACE_SUPERSCRIPT
    script_scale = _NATIVE_SCRIPT_SCALE if face & 96 else 1.0

    for run_text, family, pixel_size in segments:
        s_el = ET.SubElement(t_el, "s")
        s_el.set("font", str(fonts.id_for(family)))
        s_el.set("size", _font_size_attr(pixel_size * item_scale * s / script_scale))
        s_el.set("color", color_ref)
        if face:
            s_el.set("face", str(face))
        s_el.text = _validate_xml_text(run_text, "note", str(item.data(3) or "?"))
