from __future__ import annotations

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QColor, QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from chemvas.bootstrap.window_registry import open_new_window
from chemvas.shell.window_registry import open_windows
from chemvas.ui.canvas.canvas_text_style_state import set_text_style_for
from chemvas.ui.canvas.canvas_tool_settings_state import set_tool_setting_for
from chemvas.ui.canvas.sheet_setup_access import set_sheet_setup_for
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    set_zoom_percent_for_window,
)
from tests.document_file_helpers import read_document
from tests.gui_workflow_support import _tool, populate, release, start_drag


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


@pytest.fixture
def source(app):
    window = open_new_window()
    assert QTest.qWaitForWindowExposed(window, 5000)
    canvas = active_canvas_for_window(window)
    yield window, canvas
    for item in reversed(open_windows()):
        item.services.canvas_document_service.mark_clean(active_canvas_for_window(item))
        item.close()
    app.processEvents()


def _customize(canvas):
    canvas.renderer.set_bond_length(47.5)
    set_sheet_setup_for(canvas, "Letter", "portrait")
    set_tool_setting_for(canvas, "arrow_line_width", 2.5)
    set_tool_setting_for(canvas, "arrow_head_scale", 0.7)
    set_tool_setting_for(canvas, "orbital_phase_enabled", True)
    values = {
        "text_font_family": "DejaVu Sans",
        "text_font_size": 17,
        "text_font_weight": 600,
        "text_italic": True,
        "text_color": QColor("#13579b"),
        "text_alignment": Qt.AlignmentFlag.AlignRight,
        "text_line_spacing": 1.7,
        "note_box_enabled": True,
        "note_box_color": QColor("#2468ac"),
        "note_box_alpha": 0.4,
        "note_border_enabled": True,
        "note_border_color": QColor("#975321"),
        "note_border_width": 2.0,
        "note_padding": 9.0,
    }
    for name, value in values.items():
        set_text_style_for(canvas, name, value)


def _new_canvas(window):
    action = next(
        action
        for action in window.findChildren(QAction)
        if action.text() == "New Canvas"
    )
    before = open_windows()
    action.trigger()
    QApplication.processEvents()
    created = [item for item in open_windows() if item not in before]
    assert len(created) == 1
    assert QTest.qWaitForWindowExposed(created[0], 5000)
    return created[0], active_canvas_for_window(created[0])


@pytest.mark.parametrize(
    "command",
    [
        QKeySequence.StandardKey.New,
        QKeySequence.StandardKey.Save,
        QKeySequence.StandardKey.Close,
    ],
)
def test_document_shortcuts_finish_the_pending_bond_length(
    source, tmp_path, monkeypatch, command
):
    window, canvas = source
    _tool(window, "bond")
    populate(canvas, "molecule")
    path = tmp_path / "source.cdxml"
    assert window.services.document_action_service.save_canvas_to_path(
        window, str(path)
    )
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    count = len(history.state.history)
    questions = []

    def cancel(_parent, _title, message, *_args):
        questions.append(message)
        return QMessageBox.StandardButton.Cancel

    monkeypatch.setattr(QMessageBox, "question", cancel)
    field = window.services.context_bar_service._bond_length_spin
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, "32")
    assert field.hasFocus() and field.value() == 32
    assert canvas.renderer.style.bond_length_px != 32
    QTest.keySequence(field, QKeySequence(command))
    QApplication.processEvents()

    if command == QKeySequence.StandardKey.New:
        (created,) = [item for item in open_windows() if item is not window]
        new_canvas = active_canvas_for_window(created)
        assert new_canvas.renderer.style.bond_length_px == 32
        assert not created.isWindowModified() and not new_canvas.model.atoms
    elif command == QKeySequence.StandardKey.Save:
        assert read_document(path).state["settings"]["bond_length_px"] == 32
    else:
        assert len(questions) == 1 and window in open_windows()
    assert window.isWindowModified() == (command != QKeySequence.StandardKey.Save)
    assert canvas.renderer.style.bond_length_px == 32
    assert len(history.state.history) == count + 1
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


@pytest.mark.parametrize(("kind", "saved"), [("molecule", True), ("line", False)])
def test_new_canvas_cancels_unfinished_drag_without_losing_redo(
    source, tmp_path, kind, saved
):
    window, canvas = source
    set_zoom_percent_for_window(window, 180)
    canvas.centerOn(0, 0)
    point, item = populate(canvas, kind)
    if saved:
        assert window.services.document_action_service.save_canvas_to_path(
            window, str(tmp_path / "source.cdxml")
        )
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    history = canvas.services.history_service
    canvas.services.selection.select_all()
    canvas.services.scene_delete_controller.delete_selected_items()
    cleared = snapshot()
    history.undo()
    assert snapshot() == before and history.can_redo()
    stacks = history.capture_stack_snapshot()

    end = start_drag(canvas, kind, point, item)
    tool = canvas.services.tool_controller.active
    assert tool.has_active_gesture
    try:
        created_window, created = _new_canvas(window)
        assert not tool.has_active_gesture
        assert not created_window.isWindowModified() and not created.model.atoms
    finally:
        release(canvas, end)

    assert snapshot() == before
    history.verify_stack_snapshot(stacks)
    assert window.isWindowModified() == (not saved)
    history.redo()
    assert snapshot() == cleared


def test_new_canvas_inherits_all_document_settings_without_content(source, tmp_path):
    window, canvas = source
    _customize(canvas)
    canvas.services.canvas_atom_mutation_service.add_atom("O", 0, 0)
    services = window.services
    services.document_action_service.save_canvas_to_path(
        window, str(tmp_path / "source.cdxml")
    )
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = tuple(canvas.services.history_service.state.history)

    created_window, created = _new_canvas(window)
    after = created.services.canvas_document_session_service.snapshot_state()
    assert after["settings"] == before["settings"]
    assert not created.model.atoms and not created.model.bonds
    assert not created.services.history_service.state.history
    assert not created.services.history_service.state.redo_stack
    assert created.runtime_state.document_metadata_state.file_path is None
    assert not created_window.services.canvas_document_service.is_dirty(created)
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert tuple(canvas.services.history_service.state.history) == history
    assert created_window is not window

    path = tmp_path / "inherited.cdxml"
    created_window.services.document_action_service.save_canvas_to_path(
        created_window, str(path)
    )
    assert read_document(path).state["settings"] == before["settings"]


def test_new_canvas_text_colors_are_independent_and_inheritance_is_transitive(source):
    window, canvas = source
    _customize(canvas)
    created_window, created = _new_canvas(window)
    assert (
        created.services.canvas_document_session_service.snapshot_state()["settings"]
        == canvas.services.canvas_document_session_service.snapshot_state()["settings"]
    )
    source_colors = canvas.runtime_state.text_style_state
    created_colors = created.runtime_state.text_style_state
    for field in ("text_color", "note_box_color", "note_border_color"):
        original = QColor(getattr(source_colors, field))
        getattr(created_colors, field).setNamedColor("#abcdef")
        assert getattr(source_colors, field) == original
    created.renderer.set_bond_length(31.0)
    _, third = _new_canvas(created_window)
    assert (
        third.services.canvas_document_session_service.snapshot_state()["settings"]
        == created.services.canvas_document_session_service.snapshot_state()["settings"]
    )


def test_plain_window_creation_does_not_inherit_reference_settings(source):
    window, canvas = source
    defaults = canvas.services.canvas_document_session_service.snapshot_state()[
        "settings"
    ]
    _customize(canvas)
    created = active_canvas_for_window(open_new_window(window))
    assert (
        created.services.canvas_document_session_service.snapshot_state()["settings"]
        == defaults
    )
