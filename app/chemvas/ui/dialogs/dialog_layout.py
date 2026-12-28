"""Layout pieces shared by the dialogs, so they all line up the same way."""

from __future__ import annotations

from typing import TYPE_CHECKING, override

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QLabel,
    QLayout,
    QScrollArea,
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


def finish_settings_dialog(dialog: QDialog, contents: QVBoxLayout) -> None:
    """Fit a settings form to the screen while keeping OK and Cancel visible."""
    layout = dialog_column(dialog)
    body = QWidget(dialog)
    body.setLayout(contents)
    contents.setContentsMargins(0, 0, 0, 0)
    contents.setSpacing(layout.spacing())
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
        dialog,
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    # Keep the action row reachable even when large fonts fill the screen.
    dialog.ensurePolished()
    screen = dialog.screen()
    margins = layout.contentsMargins()
    if screen is not None:
        available = screen.availableGeometry().size() - QSize(32, 60)
        available -= QSize(
            margins.left() + margins.right(),
            margins.top()
            + margins.bottom()
            + layout.spacing()
            + buttons.sizeHint().height(),
        )
    else:
        available = body.sizeHint()
    needs_scroll = available.boundedTo(body.sizeHint()) != body.sizeHint()
    if not needs_scroll:
        layout.addWidget(body)
    else:
        scroll = QScrollArea(dialog)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        bar = scroll.verticalScrollBar()
        extra_width = bar.sizeHint().width() if bar is not None else 0
        preferred = body.sizeHint() + QSize(extra_width, 0)
        scroll.setMinimumSize(available.boundedTo(preferred))
        layout.addWidget(scroll)
    layout.addWidget(buttons)
    if needs_scroll:
        dialog.resize(dialog.minimumSizeHint())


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
    "finish_settings_dialog",
    "focus_for_typing",
    "form_rows",
    "level_fields",
    "secondary_label",
]
