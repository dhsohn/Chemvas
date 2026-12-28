"""Character ranges and paragraphs selected in Qt's rich text editors."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtGui import QTextCursor

if TYPE_CHECKING:
    from collections.abc import Iterator

    from PyQt6.QtGui import QTextBlock, QTextCharFormat


def _selection_ranges(cursor: QTextCursor) -> Iterator[tuple[int, int]]:
    if not cursor.hasComplexSelection():
        yield cursor.selectionStart(), cursor.selectionEnd()
        return

    # A rectangle of cells is discontinuous. Its two cursor positions can
    # include other columns and stop at the start of the final selected cell.
    table = cursor.currentTable()
    if table is None:
        return
    top, rows, left, columns = cursor.selectedTableCells()
    for row in range(top, top + rows):
        for column in range(left, left + columns):
            cell = table.cellAt(row, column)
            if cell.row() == row and cell.column() == column:
                # Include the final paragraph even when the cell is empty.
                yield (
                    cell.firstCursorPosition().position(),
                    cell.lastCursorPosition().position() + 1,
                )


def selected_text_blocks(cursor: QTextCursor) -> Iterator[tuple[QTextBlock, int, int]]:
    """Yield each selected block and its text range in document coordinates."""
    document = cursor.document()
    if document is None:
        raise RuntimeError("cannot format text without its document")
    for start, end in _selection_ranges(cursor):
        block = document.findBlock(start)
        while block.isValid() and block.position() < end:
            position = block.position()
            yield block, max(start, position), min(end, position + block.length() - 1)
            block = block.next()


def selected_alignments(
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
