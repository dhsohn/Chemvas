from __future__ import annotations

from typing import TYPE_CHECKING, Literal, override

from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtGui import QAction, QActionGroup, QKeySequence, QPainter
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QToolButton,
)

from chemvas.shell.toolbar_buttons import CornerMenuButton
from chemvas.shell.toolbar_styles import TOOLBAR_MENU_BUTTON_STYLE
from chemvas.ui.canvas.canvas_tool_settings_state import (
    GRID_CONTROL_HINT,
    GRID_MODES,
    GRID_STRENGTHS,
)
from chemvas.ui.scene.mark_ownership import mark_is_distant_for, mark_owner_text_for
from chemvas.ui.scene.scene_align_logic import alignment_selection_summary
from chemvas.ui.selection.selection_queries import (
    scene_selected_items_for,
    selection_status_count_for,
)
from chemvas.ui.session.session_recovery_service import recover_unsaved_work_for_window
from chemvas.ui.window.main_window_document_dialogs import prompt_zoom_percent
from chemvas.ui.window.main_window_ports import (
    active_canvas_name_for_window,
    active_canvas_or_none_for_window,
    active_tool_name_for_window,
    color_tool_for_window,
    current_zoom_percent_for_window,
    fit_canvas_to_view_for_window,
    reset_zoom_for_window,
    set_zoom_percent_for_window,
    status_bar_for,
    zoom_in_for_window,
    zoom_out_for_window,
)
from chemvas.ui.window.main_window_toolbar_logic import (
    tool_display_name,
    tool_hint_text,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from PyQt6.QtWidgets import QStatusBar

    from chemvas.ui.window.main_window_like import MainWindowLike


class _ZoomPercentButton(QToolButton):
    """Zoom-readout button: single click resets, double click types a value.

    A single click is deferred by the double-click interval so a double click
    cancels it cleanly — the view never flashes to 100% on its way to the
    custom-value dialog, and the dialog opens with the real current zoom.
    """

    def __init__(self, on_single, on_double) -> None:
        super().__init__()
        self._on_single = on_single
        self._on_double = on_double
        self._pending_single = False
        self._suppress_release = False
        self._in_mouse_release = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._emit_single)
        self.clicked.connect(self._on_accessibility_activate)

    def _emit_single(self) -> None:
        if self._pending_single:
            self._pending_single = False
            self._on_single()

    def _on_accessibility_activate(self, _checked: bool = False) -> None:
        if self._in_mouse_release or not self.isEnabled():
            return
        self._timer.stop()
        self._pending_single = False
        self._on_single()

    @override
    def keyPressEvent(self, event) -> None:
        if event.modifiers() == Qt.KeyboardModifier.NoModifier and event.key() in (
            Qt.Key.Key_Space,
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
        ):
            self._timer.stop()
            self._pending_single = False
            if not event.isAutoRepeat():
                if event.key() == Qt.Key.Key_Space:
                    self._on_single()
                else:
                    self._on_double()
            event.accept()
            return
        super().keyPressEvent(event)

    @override
    def mouseReleaseEvent(self, event) -> None:
        self._in_mouse_release = True
        try:
            super().mouseReleaseEvent(event)
        finally:
            self._in_mouse_release = False
        if self._suppress_release:
            self._suppress_release = False
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._pending_single = True
            self._timer.start(QApplication.doubleClickInterval())

    @override
    def mouseDoubleClickEvent(self, event) -> None:
        self._timer.stop()
        self._pending_single = False
        self._suppress_release = True
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_double()


# A paused Quit or autosave is painted first, so recovery guidance never hides it.
_NOTICE_ORDER = ("quit", "autosave", "recovery", "fonts")
# QStatusBar places this much space between two visible items.
_STATUS_ITEM_SPACING = 6
# QStatusBar insets its message from the bar's left edge and from the first
# permanent widget by a few pixels of its own. Reserving more than that keeps a
# fitted message from ever being clipped, whatever the platform style adds.
_MESSAGE_INSET = 16


def font_notice_text(missing: tuple[str, ...]) -> str | None:
    if not missing:
        return None
    names = ", ".join(missing)
    return (
        f"Missing fonts: {names}\n"
        "These fonts are not installed. Their text is shown with a substitute "
        "font, so its width and line breaks can differ from the original."
    )


class _NoticeLabel(QLabel):
    """Keep the full accessible notice while painting a compact status item."""

    def _line(self) -> str:
        return self.text().replace("\n", " · ")

    def compact_width(self) -> int:
        """The width that paints the whole notice, up to the label's maximum."""
        margins = self.contentsMargins()
        return min(
            self.maximumWidth(),
            self.fontMetrics().horizontalAdvance(self._line())
            + margins.left()
            + margins.right(),
        )

    def painted_text(self) -> str:
        return self.fontMetrics().elidedText(
            self._line(), Qt.TextElideMode.ElideRight, self.contentsRect().width()
        )

    @override
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(
            self.contentsRect(), int(self.alignment()), self.painted_text()
        )


class _StatusBarSpaceFilter(QObject):
    """Divide the status bar's space again whenever its width or items change."""

    def __init__(self, bar: QStatusBar, on_change: Callable[[], None]) -> None:
        super().__init__(bar)
        self._on_change = on_change
        bar.installEventFilter(self)

    @override
    def eventFilter(self, watched: QObject | None, event: QEvent | None) -> bool:
        if event is not None and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.LayoutRequest,
            QEvent.Type.Show,
        ):
            self._on_change()
        return False


class MainWindowStatusService:
    def __init__(self) -> None:
        self.tool_label: QLabel | None = None
        self.sheet_label: QLabel | None = None
        self.selection_label: QLabel | None = None
        self.autosave_error_label: _NoticeLabel | None = None
        self.recovery_button: QToolButton | None = None
        self._persistent_notices: dict[str, str] = {}
        # Track the displayed hint even when the active tool subsequently changes.
        self._shown_hint: str | None = None
        self.zoom_caption: QLabel | None = None
        self.zoom_out_button: QToolButton | None = None
        self.zoom_in_button: QToolButton | None = None
        self.zoom_fit_button: QToolButton | None = None
        self.zoom_label: QToolButton | None = None
        self.grid_button: QToolButton | None = None
        self._grid_actions: dict[str, QAction] = {}
        self._grid_opacity_actions: dict[int, QAction] = {}

    def init_status_bar(self, window: MainWindowLike) -> None:
        self.tool_label = QLabel()
        self.sheet_label = QLabel()
        self.selection_label = QLabel()
        self.autosave_error_label = _NoticeLabel()
        self.zoom_caption = QLabel("Zoom")

        self.autosave_error_label.setObjectName("statusAutosaveErrorLabel")
        self.autosave_error_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.autosave_error_label.setMaximumWidth(160)
        self.autosave_error_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.autosave_error_label.hide()
        self.recovery_button = QToolButton()
        self.recovery_button.setObjectName("statusRecoveryButton")
        self.recovery_button.setText("Recover…")
        self.recovery_button.setAccessibleName("Recover unsaved work")
        self.recovery_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.recovery_button.clicked.connect(
            lambda: recover_unsaved_work_for_window(window)
        )
        self.recovery_button.hide()

        for label in (
            self.tool_label,
            self.sheet_label,
            self.selection_label,
            self.zoom_caption,
        ):
            label.setObjectName("statusContextLabel")
            label.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        self.zoom_out_button = self._build_zoom_button(
            "−",
            f"Zoom out ({QKeySequence('Ctrl+-').toString(QKeySequence.SequenceFormat.NativeText)})",
            lambda: self._apply_zoom(window, zoom_out_for_window),
        )
        # The percent reads like a label but is interactive: a single click
        # resets to 100%, a double click opens a dialog to type an exact value.
        self.zoom_label = _ZoomPercentButton(
            on_single=lambda: self._apply_zoom(window, reset_zoom_for_window),
            on_double=lambda: self._prompt_zoom(window),
        )
        self.zoom_label.setText("100%")
        self.zoom_label.setToolTip(
            "Click or Space to reset to 100% · double-click or Enter to type a value"
        )
        self.zoom_label.setStatusTip(
            "Click or Space to reset zoom, double-click or Enter to enter a value"
        )
        self.zoom_label.setAutoRaise(True)
        self.zoom_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.zoom_label.setObjectName("statusZoomLabel")
        self.zoom_label.setMinimumWidth(46)
        self.zoom_in_button = self._build_zoom_button(
            "+",
            f"Zoom in ({QKeySequence('Ctrl++').toString(QKeySequence.SequenceFormat.NativeText)})",
            lambda: self._apply_zoom(window, zoom_in_for_window),
        )
        self.zoom_fit_button = self._build_zoom_button(
            "Fit",
            "Fit the page to the window",
            lambda: self._apply_zoom(window, fit_canvas_to_view_for_window),
        )
        self.zoom_fit_button.setObjectName("statusZoomFitButton")

        status_bar_for(window).addPermanentWidget(self.autosave_error_label, 1)
        status_bar_for(window).addPermanentWidget(self.recovery_button)
        status_bar_for(window).addPermanentWidget(self.tool_label)
        status_bar_for(window).addPermanentWidget(self.sheet_label)
        status_bar_for(window).addPermanentWidget(self.selection_label)
        status_bar_for(window).addPermanentWidget(self._build_grid_control(window))
        status_bar_for(window).addPermanentWidget(self.zoom_caption)
        # The four zoom controls read as one instrument: a single outlined
        # pill with the percentage in the middle and Fit set off at the end.
        zoom_group = QFrame()
        zoom_group.setObjectName("statusZoomGroup")
        zoom_layout = QHBoxLayout(zoom_group)
        zoom_layout.setContentsMargins(2, 0, 2, 0)
        zoom_layout.setSpacing(0)
        for widget in (
            self.zoom_out_button,
            self.zoom_label,
            self.zoom_in_button,
            self.zoom_fit_button,
        ):
            zoom_layout.addWidget(widget)
        bar = status_bar_for(window)
        bar.addPermanentWidget(zoom_group)
        bar.messageChanged.connect(
            lambda message: self._sync_feedback_space(window, message)
        )
        _StatusBarSpaceFilter(
            bar, lambda: self._sync_feedback_space(window, bar.currentMessage())
        )
        self.refresh_status_context(window)

    def _context_labels(self) -> list[QLabel]:
        """The context labels in the order they give up space.

        The zoom caption only names the control beside it and the tool and
        canvas repeat the toolbar and the window title, so the selection count
        goes last.
        """
        return [
            label
            for label in (
                self.zoom_caption,
                self.tool_label,
                self.sheet_label,
                self.selection_label,
            )
            if label is not None
        ]

    def _sync_feedback_space(self, window: MainWindowLike, message: str) -> None:
        if not message or message == self._shown_hint:
            self.show_active_tool_hint(window)
            return

        # Leave temporary feedback and its expiry timer under Qt's control.
        self._shown_hint = None
        status_bar_for(window).setToolTip("")
        for label in self._context_labels():
            label.hide()

    def _fit_hint(self, bar: QStatusBar, hint: str) -> str:
        """Budget from all labels so a wider bar can restore hidden context."""
        notice = self.autosave_error_label
        if notice is None:
            return hint

        labels = self._context_labels()
        if not bar.isVisible():
            for label in labels:
                label.show()
            bar.setToolTip("")
            return hint

        layout = bar.layout()
        if layout is not None:
            layout.activate()
        # Ignored notices contribute spacing but no width to the size hint.
        free = bar.width() - bar.sizeHint().width()
        free -= sum(_label_span(label) for label in labels if label.isHidden())
        metrics = bar.fontMetrics()
        hint_width = metrics.horizontalAdvance(hint)
        has_notice = not notice.isHidden()
        # A persistent warning takes priority. Otherwise retain enough of the
        # hint to be useful, keeping the selection count visible.
        target = notice.compact_width() if has_notice else hint_width + _MESSAGE_INSET
        for label in labels:
            hide = free < target and (has_notice or label is not self.selection_label)
            if hide:
                free += _label_span(label)
            label.setVisible(not hide)

        # A stretching notice can consume its maximum even for short text.
        room = max(
            0, free - _MESSAGE_INSET - (notice.maximumWidth() if has_notice else 0)
        )
        clipped = hint_width > room
        bar.setToolTip(hint if clipped else "")
        if not clipped or has_notice:
            # Keep the original status message alongside persistent warnings.
            return hint
        # An empty message would trigger restoration via messageChanged.
        return metrics.elidedText(hint, Qt.TextElideMode.ElideRight, room) or "…"

    def _build_grid_control(self, window: MainWindowLike) -> QToolButton:
        button = CornerMenuButton()
        button.setObjectName("statusGridButton")
        button.setStyleSheet(TOOLBAR_MENU_BUTTON_STYLE)
        button.setAutoRaise(True)
        button.setToolTip(GRID_CONTROL_HINT)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        button.clicked.connect(lambda _checked=False: self._cycle_grid(window))
        menu = QMenu(button)
        group = QActionGroup(menu)
        for mode in GRID_MODES:
            action = QAction(mode.title(), menu)
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(
                lambda _checked=False, value=mode: self._set_grid(window, value)
            )
            menu.addAction(action)
            self._grid_actions[mode] = action
        menu.addSeparator()
        opacity_group = QActionGroup(menu)
        for percent in GRID_STRENGTHS:
            action = QAction(f"Strength {percent}%", menu)
            action.setCheckable(True)
            opacity_group.addAction(action)
            action.triggered.connect(
                lambda _checked=False, value=percent: self._set_grid_opacity(
                    window, value
                )
            )
            menu.addAction(action)
            self._grid_opacity_actions[percent] = action
        menu.aboutToShow.connect(lambda: self.update_grid_control(window))
        button.setMenu(menu)
        self.grid_button = button
        return button

    def _set_grid(
        self, window: MainWindowLike, mode: Literal["none", "hex", "square"]
    ) -> None:
        from chemvas.ui.window.main_window_ports import set_grid_snap_for_window

        canvas = active_canvas_or_none_for_window(window)
        if canvas is None:
            return
        if mode != "none":
            canvas.runtime_state.tool_settings_state.grid_style = mode
        set_grid_snap_for_window(window, mode != "none")

    def _cycle_grid(self, window: MainWindowLike) -> None:
        canvas = active_canvas_or_none_for_window(window)
        if canvas is None:
            return
        settings = canvas.runtime_state.tool_settings_state
        if not settings.grid_snap_enabled:
            self._set_grid(window, "hex")
        elif settings.grid_style == "hex":
            self._set_grid(window, "square")
        else:
            self._set_grid(window, "none")

    def _set_grid_opacity(self, window: MainWindowLike, percent: int) -> None:

        canvas = active_canvas_or_none_for_window(window)
        if canvas is not None:
            canvas.runtime_state.tool_settings_state.grid_opacity = percent / 100
            viewport = canvas.viewport()
            if viewport is not None:
                viewport.update()
            self.update_grid_control(window)

    def update_grid_control(self, window: MainWindowLike) -> None:
        if self.grid_button is None:
            return
        canvas = active_canvas_or_none_for_window(window)
        self.grid_button.setEnabled(canvas is not None)
        settings = (
            canvas.runtime_state.tool_settings_state if canvas is not None else None
        )
        mode = (
            settings.grid_style
            if settings is not None and settings.grid_snap_enabled
            else "none"
        )
        self.grid_button.setText(f"Grid: {mode.title()}")
        for key, action in self._grid_actions.items():
            action.setChecked(key == mode)
        for percent, action in self._grid_opacity_actions.items():
            action.setChecked(
                settings is not None and round(settings.grid_opacity * 100) == percent
            )

    @staticmethod
    def _build_zoom_button(text: str, tooltip: str, callback) -> QToolButton:
        button = QToolButton()
        button.setObjectName("statusZoomButton")
        button.setText(text)
        button.setToolTip(tooltip)
        button.setStatusTip(tooltip)
        button.setAutoRaise(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _checked=False: callback())
        return button

    def _apply_zoom(self, window: MainWindowLike, zoom_action) -> None:
        if zoom_action is None:
            return
        self.update_zoom_label(zoom_action(window))

    def _prompt_zoom(self, window: MainWindowLike) -> None:
        current = current_zoom_percent_for_window(window)
        selected = prompt_zoom_percent(window, current)
        if selected is not None:
            self.update_zoom_label(set_zoom_percent_for_window(window, selected))

    def refresh_status_context(
        self, window: MainWindowLike, *, update_zoom: bool = True
    ) -> None:
        self.update_grid_control(window)
        self.update_tool_status_label(window)
        self.update_sheet_status_label(window)
        self.update_selection_status_label(window)
        if update_zoom:
            self.update_zoom_label(current_zoom_percent_for_window(window))
        self.update_font_notice(window)
        self._sync_feedback_space(window, status_bar_for(window).currentMessage())

    def update_tool_status_label(self, window: MainWindowLike) -> None:
        if self.tool_label is not None:
            self.tool_label.setText(self.active_tool_status_text(window))

    def update_sheet_status_label(self, window: MainWindowLike) -> None:
        if self.sheet_label is not None:
            self.sheet_label.setText(self.active_sheet_status_text(window))

    def update_selection_status_label(self, window: MainWindowLike) -> None:
        if self.selection_label is not None:
            canvas = active_canvas_or_none_for_window(window)
            objects = (
                canvas.services.scene_transform_controller.alignment_objects()
                if canvas is not None and self.current_selection_count(window)
                else []
            )
            text = f"Selection: {alignment_selection_summary(objects)}"
            marks = (
                []
                if canvas is None
                else [
                    item
                    for item in scene_selected_items_for(canvas)
                    if item.data(0) == "mark"
                ]
            )
            if canvas is not None and len(marks) == 1:
                text += " | " + mark_owner_text_for(canvas, marks[0])
            elif canvas is not None and marks:
                distant = sum(mark_is_distant_for(canvas, item) for item in marks)
                text += f" | Marks: {len(marks)}, far from owner: {distant}"
            self.selection_label.setText(text)
            self.selection_label.setToolTip(
                "Moving marks keeps their chemical owner. Dashed lines show their owners; amber means far away. Right-click a mark to reassign it."
                if marks
                else ""
            )
            # A collapsed selection count returns once its shorter text fits.
            self._sync_feedback_space(window, status_bar_for(window).currentMessage())

    def update_zoom_label(self, zoom_percent: int) -> None:
        if self.zoom_label is None:
            return
        self.zoom_label.setText(f"{zoom_percent}%")
        hint = (
            f"Zoom: {zoom_percent}% · Click or Space to reset to 100% · "
            "double-click or Enter to type a value"
        )
        self.zoom_label.setToolTip(hint)
        self.zoom_label.setStatusTip(hint)

    def show_error_message(
        self, window: MainWindowLike, message: str, *, timeout: int
    ) -> None:
        bar = status_bar_for(window)
        bar.setProperty("statusState", "error")
        _repolish(bar)
        bar.showMessage(message, timeout)
        reset_timer = QTimer(window)
        reset_timer.setSingleShot(True)
        reset_timer.timeout.connect(lambda: self.reset_status_state(window))
        reset_timer.timeout.connect(reset_timer.deleteLater)
        reset_timer.start(timeout)

    def set_autosave_error(self, window: MainWindowLike, message: str | None) -> None:
        self._set_persistent_notice("autosave", message)
        self._sync_feedback_space(window, status_bar_for(window).currentMessage())

    def set_recovery_notice(self, window: MainWindowLike, message: str | None) -> None:
        self._set_persistent_notice("recovery", message)
        button = self.recovery_button
        if button is not None:
            button.setToolTip(message or "")
            button.setAccessibleDescription(message or "")
            button.setVisible(message is not None)
        self._sync_feedback_space(window, status_bar_for(window).currentMessage())

    def update_font_notice(self, window: MainWindowLike) -> None:
        """Say which of the active document's fonts are drawn as substitutes."""
        if self.autosave_error_label is None:
            return
        canvas = active_canvas_or_none_for_window(window)
        missing = (
            ()
            if canvas is None
            else canvas.runtime_state.document_metadata_state.missing_fonts
        )
        message = font_notice_text(missing)
        if self._persistent_notices.get("fonts") == message:
            return
        self._set_persistent_notice("fonts", message)
        self._sync_feedback_space(window, status_bar_for(window).currentMessage())

    def set_quit_notice(self, window: MainWindowLike, message: str | None) -> None:
        self._set_persistent_notice("quit", message)
        self._sync_feedback_space(window, status_bar_for(window).currentMessage())

    def _set_persistent_notice(self, channel: str, message: str | None) -> None:
        if message is None:
            self._persistent_notices.pop(channel, None)
        else:
            self._persistent_notices[channel] = message
        message = (
            "\n".join(
                self._persistent_notices[channel]
                for channel in _NOTICE_ORDER
                if channel in self._persistent_notices
            )
            or None
        )
        label = self.autosave_error_label
        if label is None:
            raise RuntimeError("status bar must be initialized before autosave status")
        if message is None:
            label.clear()
            label.setToolTip("")
            label.setStatusTip("")
            label.hide()
            return
        label.setText(message)
        label.setToolTip(message)
        label.setStatusTip(message)
        label.show()

    def reset_status_state(self, window: MainWindowLike) -> None:
        bar = status_bar_for(window)
        bar.setProperty("statusState", "")
        _repolish(bar)

    def status_context_texts(self) -> dict[str, str]:
        return {
            "tool": self.tool_label.text() if self.tool_label is not None else "",
            "sheet": self.sheet_label.text() if self.sheet_label is not None else "",
            "selection": self.selection_label.text()
            if self.selection_label is not None
            else "",
            "zoom_caption": self.zoom_caption.text()
            if self.zoom_caption is not None
            else "",
            "zoom": self.zoom_label.text() if self.zoom_label is not None else "",
        }

    def has_zoom_label(self) -> bool:
        return self.zoom_label is not None

    def active_tool_status_text(self, window: MainWindowLike) -> str:
        canvas = active_canvas_or_none_for_window(window)
        if canvas is None:
            return "Tool: None"
        tool_name = active_tool_name_for_window(window)
        if not tool_name:
            return "Tool: None"
        return f"Tool: {tool_display_name(str(tool_name))}"

    def active_tool_hint_text(self, window: MainWindowLike) -> str:
        page_override = window.runtime_state.context_bar_page_override
        if page_override == "ring_fill":
            return tool_hint_text("select", page=page_override)
        canvas = active_canvas_or_none_for_window(window)
        if canvas is None:
            return "No active canvas"
        tool_name = active_tool_name_for_window(window)
        if not tool_name:
            return "Choose a drawing tool"
        key = str(tool_name)
        color = None
        if key == "color":
            tool = color_tool_for_window(window)
            color = None if tool is None else tool.current_color
        return tool_hint_text(key, color=color)

    def show_active_tool_hint(self, window: MainWindowLike) -> None:
        bar = status_bar_for(window)
        shown = self._fit_hint(bar, self.active_tool_hint_text(window))
        self._shown_hint = shown
        if bar.currentMessage() != shown:
            bar.showMessage(shown)

    def active_sheet_status_text(self, window: MainWindowLike) -> str:
        canvas_count = window.tab_references.canvas_count()
        if canvas_count <= 0:
            return "Canvas: None"
        canvas_name = active_canvas_name_for_window(window) or "Untitled"
        return f"Canvas: {canvas_name}"

    def current_selection_count(self, window: MainWindowLike) -> int:
        canvas = active_canvas_or_none_for_window(window)
        if canvas is None:
            return 0
        return selection_status_count_for(canvas)


def _label_span(label: QLabel) -> int:
    """The bar width a context label frees when it collapses."""
    return label.sizeHint().width() + _STATUS_ITEM_SPACING


def _repolish(bar: QStatusBar) -> None:
    """Re-apply the stylesheet after a dynamic property changed."""
    style = bar.style()
    if style is not None:
        style.unpolish(bar)
        style.polish(bar)


__all__ = ["MainWindowStatusService"]
