from chemvas.ui.canvas.canvas_scene_items_state import require_scene_record_id

"""Image Properties can target one panel without breaking its native group."""

from io import BytesIO

import pytest
from PIL import Image
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QAction
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QInputDialog,
    QMessageBox,
)

from chemvas.domain.document import image_state_from_bytes
from chemvas.ui.canvas.canvas_group_state import register_group_for
from chemvas.ui.canvas.input_view_access import set_zoom_for
from chemvas.ui.scene.image_actions import ImagePropertiesDialog
from tests.document_file_helpers import read_document
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import fresh_window as fresh_window
from tests.gui_workflow_support import qt_errors as qt_errors


def _panels(canvas, count=2):
    panels = []
    for index in range(count):
        output = BytesIO()
        Image.new("RGB", (80 + index, 40), (20, 80 + index, 160)).save(
            output, format="PNG"
        )
        panels.append(
            canvas.services.scene_item_controller.create_scene_item_from_state(
                image_state_from_bytes(output.getvalue(), x=120 * index)
            )
        )
    group_id = register_group_for(
        canvas, set(), [require_scene_record_id(item) for item in panels]
    )
    panels[0].setSelected(True)
    assert all(item.isSelected() for item in panels)
    return panels, group_id


def _action(window):
    return next(
        action
        for action in window.findChildren(QAction)
        if action.text() == "Image Properties..."
    )


@pytest.mark.parametrize("chosen", [0, 1])
def test_choose_grouped_panel_changes_only_target_and_reopens(
    fresh_window, monkeypatch, tmp_path, chosen
):
    window, canvas = fresh_window
    panels, group_id = _panels(canvas)
    original_group = canvas.runtime_state.group_state.groups[group_id]
    before = canvas.services.canvas_document_session_service.snapshot_state()
    calls = []

    def choose(_parent, title, label, values, current=0, editable=True):
        assert title == "Image Properties"
        assert "image" in label.lower()
        assert not editable
        assert len(values) == 2
        assert "80" in values[0] and "81" in values[1]
        assert "120" in values[1]
        calls.append(tuple(values))
        return values[chosen], True

    def edit(dialog):
        assert dialog.image_state() == panels[chosen].image_state()
        dialog.opacity.setValue(35)
        return QDialog.DialogCode.Accepted

    notices = []
    monkeypatch.setattr(QInputDialog, "getItem", choose)
    monkeypatch.setattr(ImagePropertiesDialog, "exec", edit)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: notices.append(args))
    _action(window).trigger()
    assert len(calls) == 1
    assert notices == []
    assert panels[chosen].opacity() == 0.35
    assert panels[1 - chosen].opacity() == 1
    assert all(item.isSelected() for item in panels)
    assert canvas.runtime_state.group_state.groups[group_id] is original_group
    after = canvas.services.canvas_document_session_service.snapshot_state()
    assert len(canvas.services.history_service.state.history) == 1
    canvas.services.history_service.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    canvas.services.history_service.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    path = tmp_path / "panels.cdxml"
    session = canvas.services.canvas_document_session_service
    assert session.save_to_file(str(path)) == []
    session.apply_state(read_document(path).state)
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


@pytest.mark.parametrize("outcome", ["choose_cancel", "properties_cancel", "noop"])
def test_grouped_properties_cancel_and_noop_are_exact(
    fresh_window, monkeypatch, outcome
):
    window, canvas = fresh_window
    panels, group_id = _panels(canvas)
    original_group = canvas.runtime_state.group_state.groups[group_id]
    history = canvas.services.history_service
    before = canvas.services.canvas_document_session_service.snapshot_state()
    stacks = history.capture_stack_snapshot()
    calls = []
    warnings = []

    def choose(_parent, _title, _label, values, current=0, editable=True):
        calls.append("choose")
        return values[1], outcome != "choose_cancel"

    def edit(dialog):
        calls.append("properties")
        if outcome == "properties_cancel":
            dialog.opacity.setValue(35)
            return QDialog.DialogCode.Rejected
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QInputDialog, "getItem", choose)
    monkeypatch.setattr(ImagePropertiesDialog, "exec", edit)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    _action(window).trigger()
    assert calls == (
        ["choose"] if outcome == "choose_cancel" else ["choose", "properties"]
    )
    assert warnings == []
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.verify_stack_snapshot(stacks)
    assert canvas.runtime_state.group_state.groups[group_id] is original_group
    assert all(item.isSelected() for item in panels)


def test_single_image_still_opens_directly(fresh_window, monkeypatch):
    window, canvas = fresh_window
    panels, _group_id = _panels(canvas, count=1)
    calls = []
    monkeypatch.setattr(
        QInputDialog,
        "getItem",
        lambda *args, **kwargs: pytest.fail("unexpected chooser"),
    )

    def edit(dialog):
        calls.append(dialog.image_state())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ImagePropertiesDialog, "exec", edit)
    _action(window).trigger()
    assert calls == [panels[0].image_state()]


@pytest.mark.parametrize("count", [1, 2])
def test_properties_keep_moved_image_in_view_at_high_zoom(
    fresh_window, monkeypatch, count
):
    window, canvas = fresh_window
    panels, _group_id = _panels(canvas, count=count)
    set_zoom_for(canvas, 4)
    canvas.centerOn(0, 0)
    viewport = canvas.viewport()
    first = panels[0]
    assert viewport.rect().contains(
        canvas.mapFromScene(first.sceneBoundingRect().center())
    )

    def choose(_parent, _title, _label, values, *_args):
        return values[0], True

    def move(dialog):
        dialog.fields["x"].setValue(-320)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QInputDialog, "getItem", choose)
    monkeypatch.setattr(ImagePropertiesDialog, "exec", move)
    _action(window).trigger()
    assert first.image_state()["x"] == -320
    assert viewport.rect().contains(
        canvas.mapFromScene(first.sceneBoundingRect().center())
    )
    assert canvas.transform().m11() == 4
    assert all(item.isSelected() for item in panels)

    canvas.centerOn(0, 0)
    origin = canvas.mapFromScene(first.sceneBoundingRect().center())

    def fade(dialog):
        dialog.opacity.setValue(30)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ImagePropertiesDialog, "exec", fade)
    _action(window).trigger()
    assert first.opacity() == 0.3
    assert canvas.mapFromScene(first.sceneBoundingRect().center()) == origin


def test_real_chooser_and_property_dialog_preserve_group(fresh_window, app, tmp_path):
    window, canvas = fresh_window
    panels, group_id = _panels(canvas)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    original_group = canvas.runtime_state.group_state.groups[group_id]
    events = []

    def edit_panel():
        dialog = app.activeModalWidget()
        try:
            assert isinstance(dialog, ImagePropertiesDialog)
            width = dialog.fields["width"]
            width.setFocus()
            width.selectAll()
            QTest.keyClicks(width, "137")
            dialog.opacity.setFocus()
            dialog.opacity.selectAll()
            QTest.keyClicks(dialog.opacity, "35")
            buttons = dialog.findChild(QDialogButtonBox)
            QTest.mouseClick(
                buttons.button(QDialogButtonBox.StandardButton.Ok),
                Qt.MouseButton.LeftButton,
            )
            events.append("edited")
        finally:
            if dialog is not None and dialog.isVisible():
                dialog.reject()

    def choose_panel():
        dialog = app.activeModalWidget()
        try:
            assert isinstance(dialog, QInputDialog)
            combo = dialog.findChild(QComboBox)
            assert combo.count() == 2 and not combo.isEditable()
            combo.setFocus()
            QTest.keyClick(combo, Qt.Key.Key_Down)
            assert combo.currentIndex() == 1
            buttons = dialog.findChild(QDialogButtonBox)
            QTest.mouseClick(
                buttons.button(QDialogButtonBox.StandardButton.Ok),
                Qt.MouseButton.LeftButton,
            )
            events.append("chosen")
            QTimer.singleShot(0, edit_panel)
        finally:
            if dialog is not None and dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, choose_panel)
    _action(window).trigger()
    assert events == ["chosen", "edited"]
    assert panels[0].opacity() == 1 and panels[1].opacity() == 0.35
    assert panels[0].rect().width() == 80
    assert panels[1].rect().width() == 137
    assert panels[1].rect().height() == pytest.approx(137 * 40 / 81, abs=1e-12)
    assert canvas.runtime_state.group_state.groups[group_id] is original_group
    assert all(item.isSelected() for item in panels)
    canvas.services.history_service.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    canvas.services.history_service.redo()
    session = canvas.services.canvas_document_session_service
    resized = session.snapshot_state()
    path = tmp_path / "resized-panels.cdxml"
    assert session.save_to_file(str(path)) == []
    session.apply_state(read_document(path).state)
    assert session.snapshot_state() == resized
    assert resized["images"][1]["height"] == pytest.approx(137 * 40 / 81, abs=1e-12)


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Escape])
def test_image_size_keyboard_accept_or_cancel(fresh_window, app, key):
    window, canvas = fresh_window
    panels, _ = _panels(canvas, count=1)
    session = canvas.services.canvas_document_session_service
    history = canvas.services.history_service
    before = session.snapshot_state()
    stack = history.capture_stack_snapshot()
    closed = []

    def edit():
        dialog = app.activeModalWidget()
        try:
            assert isinstance(dialog, ImagePropertiesDialog)
            for name, value in (("x", "-37"), ("width", "137")):
                field = dialog.fields[name]
                field.setFocus()
                field.selectAll()
                QTest.keyClicks(field, value)
            QTest.keyClick(field, key)
            closed.append(not dialog.isVisible())
        finally:
            if dialog is not None and dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, edit)
    _action(window).trigger()
    assert closed == [True]
    if key == Qt.Key.Key_Escape:
        history.verify_stack_snapshot(stack)
    else:
        state = panels[0].image_state()
        assert (state["x"], state["width"], state["height"]) == (-37, 137, 68.5)
        history.undo()
    assert session.snapshot_state() == before
