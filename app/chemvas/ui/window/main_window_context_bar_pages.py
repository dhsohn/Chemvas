from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut

from chemvas.ui.window.main_window_config import (
    CONTEXT_PAGE_CAPTIONS,
    TEXT_FORMAT_TARGET_MESSAGE,
)
from chemvas.ui.window.main_window_context_bar_page_factories import (
    AnnotationContextPage,
    ColorContextPage,
    TextContextPage,
    bond_label_for_state,
    build_arrow_page,
    build_atom_page,
    build_bond_page,
    build_bracket_page,
    build_color_palette_page,
    build_empty_page,
    build_line_page,
    build_mark_page,
    build_orbital_page,
    build_select_page,
    build_shape_page,
    build_template_page,
    build_text_page,
)
from chemvas.ui.window.main_window_ports import (
    active_canvas_or_none_for_window,
    align_selection_for_window,
    bond_length_px_for_window,
    distribute_selection_for_window,
    flip_selection_for_window,
    insert_controller_for_window,
    note_controller_for_window,
    rotate_selection_for_window,
    set_bond_length_for_window,
    status_bar_for,
    tool_mode_controller_for_window,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from PyQt6.QtWidgets import QButtonGroup, QLineEdit, QSlider, QToolButton, QWidget

    from chemvas.ui.window.main_window_context_bar_widgets import BondLengthSpinBox
    from chemvas.ui.window.main_window_like import MainWindowLike


@dataclass(frozen=True, kw_only=True)
class ContextBarPages:
    pages: dict[str, QWidget]
    annotations: dict[str, AnnotationContextPage]
    text: TextContextPage
    color: ColorContextPage
    bond_group: QButtonGroup | None
    bond_buttons: dict[str, QToolButton]
    ring_group: QButtonGroup | None
    ring_buttons: dict[tuple[int, str], QToolButton]
    mark_group: QButtonGroup | None
    mark_buttons: dict[str, QToolButton]
    arrow_group: QButtonGroup | None
    arrow_buttons: dict[str, QToolButton]
    arrow_preset_group: QButtonGroup
    arrow_presets: dict[str, QToolButton]
    arrow_width_slider: QSlider
    arrow_head_slider: QSlider
    bracket_group: QButtonGroup | None
    bracket_buttons: dict[str, QToolButton]
    atom_input: QLineEdit | None
    reflect_atom_symbol: Callable[[], None]
    bond_length_spin: BondLengthSpinBox | None


class MainWindowContextBarPageBuilder:
    def __init__(
        self,
        *,
        tool_state_service,
        tool_routing_service,
    ) -> None:
        self._tool_state = tool_state_service
        self._tool_routing = tool_routing_service

    def _note_command(self, window: MainWindowLike, method_name: str, *args) -> None:
        controller = note_controller_for_window(window)
        try:
            if controller is None:
                return
            if not controller.text_format_targets():
                status_bar_for(window).showMessage(TEXT_FORMAT_TARGET_MESSAGE, 6000)
                return
            getattr(controller, method_name)(*args)
        finally:
            window.services.context_bar_service.reflect_text_state(window)

    def build(self, window: MainWindowLike) -> ContextBarPages:
        tool_mode_controller = tool_mode_controller_for_window(window)
        bond_page = build_bond_page(
            window,
            self._tool_state.set_bond_style,
            set_bond_length_for_window,
            bond_length_px_for_window(window),
        )
        arrow_page = build_arrow_page(
            window,
            tool_mode_controller,
            self._tool_state,
        )
        bracket_page = build_bracket_page(window, self._tool_state)
        atom_page = build_atom_page(
            tool_mode_controller.get_atom_symbol(),
            lambda text: tool_mode_controller_for_window(window).set_atom_symbol(text),
        )

        def focus_canvas() -> None:
            # Tool keys go to the drawing again once a value has been entered.
            canvas = active_canvas_or_none_for_window(window)
            if canvas is not None:
                canvas.setFocus()

        atom_page.atom_input.returnPressed.connect(focus_canvas)
        length_edit = bond_page.length_spin.lineEdit()
        if length_edit is not None:
            length_edit.returnPressed.connect(focus_canvas)
        for field in (atom_page.atom_input, bond_page.length_spin):
            cancel = QShortcut(QKeySequence(Qt.Key.Key_Escape), field)
            cancel.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            # Leaving the field commits edits, so restore the value first.
            cancel.activated.connect(field.restore_baseline)
            cancel.activated.connect(focus_canvas)
        ring_page = build_template_page(
            window,
            lambda ring_size, *, style: insert_controller_for_window(
                window
            ).begin_ring_template_insert(
                ring_size,
                style=style,
            ),
        )
        mark_page = build_mark_page(window, self._tool_state)
        text_page = build_text_page(
            window,
            toggle_bold=lambda: self._note_command(window, "toggle_text_bold"),
            toggle_italic=lambda: self._note_command(window, "toggle_text_italic"),
            toggle_superscript=lambda: self._note_command(
                window, "toggle_text_superscript"
            ),
            toggle_subscript=lambda: self._note_command(
                window, "toggle_text_subscript"
            ),
            format_formula=lambda: self._note_command(
                window, "subscript_formula_counts"
            ),
            set_size=lambda size: self._note_command(window, "set_text_size", size),
            adjust_size=lambda delta: self._note_command(
                window, "adjust_text_size", delta
            ),
            set_alignment=lambda name: self._note_command(
                window, "set_text_alignment", name
            ),
        )
        color_page = build_color_palette_page(
            tooltip_prefix=CONTEXT_PAGE_CAPTIONS["color"],
            apply_preset=lambda value: self._tool_routing.apply_color_preset(
                window, value
            ),
            checkable=True,
        )
        annotations = {
            "orbital": build_orbital_page(window, self._tool_state),
            "shape": build_shape_page(window, self._tool_state),
            "line": build_line_page(window, self._tool_state),
        }
        pages = {
            "empty": build_empty_page(),
            "bond": bond_page.page,
            "arrow": arrow_page.page,
            "bracket": bracket_page.page,
            "atom": atom_page.page,
            "text": text_page.page,
            "ring": ring_page.page,
            "mark": mark_page.page,
            "select": build_select_page(
                window,
                flip_selection=flip_selection_for_window,
                rotate_selection=rotate_selection_for_window,
                focus_canvas=focus_canvas,
                align_selection=align_selection_for_window,
                distribute_selection=distribute_selection_for_window,
            ),
            **{key: value.page for key, value in annotations.items()},
            "color": color_page.page,
            "ring_fill": build_color_palette_page(
                tooltip_prefix=CONTEXT_PAGE_CAPTIONS["ring_fill"],
                apply_preset=lambda value: self._tool_routing.apply_ring_fill_preset(
                    window, value
                ),
                checkable=False,
            ).page,
        }
        return ContextBarPages(
            pages=pages,
            annotations=annotations,
            text=text_page,
            color=color_page,
            bond_group=bond_page.group,
            bond_buttons=bond_page.buttons,
            ring_group=ring_page.group,
            ring_buttons=ring_page.buttons,
            mark_group=mark_page.group,
            mark_buttons=mark_page.buttons,
            arrow_group=arrow_page.group,
            arrow_buttons=arrow_page.buttons,
            arrow_preset_group=arrow_page.preset_group,
            arrow_presets=arrow_page.presets,
            arrow_width_slider=arrow_page.width_slider,
            arrow_head_slider=arrow_page.head_slider,
            bracket_group=bracket_page.group,
            bracket_buttons=bracket_page.buttons,
            atom_input=atom_page.atom_input,
            reflect_atom_symbol=atom_page.reflect,
            bond_length_spin=bond_page.length_spin,
        )


__all__ = [
    "ContextBarPages",
    "MainWindowContextBarPageBuilder",
    "bond_label_for_state",
]
