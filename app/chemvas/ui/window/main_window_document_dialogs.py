from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from chemvas.domain.document.sheet import (
    CUSTOM_SHEET_SIZE,
    MAX_SHEET_MM,
    MIN_SHEET_MM,
    SHEET_SIZES_MM,
)
from chemvas.features.export import (
    DEFAULT_DPI,
    DPI_OPTIONS,
    EXPORT_BACKGROUNDS,
    EXPORT_FORMATS,
    EXPORT_SCOPES,
    EXPORT_SIZES,
    is_dpi_relevant,
    supports_minimum_font_check,
)
from chemvas.shell.toolbar_buttons import ArrowButton
from chemvas.ui.canvas.sheet_setup_logic import (
    SHEET_DIMENSION_DECIMALS,
    SHEET_DIMENSION_STEP_MM,
    SHEET_ORIENTATION_OPTIONS,
    SHEET_SETUP_TEXT,
    supported_sheet_sizes,
)
from chemvas.ui.dialogs.figure_export_preview import FigureExportPreview
from chemvas.ui.window.main_window_ports import active_canvas_or_none_for_window

if TYPE_CHECKING:
    from chemvas.ui.window.main_window_like import MainWindowLike


@dataclass(frozen=True, kw_only=True)
class FigureExportOptions:
    fmt: str
    sizing: str
    scope: str
    dpi: int
    background: str
    target_width_mm: float | None = None
    max_height_mm: float | None = None
    min_font_pt: float | None = None
    cdxml_label_bindings_path: str | None = None


@dataclass(frozen=True)
class _ExportLimitControls:
    width: QDoubleSpinBox
    height_check: QCheckBox
    height: QDoubleSpinBox
    font_check: QCheckBox
    font: QDoubleSpinBox

    def sync(self, *, sizing: str, fmt: str, scope: str) -> None:
        self.width.setEnabled(sizing == "custom")
        self.height.setEnabled(self.height_check.isChecked())
        font_available = supports_minimum_font_check(fmt, scope)
        self.font_check.setEnabled(font_available)
        if not font_available:
            self.font_check.setChecked(False)
        self.font.setEnabled(font_available and self.font_check.isChecked())


def _export_dimension_spin(
    name: str, *, value: float, maximum: float, suffix: str
) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setObjectName(name)
    spin.setRange(0.01, maximum)
    spin.setDecimals(2)
    spin.setValue(value)
    spin.setSuffix(suffix)
    spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return spin


def _add_export_limits(layout: QVBoxLayout) -> _ExportLimitControls:
    controls_layout = QGridLayout()
    controls_layout.setHorizontalSpacing(16)
    controls_layout.setVerticalSpacing(10)
    controls_layout.setColumnStretch(1, 1)
    layout.addLayout(controls_layout)
    width_label = QLabel("Custom width:")
    width = _export_dimension_spin(
        "exportWidthSpin", value=84.0, maximum=5080.0, suffix=" mm"
    )
    width_label.setBuddy(width)
    controls_layout.addWidget(width_label, 0, 0, Qt.AlignmentFlag.AlignVCenter)
    controls_layout.addWidget(width, 0, 1)
    height_check = QCheckBox("Maximum height")
    height_check.setObjectName("exportMaxHeightCheck")
    height = _export_dimension_spin(
        "exportMaxHeightSpin", value=240.0, maximum=5080.0, suffix=" mm"
    )
    controls_layout.addWidget(height_check, 1, 0, Qt.AlignmentFlag.AlignVCenter)
    controls_layout.addWidget(height, 1, 1)
    font_check = QCheckBox("Minimum font size")
    font_check.setObjectName("exportMinFontCheck")
    font = _export_dimension_spin(
        "exportMinFontSpin", value=6.0, maximum=1000.0, suffix=" pt"
    )
    controls_layout.addWidget(font_check, 2, 0, Qt.AlignmentFlag.AlignVCenter)
    controls_layout.addWidget(font, 2, 1)
    return _ExportLimitControls(width, height_check, height, font_check, font)


@dataclass(frozen=True)
class SheetSetupSelection:
    size: str
    orientation: str
    custom_size_mm: tuple[float, float] | None = None


def _add_action_row(
    dialog: QDialog, layout: QVBoxLayout, *, accept_label: str
) -> QPushButton:
    """Add accept/cancel buttons in the platform's native order.

    The labels stay explicit so a platform theme cannot rename or add
    mnemonics to them; the roles let ``QDialogButtonBox`` place them and wire
    Enter/Escape. The accept button is the dialog default regardless of where
    the platform lays it out.
    """
    buttons = QDialogButtonBox()
    accept_btn = QPushButton(accept_label)
    buttons.addButton(accept_btn, QDialogButtonBox.ButtonRole.AcceptRole)
    buttons.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    # A dialog only records its default once it owns the button; set earlier, the
    # first button in the platform's order takes Enter, which is Cancel on macOS.
    accept_btn.setDefault(True)
    return accept_btn


def _export_columns(
    dialog: QDialog,
) -> tuple[QVBoxLayout, QVBoxLayout, FigureExportPreview]:
    root = QVBoxLayout(dialog)
    columns = QHBoxLayout()
    root.addLayout(columns)
    controls = QWidget()
    controls.setMinimumWidth(390)
    layout = QVBoxLayout(controls)
    layout.setContentsMargins(0, 0, 0, 0)
    columns.addWidget(controls)
    preview_panel = FigureExportPreview()
    columns.addWidget(preview_panel, 1)

    return root, layout, preview_panel


def prompt_export_options(window: MainWindowLike) -> FigureExportOptions | None:
    dialog = QDialog(window)
    dialog.setWindowTitle("Export Figure")
    dialog.setStyleSheet(window.styleSheet())
    root, layout, preview_panel = _export_columns(dialog)

    layout.addWidget(QLabel("Format:"))
    format_combo = QComboBox()
    format_combo.setObjectName("exportFormatCombo")
    for label, fmt, _suffix in EXPORT_FORMATS:
        format_combo.addItem(label, fmt)
    format_combo.setCurrentIndex(
        max(0, format_combo.findData(window.runtime_state.last_export_format))
    )
    layout.addWidget(format_combo)

    layout.addWidget(QLabel("Size:"))
    size_combo = QComboBox()
    size_combo.setObjectName("exportSizeCombo")
    for label, value in EXPORT_SIZES:
        size_combo.addItem(label, value)
    layout.addWidget(size_combo)

    layout.addWidget(QLabel("Scope:"))
    scope_combo = QComboBox()
    scope_combo.setObjectName("exportScopeCombo")
    for label, value in EXPORT_SCOPES:
        scope_combo.addItem(label, value)
    layout.addWidget(scope_combo)

    layout.addWidget(QLabel("Background:"))
    background_combo = QComboBox()
    background_combo.setObjectName("exportBackgroundCombo")
    for label, value in EXPORT_BACKGROUNDS:
        background_combo.addItem(label, value)
    layout.addWidget(background_combo)

    dpi_label = QLabel("Resolution (DPI):")
    layout.addWidget(dpi_label)
    dpi_combo = QComboBox()
    dpi_combo.setObjectName("exportDpiCombo")
    for dpi_value in DPI_OPTIONS:
        dpi_combo.addItem(str(dpi_value), dpi_value)
    dpi_combo.setCurrentIndex(DPI_OPTIONS.index(DEFAULT_DPI))
    layout.addWidget(dpi_combo)

    limits = _add_export_limits(layout)
    previous = window.runtime_state.last_export_options
    if previous is not None:
        for combo, previous_value in (
            (size_combo, previous.sizing),
            (scope_combo, previous.scope),
            (background_combo, previous.background),
            (dpi_combo, previous.dpi),
        ):
            combo.setCurrentIndex(combo.findData(previous_value))
        if previous.target_width_mm is not None:
            limits.width.setValue(previous.target_width_mm)
        limits.height_check.setChecked(previous.max_height_mm is not None)
        if previous.max_height_mm is not None:
            limits.height.setValue(previous.max_height_mm)
        limits.font_check.setChecked(previous.min_font_pt is not None)
        if previous.min_font_pt is not None:
            limits.font.setValue(previous.min_font_pt)

    def sync_format_controls() -> None:
        fmt = format_combo.currentData()
        dpi_enabled = is_dpi_relevant(fmt)
        dpi_label.setEnabled(dpi_enabled)
        dpi_combo.setEnabled(dpi_enabled)
        limits.sync(
            sizing=size_combo.currentData(), fmt=fmt, scope=scope_combo.currentData()
        )

    format_combo.currentIndexChanged.connect(sync_format_controls)
    size_combo.currentIndexChanged.connect(sync_format_controls)
    scope_combo.currentIndexChanged.connect(sync_format_controls)
    limits.height_check.toggled.connect(sync_format_controls)
    limits.font_check.toggled.connect(sync_format_controls)
    sync_format_controls()

    export_btn = _add_action_row(dialog, root, accept_label="Export")

    def update_preview() -> None:
        export_btn.setEnabled(
            preview_panel.update_options(
                active_canvas_or_none_for_window(window),
                fmt=format_combo.currentData(),
                sizing=size_combo.currentData(),
                scope=scope_combo.currentData(),
                background=background_combo.currentData(),
                dpi=int(dpi_combo.currentData()),
                target_width_mm=limits.width.value()
                if size_combo.currentData() == "custom"
                else None,
                max_height_mm=limits.height.value()
                if limits.height_check.isChecked()
                else None,
                min_font_check=limits.font_check.isChecked(),
            )
        )

    for combo in (format_combo, size_combo, scope_combo, background_combo, dpi_combo):
        combo.currentIndexChanged.connect(update_preview)
    for spin in (limits.width, limits.height):
        spin.valueChanged.connect(update_preview)
    for check in (limits.height_check, limits.font_check):
        check.toggled.connect(update_preview)
    update_preview()

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    window.runtime_state.last_export_format = format_combo.currentData()
    options = FigureExportOptions(
        fmt=format_combo.currentData(),
        sizing=size_combo.currentData(),
        scope=scope_combo.currentData(),
        dpi=int(dpi_combo.currentData()),
        background=background_combo.currentData(),
        target_width_mm=limits.width.value()
        if size_combo.currentData() == "custom"
        else None,
        max_height_mm=limits.height.value()
        if limits.height_check.isChecked()
        else None,
        min_font_pt=limits.font.value() if limits.font_check.isChecked() else None,
    )
    window.runtime_state.last_export_options = options
    return options


def prompt_zoom_percent(
    window: MainWindowLike, current: int, *, minimum: int = 20, maximum: int = 500
) -> int | None:
    dialog = QDialog(window)
    dialog.setWindowTitle("Set Zoom")
    dialog.setStyleSheet(window.styleSheet())
    layout = QVBoxLayout(dialog)

    layout.addWidget(QLabel("Zoom (%):"))

    frame = QFrame()
    frame.setObjectName("spinFrame")
    frame_layout = QHBoxLayout(frame)
    frame_layout.setContentsMargins(2, 2, 2, 2)
    frame_layout.setSpacing(0)

    spin = QSpinBox()
    spin.setRange(minimum, maximum)
    spin.setValue(max(minimum, min(maximum, current)))
    spin.setSingleStep(10)
    spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
    spin.setMinimumWidth(90)
    spin.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    frame_layout.addWidget(spin)

    buttons_col = QVBoxLayout()
    buttons_col.setContentsMargins(0, 0, 0, 0)
    buttons_col.setSpacing(0)
    up_btn = ArrowButton("up")
    up_btn.setObjectName("spinUpButton")
    up_btn.setFixedSize(18, 14)
    down_btn = ArrowButton("down")
    down_btn.setObjectName("spinDownButton")
    down_btn.setFixedSize(18, 14)
    buttons_col.addWidget(up_btn)
    buttons_col.addWidget(down_btn)
    frame_layout.addLayout(buttons_col)

    layout.addWidget(frame)

    _add_action_row(dialog, layout, accept_label="OK")

    up_btn.clicked.connect(
        lambda: spin.setValue(min(maximum, spin.value() + spin.singleStep()))
    )
    down_btn.clicked.connect(
        lambda: spin.setValue(max(minimum, spin.value() - spin.singleStep()))
    )

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return spin.value()


def prompt_sheet_setup(
    window: MainWindowLike,
    *,
    current_size: str,
    current_orientation: str,
    current_custom_size_mm: tuple[float, float] | None = None,
) -> SheetSetupSelection | None:
    dialog = QDialog(window)
    dialog.setWindowTitle(SHEET_SETUP_TEXT["title"])
    dialog.setStyleSheet(window.styleSheet())
    layout = QVBoxLayout(dialog)

    layout.addWidget(QLabel(SHEET_SETUP_TEXT["size"]))

    size_combo = QComboBox()
    size_combo.setObjectName("sheetSizeCombo")
    size_combo.addItems(supported_sheet_sizes())
    size_index = size_combo.findText(current_size)
    if size_index >= 0:
        size_combo.setCurrentIndex(size_index)
    layout.addWidget(size_combo)

    layout.addWidget(QLabel(SHEET_SETUP_TEXT["orientation"]))

    orientation_combo = QComboBox()
    orientation_combo.setObjectName("sheetOrientationCombo")
    for value, label in SHEET_ORIENTATION_OPTIONS:
        orientation_combo.addItem(label, value)
        if value == current_orientation:
            orientation_combo.setCurrentIndex(orientation_combo.count() - 1)
    layout.addWidget(orientation_combo)

    dimensions = QFormLayout()
    dimensions.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    width = QDoubleSpinBox()
    width.setObjectName("sheetWidthSpin")
    height = QDoubleSpinBox()
    height.setObjectName("sheetHeightSpin")
    for spin in (width, height):
        spin.setRange(MIN_SHEET_MM, MAX_SHEET_MM)
        spin.setDecimals(SHEET_DIMENSION_DECIMALS)
        spin.setSingleStep(SHEET_DIMENSION_STEP_MM)
        spin.setSuffix(" mm")
    dimensions.addRow(SHEET_SETUP_TEXT["width"], width)
    dimensions.addRow(SHEET_SETUP_TEXT["height"], height)
    layout.addLayout(dimensions)
    explanation = QLabel(SHEET_SETUP_TEXT["explanation"])
    explanation.setWordWrap(True)
    layout.addWidget(explanation)

    def update_dimensions() -> None:
        custom = size_combo.currentText() == CUSTOM_SHEET_SIZE
        orientation_combo.setEnabled(not custom)
        width.setEnabled(custom)
        height.setEnabled(custom)
        if not custom:
            w, h = SHEET_SIZES_MM[size_combo.currentText()]
            if orientation_combo.currentData() == "landscape":
                w, h = h, w
            width.setValue(w)
            height.setValue(h)

    size_combo.currentIndexChanged.connect(update_dimensions)
    orientation_combo.currentIndexChanged.connect(update_dimensions)
    if current_size == CUSTOM_SHEET_SIZE:
        width.setValue(297)
        height.setValue(210)
    update_dimensions()
    if current_size == CUSTOM_SHEET_SIZE and current_custom_size_mm is not None:
        width.setValue(current_custom_size_mm[0])
        height.setValue(current_custom_size_mm[1])
    _add_action_row(dialog, layout, accept_label="OK")

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return SheetSetupSelection(
        size=size_combo.currentText(),
        orientation=orientation_combo.currentData(),
        custom_size_mm=(width.value(), height.value())
        if size_combo.currentText() == CUSTOM_SHEET_SIZE
        else None,
    )


__all__ = [
    "FigureExportOptions",
    "SheetSetupSelection",
    "prompt_export_options",
    "prompt_sheet_setup",
    "prompt_zoom_percent",
]
