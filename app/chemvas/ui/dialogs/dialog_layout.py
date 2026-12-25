"""Layout pieces shared by the dialogs, so they all line up the same way."""

from __future__ import annotations

from typing import override

from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLayout,
    QVBoxLayout,
    QWidget,
)

DIALOG_MARGIN = 18
DIALOG_SPACING = 14
_COLUMN_SPACING = 14
_ROW_SPACING = 8


class TrimmedDoubleSpinBox(QDoubleSpinBox):
    """A decimal field that shows ``120`` rather than ``120.0000``.

    Only the text is shortened; the value keeps every decimal the field allows.
    """

    @override
    def textFromValue(self, v: float) -> str:
        text = super().textFromValue(v)
        point = self.locale().decimalPoint()
        return text.rstrip("0").removesuffix(point) if point in text else text


def dialog_column(dialog: QDialog) -> QVBoxLayout:
    """Install the outer column every dialog places its sections in."""
    column = QVBoxLayout(dialog)
    apply_dialog_margins(column)
    return column


def apply_dialog_margins(layout: QLayout) -> None:
    layout.setContentsMargins(
        DIALOG_MARGIN, DIALOG_MARGIN, DIALOG_MARGIN, DIALOG_MARGIN
    )
    layout.setSpacing(DIALOG_SPACING)


def form_rows() -> QFormLayout:
    """Return a form whose labels share one column left of full-width fields."""
    rows = QFormLayout()
    rows.setContentsMargins(0, 0, 0, 0)
    rows.setHorizontalSpacing(_COLUMN_SPACING)
    rows.setVerticalSpacing(_ROW_SPACING)
    rows.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return rows


def secondary_label(text: str = "", parent: QWidget | None = None) -> QLabel:
    """Return a wrapped label for explanations, quieter than the field labels."""
    label = QLabel(text, parent)
    label.setWordWrap(True)
    label.setProperty("secondary", True)
    return label


def focus_for_typing(field: QAbstractSpinBox) -> None:
    """Open the dialog on ``field`` with its number selected.

    A dialog hands focus to its first field without selecting the content, so
    typing would add digits to the old number instead of replacing it.
    """
    field.setFocus()
    field.selectAll()


__all__ = [
    "TrimmedDoubleSpinBox",
    "apply_dialog_margins",
    "dialog_column",
    "focus_for_typing",
    "form_rows",
    "secondary_label",
]
