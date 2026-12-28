from __future__ import annotations

from decimal import Decimal
from typing import override

from PyQt6.QtCore import QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QIcon, QPainter, QPaintEvent, QPen
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from chemvas.domain.document import MAX_BOND_LENGTH_PX
from chemvas.shell.palette import PALETTE
from chemvas.shell.theme import (
    COLOR_SWATCH_SIZE,
    CONTEXT_ACTION_BUTTON_STYLE,
    CONTEXT_BAR_BUTTON_HEIGHT,
    CONTEXT_BAR_FIELD_HEIGHT,
    CONTEXT_BAR_ICON_SIZE,
    TOOLBAR_BUTTON_STYLE,
)
from chemvas.shell.toolbar_buttons import (
    ActionToolButton,
    ArrowButton,
    CornerMenuButton,
)
from chemvas.ui.dialogs.dialog_layout import TrimmedDoubleSpinBox, color_icon
from chemvas.ui.window.main_window_config import (
    ATOM_INPUT_SPEC,
    BOND_LENGTH_INPUT_SPEC,
    ROTATE_ANGLE_DEFAULT,
    ROTATE_ANGLE_RANGE,
    TEXT_POINT_SIZE_RANGE,
)

_COLOR_CHIP_SIZE = 14
_ICON_SIZE = QSize(CONTEXT_BAR_ICON_SIZE, CONTEXT_BAR_ICON_SIZE)
_ICON_BUTTON_STYLE = (
    TOOLBAR_BUTTON_STYLE
    + "QToolButton { padding: 0px; }"
    + "QToolButton::menu-indicator { image: none; width: 0px; height: 0px; }"
    "QToolButton::menu-arrow { image: none; width: 0px; height: 0px;"
    " border: none; background: transparent; }"
)
# The chevron at the right edge needs room beside the icon.
_MENU_ICON_BUTTON_STYLE = _ICON_BUTTON_STYLE + "QToolButton { padding-right: 8px; }"
_P = PALETTE
_ARROW_COMPACT_SLIDER_STYLE = (
    "QSlider#arrowCompactSlider {"
    f" min-height: {CONTEXT_BAR_BUTTON_HEIGHT}px;"
    f" max-height: {CONTEXT_BAR_BUTTON_HEIGHT}px;"
    "}"
    "QSlider#arrowCompactSlider::groove:horizontal {"
    " height: 4px;"
    f" background: {_P['border_strong']};"
    " border-radius: 2px;"
    " margin: 0px 0px;"
    "}"
    "QSlider#arrowCompactSlider::handle:horizontal {"
    " width: 12px;"
    " height: 12px;"
    f" background: {_P['accent']};"
    " border: none;"
    " border-radius: 6px;"
    " margin: -4px 0px;"
    "}"
    "QSlider#arrowCompactSlider::handle:horizontal:hover {"
    f" background: {_P['checked_text']};"
    "}"
)
_ARROW_SLIDER_MENU_STYLE = (
    "QMenu {"
    f" background: {_P['surface_input']};"
    f" border: 1px solid {_P['border']};"
    " border-radius: 6px;"
    " padding: 6px 8px;"
    "}"
)


def new_context_page() -> tuple[QWidget, QHBoxLayout]:
    page = QWidget()
    layout = QHBoxLayout(page)
    layout.setContentsMargins(2, 0, 2, 0)
    layout.setSpacing(3)
    return page, layout


# Between two bordered groups, whose borders already set them apart.
GROUP_GAP = 6


class ToolOptionsStack(QStackedWidget):
    """Hidden pages must not reserve space in the context bar."""

    def __init__(self) -> None:
        super().__init__()
        self.currentChanged.connect(self.updateGeometry)

    @override
    def sizeHint(self) -> QSize:
        page = self.currentWidget()
        return page.sizeHint() if page is not None else QSize(0, 0)

    @override
    def minimumSizeHint(self) -> QSize:
        page = self.currentWidget()
        return page.minimumSizeHint() if page is not None else QSize(0, 0)


def hint_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("toolbarSectionLabel")
    label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
    return label


def field_label(text: str) -> QLabel:
    """Name the field to its right."""
    label = QLabel(text)
    label.setObjectName("toolbarFieldLabel")
    return label


def divider() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.VLine)
    line.setFixedHeight(18)
    line.setStyleSheet(f"color: {_P['border_soft']};")
    return line


def icon_button(
    icon,
    tooltip: str,
    *,
    checkable: bool = False,
) -> QToolButton:
    button = ActionToolButton()
    _set_up_icon_button(button, icon, tooltip, checkable=checkable)
    return button


def text_choice_button(text: str, tooltip: str) -> QToolButton:
    """An options-bar button that names its choice where an icon would be vague."""
    button = ActionToolButton()
    _set_up_icon_button(button, QIcon(), tooltip, checkable=True)
    button.setText(text)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
    button.setFixedWidth(button.fontMetrics().horizontalAdvance(text) + 18)
    return button


def _set_up_icon_button(
    button: QToolButton, icon, tooltip: str, *, checkable: bool
) -> None:
    button.setIcon(icon)
    button.setIconSize(_ICON_SIZE)
    button.setFixedSize(CONTEXT_BAR_BUTTON_HEIGHT, CONTEXT_BAR_BUTTON_HEIGHT)
    button.setToolTip(tooltip)
    button.setAutoRaise(True)
    button.setCheckable(checkable)
    button.setStyleSheet(_ICON_BUTTON_STYLE)
    button.setCursor(Qt.CursorShape.PointingHandCursor)


class TextSizeButton(QToolButton):
    """A size readout with a popup editor that preserves the text selection."""

    def __init__(self, set_size) -> None:
        super().__init__()
        self.setObjectName("textSizeButton")
        self.setToolTip("Font size in points (click to enter a size)")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedHeight(CONTEXT_BAR_FIELD_HEIGHT)
        self.setMinimumWidth(72)
        # It takes a typed number, so it looks like the other fields.
        self.setStyleSheet(
            f"QToolButton#textSizeButton {{ background: {_P['surface_input']};"
            f" border: 1px solid {_P['border_strong']}; border-radius: 8px;"
            " padding: 0px 18px 0px 7px; }"
            f"QToolButton#textSizeButton:hover {{ border-color: {_P['accent']}; }}"
            f"QToolButton#textSizeButton:disabled {{ background: {_P['disabled_bg']};"
            f" border-color: {_P['disabled_border']}; color: {_P['disabled_text']}; }}"
        )
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self)
        panel = QWidget(menu)
        layout = QHBoxLayout(panel)
        self.size_input = TrimmedDoubleSpinBox(panel)
        self.size_input.setObjectName("textSizeInput")
        self.size_input.setAccessibleName("Font size in points")
        self.size_input.setRange(*TEXT_POINT_SIZE_RANGE)
        self.size_input.setDecimals(2)
        self.size_input.setSuffix(" pt")
        self.size_input.setKeyboardTracking(False)
        self.size_input.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
        )
        apply_button = QPushButton("Apply", panel)
        apply_button.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum
        )
        layout.addWidget(self.size_input)
        layout.addWidget(apply_button)
        action = QWidgetAction(menu)
        action.setDefaultWidget(panel)
        menu.addAction(action)
        self.setMenu(menu)

        def apply() -> None:
            self.size_input.interpretText()
            size = self.size_input.value()
            menu.close()
            # Restore the popup editor focus before applying to its selection.
            QTimer.singleShot(0, lambda: set_size(size))

        def focus_input() -> None:
            self.size_input.setFocus(Qt.FocusReason.PopupFocusReason)
            self.size_input.selectAll()

        apply_button.clicked.connect(apply)
        line_edit = self.size_input.lineEdit()
        assert line_edit is not None
        line_edit.returnPressed.connect(apply)
        menu.aboutToShow.connect(focus_input)

    def sync_size(self, size: float | None, *, enabled: bool) -> None:
        self.setEnabled(enabled)
        self.setText(f"{size:g} pt" if size is not None else "Mixed")
        menu = self.menu()
        assert menu is not None
        if not menu.isVisible():
            self.size_input.setValue(size if size is not None else 12.0)


class SegmentedButtonGroup(QFrame):
    """A visual container; QButtonGroup remains the owner of exclusivity."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("segmentedControl")
        self.setStyleSheet(
            f"QFrame#segmentedControl {{ background: {_P['surface_app']};"
            f" border: 1px solid {_P['border_soft']}; border-radius: 6px; }}"
        )
        self.button_layout = QHBoxLayout(self)
        self.button_layout.setContentsMargins(2, 2, 2, 2)
        self.button_layout.setSpacing(1)

    def add_button(self, button: QToolButton) -> None:
        button.setStyleSheet(
            _ICON_BUTTON_STYLE
            + "QToolButton { background: transparent; border: 1px solid transparent; border-radius: 4px; }"
            + f"QToolButton:hover {{ background: {_P['hover']}; }}"
            + f"QToolButton:checked {{ background: {_P['checked_bg']};"
            + f" border-color: {_P['checked_border']}; color: {_P['checked_text']}; }}"
            + f"QToolButton:checked:disabled {{ color: {_P['text_faint']};"
            + " background: transparent; border-color: transparent; }"
            + f"QToolButton:focus {{ border-color: {_P['accent']}; }}"
        )
        self.button_layout.addWidget(button)


class KindMenuButton(CornerMenuButton):
    """One checkable button standing in for several rarely used kinds.

    Its menu lists the kinds; picking one fires ``on_pick`` and the button
    takes that kind's icon and label, so the bar shows which one is active
    without a row of buttons for options that are seldom needed.
    """

    def __init__(self, entries, on_pick, *, tooltip: str) -> None:
        super().__init__()
        self._icons = {kind: icon for kind, icon, _label in entries}
        self._labels = {kind: label for kind, _icon, label in entries}
        self._tooltip = tooltip
        self.setIconSize(_ICON_SIZE)
        self.setFixedSize(CONTEXT_BAR_BUTTON_HEIGHT + 10, CONTEXT_BAR_BUTTON_HEIGHT)
        self.setAutoRaise(True)
        self.setCheckable(True)
        self.setStyleSheet(_MENU_ICON_BUTTON_STYLE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self)
        for kind, icon, label in entries:
            action = menu.addAction(icon, label)
            if action is not None:
                action.triggered.connect(
                    lambda _checked=False, value=kind: self._pick(value)
                )
        self.setMenu(menu)
        self._on_pick = on_pick
        self.show_kind(entries[0][0])

    def _pick(self, kind: str) -> None:
        self.show_kind(kind)
        self._on_pick(kind)

    def kinds(self) -> tuple[str, ...]:
        return tuple(self._icons)

    def show_kind(self, kind: str) -> None:
        icon = self._icons.get(kind)
        if icon is None:
            return
        self.setIcon(icon)
        self.setToolTip(f"{self._tooltip}: {self._labels[kind]}")


def action_button(text: str, tooltip: str) -> QToolButton:
    button = QToolButton()
    button.setText(text)
    button.setToolTip(tooltip)
    button.setStatusTip(tooltip)
    button.setFixedHeight(CONTEXT_BAR_FIELD_HEIGHT)
    button.setAutoRaise(True)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setStyleSheet(CONTEXT_ACTION_BUTTON_STYLE)
    return button


def show_color_chip(button: QToolButton, color: str | None) -> None:
    """Put ``color`` beside the button's text, or only the text for ``None``."""
    if color is None:
        button.setIcon(QIcon())
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        return
    button.setIconSize(QSize(_COLOR_CHIP_SIZE, _COLOR_CHIP_SIZE))
    button.setIcon(color_icon(button, color, _COLOR_CHIP_SIZE))
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)


def _configure_arrow_compact_slider(slider: QSlider) -> QSlider:
    slider.setObjectName("arrowCompactSlider")
    slider.setFixedHeight(CONTEXT_BAR_BUTTON_HEIGHT)
    slider.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    slider.setStyleSheet(_ARROW_COMPACT_SLIDER_STYLE)
    return slider


def slider_dropdown_button(icon, tooltip: str, slider: QSlider) -> QToolButton:
    button = CornerMenuButton()
    _set_up_icon_button(button, icon, tooltip, checkable=False)
    button.setStyleSheet(_MENU_ICON_BUTTON_STYLE)
    button.setFixedWidth(CONTEXT_BAR_BUTTON_HEIGHT + 10)
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = QMenu(button)
    menu.setStyleSheet(_ARROW_SLIDER_MENU_STYLE)
    slider.setFixedWidth(120)
    _configure_arrow_compact_slider(slider)

    container = QWidget(menu)
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(slider)

    action = QWidgetAction(menu)
    action.setDefaultWidget(container)
    menu.addAction(action)
    button.setMenu(menu)
    return button


class AtomSymbolInput(QLineEdit):
    """Keep the last accepted symbol while typed changes update the tool live."""

    def __init__(self) -> None:
        super().__init__()
        self._baseline = ""
        self.editingFinished.connect(self._remember_symbol)

    @override
    def setText(self, text: str | None) -> None:
        # Preset buttons and canvas switches replace the choice directly,
        # including while the field's signals are blocked.
        super().setText(text)
        self._remember_symbol()

    def _remember_symbol(self) -> None:
        self._baseline = self.text()

    def restore_baseline(self) -> None:
        self.setText(self._baseline)


def atom_symbol_input(current_symbol: str, set_symbol) -> AtomSymbolInput:
    input_box = AtomSymbolInput()
    input_box.setObjectName("atomInput")
    input_box.setPlaceholderText(str(ATOM_INPUT_SPEC["placeholder"]))
    input_box.setMinimumWidth(int(ATOM_INPUT_SPEC["min_width"]))
    input_box.setMaximumWidth(int(ATOM_INPUT_SPEC["max_width"]))
    input_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    input_box.setFixedHeight(CONTEXT_BAR_FIELD_HEIGHT)
    input_box.setMaxLength(int(ATOM_INPUT_SPEC["max_length"]))
    input_box.setText(current_symbol)
    input_box.setToolTip(str(ATOM_INPUT_SPEC["tooltip"]))
    input_box.setStatusTip(str(ATOM_INPUT_SPEC["status"]))
    input_box.textChanged.connect(set_symbol)
    return input_box


def _stepper_frame(
    object_name: str,
    *,
    up_tooltip: str,
    down_tooltip: str,
    on_step_up,
    on_step_down,
) -> QFrame:
    stepper = QFrame()
    stepper.setObjectName(object_name)
    stepper.setFixedSize(22, CONTEXT_BAR_FIELD_HEIGHT)
    stepper.setCursor(Qt.CursorShape.ArrowCursor)
    stepper.setStyleSheet(
        f"QFrame#{object_name} {{ background: transparent; border: none; }}"
        f"QFrame#{object_name} QToolButton {{ background: transparent; border: none; }}"
        f"QFrame#{object_name} QToolButton:hover {{ background: {_P['hover']}; border-radius: 4px; }}"
    )
    stepper_col = QVBoxLayout(stepper)
    stepper_col.setContentsMargins(0, 1, 0, 1)
    stepper_col.setSpacing(0)
    up_btn = ArrowButton("up")
    up_btn.setFixedSize(20, 13)
    up_btn.setToolTip(up_tooltip)
    up_btn.clicked.connect(on_step_up)
    down_btn = ArrowButton("down")
    down_btn.setFixedSize(20, 13)
    down_btn.setToolTip(down_tooltip)
    down_btn.clicked.connect(on_step_down)
    stepper_col.addWidget(up_btn)
    stepper_col.addWidget(down_btn)
    return stepper


def _put_stepper_inside(spin: QAbstractSpinBox, stepper: QFrame, *, width: int) -> None:
    """Draw the arrows inside the field, so number and arrows read as one control."""
    spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    spin.setFixedSize(width, CONTEXT_BAR_FIELD_HEIGHT)
    spin.setStyleSheet(f"QAbstractSpinBox {{ padding-right: {stepper.width()}px; }}")
    stepper.setParent(spin)
    stepper.move(width - stepper.width() - 1, 0)


def rotate_angle_input() -> tuple[QWidget, QSpinBox]:
    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)

    spin = QSpinBox()
    spin.setObjectName("rotateAngleInput")
    spin.setRange(*ROTATE_ANGLE_RANGE)
    spin.setValue(ROTATE_ANGLE_DEFAULT)
    spin.setSuffix("°")
    spin.setToolTip("Rotation angle")
    spin.setStatusTip("Enter a rotation angle from -180 to 180 degrees")
    layout.addWidget(spin)
    _put_stepper_inside(
        spin,
        _stepper_frame(
            "rotateStepper",
            up_tooltip="Increase angle",
            down_tooltip="Decrease angle",
            on_step_up=spin.stepUp,
            on_step_down=spin.stepDown,
        ),
        width=72,
    )
    return container, spin


class BondLengthSpinBox(TrimmedDoubleSpinBox):
    """Decimal spin box that only reports edits the user actually made.

    Documents may carry a fractional bond length, so a decimal field avoids
    silently rounding it on display. ``sync_value`` records the value pushed in
    programmatically (from the active canvas) as the baseline; ``is_changed``
    is then False after a mere focus/blur, so ``editingFinished`` won't commit a
    rounded value the user never asked to change.
    """

    def __init__(self) -> None:
        super().__init__()
        self._baseline = 0.0

    def sync_value(self, value: float) -> None:
        blocked = self.blockSignals(True)
        # Preserve the precision already present in a legal document. The UI
        # range must not become a second, narrower document validation policy.
        exponent = Decimal(str(value)).as_tuple().exponent
        self.setDecimals(max(1, min(323, -int(exponent))))
        self.setValue(float(value))
        self.blockSignals(blocked)
        self._baseline = self.value()

    def is_changed(self) -> bool:
        return self.value() != self._baseline

    def mark_committed(self) -> None:
        self._baseline = self.value()

    def restore_baseline(self) -> None:
        self.sync_value(self._baseline)


def bond_length_input(
    current_px: float, on_commit
) -> tuple[QWidget, BondLengthSpinBox]:
    """Inline bond-length editor: a px spin box plus a compact stepper.

    Replaces the modal "Set bond length" dialog. The new value is committed
    (``on_commit(value)``) when editing finishes or a stepper arrow is clicked,
    not on every intermediate keystroke, so each change is a single history
    entry rather than a flood of partial rescales. Commits are skipped unless
    the value actually changed, so focusing and blurring the field never
    rescales the structure.
    """
    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)

    spin = BondLengthSpinBox()
    spin.setObjectName("bondLengthInput")
    spin.setDecimals(int(BOND_LENGTH_INPUT_SPEC["decimals"]))
    spin.setRange(0.0, float(MAX_BOND_LENGTH_PX))
    spin.setSingleStep(float(BOND_LENGTH_INPUT_SPEC["step"]))
    spin.setSuffix(" px")
    spin.setToolTip(str(BOND_LENGTH_INPUT_SPEC["tooltip"]))
    spin.setStatusTip(str(BOND_LENGTH_INPUT_SPEC["status_tip"]))
    spin.sync_value(current_px)

    def commit() -> None:
        if not spin.is_changed():
            return
        if spin.value() <= 0.0:
            spin.restore_baseline()
            return
        on_commit(spin.value())
        spin.mark_committed()

    spin.editingFinished.connect(commit)

    def step(delta: float) -> None:
        spin.setValue(spin.value() + delta)
        commit()

    layout.addWidget(spin)
    _put_stepper_inside(
        spin,
        _stepper_frame(
            "bondLengthStepper",
            up_tooltip=str(BOND_LENGTH_INPUT_SPEC["up_tooltip"]),
            down_tooltip=str(BOND_LENGTH_INPUT_SPEC["down_tooltip"]),
            on_step_up=lambda _checked=False: step(spin.singleStep()),
            on_step_down=lambda _checked=False: step(-spin.singleStep()),
        ),
        width=84,
    )
    return container, spin


class ColorSwatchButton(ActionToolButton):
    """Color-palette swatch with separate choose-preset and apply-selection paths.

    The palette keeps its button group non-exclusive so assistive-technology
    ``toggle()`` reaches ``checkStateSet`` when re-activating the displayed
    preset; callers resync the single checked swatch from the chosen preset.
    """

    @override
    def paintEvent(self, event: QPaintEvent | None) -> None:
        super().paintEvent(event)
        if not self.isChecked():
            return
        # A light ring inside the dark border reads on every palette color.
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(_P["surface_input"]), 2.0))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(3, 3, -3, -3), 3, 3)


def color_swatch_button(label: str, hex_value: str, tooltip_prefix: str) -> QToolButton:
    button = ColorSwatchButton()
    button.setObjectName(
        f"{tooltip_prefix.lower().replace(' ', '_')}_swatch_{label.lower()}"
    )
    button.setFixedSize(COLOR_SWATCH_SIZE, COLOR_SWATCH_SIZE)
    button.setToolTip(f"{tooltip_prefix}: {label}")
    button.setStatusTip(f"{tooltip_prefix}: {label}")
    button.setAutoRaise(True)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setStyleSheet(
        "QToolButton {"
        f" background-color: {hex_value};"
        f" border: 1px solid {_P['icon_muted']};"
        " border-radius: 5px;"
        " padding: 0px;"
        "}"
        f"QToolButton:hover {{ border: 2px solid {_P['accent']}; }}"
        f"QToolButton:pressed {{ border: 2px solid {_P['accent_pressed']}; }}"
        f"QToolButton:checked {{ border: 2px solid {_P['text']}; }}"
    )
    return button


__all__ = [
    "GROUP_GAP",
    "AtomSymbolInput",
    "BondLengthSpinBox",
    "ColorSwatchButton",
    "action_button",
    "atom_symbol_input",
    "bond_length_input",
    "color_swatch_button",
    "divider",
    "hint_label",
    "icon_button",
    "new_context_page",
    "rotate_angle_input",
    "show_color_chip",
    "slider_dropdown_button",
    "text_choice_button",
]
