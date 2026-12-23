"""A small, reusable dialog for choosing one page of a multipage CDXML file."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


def prompt_cdxml_page(
    parent: QWidget | None,
    *,
    title: str,
    message: str,
    labels: Sequence[str],
    accept_text: str,
) -> int | None:
    """Return the zero-based index of the chosen page, or ``None`` if cancelled."""
    dialog = QDialog(parent)
    dialog.setObjectName("cdxmlPageDialog")
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)

    prompt = QLabel(message)
    prompt.setWordWrap(True)
    layout.addWidget(prompt)

    page_list = QListWidget()
    page_list.setObjectName("cdxmlPageList")
    page_list.addItems(list(labels))
    if labels:
        page_list.setCurrentRow(0)
    page_list.itemDoubleClicked.connect(lambda _item: dialog.accept())
    layout.addWidget(page_list)

    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    accept_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
    if accept_button is not None:
        accept_button.setText(accept_text)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    row = page_list.currentRow()
    return row if row >= 0 else None


__all__ = ["prompt_cdxml_page"]
