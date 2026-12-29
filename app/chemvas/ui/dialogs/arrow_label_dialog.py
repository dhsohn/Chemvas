from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
)

from chemvas.domain.document import MAX_ARROW_LABEL_CHARS
from chemvas.shell.palette import PALETTE
from chemvas.shell.toolbar_styles import (
    CONTEXT_ACTION_BUTTON_STYLE,
    CONTEXT_BAR_BUTTON_HEIGHT,
)
from chemvas.ui.dialogs.arrow_label_editor import ArrowLabelEditor
from chemvas.ui.dialogs.dialog_layout import dialog_column
from chemvas.ui.window.main_window_config import FORMULA_ACTION_TIP

if TYPE_CHECKING:
    from collections.abc import Callable


_FORMAT_BUTTON_HEIGHT = CONTEXT_BAR_BUTTON_HEIGHT
_SCRIPT_BUTTON_WIDTH = 34
_FORMAT_BUTTON_SPACING = 4
# Outlined context-bar button, so the controls share one visual family.
_FORMAT_BUTTON_STYLE = CONTEXT_ACTION_BUTTON_STYLE + (
    "QToolButton { padding: 0px 10px; }"
    'QToolButton[scriptButton="true"] { padding: 0px; font-size: 15px; }'
    'QToolButton[symbolsButton="true"] { padding-right: 22px; }'
    "QToolButton::menu-indicator { subcontrol-origin: padding;"
    " subcontrol-position: right center; right: 6px; }"
)


def _format_button(
    text: str, object_name: str, accessible_name: str, kind: str
) -> QToolButton:
    button = QToolButton()
    button.setProperty(kind, True)
    button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
    button.setText(text)
    button.setObjectName(object_name)
    button.setAccessibleName(accessible_name)
    button.setFixedHeight(_FORMAT_BUTTON_HEIGHT)
    button.setStyleSheet(_FORMAT_BUTTON_STYLE)
    return button


def _label_format_controls(
    layout: QVBoxLayout, active_field: Callable[[], ArrowLabelEditor]
) -> None:
    format_row = QHBoxLayout()
    format_row.setContentsMargins(0, 0, 0, 0)
    format_row.setSpacing(_FORMAT_BUTTON_SPACING)

    def insert_symbol(symbol: str) -> None:
        field = active_field()
        field.insert_symbol(symbol)
        field.setFocus(Qt.FocusReason.OtherFocusReason)

    for glyph, role, key in (
        ("x₂", "sub", "Subscript"),
        ("x²", "super", "Superscript"),
    ):
        button = _format_button(
            glyph, f"arrowLabel{key}", f"Label {key.lower()}", "scriptButton"
        )
        button.setFixedWidth(_SCRIPT_BUTTON_WIDTH)
        button.setToolTip(f"Toggle {key.lower()} ({glyph})")
        button.setAccessibleDescription(f"Toggle {key.lower()} on the selected text")

        def toggle(checked: bool = False, role: str = role) -> None:
            field = active_field()
            field.toggle_script(role)
            field.setFocus(Qt.FocusReason.OtherFocusReason)

        button.clicked.connect(toggle)
        format_row.addWidget(button)

    formula = _format_button(
        "H₂O", "arrowLabelFormula", "Label formula", "formulaButton"
    )
    formula.setToolTip(FORMULA_ACTION_TIP)
    formula.setAccessibleDescription(FORMULA_ACTION_TIP)

    def format_formula() -> None:
        field = active_field()
        field.subscript_formula_counts()
        field.setFocus(Qt.FocusReason.OtherFocusReason)

    formula.clicked.connect(format_formula)
    format_row.addWidget(formula)

    symbols = _format_button(
        "Symbols", "arrowLabelSymbols", "Label symbols", "symbolsButton"
    )
    symbols.setToolTip("Insert a symbol")
    symbols.setAccessibleDescription("Insert a chemistry symbol into the label")
    symbols.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = QMenu(symbols)
    for symbol, description in (
        ("Δ", "Delta / heat"),
        ("°", "Degree"),
        ("±", "Plus or minus"),
        ("‡", "Transition state"),
        ("→", "Right arrow"),
        ("⇌", "Equilibrium"),
    ):
        action = QAction(f"{symbol}  {description}", menu)
        menu.addAction(action)
        action.triggered.connect(
            lambda checked=False, symbol=symbol: insert_symbol(symbol)
        )
    symbols.setMenu(menu)
    format_row.addWidget(symbols)
    format_row.addStretch(1)
    layout.insertLayout(0, format_row)


def _label_error(field: ArrowLabelEditor) -> str:
    # Reject oversized pastes before parsing the storage syntax. Count Python
    # characters, not Qt UTF-16 units, so emoji still count as one each.
    limit = MAX_ARROW_LABEL_CHARS
    visible = field.toPlainText()
    if len(visible) > limit:
        return f"Label is too long ({len(visible)}/{limit}). Shorten it or use a note."
    try:
        stored = field.label_value()
    except ValueError:
        if "_" in visible or "^" in visible:
            return "Remove _ or ^ and apply x₂ or x² to the selected text."
        return "Undo the last formatting change or move braces outside the script."
    if len(stored) > limit:
        return f"Label is too long ({len(stored)}/{limit} including formatting)."
    return ""


def _label_input(
    layout: QVBoxLayout, caption: str, name: str, text: str
) -> ArrowLabelEditor:
    caption_label = QLabel(caption)
    layout.addWidget(caption_label)
    field = ArrowLabelEditor(text)
    field.setStyleSheet(
        f"QTextEdit {{ background: {PALETTE['surface_input']};"
        f" color: {PALETTE['text']}; border: 1px solid {PALETTE['border_strong']};"
        " border-radius: 8px; padding: 4px 7px;"
        f" selection-background-color: {PALETTE['checked_bg']};"
        f" selection-color: {PALETTE['checked_text']}; }}"
        f"QTextEdit:focus {{ border-color: {PALETTE['accent']}; }}"
    )
    field.setPlaceholderText(f"Up to {MAX_ARROW_LABEL_CHARS} characters")
    field.setObjectName(name)
    field.setAccessibleName(f"{caption} label")
    caption_label.setBuddy(field)
    field.setTabChangesFocus(True)
    # Let inline warnings take space from the scrollable editors first.
    line_height = field.fontMetrics().lineSpacing()
    field.setMinimumHeight(line_height + 20)
    field.setMaximumHeight(line_height * 3 + 20)
    layout.addWidget(field)
    validation_message = QLabel()
    validation_message.setObjectName(f"{name}Limit")
    validation_message.setTextFormat(Qt.TextFormat.PlainText)
    validation_message.setWordWrap(True)
    layout.addWidget(validation_message)

    def update_validation() -> None:
        error = _label_error(field)
        field.validation_error = error
        field.setAccessibleDescription(error)
        validation_message.setText(error)
        validation_message.setVisible(bool(error))

    field.textChanged.connect(update_validation)
    update_validation()
    return field


def prompt_arrow_labels(
    parent, *, above: str, below: str, initial_side: str = "above"
) -> dict[str, str] | None:
    dialog = QDialog(parent)
    dialog.setWindowTitle("Arrow Labels")
    dialog.setStyleSheet(parent.window().styleSheet())
    dialog.setMinimumWidth(480)
    dialog.setMaximumWidth(640)
    layout = dialog_column(dialog)
    layout.setSpacing(8)

    above_input = _label_input(layout, "Above", "arrowLabelAboveInput", above)
    below_input = _label_input(layout, "Below", "arrowLabelBelowInput", below)
    active_input = below_input if initial_side == "below" else above_input

    def activate(field: ArrowLabelEditor) -> None:
        nonlocal active_input
        active_input = field

    above_input.focused.connect(lambda: activate(above_input))
    below_input.focused.connect(lambda: activate(below_input))
    _label_format_controls(layout, lambda: active_input)
    QDialog.setTabOrder(above_input, below_input)

    buttons = QDialogButtonBox()
    ok_btn = QPushButton("OK")
    buttons.addButton(ok_btn, QDialogButtonBox.ButtonRole.AcceptRole)
    buttons.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addSpacing(6)
    layout.addWidget(buttons)
    # A dialog only records its default once it owns the button; set earlier, the
    # first button in the platform's order takes Enter, which is Cancel on macOS.
    ok_btn.setDefault(True)

    def label_values() -> dict[str, str]:
        return {"above": above_input.label_value(), "below": below_input.label_value()}

    def update_acceptance() -> None:
        ok_btn.setEnabled(
            not (above_input.validation_error or below_input.validation_error)
        )

    above_input.textChanged.connect(update_acceptance)
    below_input.textChanged.connect(update_acceptance)
    update_acceptance()
    active_input.setFocus()
    dialog.resize(dialog.sizeHint())

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return label_values()


__all__ = ["prompt_arrow_labels"]
