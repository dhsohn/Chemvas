"""A small, reusable dialog for choosing one page of a multipage CDXML file."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
)

from chemvas.ui.dialogs.dialog_layout import dialog_column
from chemvas.ui.window.cdxml_page_preview import CdxmlPagePreview

if TYPE_CHECKING:
    from collections.abc import Sequence

    from PyQt6.QtWidgets import QWidget


def prompt_cdxml_page(
    parent: QWidget | None,
    *,
    title: str,
    message: str,
    labels: Sequence[str],
    accept_text: str,
    pages: Sequence[bytes] | None = None,
) -> int | None:
    """Return the zero-based index of the chosen page, or ``None`` if cancelled.

    ``pages`` holds the single-page documents behind ``labels``. When given, the
    selected page is previewed beside the list.
    """
    dialog = QDialog(parent)
    dialog.setObjectName("cdxmlPageDialog")
    dialog.setWindowTitle(title)
    layout = dialog_column(dialog)

    prompt = QLabel(message)
    prompt.setWordWrap(True)
    layout.addWidget(prompt)

    page_list = QListWidget()
    page_list.setObjectName("cdxmlPageList")
    page_list.addItems(list(labels))
    page_list.itemDoubleClicked.connect(lambda _item: dialog.accept())
    if pages is None:
        layout.addWidget(page_list)
    else:
        body = QHBoxLayout()
        body.addWidget(page_list, 1)
        preview = CdxmlPagePreview()
        body.addWidget(preview)
        layout.addLayout(body)

        def show_row(row: int) -> None:
            preview.show_page(pages[row] if 0 <= row < len(pages) else None)

        page_list.currentRowChanged.connect(show_row)
    if labels:
        page_list.setCurrentRow(0)

    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    accept_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
    if accept_button is not None:
        accept_button.setText(accept_text)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)

    try:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        row = page_list.currentRow()
        return row if row >= 0 else None
    finally:
        # The selection callback owns all page bytes until the dialog is deleted.
        dialog.deleteLater()


__all__ = ["prompt_cdxml_page"]
