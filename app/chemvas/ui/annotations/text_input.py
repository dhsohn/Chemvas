"""Input-method editing shared by notes and reaction labels."""

from __future__ import annotations

from typing import TYPE_CHECKING

from chemvas.ui.annotations.formula_script import (
    insert_formula_text,
    reset_formula_typing,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from PyQt6.QtGui import QInputMethodEvent, QTextCursor


class TextInputMethod:
    def __init__(self) -> None:
        self._replacement: tuple[int, int] | None = None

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
        self._replacement = None
        starting = cursor.hasSelection() and not event.commitString()
        previous_steps = document.availableUndoSteps()
        join = continuing and bool(event.commitString())
        if join:
            cursor.joinPreviousEditBlock()
        try:
            if insert_formula_text(cursor, event, finish_preedit=deliver):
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
