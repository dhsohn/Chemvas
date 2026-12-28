from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGraphicsView,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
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
from chemvas.ui.annotations.items import NoteItem
from chemvas.ui.canvas.sheet_setup_logic import (
    SHEET_DIMENSION_DECIMALS,
    SHEET_DIMENSION_STEP_MM,
    SHEET_ORIENTATION_OPTIONS,
    SHEET_SETUP_TEXT,
    supported_sheet_sizes,
)
from chemvas.ui.dialogs.dialog_layout import (
    TrimmedDoubleSpinBox,
    align_checkbox,
    dialog_column,
    focus_for_typing,
    form_rows,
    level_fields,
    secondary_label,
)
from chemvas.ui.dialogs.figure_export_preview import FigureExportPreview
from chemvas.ui.window.main_window_ports import active_canvas_or_none_for_window

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from chemvas.ui.window.main_window_like import MainWindowLike


def focused_note_for_canvas(canvas: QGraphicsView | None) -> NoteItem | None:
    scene = canvas.scene() if isinstance(canvas, QGraphicsView) else None
    note = scene.focusItem() if scene is not None else None
    return note if isinstance(note, NoteItem) else None


@contextmanager
def keep_note_editor_during_dialog(canvas: QGraphicsView | None) -> Iterator[None]:
    """Modal dialogs temporarily borrow focus from the note editor."""
    note = focused_note_for_canvas(canvas)
    if note is None:
        yield
        return
    previous = note.format_popup_open
    note.format_popup_open = True
    try:
        yield
    finally:
        note.format_popup_open = previous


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


@dataclass
class _ExportLimitControls:
    width: QDoubleSpinBox
    height_check: QCheckBox
    height: QDoubleSpinBox
    font_check: QCheckBox
    font: QDoubleSpinBox
    _font_requested: bool = False

    def sync(self, *, sizing: str, fmt: str, scope: str) -> None:
        self.width.setEnabled(sizing == "custom")
        self.height.setEnabled(self.height_check.isChecked())
        font_available = supports_minimum_font_check(fmt, scope)
        # Keep the user's choice while previewing scopes or formats that
        # cannot check the font size. The combo change refreshes the preview.
        if self.font_check.isEnabled():
            self._font_requested = self.font_check.isChecked()
        self.font_check.setEnabled(font_available)
        with QSignalBlocker(self.font_check):
            self.font_check.setChecked(font_available and self._font_requested)
        self.font.setEnabled(self.font_check.isChecked())


def _export_dimension_spin(
    name: str, *, value: float, maximum: float, suffix: str
) -> QDoubleSpinBox:
    spin = TrimmedDoubleSpinBox()
    spin.setObjectName(name)
    spin.setRange(0.01, maximum)
    spin.setDecimals(2)
    spin.setValue(value)
    spin.setSuffix(suffix)
    spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return spin


def _custom_width_spin() -> QDoubleSpinBox:
    return _export_dimension_spin(
        "exportWidthSpin", value=84.0, maximum=5080.0, suffix=" mm"
    )


def _add_limit_row(rows: QFormLayout, check: QCheckBox, spin: QDoubleSpinBox) -> None:
    # A form only centres plain labels on their field. A checkbox that may grow
    # takes the height of the row and centres itself.
    check.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
    align_checkbox(check)
    rows.addRow(check, spin)


def _add_export_limits(
    rows: QFormLayout, *, width: QDoubleSpinBox
) -> _ExportLimitControls:
    height_check = QCheckBox("Maximum height")
    height_check.setObjectName("exportMaxHeightCheck")
    height = _export_dimension_spin(
        "exportMaxHeightSpin", value=240.0, maximum=5080.0, suffix=" mm"
    )
    _add_limit_row(rows, height_check, height)
    font_check = QCheckBox("Minimum font size")
    font_check.setObjectName("exportMinFontCheck")
    font = _export_dimension_spin(
        "exportMinFontSpin", value=6.0, maximum=1000.0, suffix=" pt"
    )
    _add_limit_row(rows, font_check, font)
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
) -> tuple[QVBoxLayout, QFormLayout, FigureExportPreview, QWidget]:
    root = dialog_column(dialog)
    body = QWidget()
    columns = QHBoxLayout(body)
    columns.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setWidget(body)
    viewport = scroll.viewport()
    if viewport is not None:
        viewport.setAutoFillBackground(False)
    body.setAutoFillBackground(False)
    root.addWidget(scroll)
    controls = QVBoxLayout()
    rows = form_rows()
    controls.addLayout(rows)
    controls.addStretch(1)
    columns.addLayout(controls, 1)
    preview_panel = FigureExportPreview()
    columns.addWidget(preview_panel)
    return root, rows, preview_panel, body


def _export_combo(name: str, options: Iterable[tuple[str, object]]) -> QComboBox:
    combo = QComboBox()
    combo.setObjectName(name)
    for label, value in options:
        combo.addItem(label, value)
    combo.setMinimumWidth(210)
    return combo


def prompt_export_options(window: MainWindowLike) -> FigureExportOptions | None:
    dialog = QDialog(window)
    dialog.setWindowTitle("Export Figure")
    dialog.setStyleSheet(window.styleSheet())
    root, rows, preview_panel, body = _export_columns(dialog)

    format_combo = _export_combo(
        "exportFormatCombo", ((label, fmt) for label, fmt, _suffix in EXPORT_FORMATS)
    )
    format_combo.setCurrentIndex(
        max(0, format_combo.findData(window.runtime_state.last_export_format))
    )
    rows.addRow("Format", format_combo)
    size_combo = _export_combo("exportSizeCombo", EXPORT_SIZES)
    rows.addRow("Size", size_combo)
    width_spin = _custom_width_spin()
    rows.addRow("Custom width", width_spin)
    scope_combo = _export_combo("exportScopeCombo", EXPORT_SCOPES)
    rows.addRow("Scope", scope_combo)
    background_combo = _export_combo("exportBackgroundCombo", EXPORT_BACKGROUNDS)
    rows.addRow("Background", background_combo)
    dpi_combo = _export_combo(
        "exportDpiCombo", ((str(value), value) for value in DPI_OPTIONS)
    )
    dpi_combo.setCurrentIndex(DPI_OPTIONS.index(DEFAULT_DPI))
    rows.addRow("Resolution (DPI)", dpi_combo)

    for combo in (format_combo, size_combo, scope_combo, background_combo, dpi_combo):
        # Larger fonts need more than the usual width for the longest choice.
        combo.ensurePolished()
        combo.setMinimumWidth(max(combo.minimumWidth(), combo.sizeHint().width()))

    limits = _add_export_limits(rows, width=width_spin)
    level_fields(rows)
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
        dpi_combo.setEnabled(is_dpi_relevant(fmt))
        limits.sync(
            sizing=size_combo.currentData(), fmt=fmt, scope=scope_combo.currentData()
        )
        for field in (dpi_combo, width_spin):
            label = rows.labelForField(field)
            if label is not None:
                label.setEnabled(field.isEnabled())

    format_combo.currentIndexChanged.connect(sync_format_controls)
    size_combo.currentIndexChanged.connect(sync_format_controls)
    scope_combo.currentIndexChanged.connect(sync_format_controls)
    limits.height_check.toggled.connect(sync_format_controls)
    limits.font_check.toggled.connect(sync_format_controls)
    sync_format_controls()

    export_btn = _add_action_row(dialog, root, accept_label="Export")

    # Leave room for the window frame. Keep actions outside the scrollable
    # area so even very large system fonts cannot push Export off screen.
    screen = window.screen() or dialog.screen()
    assert screen is not None
    available = screen.availableGeometry().size()
    dialog.ensurePolished()
    margins = root.contentsMargins()
    width = available.width() - 20 - margins.left() - margins.right()
    chrome = (
        margins.top()
        + margins.bottom()
        + root.spacing()
        + export_btn.sizeHint().height()
    )
    height = available.height() - 60 - chrome
    # Allow for the preview heading, dimensions and a wrapped status message.
    captions = 6 * dialog.fontMetrics().lineSpacing() + 24
    preview_panel.fit_space(
        width - body.minimumSizeHint().width() + preview_panel.image.width(),
        height - captions,
    )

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
    dialog.resize(
        min(width, body.sizeHint().width()) + margins.left() + margins.right(),
        min(
            height,
            max(body.sizeHint().height(), preview_panel.image.height() + captions),
        )
        + chrome,
    )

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
    column = dialog_column(dialog)
    rows = form_rows()
    column.addLayout(rows)
    spin = QSpinBox()
    spin.setObjectName("zoomPercentSpin")
    spin.setRange(minimum, maximum)
    spin.setValue(max(minimum, min(maximum, current)))
    spin.setSingleStep(10)
    spin.setSuffix(" %")
    spin.setMinimumWidth(130)
    rows.addRow("Zoom", spin)
    _add_action_row(dialog, column, accept_label="OK")
    focus_for_typing(spin)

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
    dialog.setMinimumWidth(340)
    layout = dialog_column(dialog)
    rows = form_rows()
    layout.addLayout(rows)

    size_combo = QComboBox()
    size_combo.setObjectName("sheetSizeCombo")
    size_combo.addItems(supported_sheet_sizes())
    size_index = size_combo.findText(current_size)
    if size_index >= 0:
        size_combo.setCurrentIndex(size_index)
    rows.addRow(SHEET_SETUP_TEXT["size"], size_combo)

    orientation_combo = QComboBox()
    orientation_combo.setObjectName("sheetOrientationCombo")
    for value, label in SHEET_ORIENTATION_OPTIONS:
        orientation_combo.addItem(label, value)
        if value == current_orientation:
            orientation_combo.setCurrentIndex(orientation_combo.count() - 1)

    swap = QPushButton("Swap width and height")
    swap.setObjectName("swapSheetDimensions")
    swap.setAutoDefault(False)
    orientation_control = QStackedWidget()
    orientation_control.addWidget(orientation_combo)
    orientation_control.addWidget(swap)
    rows.addRow(SHEET_SETUP_TEXT["orientation"], orientation_control)

    width = TrimmedDoubleSpinBox()
    width.setObjectName("sheetWidthSpin")
    height = TrimmedDoubleSpinBox()
    height.setObjectName("sheetHeightSpin")
    for spin in (width, height):
        spin.setRange(MIN_SHEET_MM, MAX_SHEET_MM)
        spin.setDecimals(SHEET_DIMENSION_DECIMALS)
        spin.setSingleStep(SHEET_DIMENSION_STEP_MM)
        spin.setSuffix(" mm")
    rows.addRow(SHEET_SETUP_TEXT["width"], width)
    rows.addRow(SHEET_SETUP_TEXT["height"], height)
    level_fields(rows)
    layout.addWidget(secondary_label(SHEET_SETUP_TEXT["explanation"]))

    # A CDXML page can have more precision than the millimetre fields show.
    # Keep its exact dimensions until the corresponding field actually changes.
    custom_mm = None
    if current_size == CUSTOM_SHEET_SIZE:
        custom_mm = current_custom_size_mm or (297.0, 210.0)
    other_orientation: int | None = None
    displayed_custom: tuple[float, float] | None = None

    def custom_dimensions() -> tuple[float, float]:
        w, h = width.value(), height.value()
        if custom_mm is not None and displayed_custom is not None:
            if w == displayed_custom[0]:
                w = custom_mm[0]
            if h == displayed_custom[1]:
                h = custom_mm[1]
        return w, h

    def update_dimensions() -> None:
        nonlocal custom_mm, other_orientation, displayed_custom
        if displayed_custom is not None:
            custom_mm = custom_dimensions()
        custom = size_combo.currentText() == CUSTOM_SHEET_SIZE
        # Browsing presets must not change a custom sheet's disabled
        # orientation. Keep the two choices separate when switching modes.
        if custom != (displayed_custom is not None):
            previous = orientation_combo.currentIndex()
            if other_orientation is not None:
                with QSignalBlocker(orientation_combo):
                    orientation_combo.setCurrentIndex(other_orientation)
            other_orientation = previous
        orientation_control.setCurrentWidget(swap if custom else orientation_combo)
        orientation_combo.setEnabled(not custom)
        width.setEnabled(custom)
        height.setEnabled(custom)
        if custom:
            # The first visit starts from the chosen preset. Later visits
            # restore the custom values instead of overwriting them.
            if custom_mm is not None:
                width.setValue(custom_mm[0])
                height.setValue(custom_mm[1])
            displayed_custom = (width.value(), height.value())
        else:
            displayed_custom = None
            w, h = SHEET_SIZES_MM[size_combo.currentText()]
            if orientation_combo.currentData() == "landscape":
                w, h = h, w
            width.setValue(w)
            height.setValue(h)

    def swap_dimensions() -> None:
        nonlocal custom_mm, displayed_custom
        w, h = custom_dimensions()
        # Swap the original CDXML measurements, not just the rounded display.
        custom_mm = (h, w)
        width.setValue(h)
        height.setValue(w)
        displayed_custom = (width.value(), height.value())

    swap.clicked.connect(swap_dimensions)
    size_combo.currentIndexChanged.connect(update_dimensions)
    orientation_combo.currentIndexChanged.connect(update_dimensions)
    update_dimensions()
    _add_action_row(dialog, layout, accept_label="OK")

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return SheetSetupSelection(
        size=size_combo.currentText(),
        orientation=orientation_combo.currentData(),
        custom_size_mm=custom_dimensions() if displayed_custom is not None else None,
    )


__all__ = [
    "FigureExportOptions",
    "SheetSetupSelection",
    "focused_note_for_canvas",
    "keep_note_editor_during_dialog",
    "prompt_export_options",
    "prompt_sheet_setup",
    "prompt_zoom_percent",
]
