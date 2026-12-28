"""Visual label editor backed by the existing arrow-label storage contract."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, override

from PyQt6.QtCore import QMimeData, pyqtSignal
from PyQt6.QtGui import (
    QFocusEvent,
    QInputMethodEvent,
    QKeyEvent,
    QKeySequence,
    QTextCharFormat,
    QTextCursor,
    QTextDocumentFragment,
)
from PyQt6.QtWidgets import QTextEdit

from chemvas.features.annotations import (
    LabelRun,
    parse_arrow_label,
    serialize_arrow_label,
)
from chemvas.ui.annotations.formula_script import (
    insert_formula_text,
    reset_formula_typing,
    subscript_formula_counts,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

_LOCAL_FRAGMENT = "chemvasArrowLabelFragment"
_ALIGNMENTS = {
    "normal": QTextCharFormat.VerticalAlignment.AlignNormal,
    "sub": QTextCharFormat.VerticalAlignment.AlignSubScript,
    "super": QTextCharFormat.VerticalAlignment.AlignSuperScript,
}


def _selected_alignments(
    cursor: QTextCursor,
) -> Iterator[QTextCharFormat.VerticalAlignment]:
    probe = QTextCursor(cursor)
    for position in range(cursor.selectionStart(), cursor.selectionEnd()):
        probe.setPosition(position + 1)
        # As in label_runs, the next block carries the line break's format.
        format_ = (
            probe.block().charFormat() if probe.atBlockStart() else probe.charFormat()
        )
        yield format_.verticalAlignment()


class ArrowLabelEditor(QTextEdit):
    focused = pyqtSignal()

    def __init__(self, source: str) -> None:
        super().__init__()
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)
        cursor = self.textCursor()
        for run in parse_arrow_label(source):
            format_ = QTextCharFormat()
            format_.setVerticalAlignment(_ALIGNMENTS[run.role])
            cursor.insertText(
                run.text.replace("\r\n", "\n").replace("\r", "\n"), format_
            )
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.setTextCursor(cursor)
        document = self.document()
        assert document is not None
        document.clearUndoRedoStacks()
        self._original = source
        self._initial_runs = self.label_runs()

    @override
    def focusInEvent(self, event: QFocusEvent | None) -> None:
        super().focusInEvent(event)
        self.focused.emit()

    @override
    def keyPressEvent(self, event: QKeyEvent | None) -> None:
        cursor = self.textCursor()
        if (
            event is not None
            and not self.isReadOnly()
            and insert_formula_text(cursor, event)
        ):
            self.setTextCursor(cursor)
            event.accept()
            return
        # Paste uses the clipboard text in insertFromMimeData. The shortcut's
        # own "v" would reset a formula count before we see the text.
        if (
            event is not None
            and not event.matches(QKeySequence.StandardKey.Paste)
            and reset_formula_typing(cursor, event)
        ):
            self.setTextCursor(cursor)
        super().keyPressEvent(event)

    @override
    def inputMethodEvent(self, event: QInputMethodEvent | None) -> None:
        cursor = self.textCursor()
        if (
            event is not None
            and not self.isReadOnly()
            and insert_formula_text(cursor, event)
        ):
            self.setTextCursor(cursor)
            event.accept()
            return
        if reset_formula_typing(cursor, event):
            self.setTextCursor(cursor)
        super().inputMethodEvent(event)

    @override
    def createMimeDataFromSelection(self) -> QMimeData | None:
        mime = super().createMimeDataFromSelection()
        cursor = self.textCursor()
        # Plain selections inherit the destination's typing format.
        if mime is not None and any(
            alignment in (_ALIGNMENTS["sub"], _ALIGNMENTS["super"])
            for alignment in _selected_alignments(cursor)
        ):
            # A Qt object property stays local to Chemvas. Keep the normal
            # clipboard formats for other apps without accepting external HTML.
            mime.setProperty(_LOCAL_FRAGMENT, cursor.selection())
        return mime

    @override
    def insertFromMimeData(self, source: QMimeData | None) -> None:
        cursor = self.textCursor()
        if source is not None:
            fragment = source.property(_LOCAL_FRAGMENT)
            if isinstance(fragment, QTextDocumentFragment) and not fragment.isEmpty():
                cursor.insertFragment(fragment)
                self.setTextCursor(cursor)
                return
            if insert_formula_text(cursor, source):
                self.setTextCursor(cursor)
                return
        if reset_formula_typing(cursor, source):
            self.setTextCursor(cursor)
        super().insertFromMimeData(source)

    def label_runs(self) -> tuple[LabelRun, ...]:
        runs: list[LabelRun] = []

        def append(text: str, format_: QTextCharFormat) -> None:
            if not text:
                return
            role = next(
                (
                    key
                    for key, value in _ALIGNMENTS.items()
                    if format_.verticalAlignment() == value
                ),
                "normal",
            )
            if runs and runs[-1].role == role:
                runs[-1] = LabelRun(runs[-1].text + text, role)
            else:
                runs.append(LabelRun(text, role))

        document = self.document()
        assert document is not None
        block = document.begin()
        while block.isValid():
            iterator: Any = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                if fragment.isValid():
                    append(
                        fragment.text().replace("\u2028", "\n"), fragment.charFormat()
                    )
                iterator += 1
            block = block.next()
            if block.isValid():
                append("\n", block.charFormat())
        return tuple(runs)

    def label_value(self) -> str:
        runs = self.label_runs()
        if runs == self._initial_runs:
            return self._original
        return serialize_arrow_label(runs)

    def subscript_formula_counts(self) -> None:
        cursor = self.textCursor()
        subscript_formula_counts(cursor)
        self.setTextCursor(cursor)

    def insert_symbol(self, symbol: str) -> None:
        cursor = self.textCursor()
        if not insert_formula_text(cursor, symbol):
            reset_formula_typing(cursor, symbol)
            cursor.insertText(symbol)
        self.setTextCursor(cursor)

    def toggle_script(self, role: str) -> None:
        cursor = self.textCursor()
        target = _ALIGNMENTS[role]
        if cursor.hasSelection():
            all_selected = all(
                value == target for value in _selected_alignments(cursor)
            )
        else:
            all_selected = self.currentCharFormat().verticalAlignment() == target
        format_ = QTextCharFormat()
        format_.setVerticalAlignment(_ALIGNMENTS["normal"] if all_selected else target)
        cursor.beginEditBlock()
        self.mergeCurrentCharFormat(format_)
        cursor.endEditBlock()
