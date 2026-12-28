"""Edit the existing document-wide note box and line-spacing settings."""

from __future__ import annotations

from functools import partial
from typing import cast

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from chemvas.ui.dialogs.dialog_layout import (
    TrimmedDoubleSpinBox,
    align_checkbox,
    color_icon,
    dialog_column,
    form_rows,
    level_fields,
    secondary_label,
)

_SWATCH_SIZE = 16
_MAXIMUM = 1_000_000.0
_PERCENT_ROWS = frozenset({"note_box_alpha"})
_DEPENDENT_ROWS = {
    "note_box_enabled": ("note_box_color", "note_box_alpha"),
    "note_border_enabled": ("note_border_color", "note_border_width"),
}


class NoteAppearanceDialog(QDialog):
    def __init__(self, values: dict[str, object], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Note Appearance")
        self._values = dict(values)
        self._initial_numbers: dict[str, float] = {}
        self.checks: dict[str, QCheckBox] = {}
        self.numbers: dict[str, QDoubleSpinBox] = {}
        self.colors: dict[str, QPushButton] = {}
        layout = dialog_column(self)
        body = QWidget(self)
        contents = QVBoxLayout(body)
        contents.setContentsMargins(0, 0, 0, 0)
        contents.setSpacing(layout.spacing())
        contents.addWidget(
            secondary_label(
                "Applies to every note in this document, including new notes. "
                "Character formatting is unchanged. Lengths are in canvas units.",
                self,
            )
        )
        rows = form_rows()
        contents.addLayout(rows)
        self._add_check(rows, "note_box_enabled", "Background fill")
        self._add_color(rows, "note_box_color", "Fill color")
        self._add_number(rows, "note_box_alpha", "Fill opacity", (0.0, 100.0), 5.0)
        self._add_check(rows, "note_border_enabled", "Border")
        self._add_color(rows, "note_border_color", "Border color")
        self._add_number(
            rows, "note_border_width", "Border width", (0.5, _MAXIMUM), 0.5
        )
        self._add_number(rows, "note_padding", "Padding", (2.0, _MAXIMUM), 0.5)
        self._add_number(
            rows, "text_line_spacing", "Line spacing multiplier", (0.8, _MAXIMUM), 0.1
        )
        level_fields(rows)
        for check_name, row_names in _DEPENDENT_ROWS.items():
            check = self.checks[check_name]
            for name in row_names:
                field = self.colors.get(name) or self.numbers[name]
                label = rows.labelForField(field)
                for widget in (field, label):
                    if widget is not None:
                        widget.setEnabled(check.isChecked())
                        check.toggled.connect(widget.setEnabled)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        # Keep the action row reachable even when large fonts fill the screen.
        self.ensurePolished()
        screen = self.screen()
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
            scroll = QScrollArea(self)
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
            self.resize(self.minimumSizeHint())

    def _add_check(self, rows: QFormLayout, name: str, label: str) -> None:
        check = QCheckBox(label, self)
        check.setChecked(cast("bool", self._values[name]))
        align_checkbox(check)
        self.checks[name] = check
        rows.addRow(check)

    def _add_color(self, rows: QFormLayout, name: str, label: str) -> None:
        color = str(self._values[name])
        button = QPushButton(color, self)
        button.setStyleSheet("text-align: left;")
        button.setIconSize(QSize(_SWATCH_SIZE, _SWATCH_SIZE))
        button.setIcon(color_icon(button, color, _SWATCH_SIZE))
        button.clicked.connect(partial(self._choose_color, name, label))
        self.colors[name] = button
        rows.addRow(label, button)

    def _add_number(
        self,
        rows: QFormLayout,
        name: str,
        label: str,
        limits: tuple[float, float],
        step: float,
    ) -> None:
        spin = TrimmedDoubleSpinBox(self)
        spin.setDecimals(4)
        spin.setRange(*limits)
        spin.setSingleStep(step)
        value = float(cast("float", self._values[name]))
        if name in _PERCENT_ROWS:
            spin.setSuffix(" %")
            value *= 100.0
        spin.setValue(value)
        self.numbers[name] = spin
        self._initial_numbers[name] = spin.value()
        rows.addRow(label, spin)

    def _choose_color(self, name: str, title: str) -> None:
        color = QColorDialog.getColor(QColor(str(self._values[name])), self, title)
        if color.isValid():
            self._values[name] = color.name()
            button = self.colors[name]
            button.setText(color.name())
            button.setIcon(color_icon(button, color.name(), _SWATCH_SIZE))

    def appearance_values(self) -> dict[str, object]:
        values = dict(self._values)
        for name, check in self.checks.items():
            values[name] = check.isChecked()
        for name, spin in self.numbers.items():
            # Accepting displayed rounding or a clipped imported value is a no-op.
            if spin.value() != self._initial_numbers[name]:
                values[name] = (
                    spin.value() / 100.0 if name in _PERCENT_ROWS else spin.value()
                )
        return values


__all__ = ["NoteAppearanceDialog"]
