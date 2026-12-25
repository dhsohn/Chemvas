"""Questions answered by a named action, and the cursor shown while it runs."""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QMessageBox

if TYPE_CHECKING:
    from collections.abc import Iterator

    from PyQt6.QtWidgets import QWidget


@contextmanager
def wait_cursor() -> Iterator[None]:
    """Show work in progress around file I/O; never hold it across a dialog."""
    QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        QGuiApplication.restoreOverrideCursor()


def confirm_action(
    message_box: type[QMessageBox],
    parent: QWidget | None,
    title: str,
    text: str,
    action: str,
    *,
    default_action: bool = False,
) -> bool:
    """Ask a question answered by the named action or Cancel."""
    box = message_box(parent)
    try:
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        accept = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(accept if default_action else cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is accept
    finally:
        box.deleteLater()


__all__ = ["confirm_action", "wait_cursor"]
