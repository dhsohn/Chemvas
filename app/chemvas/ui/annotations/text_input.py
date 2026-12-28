"""Input-method editing shared by notes and reaction labels."""

from __future__ import annotations

from typing import TYPE_CHECKING

from chemvas.ui.annotations.formula_script import (
    formula_replacement_format,
    insert_formula_text,
    reset_formula_typing,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from PyQt6.QtGui import QInputMethodEvent, QTextCharFormat, QTextCursor


class TextInputMethod:
    def __init__(self) -> None:
        self._replacement: tuple[int, int] | None = None
        self._replacement_format: QTextCharFormat | None = None

    def apply(
        self,
        event: QInputMethodEvent,
        cursor: QTextCursor,
        set_cursor: Callable[[QTextCursor], None],
        deliver: Callable[[QInputMethodEvent], None],
    ) -> None:
        # Qt deletes the selected text at the first preedit. The first
        # committed syllable may arrive several input events later.
        document = cursor.document()
        assert document is not None
        layout = cursor.block().layout()
        continuing = (
            self._replacement == (document.revision(), cursor.position())
            and not cursor.hasSelection()
            and layout is not None
            and bool(layout.preeditAreaText())
            and document.isUndoAvailable()
        )
        replacement_format = self._replacement_format if continuing else None
        self._replacement = None
        self._replacement_format = None
        starting = cursor.hasSelection() and not event.commitString()
        if starting and event.preeditString():
            replacement_format = formula_replacement_format(cursor)
        previous_steps = document.availableUndoSteps()
        join = continuing and bool(event.commitString())
        if join:
            cursor.joinPreviousEditBlock()
        try:
            if insert_formula_text(
                cursor,
                event,
                replacement_format=replacement_format,
                finish_preedit=deliver,
            ):
                set_cursor(cursor)
                event.accept()
            else:
                if reset_formula_typing(cursor, event):
                    set_cursor(cursor)
                deliver(event)
        finally:
            if join:
                cursor.endEditBlock()

        # Do not leave an edit block open between events. Cancelling,
        # moving the caret or changing the document breaks the association.
        removed = starting and document.availableUndoSteps() > previous_steps
        if event.preeditString() and (continuing or removed):
            self._replacement = (document.revision(), cursor.position())
            if not event.commitString():
                self._replacement_format = replacement_format
