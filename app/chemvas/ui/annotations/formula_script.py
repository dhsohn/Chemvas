"""Subscript the counts of the formulas in a rich-text document."""

from __future__ import annotations

from PyQt6.QtGui import QTextCharFormat, QTextCursor

from chemvas.features.annotations import formula_count_spans

_SUBSCRIPT = QTextCharFormat.VerticalAlignment.AlignSubScript
_SUPERSCRIPT = QTextCharFormat.VerticalAlignment.AlignSuperScript


def subscript_formula_counts(cursor: QTextCursor) -> None:
    """Format the counts in the cursor's selection, or in the whole text.

    The words around a selection still decide what is a formula. Superscripts,
    such as a charge, stay. All changes are one step of the text's own Undo, and
    text typed at a cursor after a count goes on in the normal position; an editor
    has to take the cursor back for that.
    """
    document = cursor.document()
    if document is None:
        raise RuntimeError("cannot format text without its document")
    text = document.toPlainText()
    if cursor.hasSelection():
        first, last = cursor.selectionStart(), cursor.selectionEnd()
    else:
        first, last = 0, document.characterCount()
    typing = cursor.charFormat()
    subscript = QTextCharFormat()
    subscript.setVerticalAlignment(_SUBSCRIPT)
    work = QTextCursor(cursor)
    work.beginEditBlock()
    try:
        for start, end in formula_count_spans(text):
            for index in range(start, end):
                # Qt counts UTF-16 units, so an emoji before it shifts a digit.
                position = _utf16_length(text[:index])
                if not first <= position < last:
                    continue
                work.setPosition(position)
                work.setPosition(position + 1, QTextCursor.MoveMode.KeepAnchor)
                if work.charFormat().verticalAlignment() not in (
                    _SUBSCRIPT,
                    _SUPERSCRIPT,
                ):
                    work.mergeCharFormat(subscript)
    finally:
        work.endEditBlock()
    if not cursor.hasSelection():
        caret = cursor.position()
        if typing.verticalAlignment() == _SUBSCRIPT and any(
            _utf16_length(text[:end]) == caret
            for _start, end in formula_count_spans(text)
        ):
            typing.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignNormal)
        cursor.setCharFormat(typing)


def _utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


__all__ = ["subscript_formula_counts"]
