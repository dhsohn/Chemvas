"""Subscript the counts of the formulas in a rich-text document."""

from __future__ import annotations

import re
import unicodedata
from sys import platform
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
_CHARGE_SIGNS = "+−–-"
_CHARGE = re.compile(rf"[0-9]*[{_CHARGE_SIGNS}]+")
_ION_END = re.compile(rf"(?:[A-Z][a-z]?|[)\]])({_CHARGE.pattern})$")


def _is_typing_text(text: str) -> bool:
    # Qt accepts space separators such as Option+Space (NBSP) as typed text.
    return bool(text) and all(
        char.isprintable() or unicodedata.category(char) == "Zs" for char in text
    )


def _formula_key_text(event: QKeyEvent) -> str:
    flags = Qt.KeyboardModifier
    modifiers = event.modifiers() & ~(flags.ShiftModifier | flags.KeypadModifier)
    if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
        return "\n" if not modifiers else ""
    text = event.text()
    if not modifiers:
        return text
    # Option types on macOS, where Ctrl+Alt represents Command+Option.
    # Elsewhere AltGr may arrive as Ctrl+Alt or as X11 GroupSwitch.
    altgr = (
        flags.AltModifier
        if platform == "darwin"
        else flags.ControlModifier | flags.AltModifier
    )
    if modifiers in (altgr, flags.GroupSwitchModifier) and _is_typing_text(text):
        return text
    return ""


def reset_formula_typing(
    cursor: QTextCursor, source: QKeyEvent | QInputMethodEvent | QMimeData | str | None
) -> bool:
    """Return to the baseline after a formula count or a signed ionic charge.

    Moving the caret back to MnO₂ restores Qt's subscript typing format.
    Leave it in place for more digits, selections and non-formula scripts.
    """
    if source is None or cursor.hasSelection():
        return False
    typing = cursor.charFormat()
    alignment = typing.verticalAlignment()
    if alignment not in (_SUBSCRIPT, _SUPERSCRIPT):
        return False
    if isinstance(source, str):
        text = source
    elif isinstance(source, QInputMethodEvent):
        # Preedit may be cancelled or replaced. Wait for a committed character.
        text = source.commitString()
    elif isinstance(source, QKeyEvent):
        text = _formula_key_text(source)
    else:
        text = source.text()
    if not text or not (text[0].isprintable() or text[0].isspace()):
        return False
    if alignment == _SUBSCRIPT:
        if text[0].isdecimal() or not _in_or_after_formula_count(cursor):
            return False
    elif text[0] in _CHARGE_SIGNS or not _after_ionic_charge(cursor):
        return False
    typing.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignNormal)
    cursor.setCharFormat(typing)
    return True


def _after_ionic_charge(
    cursor: QTextCursor, *, include_magnitude: bool = False
) -> bool:
    # Inspect the actual sign, since the toolbar can change the typing
    # format independently of the preceding character.
    prefix = QTextCursor(cursor.document())
    prefix.setPosition(cursor.position())
    if prefix.charFormat().verticalAlignment() != _SUPERSCRIPT:
        return False
    document = cursor.document()
    assert document is not None
    if (
        include_magnitude
        and cursor.position()
        and document.characterAt(cursor.position() - 1).isdecimal()
    ):
        # A selection may end on the 3 of Fe³⁺. Read through the sign
        # without extending the user's selection or changing its direction.
        end = cursor.position()
        while document.characterAt(end).isdecimal():
            end += 1
        if document.characterAt(end) in _CHARGE_SIGNS:
            prefix.setPosition(end + 1)
            if prefix.charFormat().verticalAlignment() != _SUPERSCRIPT:
                return False
    return _ends_in_ion(prefix)


def _ends_in_ion(cursor: QTextCursor, incoming: str = "") -> bool:
    """Test the paragraph prefix with any pending charge before inserting it."""
    prefix = QTextCursor(cursor)
    charge_end = prefix.position() + len(incoming)
    prefix.movePosition(
        QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor
    )
    ion = _ION_END.search(prefix.selectedText() + incoming)
    if ion is None:
        return False
    # In X^(n+1), the n is raised too. The matched digits and signs are
    # each one UTF-16 unit, even when the paragraph starts with an emoji.
    prefix.setPosition(charge_end - len(ion[1]))
    return prefix.charFormat().verticalAlignment() != _SUPERSCRIPT


def formula_replacement_format(cursor: QTextCursor) -> QTextCharFormat | None:
    """Capture the selected script before Qt removes it on the first preedit."""
    if not cursor.hasSelection() or cursor.hasComplexSelection():
        return None
    probe = QTextCursor(cursor)
    probe.setPosition(cursor.selectionStart())
    before = _on_count(probe)
    probe.movePosition(QTextCursor.MoveOperation.NextCharacter)
    first = _on_count(probe)
    fmt = probe.charFormat()
    probe.setPosition(cursor.selectionEnd())
    ends_on_charge = _after_ionic_charge(probe, include_magnitude=True)
    if (
        fmt.verticalAlignment() == _SUPERSCRIPT
        and (before or ends_on_charge)
        and all(alignment == _SUPERSCRIPT for alignment in selected_alignments(cursor))
    ):
        return fmt
    if not (before or first or ends_on_charge or _on_count(probe)):
        return None
    # A replacement for a whole reagent must not inherit the script at
    # the active end of the selection, regardless of selection direction.
    if not (first and cursor.selectedText().isdecimal()):
        fmt.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignNormal)
    return fmt


def insert_formula_text(
    cursor: QTextCursor,
    source: QKeyEvent | QInputMethodEvent | QMimeData | str | None,
    *,
    replacement_format: QTextCharFormat | None = None,
    finish_preedit: Callable[[QInputMethodEvent], None] | None = None,
) -> bool:
    """Handle plain replacements touching a formula count, in either direction."""
    if source is None or cursor.hasComplexSelection():
        return False
    if isinstance(source, QKeyEvent):
        # Leave shortcuts, navigation, paragraph breaks and deletion to Qt.
        if not cursor.hasSelection():
            return False
        text = _formula_key_text(source)
        if not _is_typing_text(text):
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
        replacement_format = formula_replacement_format(cursor)
        if replacement_format is None:
            return False
    if replacement_format is not None:
        fmt = replacement_format
        if fmt.verticalAlignment() == _SUPERSCRIPT:
            charge = _CHARGE.match(text)
            split = charge.end() if charge else len(text)
            if isinstance(source, QKeyEvent) and not charge and not text.isdecimal():
                # Only signs and magnitudes continue a selected ionic charge.
                split = 0
        else:
            digits = (
                re.match(r"\d+", text)
                if fmt.verticalAlignment() == _SUBSCRIPT
                else None
            )
            split = digits.end() if digits else 0
    elif cursor.charFormat().verticalAlignment() == _SUPERSCRIPT:
        # After deleting the sign in Fe³⁺, pasting "+, rt" restores only
        # the sign in superscript. Leave non-chemical exponents to Qt.
        charge = _CHARGE.match(text)
        if (
            not charge
            or charge.end() == len(text)
            or not _ends_in_ion(cursor, charge.group())
        ):
            return False
        fmt = cursor.charFormat()
        split = charge.end()
    else:
        # A leading digit in "0, rt" extends the preceding count.
        digits = re.match(r"\d+", text)
        if not digits or digits.end() == len(text) or not _on_count(cursor):
            return False
        fmt = cursor.charFormat()
        split = digits.end()

    # A formatted commit may move into another paragraph. End composition in
    # its original block before our formatted insert bypasses Qt's commit.
    if finish_preedit is not None:
        layout = cursor.block().layout()
        if layout is not None and layout.preeditAreaText():
            finish_preedit(QInputMethodEvent())
    if not split or split == len(text):
        if not split:
            fmt.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignNormal)
        cursor.insertText(text, fmt)
        return True
    cursor.beginEditBlock()
    try:
        cursor.insertText(text[:split], fmt)
        fmt.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignNormal)
        cursor.insertText(text[split:], fmt)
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
    "formula_replacement_format",
    "insert_formula_text",
    "reset_formula_typing",
    "subscript_formula_counts",
]
