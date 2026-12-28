from __future__ import annotations

import time
from types import SimpleNamespace
from unittest import mock

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMainWindow

from chemvas.ui.canvas.canvas_tool_settings_state import CanvasToolSettingsState
from chemvas.ui.window import main_window_status_service as module
from chemvas.ui.window.main_window_config import TOOL_HINTS
from chemvas.ui.window.main_window_state import MainWindowState
from chemvas.ui.window.main_window_status_service import MainWindowStatusService
from tests.runtime_state import canvas_runtime_state


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _wait_until(predicate) -> None:
    deadline = time.monotonic() + 60
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(10)
    assert predicate(), "the status bar did not change within 60 s"


def _service(
    monkeypatch: pytest.MonkeyPatch,
    *,
    active_tool_name_for_window=None,
    current_zoom_percent_for_window=None,
    active_canvas_or_none_for_window=None,
):
    """Build the service with the window ports patched on its module."""
    ports = {
        "color_tool_for_window": lambda _window: None,
        "active_tool_name_for_window": active_tool_name_for_window or mock.Mock(),
        "current_zoom_percent_for_window": current_zoom_percent_for_window
        or mock.Mock(return_value=100),
        "active_canvas_or_none_for_window": active_canvas_or_none_for_window
        or mock.Mock(
            return_value=SimpleNamespace(
                runtime_state=canvas_runtime_state(
                    tool_settings_state=CanvasToolSettingsState()
                )
            )
        ),
    }
    for name, port in ports.items():
        monkeypatch.setattr(module, name, port)
    return MainWindowStatusService()


def _window(page_override: str | None = None, **attrs) -> SimpleNamespace:
    """Fake window whose runtime_state owns the context-bar page override."""
    return SimpleNamespace(
        runtime_state=MainWindowState(context_bar_page_override=page_override),
        **attrs,
    )


def _qt_window(canvas_count: int = 1) -> QMainWindow:
    """Real window carrying the owner state the status service reads."""
    window = QMainWindow()
    window.runtime_state = MainWindowState()
    window.tab_references = SimpleNamespace(canvas_count=lambda: canvas_count)
    return window


def test_active_tool_hint_text_respects_ring_fill_override_without_canvas_lookup(
    monkeypatch,
) -> None:
    active_tool_name_for_window = mock.Mock(return_value="select")
    active_canvas_or_none_for_window = mock.Mock(return_value=object())
    service = _service(
        monkeypatch,
        active_tool_name_for_window=active_tool_name_for_window,
        active_canvas_or_none_for_window=active_canvas_or_none_for_window,
    )

    assert (
        service.active_tool_hint_text(_window("ring_fill")) == TOOL_HINTS["ring_fill"]
    )
    active_canvas_or_none_for_window.assert_not_called()
    active_tool_name_for_window.assert_not_called()


def test_show_error_message_owns_reset_timer_by_window(qapp, monkeypatch) -> None:
    service = _service(monkeypatch)
    window = QMainWindow()
    bar = window.statusBar()

    service.show_error_message(window, "Invalid molecule", timeout=500)

    reset_timers = [child for child in window.children() if isinstance(child, QTimer)]
    assert len(reset_timers) == 1
    assert reset_timers[0].parent() is window
    assert reset_timers[0].isSingleShot()
    assert reset_timers[0].isActive()
    assert bar.property("statusState") == "error"
    assert bar.currentMessage() == "Invalid molecule"
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(window)


def test_error_reset_timer_is_cancelled_when_window_is_deleted(
    qapp, monkeypatch
) -> None:
    service = _service(monkeypatch)
    service.reset_status_state = mock.Mock()
    window = QMainWindow()

    service.show_error_message(window, "Invalid molecule", timeout=10)
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(window)
    QTest.qWait(30)

    service.reset_status_state.assert_not_called()


def test_autosave_error_stays_visible_until_cleared(qapp, monkeypatch) -> None:
    service = _service(monkeypatch)
    window = _qt_window()
    service.init_status_bar(window)
    label = service.autosave_error_label
    assert label is not None and label.isHidden()

    message = "Autosave paused: disk full"
    service.set_autosave_error(window, message)

    assert label.text() == message
    assert label.toolTip() == message
    assert label.statusTip() == message
    assert not label.isHidden()

    service.set_autosave_error(window, None)

    assert label.text() == ""
    assert label.toolTip() == ""
    assert label.statusTip() == ""
    assert label.isHidden()
    window.close()


def test_autosave_error_requires_initialized_status_bar(monkeypatch) -> None:
    service = _service(monkeypatch)

    with pytest.raises(RuntimeError, match="status bar must be initialized"):
        service.set_autosave_error(mock.Mock(), "Autosave paused: disk full")


def test_refresh_status_context_uses_injected_zoom_port(monkeypatch) -> None:
    current_zoom_percent_for_window = mock.Mock(return_value=175)
    service = _service(
        monkeypatch, current_zoom_percent_for_window=current_zoom_percent_for_window
    )
    service.update_selection_status_label = mock.Mock()
    service.update_zoom_label = mock.Mock()
    window = _window(None, statusBar=mock.Mock(return_value=mock.Mock()))

    service.refresh_status_context(window)

    current_zoom_percent_for_window.assert_called_once_with(window)
    service.update_zoom_label.assert_called_once_with(175)


def test_empty_status_tip_and_expired_feedback_restore_current_tool_hint(
    qapp, monkeypatch
):
    from PyQt6.QtGui import QStatusTipEvent

    expected_hint = TOOL_HINTS["select"]
    tool = mock.Mock(return_value="bond")
    service = _service(monkeypatch, active_tool_name_for_window=tool)
    window = _qt_window()
    service.init_status_bar(window)
    bar = window.statusBar()
    QCoreApplication.sendEvent(window, QStatusTipEvent("Hover feedback"))
    assert bar.currentMessage() == "Hover feedback"
    tool.return_value = "select"
    QCoreApplication.sendEvent(window, QStatusTipEvent(""))
    assert bar.currentMessage() == expected_hint
    bar.showMessage("Saved", 10)
    assert bar.currentMessage() == "Saved"
    _wait_until(lambda: bar.currentMessage() == expected_hint)
    service.show_error_message(window, "Invalid molecule", timeout=10)
    assert bar.currentMessage() == "Invalid molecule"
    _wait_until(
        lambda: (
            bar.currentMessage() == expected_hint and bar.property("statusState") == ""
        )
    )
    window.close()


def test_hint_fits_beside_the_selection_and_restores_on_widening(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(monkeypatch, active_tool_name_for_window=lambda _: "select")
    window = _qt_window()
    try:
        service.init_status_bar(window)
        bar = window.statusBar()
        hint = TOOL_HINTS["select"]
        metrics = bar.fontMetrics()
        window.resize(1600, 240)
        window.show()
        qapp.processEvents()
        wide = bar.sizeHint().width() + metrics.horizontalAdvance(hint) + 260
        window.resize(wide, 240)
        qapp.processEvents()
        selection = service.selection_label
        assert selection is not None and selection.isHidden()
        selection.setText("Selection: 1 molecule")
        service.show_active_tool_hint(window)
        qapp.processEvents()
        assert selection.isVisible()
        assert bar.currentMessage() == hint
        assert not bar.toolTip()

        window.resize(bar.sizeHint().width() + 20, 240)
        _wait_until(lambda: bar.toolTip() == hint)
        assert selection.isVisible()
        assert bar.currentMessage().endswith("…")
        _wait_until(
            lambda: metrics.horizontalAdvance(bar.currentMessage()) <= selection.x()
        )

        window.resize(wide, 240)
        _wait_until(lambda: bar.currentMessage() == hint)
        assert not bar.toolTip()
    finally:
        window.close()


def test_feedback_survives_refresh_and_restores_latest_clipped_hint(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = mock.Mock(return_value="select")
    service = _service(monkeypatch, active_tool_name_for_window=tool)
    window = _qt_window()
    try:
        service.init_status_bar(window)
        bar = window.statusBar()
        window.resize(1600, 240)
        window.show()
        qapp.processEvents()
        assert service.selection_label is not None
        service.selection_label.setText("Selection: 1 molecule")
        service.show_active_tool_hint(window)
        qapp.processEvents()
        # Leave space for a shortened message and the selection count.
        window.resize(bar.sizeHint().width() + 120, 240)
        _wait_until(lambda: bar.toolTip() == TOOL_HINTS["select"])
        bar.showMessage("Saved")
        tool.return_value = "bond"
        service.refresh_status_context(window)
        assert bar.currentMessage() == "Saved"
        # The refresh reads the real selection, which this window has none of.
        service.selection_label.setText("Selection: 1 molecule")
        service.set_autosave_error(window, "Autosave paused: disk full")
        qapp.processEvents()
        assert bar.currentMessage() == "Saved"
        assert not bar.toolTip()
        assert service.selection_label is not None
        assert service.selection_label.isHidden()
        assert service.autosave_error_label is not None
        assert service.autosave_error_label.isVisible()

        service.set_autosave_error(window, None)
        bar.clearMessage()
        _wait_until(lambda: bar.toolTip() == TOOL_HINTS["bond"])
        assert bar.currentMessage().startswith("Drag to draw")
        assert service.selection_label.isVisible()
    finally:
        window.close()


@pytest.mark.parametrize(
    "key,action", [("select_rotation", "rotate"), ("select_selection", "Delete")]
)
def test_narrow_selection_hint_keeps_both_actions(qapp, monkeypatch, key, action):
    service = _service(monkeypatch, active_tool_name_for_window=lambda _: "select")
    window = _qt_window()
    hint = TOOL_HINTS[key]
    monkeypatch.setattr(service, "active_tool_hint_text", lambda _: hint)
    try:
        service.init_status_bar(window)
        bar = window.statusBar()
        window.resize(1600, 240)
        window.show()
        qapp.processEvents()
        service.selection_label.setText("Selection: 1 molecule")
        service.show_active_tool_hint(window)
        qapp.processEvents()
        room = bar.fontMetrics().horizontalAdvance(hint) * 3 // 4
        window.resize(bar.sizeHint().width() + room, 240)
        _wait_until(lambda: bar.toolTip() == hint)
        assert "move" in bar.currentMessage()
        assert action in bar.currentMessage()
        assert service.selection_label.isVisible()
        window.resize(1600, 240)
        _wait_until(lambda: bar.currentMessage() == hint)
        assert not bar.toolTip()
    finally:
        window.close()
