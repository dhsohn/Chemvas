"""Layout pieces shared by the dialogs, so they all line up the same way."""

from __future__ import annotations

from typing import TYPE_CHECKING, override

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLayout,
    QVBoxLayout,
    QWidget,
)

from chemvas.shell.palette import PALETTE

if TYPE_CHECKING:
    from PyQt6.QtGui import QFocusEvent

DIALOG_MARGIN = 18
DIALOG_SPACING = 14
_COLUMN_SPACING = 14
_ROW_SPACING = 8


class TrimmedDoubleSpinBox(QDoubleSpinBox):
    """A decimal field that shows ``120`` rather than ``120.0000``.

    Only the text is shortened; the value keeps every decimal the field allows.
    """

    _was_focused = False

    @override
    def focusInEvent(self, event: QFocusEvent | None) -> None:
        super().focusInEvent(event)
        # A dialog may open on this field: on macOS, focus skips check boxes and
        # buttons. Qt selects the number for Tab but not for an opening dialog.
        if (
            not self._was_focused
            and event is not None
            and event.reason() != Qt.FocusReason.MouseFocusReason
        ):
            self.selectAll()
        self._was_focused = True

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
    # macOS would set the labels flush right and centre the whole form.
    rows.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    rows.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    rows.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return rows


def level_fields(rows: QFormLayout) -> None:
    """Give the fields of a finished form the height of the tallest one.

    How much a number field and a list differ depends on the platform.
    """
    items = (
        rows.itemAt(row, QFormLayout.ItemRole.FieldRole)
        for row in range(rows.rowCount())
    )
    fields = [
        field
        for item in items
        if item is not None and (field := item.widget()) is not None
    ]
    for field in fields:
        field.ensurePolished()
    height = max(field.sizeHint().height() for field in fields)
    for field in fields:
        field.setMinimumHeight(height)


def align_checkbox(check: QCheckBox) -> None:
    """Line the box up with the labels above and below it.

    macOS otherwise shifts it to where a native, unstyled box would line up.
    """
    check.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect)


def color_icon(widget: QWidget, color_name: str, size: int) -> QIcon:
    """Draw the color with a neutral outline so white and dark stay visible."""
    ratio = widget.devicePixelRatioF()
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(QColor(PALETTE["text_faint"]))
    painter = QPainter(pixmap)
    painter.fillRect(1, 1, size - 2, size - 2, QColor(color_name))
    painter.end()
    return QIcon(pixmap)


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
    "align_checkbox",
    "apply_dialog_margins",
    "color_icon",
    "dialog_column",
    "focus_for_typing",
    "form_rows",
    "level_fields",
    "secondary_label",
]
