"""Subscript the counts of the formulas in a rich-text document."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from PyQt6.QtCore import QMimeData, Qt
from PyQt6.QtGui import QInputMethodEvent, QKeyEvent, QTextCharFormat, QTextCursor

from chemvas.features.annotations import formula_count_spans
from chemvas.ui.annotations.text_selection import (
    selected_alignments,
    selected_text_blocks,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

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
    if not _in_or_after_formula_count(cursor):
        return False
    typing.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignNormal)
    cursor.setCharFormat(typing)
    return True


def insert_formula_text(
    cursor: QTextCursor,
    source: QKeyEvent | QInputMethodEvent | QMimeData | str | None,
    *,
    finish_preedit: Callable[[QInputMethodEvent], None] | None = None,
) -> bool:
    """Handle plain replacements touching a formula count, in either direction."""
    if source is None or cursor.hasComplexSelection():
        return False
    if isinstance(source, QKeyEvent):
        # Leave shortcuts, navigation, paragraph breaks and deletion to Qt.
        if not cursor.hasSelection() or source.modifiers() & ~(
            Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.KeypadModifier
        ):
            return False
        text = source.text()
        if not text.isprintable():
            return False
    elif isinstance(source, QInputMethodEvent):
        if (
            source.preeditString()
            or source.attributes()
            or source.replacementLength()
            or source.replacementStart()
        ):
            return False
        text = source.commitString()
    else:
        text = source if isinstance(source, str) else source.text()
    if not text:
        return False

    if cursor.hasSelection():
        # Qt can inherit the format at the active end or just before the
        # selection. Neither should turn all of a new reagent into a count.
        probe = QTextCursor(cursor)
        probe.setPosition(cursor.selectionStart())
        before = _on_count(probe)
        probe.movePosition(QTextCursor.MoveOperation.NextCharacter)
        first = _on_count(probe)
        fmt = probe.charFormat()
        probe.setPosition(cursor.selectionEnd())
        if not (before or first or _on_count(probe)):
            return False
        # A selected ionic charge next to a count has its own script.
        if fmt.verticalAlignment() == _SUPERSCRIPT and all(
            alignment == _SUPERSCRIPT for alignment in selected_alignments(cursor)
        ):
            cursor.insertText(text, fmt)
            return True
        count = first and cursor.selectedText().isdecimal()
    else:
        # A leading digit in "0, rt" extends the preceding count.
        if not text[0].isdecimal() or text.isdecimal() or not _on_count(cursor):
            return False
        fmt = cursor.charFormat()
        count = True

    digits = re.match(r"\d+", text) if count else None
    if not digits or digits.end() == len(text):
        if (
            not digits
            and fmt.verticalAlignment() != QTextCharFormat.VerticalAlignment.AlignNormal
        ):
            fmt.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignNormal)
        cursor.insertText(text, fmt)
        return True
    # A mixed commit may move into another paragraph. End composition in
    # its original block before our formatted insert bypasses Qt's commit.
    if finish_preedit is not None:
        layout = cursor.block().layout()
        if layout is not None and layout.preeditAreaText():
            finish_preedit(QInputMethodEvent())
    cursor.beginEditBlock()
    try:
        cursor.insertText(digits.group(), fmt)
        fmt.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignNormal)
        cursor.insertText(text[digits.end() :], fmt)
    finally:
        cursor.endEditBlock()
    return True


def _on_count(cursor: QTextCursor) -> bool:
    return (
        cursor.charFormat().verticalAlignment() == _SUBSCRIPT
        and _in_or_after_formula_count(cursor)
    )


def _in_or_after_formula_count(cursor: QTextCursor) -> bool:
    # Translate Qt's UTF-16 position to the Python offsets of this paragraph.
    prefix = QTextCursor(cursor)
    prefix.movePosition(
        QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor
    )
    caret = len(prefix.selectedText())
    return any(
        start < caret <= end
        for start, end in formula_count_spans(cursor.block().text())
    )


def subscript_formula_counts(cursor: QTextCursor) -> None:
    """Format the counts in the cursor's selection, or in the whole text.

    The words around a selection still decide what is a formula. Superscripts,
    such as a charge, stay. All changes are one step of the text's own Undo, and
    the editor takes the cursor back so another digit can extend a count.
    """
    selection = QTextCursor(cursor)
    if not selection.hasSelection():
        selection.select(QTextCursor.SelectionType.Document)
    typing = cursor.charFormat()
    subscript = QTextCharFormat()
    subscript.setVerticalAlignment(_SUBSCRIPT)
    work = QTextCursor(cursor)
    work.beginEditBlock()
    try:
        for position in _count_positions(selection):
            work.setPosition(position)
            work.setPosition(position + 1, QTextCursor.MoveMode.KeepAnchor)
            if work.charFormat().verticalAlignment() not in (_SUBSCRIPT, _SUPERSCRIPT):
                work.mergeCharFormat(subscript)
    finally:
        work.endEditBlock()
    if not cursor.hasSelection():
        # Read the formatted character, not the cached typing format.
        # reset_formula_typing returns non-digits to the baseline.
        probe = QTextCursor(cursor.document())
        probe.setPosition(cursor.position())
        if (
            _on_count(probe)
            and typing.verticalAlignment()
            == QTextCharFormat.VerticalAlignment.AlignNormal
        ):
            typing.setVerticalAlignment(_SUBSCRIPT)
        cursor.setCharFormat(typing)


def _count_positions(selection: QTextCursor) -> Iterator[int]:
    for block, first, last in selected_text_blocks(selection):
        text = block.text()
        previous = 0
        position = block.position()
        for start, end in formula_count_spans(text):
            # Advance in Qt's UTF-16 units once per gap. Counts themselves
            # contain only ASCII digits, each occupying exactly one unit.
            position += len(text[previous:start].encode("utf-16-le")) // 2
            previous = start
            if position >= last:
                break
            yield from range(max(first, position), min(last, position + end - start))


__all__ = [
    "insert_formula_text",
    "reset_formula_typing",
    "subscript_formula_counts",
]
