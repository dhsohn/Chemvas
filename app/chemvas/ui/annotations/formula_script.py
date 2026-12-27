"""Subscript the counts of the formulas in a rich-text document."""

from __future__ import annotations

import re

from PyQt6.QtCore import QMimeData, Qt
from PyQt6.QtGui import QInputMethodEvent, QKeyEvent, QTextCharFormat, QTextCursor

from chemvas.features.annotations import formula_count_spans

_SUBSCRIPT = QTextCharFormat.VerticalAlignment.AlignSubScript
_SUPERSCRIPT = QTextCharFormat.VerticalAlignment.AlignSuperScript


def reset_formula_typing(
    cursor: QTextCursor, source: QKeyEvent | QInputMethodEvent | QMimeData | str | None
) -> bool:
    """Return to the baseline when continuing text after a formula count.

    Moving the caret back to MnO₂ restores Qt's subscript typing format.
    Leave it in place for more digits, selections and non-formula scripts.
    """
    if source is None or cursor.hasSelection():
        return False
    typing = cursor.charFormat()
    if typing.verticalAlignment() != _SUBSCRIPT:
        return False
    if isinstance(source, str):
        text = source
    elif isinstance(source, QInputMethodEvent):
        # Preedit may be cancelled or replaced. Wait for a committed character.
        text = source.commitString()
    elif isinstance(source, QKeyEvent) and source.key() in (
        Qt.Key.Key_Return,
        Qt.Key.Key_Enter,
    ):
        text = "\n"
    else:
        text = source.text()
    if (
        not text
        or text[0].isdecimal()
        or not (text[0].isprintable() or text[0].isspace())
    ):
        return False
    if not _after_formula_count(cursor):
        return False
    typing.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignNormal)
    cursor.setCharFormat(typing)
    return True


def paste_formula_continuation(cursor: QTextCursor, source: QMimeData) -> bool:
    """Split plain text like "0, rt" after a count, as typing it would."""
    if cursor.hasSelection() or cursor.charFormat().verticalAlignment() != _SUBSCRIPT:
        return False
    text = source.text()
    digits = re.match(r"\d+", text)
    if not digits or digits.end() == len(text) or not _after_formula_count(cursor):
        return False
    baseline = cursor.charFormat()
    baseline.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignNormal)
    cursor.beginEditBlock()
    try:
        cursor.insertText(digits.group())
        cursor.insertText(text[digits.end() :], baseline)
    finally:
        cursor.endEditBlock()
    return True


def _after_formula_count(cursor: QTextCursor) -> bool:
    # Translate Qt's UTF-16 position to the Python offsets of this paragraph.
    prefix = QTextCursor(cursor)
    prefix.movePosition(
        QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor
    )
    caret = len(prefix.selectedText())
    return any(end == caret for _, end in formula_count_spans(cursor.block().text()))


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
        if typing.verticalAlignment() == _SUBSCRIPT and _after_formula_count(cursor):
            typing.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignNormal)
        cursor.setCharFormat(typing)


def _utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


__all__ = [
    "paste_formula_continuation",
    "reset_formula_typing",
    "subscript_formula_counts",
]
