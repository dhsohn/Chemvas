"""Edit the existing document-wide note box and line-spacing settings."""

from __future__ import annotations

from functools import partial
from typing import cast

from PyQt6.QtCore import QSize
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QPushButton,
)

from chemvas.shell.palette import PALETTE
from chemvas.ui.dialogs.dialog_layout import (
    TrimmedDoubleSpinBox,
    align_checkbox,
    dialog_column,
    form_rows,
    secondary_label,
)

_SWATCH_SIZE = 16
_MAXIMUM = 1_000_000.0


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
        layout.addWidget(
            secondary_label(
                "Applies to every note in this document, including new notes. "
                "Character formatting is unchanged. Lengths are in canvas units.",
                self,
            )
        )
        rows = form_rows()
        layout.addLayout(rows)
        self._add_check(rows, "note_box_enabled", "Background fill")
        self._add_color(rows, "note_box_color", "Fill color")
        self._add_number(rows, "note_box_alpha", "Fill opacity", (0.0, 1.0), 0.1)
        self._add_check(rows, "note_border_enabled", "Border")
        self._add_color(rows, "note_border_color", "Border color")
        self._add_number(
            rows, "note_border_width", "Border width", (0.5, _MAXIMUM), 0.5
        )
        self._add_number(rows, "note_padding", "Padding", (2.0, _MAXIMUM), 0.5)
        self._add_number(
            rows, "text_line_spacing", "Line spacing multiplier", (0.8, _MAXIMUM), 0.1
        )
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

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
        button.setIcon(self._swatch_icon(button, color))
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
        spin.setValue(float(cast("float", self._values[name])))
        self.numbers[name] = spin
        self._initial_numbers[name] = spin.value()
        rows.addRow(label, spin)

    def _choose_color(self, name: str, title: str) -> None:
        color = QColorDialog.getColor(QColor(str(self._values[name])), self, title)
        if color.isValid():
            self._values[name] = color.name()
            button = self.colors[name]
            button.setText(color.name())
            button.setIcon(self._swatch_icon(button, color.name()))

    @staticmethod
    def _swatch_icon(button: QPushButton, color_name: str) -> QIcon:
        """Draw the color with a neutral outline so white and dark stay visible."""
        ratio = button.devicePixelRatioF()
        pixmap = QPixmap(round(_SWATCH_SIZE * ratio), round(_SWATCH_SIZE * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(QColor(PALETTE["text_faint"]))
        painter = QPainter(pixmap)
        painter.fillRect(1, 1, _SWATCH_SIZE - 2, _SWATCH_SIZE - 2, QColor(color_name))
        painter.end()
        return QIcon(pixmap)

    def appearance_values(self) -> dict[str, object]:
        values = dict(self._values)
        for name, check in self.checks.items():
            values[name] = check.isChecked()
        for name, spin in self.numbers.items():
            # Accepting displayed rounding or a clipped imported value is a no-op.
            if spin.value() != self._initial_numbers[name]:
                values[name] = spin.value()
        return values


__all__ = ["NoteAppearanceDialog"]
