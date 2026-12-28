from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QColorDialog,
    QSlider,
    QToolButton,
    QWidget,
)

from chemvas.ui.annotations.items import NoteItem
from chemvas.ui.window.main_window_config import (
    ALIGN_SPECS,
    ARROW_MENU_SPECS,
    ARROW_PRESET_SPECS,
    ARROW_SLIDER_LABELS,
    ARROW_SLIDER_PAGE_STEP,
    ARROW_SLIDER_RANGES,
    ATOM_SYMBOL_BUTTONS,
    BRACKET_MENU_SPECS,
    COLOR_PALETTE_SPECS,
    CONTEXT_PAGE_CAPTIONS,
    DISTRIBUTE_SPECS,
    FLIP_ACTION_SPECS,
    LINE_KIND_SPECS,
    MARK_TOOL_ACTION_SPECS,
    MORE_ARROW_KINDS,
    ORBITAL_MO_TEXT,
    ORBITAL_PHASE_SPECS,
    SHAPE_KIND_SPECS,
    SHAPE_STROKE_SPECS,
    TEMPLATE_ENTRY_SPECS,
    TEXT_FORMAT_ACTION_GROUPS,
    TEXT_SIZE_ACTION_SPECS,
)
from chemvas.ui.window.main_window_config import BOND_MODIFIERS as _BOND_MODIFIERS
from chemvas.ui.window.main_window_config import (
    BOND_ORDER_SEGMENTS as _BOND_ORDER_SEGMENTS,
)
from chemvas.ui.window.main_window_context_bar_widgets import (
    GROUP_GAP,
    AtomSymbolInput,
    BondLengthSpinBox,
    KindMenuButton,
    SegmentedButtonGroup,
    TextSizeButton,
    action_button,
    atom_symbol_input,
    bond_length_input,
    color_swatch_button,
    divider,
    field_label,
    hint_label,
    icon_button,
    new_context_page,
    rotate_angle_input,
    show_color_chip,
    slider_dropdown_button,
    text_choice_button,
)
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    active_canvas_or_none_for_window,
)
from chemvas.ui.window.main_window_toolbar_logic import (
    BOND_STYLE_BY_LABEL,
    ORBITAL_TYPE_BY_LABEL,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from chemvas.ui.window.main_window_like import MainWindowLike


_LABEL_BY_STYLE = {value: label for label, value in BOND_STYLE_BY_LABEL.items()}


@dataclass(frozen=True)
class BondContextPage:
    page: QWidget
    group: QButtonGroup
    buttons: dict[str, QToolButton]
    length_spin: BondLengthSpinBox


@dataclass(frozen=True)
class ButtonGroupPage:
    """A context page whose options are one exclusive group of icon buttons."""

    page: QWidget
    group: QButtonGroup
    buttons: dict[str, QToolButton]


@dataclass(frozen=True)
class TextContextPage:
    page: QWidget
    buttons: dict[str, QToolButton]
    size_button: TextSizeButton


@dataclass(frozen=True)
class AnnotationContextPage:
    page: QWidget
    buttons: dict[str, dict[str | bool, QToolButton]]


@dataclass(frozen=True)
class ColorContextPage(ButtonGroupPage):
    reflect: Callable[[str | None], None]


@dataclass(frozen=True)
class ArrowContextPage(ButtonGroupPage):
    preset_group: QButtonGroup
    presets: dict[str, QToolButton]
    width_slider: QSlider
    head_slider: QSlider


@dataclass(frozen=True)
class TemplateContextPage:
    page: QWidget
    group: QButtonGroup
    buttons: dict[tuple[int, str], QToolButton]


@dataclass(frozen=True)
class AtomContextPage:
    page: QWidget
    atom_input: AtomSymbolInput
    buttons: dict[str, QToolButton]
    reflect: Callable[[], None]


def bond_label_for_state(style: str, order: int) -> str | None:
    return _LABEL_BY_STYLE.get((style, order))


def _add_group_buttons(
    group: QButtonGroup, layout, buttons: dict, entries
) -> SegmentedButtonGroup:
    """Append checkable icon buttons to ``group``/``layout``, keyed into ``buttons``.

    Each entry is ``(key, icon, tooltip, on_click)``.
    """
    segments = SegmentedButtonGroup()
    layout.addWidget(segments)
    for key, icon, tooltip, handler in entries:
        button = icon_button(icon, tooltip, checkable=True)
        button.clicked.connect(handler)
        group.addButton(button)
        buttons[key] = button
        segments.add_button(button)
    return segments


def build_empty_page() -> QWidget:
    # Tools without options (the eraser) leave the bar quiet rather than
    # explaining itself.
    page, layout = new_context_page()
    layout.addStretch(1)
    return page


def build_select_page(
    window: MainWindowLike,
    *,
    flip_selection,
    rotate_selection,
    focus_canvas,
    align_selection,
    distribute_selection,
) -> QWidget:
    """Everything that acts on the current selection: flip, rotate, align, distribute."""
    icons = window.ui_references.require_icon_factory()
    page, layout = new_context_page()
    layout.addWidget(hint_label(CONTEXT_PAGE_CAPTIONS["select"]))
    rotation_action = window.ui_references.tool_actions["perspective"]
    rotation_button = icon_button(rotation_action.icon(), rotation_action.toolTip())
    rotation_button.setObjectName("toolButton_perspective")
    rotation_button.setDefaultAction(rotation_action)
    layout.addWidget(rotation_button)
    for object_name, icon_name, label, shortcut, horizontal in FLIP_ACTION_SPECS:
        icon = getattr(icons, icon_name)()
        tooltip = f"{label} ({QKeySequence(shortcut).toString(QKeySequence.SequenceFormat.NativeText)})"
        button = icon_button(icon, tooltip)
        button.setObjectName(object_name)
        window.ui_references.transform_buttons.append(button)
        button.setStatusTip(tooltip)
        button.clicked.connect(
            lambda _checked=False, h=horizontal: flip_selection(window, horizontal=h)
        )
        layout.addWidget(button)

    layout.addWidget(divider())
    angle_frame, angle_input = rotate_angle_input()
    window.ui_references.rotate_angle_input = angle_input
    layout.addWidget(angle_frame)

    def apply_rotation() -> None:
        rotate_selection(window, float(angle_input.value()))
        focus_canvas()

    apply_button = action_button("Rotate", "Rotate the selection by the entered angle")
    apply_button.setObjectName("rotateApplyButton")
    window.ui_references.transform_buttons.append(apply_button)
    apply_button.clicked.connect(apply_rotation)
    line_edit = angle_input.lineEdit()
    if line_edit is not None:
        line_edit.returnPressed.connect(apply_button.click)
    cancel = QShortcut(QKeySequence(Qt.Key.Key_Escape), angle_input)
    cancel.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
    cancel.activated.connect(focus_canvas)
    layout.addWidget(apply_button)

    layout.addWidget(divider())
    for mode, tooltip in ALIGN_SPECS:
        button = icon_button(icons.icon_align_objects(mode), tooltip)
        button.setObjectName(f"align_{mode}_button")
        window.ui_references.layout_controls.append((button, 2, tooltip))
        button.setStatusTip(tooltip)
        button.clicked.connect(
            lambda _checked=False, m=mode: align_selection(window, m)
        )
        layout.addWidget(button)

    layout.addWidget(divider())
    for axis, tooltip in DISTRIBUTE_SPECS:
        button = icon_button(icons.icon_distribute(axis), tooltip)
        button.setObjectName(f"distribute_{axis}_button")
        window.ui_references.layout_controls.append((button, 3, tooltip))
        button.setStatusTip(tooltip)
        button.clicked.connect(
            lambda _checked=False, a=axis: distribute_selection(window, a)
        )
        layout.addWidget(button)
    layout.addStretch(1)
    return page


def build_bond_page(
    window: MainWindowLike,
    activate_bond_style_for_window,
    set_bond_length_value_for_window,
    current_bond_length_px,
) -> BondContextPage:
    page, layout = new_context_page()
    icon_factory = window.ui_references.require_icon_factory()

    layout.addWidget(hint_label(CONTEXT_PAGE_CAPTIONS["bond"]))
    group = QButtonGroup(page)
    group.setExclusive(True)
    buttons: dict[str, QToolButton] = {}

    def bond_entries(specs):
        return [
            (
                label,
                getattr(icon_factory, icon_method)(),
                tip,
                lambda _checked, v=label: activate_bond_style_for_window(window, v),
            )
            for label, icon_method, tip in specs
        ]

    _add_group_buttons(group, layout, buttons, bond_entries(_BOND_ORDER_SEGMENTS))
    layout.addSpacing(GROUP_GAP)
    _add_group_buttons(group, layout, buttons, bond_entries(_BOND_MODIFIERS))

    layout.addSpacing(GROUP_GAP)
    layout.addWidget(field_label("Length"))
    length_widget, length_spin = bond_length_input(
        current_bond_length_px,
        lambda value: set_bond_length_value_for_window(window, value),
    )
    layout.addWidget(length_widget)
    layout.addStretch(1)
    return BondContextPage(
        page=page, group=group, buttons=buttons, length_spin=length_spin
    )


def build_template_page(
    window: MainWindowLike, begin_ring_template_insert
) -> TemplateContextPage:
    page, layout = new_context_page()
    icon_factory = window.ui_references.require_icon_factory()
    layout.addWidget(hint_label(CONTEXT_PAGE_CAPTIONS["ring"]))
    group = QButtonGroup(page)
    group.setExclusive(True)
    buttons: dict[tuple[int, str], QToolButton] = {}
    _add_group_buttons(
        group,
        layout,
        buttons,
        [
            (
                (ring_size, style),
                icon_factory.icon_template_preview(label),
                label,
                lambda _checked=False, n=ring_size, s=style: begin_ring_template_insert(
                    n,
                    style=s,
                ),
            )
            for label, ring_size, style in TEMPLATE_ENTRY_SPECS
        ],
    )
    layout.addStretch(1)
    return TemplateContextPage(page=page, group=group, buttons=buttons)


def build_mark_page(window: MainWindowLike, tool_state_service) -> ButtonGroupPage:
    page, layout = new_context_page()
    icon_factory = window.ui_references.require_icon_factory()

    layout.addWidget(hint_label(CONTEXT_PAGE_CAPTIONS["mark"]))
    group = QButtonGroup(page)
    group.setExclusive(True)
    buttons: dict[str, QToolButton] = {}
    _add_group_buttons(
        group,
        layout,
        buttons,
        [
            (
                kind,
                getattr(icon_factory, icon_method)(),
                tooltip,
                lambda _checked=False, value=kind: tool_state_service.set_mark_kind(
                    window, value
                ),
            )
            for _key, _label, kind, icon_method, tooltip in MARK_TOOL_ACTION_SPECS
        ],
    )
    layout.addStretch(1)
    return ButtonGroupPage(page=page, group=group, buttons=buttons)


def build_arrow_page(
    window: MainWindowLike, tool_mode_controller, tool_state_service
) -> ArrowContextPage:
    page, layout = new_context_page()
    icon_factory = window.ui_references.require_icon_factory()

    layout.addWidget(hint_label(CONTEXT_PAGE_CAPTIONS["arrow"]))
    group = QButtonGroup(page)
    group.setExclusive(True)
    buttons: dict[str, QToolButton] = {}
    _add_group_buttons(
        group,
        layout,
        buttons,
        [
            (
                value,
                icon_factory.icon_arrow_preview(value),
                label,
                lambda _checked, v=value: tool_state_service.set_arrow_type(window, v),
            )
            for label, value in ARROW_MENU_SPECS
            if value not in MORE_ARROW_KINDS
        ],
    )
    # The seldom-used kinds share one button whose menu lists them; the
    # button wears whichever was picked last.
    more_entries = [
        (value, icon_factory.icon_arrow_preview(value), label)
        for label, value in ARROW_MENU_SPECS
        if value in MORE_ARROW_KINDS
    ]
    if more_entries:
        more_button = KindMenuButton(
            more_entries,
            lambda value: tool_state_service.set_arrow_type(window, value),
            tooltip="More arrows",
        )
        more_button.setObjectName("more_arrows_button")
        group.addButton(more_button)
        for kind in more_button.kinds():
            buttons[kind] = more_button
        layout.addWidget(more_button)

    layout.addSpacing(GROUP_GAP)
    preset_group = QButtonGroup(page)
    presets: dict[str, QToolButton] = {}
    segments = SegmentedButtonGroup()
    layout.addWidget(segments)
    for label in ARROW_PRESET_SPECS:
        button = text_choice_button(label, f"{label} arrow preset")
        button.clicked.connect(
            lambda _checked=False, v=label: tool_state_service.set_arrow_preset(
                window, v
            )
        )
        preset_group.addButton(button)
        presets[label] = button
        segments.add_button(button)

    layout.addSpacing(GROUP_GAP)
    width = QSlider(Qt.Orientation.Horizontal)
    width.setTracking(False)
    width.setPageStep(ARROW_SLIDER_PAGE_STEP)
    width_min, width_max, width_factor = ARROW_SLIDER_RANGES["arrow_line_width"]
    width.setMinimum(width_min)
    width.setMaximum(width_max)
    width.setValue(round(tool_mode_controller.get_arrow_line_width() * width_factor))
    width.valueChanged.connect(
        lambda v: tool_mode_controller.set_arrow_line_width(v / width_factor)
    )
    layout.addWidget(
        slider_dropdown_button(
            icon_factory.icon_arrow_width(),
            ARROW_SLIDER_LABELS["arrow_line_width"],
            width,
        )
    )

    head = QSlider(Qt.Orientation.Horizontal)
    head.setTracking(False)
    head.setPageStep(ARROW_SLIDER_PAGE_STEP)
    head_min, head_max, head_factor = ARROW_SLIDER_RANGES["arrow_head_scale"]
    head.setMinimum(head_min)
    head.setMaximum(head_max)
    head.setValue(round(tool_mode_controller.get_arrow_head_scale() * head_factor))
    head.valueChanged.connect(
        lambda v: tool_mode_controller.set_arrow_head_scale(v / head_factor)
    )
    layout.addWidget(
        slider_dropdown_button(
            icon_factory.icon_arrow_head_scale(),
            ARROW_SLIDER_LABELS["arrow_head_scale"],
            head,
        )
    )

    layout.addStretch(1)
    return ArrowContextPage(
        page=page,
        group=group,
        buttons=buttons,
        preset_group=preset_group,
        presets=presets,
        width_slider=width,
        head_slider=head,
    )


def build_bracket_page(window: MainWindowLike, tool_state_service) -> ButtonGroupPage:
    page, layout = new_context_page()
    icon_factory = window.ui_references.require_icon_factory()

    layout.addWidget(hint_label(CONTEXT_PAGE_CAPTIONS["bracket"]))
    group = QButtonGroup(page)
    group.setExclusive(True)
    buttons: dict[str, QToolButton] = {}
    _add_group_buttons(
        group,
        layout,
        buttons,
        [
            (
                value,
                icon_factory.icon_bracket_preview(value),
                label,
                lambda _checked=False, v=value: tool_state_service.set_bracket_type(
                    window, v
                ),
            )
            for label, value in BRACKET_MENU_SPECS
        ],
    )
    layout.addStretch(1)
    return ButtonGroupPage(page=page, group=group, buttons=buttons)


def build_atom_page(current_symbol: str, set_atom_symbol) -> AtomContextPage:
    page, layout = new_context_page()
    layout.addWidget(hint_label(CONTEXT_PAGE_CAPTIONS["atom"]))
    atom_input = atom_symbol_input(
        current_symbol,
        set_atom_symbol,
    )
    segments = SegmentedButtonGroup()
    layout.addWidget(segments)
    buttons: dict[str, QToolButton] = {}

    def reflect() -> None:
        symbol = atom_input.text().strip()
        for name, button in buttons.items():
            blocked = button.blockSignals(True)
            button.setChecked(name == symbol)
            button.blockSignals(blocked)

    def choose(symbol: str) -> None:
        # The field owns the symbol, so a second click must not clear the mark.
        atom_input.setText(symbol)
        reflect()

    for symbol, name in ATOM_SYMBOL_BUTTONS:
        button = text_choice_button(symbol, name)
        button.clicked.connect(lambda _checked=False, v=symbol: choose(v))
        buttons[symbol] = button
        segments.add_button(button)
    atom_input.textChanged.connect(reflect)
    reflect()
    layout.addSpacing(GROUP_GAP)
    layout.addWidget(atom_input)
    layout.addStretch(1)
    return AtomContextPage(
        page=page, atom_input=atom_input, buttons=buttons, reflect=reflect
    )


def _text_icon_button(icon, tooltip: str, on_click, *, checkable=False) -> QToolButton:
    button = icon_button(icon, tooltip, checkable=checkable)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.clicked.connect(lambda _checked=False: on_click())
    return button


def build_text_page(
    window: MainWindowLike,
    *,
    toggle_bold,
    toggle_italic,
    toggle_superscript,
    toggle_subscript,
    format_formula,
    adjust_size,
    set_size,
    set_alignment,
) -> TextContextPage:
    icons = window.ui_references.require_icon_factory()
    page, layout = new_context_page()
    layout.addWidget(hint_label(CONTEXT_PAGE_CAPTIONS["text"]))
    saved_editor = None
    popup_canvas = None

    def editor_is_current() -> bool:
        return (
            popup_canvas is not None
            and not sip.isdeleted(popup_canvas)
            and QApplication.applicationState() == Qt.ApplicationState.ApplicationActive
            and active_canvas_or_none_for_window(window) is popup_canvas
            and (
                saved_editor is None
                or (
                    not sip.isdeleted(saved_editor[1])
                    and saved_editor[1].scene() is popup_canvas.scene()
                )
            )
        )

    size_button = TextSizeButton(
        lambda size: set_size(size) if editor_is_current() else None
    )

    def remember_editor() -> None:
        nonlocal saved_editor, popup_canvas
        canvas = active_canvas_for_window(window)
        popup_canvas = canvas
        scene = canvas.scene()
        assert scene is not None
        item = scene.focusItem()
        saved_editor = None
        if isinstance(item, NoteItem):
            item.format_popup_open = True
            saved_editor = (canvas, item, item.textCursor())

    def restore_editor() -> None:
        if saved_editor is not None:
            canvas, item, cursor = saved_editor
            if sip.isdeleted(item):
                return
            try:
                if editor_is_current():
                    QApplication.setActiveWindow(canvas.window())
                    canvas.setFocus(Qt.FocusReason.PopupFocusReason)
                    item.setFocus(Qt.FocusReason.PopupFocusReason)
                    item.setTextCursor(cursor)
            finally:
                item.format_popup_open = False

    size_menu = size_button.menu()
    assert size_menu is not None
    size_menu.aboutToShow.connect(remember_editor)
    size_menu.aboutToHide.connect(lambda: QTimer.singleShot(0, restore_editor))
    layout.addWidget(size_button)
    for icon, tip, delta in TEXT_SIZE_ACTION_SPECS:
        layout.addWidget(
            _text_icon_button(
                getattr(icons, icon)(), tip, lambda delta=delta: adjust_size(delta)
            )
        )
    handlers = {
        "bold": toggle_bold,
        "italic": toggle_italic,
        "superscript": toggle_superscript,
        "subscript": toggle_subscript,
        "formula": format_formula,
        **{
            name: lambda name=name: set_alignment(name)
            for name in ("left", "center", "right")
        },
    }
    buttons = {}
    for group in TEXT_FORMAT_ACTION_GROUPS:
        layout.addWidget(divider())
        for key, icon, tip in group:
            # Every button but the one-way formula command shows its state.
            checkable = key != "formula"
            button = _text_icon_button(
                getattr(icons, icon)(), tip, handlers[key], checkable=checkable
            )
            if checkable:
                buttons[key] = button
            layout.addWidget(button)
    layout.addStretch(1)
    return TextContextPage(page, buttons, size_button)


def build_orbital_page(
    window: MainWindowLike, tool_state_service
) -> AnnotationContextPage:
    page, layout = new_context_page()
    icon_factory = window.ui_references.require_icon_factory()
    layout.addWidget(hint_label(CONTEXT_PAGE_CAPTIONS["orbital"]))
    kinds: dict[str | bool, QToolButton] = {}
    _add_group_buttons(
        QButtonGroup(page),
        layout,
        kinds,
        [
            (
                kind,
                icon_factory.icon_orbital_preview(kind),
                f"Orbital: {label}",
                lambda _checked=False, value=label: tool_state_service.set_orbital_type(
                    window, value
                ),
            )
            for label, kind in ORBITAL_TYPE_BY_LABEL.items()
        ],
    )
    for kind, text in ORBITAL_MO_TEXT.items():
        kinds[kind].setText(text)
        kinds[kind].setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        kinds[kind].setFixedWidth(40)
    layout.addSpacing(GROUP_GAP)
    phases: dict[str | bool, QToolButton] = {}
    _add_group_buttons(
        QButtonGroup(page),
        layout,
        phases,
        [
            (
                enabled,
                icon_factory.icon_orbital_phase(enabled),
                label,
                lambda _checked=False, value=label: (
                    tool_state_service.set_orbital_phase(window, value)
                ),
            )
            for label, enabled in ORBITAL_PHASE_SPECS
        ],
    )
    layout.addStretch(1)
    return AnnotationContextPage(
        page, {"active_orbital_type": kinds, "orbital_phase_enabled": phases}
    )


def build_shape_page(
    window: MainWindowLike, tool_state_service
) -> AnnotationContextPage:
    page, layout = new_context_page()
    icon_factory = window.ui_references.require_icon_factory()
    layout.addWidget(hint_label(CONTEXT_PAGE_CAPTIONS["shape"]))

    kinds: dict[str | bool, QToolButton] = {}
    _add_group_buttons(
        QButtonGroup(page),
        layout,
        kinds,
        [
            (
                kind,
                icon_factory.icon_shape_kind(kind),
                tip,
                lambda _checked=False, value=kind: tool_state_service.set_shape_type(
                    window, value
                ),
            )
            for kind, tip in SHAPE_KIND_SPECS
        ],
    )
    layout.addSpacing(GROUP_GAP)
    strokes: dict[str | bool, QToolButton] = {}
    _add_group_buttons(
        QButtonGroup(page),
        layout,
        strokes,
        [
            (
                style,
                icon_factory.icon_shape_stroke(style),
                tip,
                lambda _checked=False, value=style: tool_state_service.set_shape_stroke(
                    window, value
                ),
            )
            for style, tip in SHAPE_STROKE_SPECS
        ],
    )
    layout.addStretch(1)
    return AnnotationContextPage(
        page, {"active_shape_type": kinds, "active_shape_stroke": strokes}
    )


def build_line_page(
    window: MainWindowLike, tool_state_service
) -> AnnotationContextPage:
    page, layout = new_context_page()
    icon_factory = window.ui_references.require_icon_factory()
    layout.addWidget(hint_label(CONTEXT_PAGE_CAPTIONS["line"]))

    kinds: dict[str | bool, QToolButton] = {}
    _add_group_buttons(
        QButtonGroup(page),
        layout,
        kinds,
        [
            (
                kind,
                icon_factory.icon_line_kind(kind),
                tip,
                lambda _checked=False, value=kind: tool_state_service.set_line_kind(
                    window, value
                ),
            )
            for kind, tip in LINE_KIND_SPECS
        ],
    )
    layout.addStretch(1)
    return AnnotationContextPage(page, {"active_line_kind": kinds})


def build_color_palette_page(
    *,
    tooltip_prefix: str,
    apply_preset,
    checkable: bool,
) -> ColorContextPage:
    page, layout = new_context_page()
    group = QButtonGroup(page)
    # Exclusive groups reject accessibility toggle on the already-checked swatch.
    group.setExclusive(not checkable)
    buttons: dict[str, QToolButton] = {}
    selected_color = QColor("#000000")

    def reflect(value: str | None) -> None:
        """Show ``value`` as the swatch that has it, or beside "More colors".

        A palette that colors the selection has no current color to show.
        """
        nonlocal selected_color
        selected_color = QColor("#000000" if value is None else value)
        if checkable:
            for hex_value_key, button in buttons.items():
                blocked = button.blockSignals(True)
                button.setChecked(hex_value_key == value)
                button.blockSignals(blocked)
            show_color_chip(custom, None if value in buttons else value)

    def apply_color(value: str) -> None:
        apply_preset(value)
        reflect(value)

    def choose_color() -> None:
        color = QColorDialog.getColor(selected_color, page, tooltip_prefix)
        if color.isValid():
            apply_color(color.name())

    layout.addWidget(hint_label(tooltip_prefix))
    for label, hex_value in COLOR_PALETTE_SPECS:
        button = color_swatch_button(label, hex_value, tooltip_prefix)
        button.setCheckable(checkable)
        group.addButton(button)
        buttons[hex_value] = button
        button.clicked.connect(
            lambda _checked=False, value=hex_value: apply_color(value)
        )
        layout.addWidget(button)
    layout.addSpacing(GROUP_GAP)
    custom = action_button("More colors…", f"{tooltip_prefix}: choose a custom color")
    custom.setObjectName(f"{tooltip_prefix.lower().replace(' ', '_')}_more_colors")
    custom.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    custom.clicked.connect(lambda _checked=False: choose_color())
    layout.addWidget(custom)
    layout.addStretch(1)
    return ColorContextPage(page, group, buttons, reflect)


__all__ = [
    "AtomContextPage",
    "BondContextPage",
    "ButtonGroupPage",
    "TemplateContextPage",
    "bond_label_for_state",
    "build_arrow_page",
    "build_atom_page",
    "build_bond_page",
    "build_bracket_page",
    "build_color_palette_page",
    "build_empty_page",
    "build_line_page",
    "build_mark_page",
    "build_orbital_page",
    "build_select_page",
    "build_shape_page",
    "build_template_page",
    "build_text_page",
]
