"""Typing updates the unsaved marker without resnapshotting image payloads."""

import xml.etree.ElementTree as ET
from unittest.mock import Mock

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.ui.canvas.canvas_document_metadata_state import mark_document_dirty_for
from chemvas.ui.canvas.canvas_window_access import notify_document_change_for
from tests.gui_workflow_support import _click, _key, _redo, _saved_note, _tool
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


def test_live_note_keys_take_at_most_one_full_snapshot(drawing, tmp_path, monkeypatch):
    window, canvas = drawing
    _saved_note(drawing, tmp_path)
    session = canvas.services.canvas_document_session_service
    snapshot = Mock(wraps=session.snapshot_state)
    monkeypatch.setattr(session, "snapshot_state", snapshot)

    QTest.keyClicks(canvas, "0123456789")

    assert window.isWindowModified()
    assert snapshot.call_count <= 1


def test_native_undo_and_retyping_saved_content_update_the_marker(drawing, tmp_path):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    QTest.keyClicks(canvas, " changed")
    assert window.isWindowModified()
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert not window.isWindowModified()
    _redo(canvas)
    assert window.isWindowModified()
    for _ in " changed":
        _key(canvas, Qt.Key.Key_Backspace)
    assert note.toPlainText() == "alpha beta gamma"
    assert not window.isWindowModified()


def test_saving_during_edit_resets_the_baseline_for_native_undo(drawing, tmp_path):
    window, canvas = drawing
    note = _saved_note(drawing, tmp_path)
    QTest.keyClicks(canvas, " saved")
    actions = window.services.document_action_service
    assert actions.save_canvas_to_path(window, str(tmp_path / "active.cdxml"))
    assert not window.isWindowModified()
    assert note.hasFocus()
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert window.isWindowModified()
    _redo(canvas)
    assert not window.isWindowModified()
    QTest.keyClicks(canvas, " next")
    assert window.isWindowModified()


@pytest.mark.parametrize("new_note", [True, False])
def test_undo_stops_at_the_saved_text_when_typing_continues(
    drawing, tmp_path, new_note
):
    window, canvas = drawing
    if new_note:
        assert window.services.document_action_service.save_canvas_to_path(
            window, str(tmp_path / "draft.cdxml")
        )
        _tool(window, "note")
        _click(canvas, QPointF(-80, 35))
        note = canvas.runtime_state.note_items()[0]
    else:
        note = _saved_note(drawing, tmp_path)
    before = note.toPlainText()
    QTest.keyClicks(canvas, "EtOH")
    _key(canvas, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert not window.isWindowModified()
    QTest.keyClicks(canvas, " 10 mL")
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.hasFocus() and note.toPlainText() == before + "EtOH"
    assert not window.isWindowModified()
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == before
    assert window.isWindowModified()
    _redo(canvas)
    assert note.toPlainText() == before + "EtOH"
    assert not window.isWindowModified()
    _redo(canvas)
    assert note.toPlainText() == before + "EtOH 10 mL"
    assert window.isWindowModified()


@pytest.mark.parametrize("recovered", [False, True])
def test_returning_note_to_saved_text_keeps_other_dirty_content(
    drawing, tmp_path, recovered
):
    window, canvas = drawing
    _saved_note(drawing, tmp_path)
    if recovered:
        mark_document_dirty_for(canvas)
    else:
        canvas.services.canvas_atom_mutation_service.add_atom("N", 180, 100)
    QTest.keyClicks(canvas, " changed")
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert window.isWindowModified()
    assert window.services.canvas_document_service.is_dirty(canvas)


def test_format_only_edit_and_undo_use_the_saved_html(drawing, tmp_path):
    window, canvas = drawing
    _saved_note(drawing, tmp_path)
    _key(canvas, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    canvas.services.note_controller.toggle_text_bold()
    assert window.isWindowModified()
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert not window.isWindowModified()


def test_authoritative_dirty_check_sees_unobserved_mutations(drawing, tmp_path):
    window, canvas = drawing
    _saved_note(drawing, tmp_path)
    QTest.keyClicks(canvas, "x")
    _key(canvas, Qt.Key.Key_Backspace)
    assert not window.isWindowModified()
    # Model writes need not emit UI notifications. Close/save decisions must
    # still inspect the whole document rather than trust the editing hint.
    canvas.services.canvas_atom_mutation_service.add_atom("O", 170, 100)
    service = window.services.canvas_document_service
    assert service.is_dirty(canvas)
    notify_document_change_for(canvas)
    assert window.isWindowModified()


def test_failed_save_keeps_the_previous_note_baseline(drawing, tmp_path, monkeypatch):
    window, canvas = drawing
    _saved_note(drawing, tmp_path)
    QTest.keyClicks(canvas, " unsaved")
    write = Mock(side_effect=OSError("disk full"))
    monkeypatch.setattr(
        canvas.services.canvas_document_session_service, "save_to_file", write
    )
    message_box = Mock()
    actions = window.services.document_action_service
    assert not actions.save_canvas_to_path(
        window, str(tmp_path / "failed.cdxml"), message_box=message_box
    )
    message_box.warning.assert_called_once()
    assert window.isWindowModified()
    QTest.keyClicks(canvas, " continued")
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert not window.isWindowModified()


@pytest.mark.parametrize("native", [True, False])
def test_save_cleared_note_before_focus_out_preserves_other_notes_and_undo(
    drawing, tmp_path, native
):
    window, canvas = drawing
    session = canvas.services.canvas_document_session_service
    if native:
        state = parse_cdxml_document(
            b'<CDXML BondLength="20"><page id="1" BoundingBox="0 0 400 300">'
            b'<group id="2"><fragment id="3">'
            b'<n id="4" p="100 100"/><n id="5" p="120 100"/>'
            b'<b id="6" B="4" E="5"/></fragment>'
            b'<t id="7" p="100 140"><s size="12">Sample</s></t>'
            b'<t id="8" p="220 160"><s size="12">MeOH</s></t>'
            b"</group></page></CDXML>"
        ).state
    else:
        state = session.snapshot_state()
        state["notes"] = [
            {"text": "Sample", "x": -80, "y": 0},
            {"text": "MeOH", "x": 30, "y": 0},
            {"text": "", "x": 90, "y": 40},
        ]
        state["groups"] = [{"atoms": [], "items": [["notes", 0], ["notes", 1]]}]
    session.restore_state(state)
    path = tmp_path / "grouped.cdxml"
    assert window.services.document_action_service.save_canvas_to_path(
        window, str(path)
    )
    note = canvas.runtime_state.note_items()[0]
    _tool(window, "note")
    canvas.centerOn(note)
    _click(canvas, note.sceneBoundingRect().center())
    assert note.hasFocus()
    _key(canvas, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    _key(canvas, Qt.Key.Key_Backspace)
    assert not note.toPlainText() and window.isWindowModified()
    _key(canvas, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    saved = path.read_bytes()
    reopened = parse_cdxml_document(saved).state
    remaining = ["MeOH"] if native else ["MeOH", ""]
    assert [n["text"] for n in reopened["notes"]] == remaining
    assert reopened["groups"][0]["items"] == [["notes", 0]]
    if native:
        group = ET.fromstring(saved).find('.//group[@id="2"]')
        assert group is not None and [child.get("id") for child in group] == ["3", "8"]
        assert reopened["cdxml_source"]["items"]["notes"] == ["8"]
    assert note.hasFocus() and not window.isWindowModified()
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert note.toPlainText() == "Sample" and window.isWindowModified()
    _redo(canvas)
    assert not note.toPlainText() and not window.isWindowModified()
    _key(canvas, Qt.Key.Key_Escape)
    assert not window.isWindowModified()
    _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    restored = session.snapshot_state()
    assert [n["text"] for n in restored["notes"]] == ["Sample", *remaining]
    assert restored["groups"] == state["groups"]
    if native:
        assert restored["cdxml_source"]["items"]["notes"] == ["7", "8"]
    assert window.isWindowModified()
    _redo(canvas)
    assert not window.isWindowModified()
    session.restore_state(reopened)
    assert [n.toPlainText() for n in canvas.runtime_state.note_items()] == remaining
    assert session.snapshot_state()["groups"] == reopened["groups"]


@pytest.mark.parametrize("typed", ["", "EtOH"])
def test_edit_loaded_blank_note_preserves_its_place_and_group(drawing, tmp_path, typed):
    window, canvas = drawing
    session = canvas.services.canvas_document_session_service
    state = session.snapshot_state()
    state["notes"] = [
        {"text": "", "x": -80, "y": 0},
        {"text": "MeOH", "x": 30, "y": 0},
    ]
    state["groups"] = [{"atoms": [], "items": [["notes", 0], ["notes", 1]]}]
    session.restore_state(state)
    path = tmp_path / "blank.cdxml"
    assert window.services.document_action_service.save_canvas_to_path(
        window, str(path)
    )
    session.restore_state(parse_cdxml_document(path.read_bytes()).state)
    original = session.snapshot_state()
    note = canvas.runtime_state.note_items()[0]
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    _tool(window, "note")
    _click(canvas, note.sceneBoundingRect().center())
    assert note.hasFocus()
    if typed:
        QTest.keyClicks(canvas, typed)
    _key(canvas, Qt.Key.Key_Escape)
    if typed:
        assert window.isWindowModified()
        _key(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    else:
        history.verify_stack_snapshot(stacks)
    assert session.snapshot_state() == original
    assert not window.isWindowModified()
    if typed:
        _redo(canvas)
        assert [n.toPlainText() for n in canvas.runtime_state.note_items()] == [
            typed,
            "MeOH",
        ]
        assert session.snapshot_state()["groups"] == original["groups"]
        assert window.isWindowModified()
