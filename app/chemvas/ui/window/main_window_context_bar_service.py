from __future__ import annotations

from math import isclose
from typing import TYPE_CHECKING, override

from PyQt6.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PyQt6.QtWidgets import (
    QButtonGroup,
    QLabel,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QToolBar,
    QToolButton,
    QWidget,
)

from chemvas.shell.theme import (
    CONTEXT_BAR_CONTENT_HEIGHT,
    TOOLBAR_ICON_SIZE,
    TOOLBAR_THICKNESS,
)
from chemvas.ui.window.main_window_config import TOOL_CONTEXT_PAGE_KEYS
from chemvas.ui.window.main_window_context_bar_pages import bond_label_for_state
from chemvas.ui.window.main_window_context_bar_widgets import (
    KindMenuButton,
    TextSizeButton,
    ToolOptionsStack,
)
from chemvas.ui.window.main_window_ports import (
    active_canvas_or_none_for_window,
    active_tool_name_for_window,
    bond_length_px_for_window,
    color_tool_for_window,
    note_controller_for_window,
)
from chemvas.ui.window.main_window_toolbar_logic import arrow_preset_from_label

if TYPE_CHECKING:
    from collections.abc import Callable

    from chemvas.ui.window.main_window_context_bar_page_factories import (
        AnnotationContextPage,
        ColorContextPage,
    )
    from chemvas.ui.window.main_window_like import MainWindowLike


class _TextOptionsObserver(QObject):
    """Refresh after native cursor/selection input, without stealing focus."""

    def __init__(self, window, refresh) -> None:
        super().__init__(window)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(refresh)

    @override
    def eventFilter(self, watched, event) -> bool:
        if event.type() in {
            QEvent.Type.KeyRelease,
            QEvent.Type.InputMethod,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.FocusIn,
        }:
            self.timer.start(0)
        return False


class MainWindowContextBarService:
    """Builds and updates the tool-sensitive options toolbar."""

    def __init__(
        self,
        *,
        page_builder,
    ) -> None:
        self._page_builder = page_builder
        self._annotations: dict[str, AnnotationContextPage] = {}
        self._text_buttons: dict[str, QToolButton] = {}
        self._text_size_button: TextSizeButton | None = None
        self._text_observer: _TextOptionsObserver | None = None
        self._observed_text_widgets: tuple[QWidget, ...] = ()
        self._color_page: ColorContextPage | None = None
        self._reflect_atom_symbol: Callable[[], None] | None = None
        self._bond_length_spin = None
        self._stack: QStackedWidget | None = None
        self._pages: dict[str, QWidget] = {}
        self._bond_group: QButtonGroup | None = None
        self._bond_buttons: dict[str, QToolButton] = {}
        self._ring_group: QButtonGroup | None = None
        self._ring_buttons: dict[tuple[int, str], QToolButton] = {}
        self._mark_group: QButtonGroup | None = None
        self._mark_buttons: dict[str, QToolButton] = {}
        self._arrow_group: QButtonGroup | None = None
        self._arrow_buttons: dict[str, QToolButton] = {}
        self._arrow_preset_group: QButtonGroup | None = None
        self._arrow_presets: dict[str, QToolButton] = {}
        self._arrow_width_slider: QSlider | None = None
        self._arrow_head_slider: QSlider | None = None
        self._arrow_slider_default_ranges: dict[QSlider, tuple[int, int]] = {}
        self._bracket_group: QButtonGroup | None = None
        self._bracket_buttons: dict[str, QToolButton] = {}

    def init_context_bar(self, window: MainWindowLike) -> QToolBar:
        bar = QToolBar("Options", window)
        bar.setObjectName("contextOptionsBar")
        bar.setMovable(False)
        bar.setFloatable(False)
        # Qt expands the extension into extra rows when widgets do not fit.
        bar.setMinimumHeight(TOOLBAR_THICKNESS)
        bar.setIconSize(QSize(TOOLBAR_ICON_SIZE, TOOLBAR_ICON_SIZE))

        stack = ToolOptionsStack()
        stack.setFixedHeight(CONTEXT_BAR_CONTENT_HEIGHT)
        stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._stack = stack
        context_pages = self._page_builder.build(window)
        self._pages = context_pages.pages
        self._annotations = context_pages.annotations
        self._text_buttons = context_pages.text.buttons
        self._text_size_button = context_pages.text.size_button
        self._text_observer = _TextOptionsObserver(
            window, lambda: self.reflect_text_state(window)
        )
        self._color_page = context_pages.color
        self._reflect_atom_symbol = context_pages.reflect_atom_symbol
        self._bond_group = context_pages.bond_group
        self._bond_buttons = context_pages.bond_buttons
        self._ring_group = context_pages.ring_group
        self._ring_buttons = context_pages.ring_buttons
        self._mark_group = context_pages.mark_group
        self._mark_buttons = context_pages.mark_buttons
        self._arrow_group = context_pages.arrow_group
        self._arrow_buttons = context_pages.arrow_buttons
        self._arrow_preset_group = context_pages.arrow_preset_group
        self._arrow_presets = context_pages.arrow_presets
        self._arrow_width_slider = context_pages.arrow_width_slider
        self._arrow_head_slider = context_pages.arrow_head_slider
        self._arrow_slider_default_ranges = {
            slider: (slider.minimum(), slider.maximum())
            for slider in (self._arrow_width_slider, self._arrow_head_slider)
        }
        self._bracket_group = context_pages.bracket_group
        self._bracket_buttons = context_pages.bracket_buttons
        self._bond_length_spin = context_pages.bond_length_spin
        window.ui_references.set_atom_input(context_pages.atom_input)
        for page in self._pages.values():
            stack.addWidget(page)
        for key in self._annotations:
            self.reflect_annotation_state(window, key)
        stack.setCurrentWidget(self._pages["empty"])
        bar.addWidget(stack)

        window.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        window.addToolBar(Qt.ToolBarArea.TopToolBarArea, bar)
        # Equal captions keep the options in place when the tool changes.
        captions = stack.findChildren(QLabel, "toolbarSectionLabel")
        for caption in captions:
            caption.ensurePolished()
        width = max(caption.sizeHint().width() for caption in captions)
        for caption in captions:
            caption.setMinimumWidth(width)
        return bar

    def refresh(
        self, window: MainWindowLike, tool: str | None, *, page_key: str | None = None
    ) -> None:
        if self._stack is None:
            return
        key = page_key or TOOL_CONTEXT_PAGE_KEYS.get(tool or "", "empty")
        page = self._pages.get(key, self._pages["empty"])
        self._stack.setCurrentWidget(page)
        self.reflect_ring_state(window)
        self.reflect_annotation_state(window, key)
        self.reflect_text_state(window)
        if key == "bond":
            self.reflect_state(window)
            self.reflect_bond_length(window)
        elif key == "mark":
            self.reflect_mark_state(window)
        elif key == "arrow":
            self.reflect_arrow_state(window)
        elif key == "bracket":
            self.reflect_bracket_state(window)
        elif key == "color":
            self.reflect_color_state(window)
        elif key == "atom" and self._reflect_atom_symbol is not None:
            self._reflect_atom_symbol()

    def reflect_annotation_state(self, window: MainWindowLike, key: str) -> None:
        page = self._annotations.get(key)
        canvas = active_canvas_or_none_for_window(window)
        if page is None or canvas is None:
            return
        settings = canvas.runtime_state.tool_settings_state
        for setting, buttons in page.buttons.items():
            value = getattr(settings, setting)
            group = next(iter(buttons.values())).group()
            if group is not None:
                group.setExclusive(False)
            for kind, button in buttons.items():
                blocked = button.blockSignals(True)
                button.setChecked(kind == value)
                button.blockSignals(blocked)
            if group is not None:
                group.setExclusive(True)

    def reflect_text_state(self, window: MainWindowLike) -> None:
        canvas = active_canvas_or_none_for_window(window)
        viewport = canvas.viewport() if canvas is not None else None
        # Qt sends keys and input methods to the focused view, and mouse
        # selection to its viewport. Observe both on the active canvas only.
        widgets = tuple(w for w in (canvas, viewport) if w is not None)
        if widgets != self._observed_text_widgets and self._text_observer is not None:
            from PyQt6 import sip

            for widget in self._observed_text_widgets:
                if not sip.isdeleted(widget):
                    widget.removeEventFilter(self._text_observer)
            self._observed_text_widgets = widgets
            for widget in widgets:
                widget.installEventFilter(self._text_observer)
        if self._stack is None or self._stack.currentWidget() is not self._pages.get(
            "text"
        ):
            return
        controller = note_controller_for_window(window) if canvas is not None else None
        state = controller.text_format_state() if controller is not None else {}
        # Without text to format, show the size a new note starts with.
        has_target = bool(controller and controller.text_format_targets())
        size = state.get("size")
        if canvas is not None and not has_target:
            size = canvas.runtime_state.text_style_state.text_font_size
        if self._text_size_button is not None:
            self._text_size_button.sync_size(size, enabled=has_target)
        for name, button in self._text_buttons.items():
            blocked = button.blockSignals(True)
            button.setChecked(bool(state.get(name, False)))
            button.blockSignals(blocked)

    def reflect_color_state(self, window: MainWindowLike) -> None:
        if self._color_page is None:
            return
        canvas = active_canvas_or_none_for_window(window)
        tool = color_tool_for_window(window) if canvas is not None else None
        self._color_page.reflect(tool.current_color if tool is not None else None)

    def refresh_window(self, window: MainWindowLike) -> None:
        self.refresh(
            window,
            self.active_tool_name(window),
            page_key=window.runtime_state.context_bar_page_override,
        )

    def active_tool_name(self, window: MainWindowLike) -> str | None:
        return active_tool_name_for_window(window)

    def reflect_state(self, window: MainWindowLike) -> None:
        if not self._bond_buttons or self._bond_group is None:
            return
        canvas = active_canvas_or_none_for_window(window)
        if canvas is None:
            return
        settings = canvas.runtime_state.tool_settings_state
        key = (
            settings.active_bond_style,
            settings.active_bond_order,
        )
        label = bond_label_for_state(*key)
        target = self._bond_buttons.get(label) if label is not None else None
        self._bond_group.setExclusive(False)
        for button in self._bond_buttons.values():
            blocked = button.blockSignals(True)
            button.setChecked(button is target)
            button.blockSignals(blocked)
        self._bond_group.setExclusive(True)

    def reflect_bond_length(self, window: MainWindowLike) -> None:
        # The spin box copies the bond length once at build time, so re-sync it
        # from the active canvas here. Without this, switching canvases, loading
        # a document, or undoing a change can leave a stale value that the next
        # edit/stepper click would write back, rescaling the canvas unexpectedly.
        if self._bond_length_spin is None:
            return
        canvas = active_canvas_or_none_for_window(window)
        if canvas is None:
            return
        # sync_value blocks signals and records the baseline, so a later
        # focus/blur won't commit this value and a fractional length is kept.
        self._bond_length_spin.sync_value(bond_length_px_for_window(window))

    def reflect_ring_state(self, window: MainWindowLike) -> None:
        if not self._ring_buttons or self._ring_group is None:
            return
        canvas = active_canvas_or_none_for_window(window)
        target = None
        if canvas is not None:
            insert_state = canvas.runtime_state.insert_state
            if (
                insert_state.template_active
                and insert_state.template_ring_size is not None
            ):
                target = self._ring_buttons.get(
                    (
                        insert_state.template_ring_size,
                        insert_state.template_ring_style or "regular",
                    )
                )
        self._ring_group.setExclusive(False)
        for button in self._ring_buttons.values():
            blocked = button.blockSignals(True)
            button.setChecked(button is target)
            button.blockSignals(blocked)
        self._ring_group.setExclusive(True)

    def reflect_mark_state(self, window: MainWindowLike) -> None:
        if not self._mark_buttons or self._mark_group is None:
            return
        canvas = active_canvas_or_none_for_window(window)
        if canvas is None:
            return
        target = self._mark_buttons.get(
            canvas.runtime_state.tool_settings_state.mark_kind
        )
        self._mark_group.setExclusive(False)
        for button in self._mark_buttons.values():
            blocked = button.blockSignals(True)
            button.setChecked(button is target)
            button.blockSignals(blocked)
        self._mark_group.setExclusive(True)

    def reflect_arrow_state(self, window: MainWindowLike) -> None:
        if not self._arrow_buttons or self._arrow_group is None:
            return
        canvas = active_canvas_or_none_for_window(window)
        if canvas is None:
            return
        settings = canvas.runtime_state.tool_settings_state
        kind = settings.active_arrow_type
        for slider, current, factor in (
            (self._arrow_width_slider, settings.arrow_line_width, 10),
            (self._arrow_head_slider, settings.arrow_head_scale, 100),
        ):
            if slider is not None:
                # Qt sliders take signed 32-bit integers; keep an extreme but
                # finite loaded setting from overflowing the UI conversion.
                value = round(min(current * factor, 2**31 - 1))
                blocked = slider.blockSignals(True)
                # A loaded document can have a wider supported setting than
                # the default slider range. Merely reflecting it must not clamp
                # or write a different value into that document.
                # Derive the range from its original UI bounds each time, not
                # a previous document's extension. Undo and document switches
                # must restore a useful mouse range for ordinary values.
                minimum, maximum = self._arrow_slider_default_ranges[slider]
                slider.setRange(min(minimum, value), max(maximum, value))
                slider.setValue(value)
                slider.setToolTip(f"{current:g}")
                slider.blockSignals(blocked)
        if self._arrow_preset_group is not None:
            self._arrow_preset_group.setExclusive(False)
            for label, button in self._arrow_presets.items():
                width, head = arrow_preset_from_label(label)
                blocked = button.blockSignals(True)
                button.setChecked(
                    isclose(settings.arrow_line_width, width)
                    and isclose(settings.arrow_head_scale, head)
                )
                button.blockSignals(blocked)
            self._arrow_preset_group.setExclusive(True)
        target = self._arrow_buttons.get(kind)
        if isinstance(target, KindMenuButton):
            target.show_kind(kind)
        self._arrow_group.setExclusive(False)
        for button in self._arrow_buttons.values():
            blocked = button.blockSignals(True)
            button.setChecked(button is target)
            button.blockSignals(blocked)
        self._arrow_group.setExclusive(True)

    def reflect_bracket_state(self, window: MainWindowLike) -> None:
        if not self._bracket_buttons or self._bracket_group is None:
            return
        canvas = active_canvas_or_none_for_window(window)
        if canvas is None:
            return
        target = self._bracket_buttons.get(
            canvas.runtime_state.tool_settings_state.active_bracket_type
        )
        self._bracket_group.setExclusive(False)
        for button in self._bracket_buttons.values():
            blocked = button.blockSignals(True)
            button.setChecked(button is target)
            button.blockSignals(blocked)
        self._bracket_group.setExclusive(True)


__all__ = ["MainWindowContextBarService"]
