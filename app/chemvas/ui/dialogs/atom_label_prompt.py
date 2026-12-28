"""Ask for the symbol of one atom."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLineEdit

from chemvas.ui.dialogs.dialog_layout import dialog_column, form_rows

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QWidget


def prompt_atom_symbol(parent: QWidget | None, initial: str) -> str | None:
    """Return the text as typed, or ``None`` when the dialog is cancelled."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Atom Label")
    layout = dialog_column(dialog)
    rows = form_rows()
    layout.addLayout(rows)
    field = QLineEdit(initial, dialog)
    field.setMinimumWidth(180)
    field.selectAll()
    rows.addRow("Atom or group", field)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
        dialog,
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    # The entire label is selected on open. Show what typing would replace.
    screen = dialog.screen()
    if initial and screen is not None:
        dialog.adjustSize()
        extra = field.fontMetrics().horizontalAdvance(field.text()) + 24 - field.width()
        if extra > 0:
            limit = screen.availableGeometry().width() - 32
            dialog.resize(min(dialog.width() + extra, limit), dialog.height())
    field.setFocus()
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return field.text()


__all__ = ["prompt_atom_symbol"]
