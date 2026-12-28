"""Bound repeat work on real selection operations, not wall-clock budgets."""

import json
from itertools import pairwise
from unittest import mock

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from scripts.benchmark_editor import document_state, exercise

from chemvas.ui.canvas.canvas_document_metadata_state import (
    document_is_dirty_for,
    mark_document_clean_for,
)
from chemvas.ui.molecule.structure_mutation_access import add_bond_for
from chemvas.ui.scene import scene_geometry as glyph_geometry
from chemvas.ui.selection.selection_queries import selected_ids_for
from chemvas.ui.selection.selection_update_batch import batch_selection_updates
from tests.canvas_factory import build_canvas_view


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


@pytest.fixture
def canvas(app):
    view = build_canvas_view()
    yield view
    view.services.canvas_scene_reset_service.clear_scene()
    view.close()


@pytest.mark.parametrize("count", [10, 100])
@pytest.mark.parametrize("operation", ["move", "delete", "paste"])
def test_edit_undo_redo_capture_one_savepoint_each(app, count, operation):
    measurements = exercise(app, document_state(count), operation)
    assert set(measurements) == {operation, f"{operation}_undo", f"{operation}_redo"}
    assert {name: captures for name, (_, captures) in measurements.items()} == {
        name: 1 for name in measurements
    }


def _chain(canvas, count=18, *, labels=False):
    before_atom = canvas.model.next_atom_id
    before_bond = len(canvas.model.bonds)
    ids = [
        canvas.services.canvas_atom_mutation_service.add_atom(
            "O" if labels and i in {0, count - 1} else "C", i * 20, i % 2 * 15
        )
        for i in range(count)
    ]
    for a, b in pairwise(ids):
        add_bond_for(canvas, a, b)
    canvas.services.canvas_history_recording_service.record_additions(
        before_atom, before_bond
    )
    canvas.services.structure_build_service.render_model()
    return ids


def _outline(canvas):
    return canvas.services.selection.outline_service


@pytest.mark.parametrize("count", [1, 12])
def test_select_all_builds_outline_once_with_notes(canvas, count):
    _chain(canvas)
    notes = [
        canvas.services.scene_item_controller.create_scene_item_from_state(
            {"kind": "note", "text": f"Step {i}", "x": i * 40, "y": 60}
        )
        for i in range(count)
    ]
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service.capture_stack_snapshot()
    outline = _outline(canvas)
    with mock.patch.object(
        outline, "selection_path_for_bond", wraps=outline.selection_path_for_bond
    ) as paths:
        assert canvas.services.selection.select_all()
    assert paths.call_count == len(canvas.model.bonds)
    assert set(notes) == set(canvas.runtime_state.selection_state.selected_notes)
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    canvas.services.history_service.verify_stack_snapshot(history)


@pytest.mark.parametrize("count", [4, 18])
def test_selected_addition_undo_does_not_build_decreasing_outlines(canvas, count):
    before = canvas.services.canvas_document_session_service.snapshot_state()
    mark_document_clean_for(canvas, before)
    _chain(canvas, count)
    drawn = canvas.services.canvas_document_session_service.snapshot_state()
    assert canvas.services.selection.select_all()
    outline = _outline(canvas)
    history = canvas.services.history_service
    with mock.patch.object(
        outline, "selection_path_for_bond", wraps=outline.selection_path_for_bond
    ) as paths:
        history.undo()
    assert paths.call_count == 0
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert not document_is_dirty_for(
        canvas, canvas.services.canvas_document_session_service.snapshot_state()
    )
    assert not canvas.scene().selectedItems()
    assert not canvas.scene().signalsBlocked()
    assert not canvas.runtime_state.selection_state.suspend_outline
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == drawn


@pytest.mark.parametrize("kind", ["rotate", "flip", "knob"])
def test_transform_builds_outline_once_per_frame(canvas, kind):
    _chain(canvas, 6, labels=True)
    assert canvas.services.selection.select_all()
    outline = _outline(canvas)
    controller = canvas.services.scene_transform_controller
    with mock.patch.object(
        outline, "selection_path_for_bond", wraps=outline.selection_path_for_bond
    ) as paths:
        if kind == "rotate":
            controller.rotate_selected_items(15)
        elif kind == "flip":
            controller.flip_selected_items(True)
        else:
            session = controller.begin_rotation_drag(QPointF(120, 0))
            assert session is not None
            controller.update_rotation_drag(session, QPointF(120, 30))
    assert paths.call_count == len(canvas.model.bonds)


def test_rotation_reuses_unchanged_glyph_clearance_geometry(canvas):
    _chain(canvas, 6, labels=True)
    assert canvas.services.selection.select_all()
    controller = canvas.services.scene_transform_controller
    controller.rotate_selected_items(5)
    with mock.patch.object(
        glyph_geometry,
        "_glyph_clearance_path",
        wraps=glyph_geometry._glyph_clearance_path,
    ) as envelopes:
        for _ in range(3):
            controller.rotate_selected_items(5)
    assert envelopes.call_count == 0


@pytest.mark.parametrize("fail", [False, True])
def test_nested_batch_restores_prior_flags_without_early_repaint(canvas, fail):
    _chain(canvas, 4)
    style = canvas.runtime_state.selection_state
    style.suspend_outline = True
    canvas.scene().blockSignals(True)
    outline = _outline(canvas)
    with mock.patch.object(outline, "update_selection_outline") as refresh:
        if fail:
            with pytest.raises(RuntimeError, match="selection failed"):
                with batch_selection_updates(canvas):
                    with batch_selection_updates(canvas):
                        raise RuntimeError("selection failed")
        else:
            with batch_selection_updates(canvas):
                assert canvas.services.selection.select_all()
    assert style.suspend_outline
    assert canvas.scene().signalsBlocked()
    # Calls from note/command owners may be suppressed by the existing flag;
    # these atom-only operations have no reason even to request a refresh.
    refresh.assert_not_called()
    style.suspend_outline = False
    canvas.scene().blockSignals(False)


@pytest.mark.parametrize("phase", ["remove", "refresh"])
def test_failed_undo_batch_preserves_exact_scene_stacks_and_retry(canvas, phase):
    _chain(canvas, 6)
    assert canvas.services.selection.select_all()
    history = canvas.services.history_service
    before = canvas.services.canvas_document_session_service.snapshot_state()
    selected = set(canvas.scene().selectedItems())
    scene_items = set(canvas.scene().items())
    stacks = history.capture_stack_snapshot()
    if phase == "remove":
        owner = canvas.services.canvas_atom_mutation_service
        original = owner.remove_atom_only
        calls = 0

        def fail(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("batch failed")
            return original(*args, **kwargs)

        patch = mock.patch.object(owner, "remove_atom_only", side_effect=fail)
    else:
        patch = mock.patch.object(
            _outline(canvas),
            "clear_selection_outlines",
            side_effect=RuntimeError("batch failed"),
        )
    with patch, pytest.raises(RuntimeError, match="batch failed"):
        history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert set(canvas.scene().selectedItems()) == selected
    assert set(canvas.scene().items()) == scene_items
    history.verify_stack_snapshot(stacks)
    assert not canvas.scene().signalsBlocked()
    assert not canvas.runtime_state.selection_state.suspend_outline
    history.undo()
    assert not canvas.model.atoms
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


def test_actual_selected_paste_undo_is_bounded_and_redo_exact(canvas):
    _chain(canvas, 18)
    canvas.services.scene_item_controller.create_scene_item_from_state(
        {"kind": "note", "text": "Synthetic step", "x": 10, "y": 60}
    )
    assert canvas.services.selection.select_all()
    before = canvas.services.canvas_document_session_service.snapshot_state()
    mark_document_clean_for(canvas, before)
    controller = canvas.services.scene_clipboard_controller
    payload = controller.selection_payload_for_clipboard()
    assert payload is not None
    assert controller.paste_selection_from_clipboard(
        payload_provider=lambda: (payload, json.dumps(payload))
    )
    pasted = canvas.services.canvas_document_session_service.snapshot_state()
    assert len(canvas.model.atoms) == 36
    history = canvas.services.history_service
    outline = _outline(canvas)
    with mock.patch.object(
        outline, "selection_path_for_bond", wraps=outline.selection_path_for_bond
    ) as paths:
        history.undo()
    assert paths.call_count == 0
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert not document_is_dirty_for(
        canvas, canvas.services.canvas_document_session_service.snapshot_state()
    )
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == pasted


def _paste_fixture(canvas, note_count):
    atom_ids = set(_chain(canvas))
    notes = [
        canvas.services.scene_item_controller.create_scene_item_from_state(
            {"kind": "note", "text": f"Step {i}", "x": i * 40, "y": 60}
        )
        for i in range(note_count)
    ]
    assert canvas.services.selection.select_all()
    controller = canvas.services.scene_clipboard_controller
    payload = controller.selection_payload_for_clipboard()
    assert payload is not None
    # Use only the in-memory provider, including when this file runs natively.
    return controller, lambda: (payload, json.dumps(payload)), atom_ids, notes


@pytest.mark.parametrize("note_count", [0, 1, 12])
def test_forward_paste_builds_one_outline_and_keeps_exact_history(canvas, note_count):
    controller, provider, original_atoms, original_notes = _paste_fixture(
        canvas, note_count
    )
    before = canvas.services.canvas_document_session_service.snapshot_state()
    mark_document_clean_for(canvas, before)
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    outline = _outline(canvas)
    with (
        mock.patch.object(
            controller, "_clipboard", side_effect=AssertionError("OS clipboard")
        ),
        mock.patch.object(
            outline, "update_selection_outline", wraps=outline.update_selection_outline
        ) as refresh,
        mock.patch.object(
            outline, "selection_path_for_bond", wraps=outline.selection_path_for_bond
        ) as paths,
    ):
        assert controller.paste_selection_from_clipboard(payload_provider=provider)
    assert refresh.call_count == 1
    assert paths.call_count == 17
    assert len(canvas.model.atoms) == 36
    assert len(canvas.model.bonds) == 34
    assert selected_ids_for(canvas)[0] == set(canvas.model.atoms) - original_atoms
    assert len(canvas.runtime_state.selection_state.selected_notes) == note_count
    assert not set(original_notes).intersection(
        canvas.runtime_state.selection_state.selected_notes
    )
    pasted = canvas.services.canvas_document_session_service.snapshot_state()
    assert document_is_dirty_for(canvas, pasted)
    after_stacks = history.capture_stack_snapshot()
    assert len(after_stacks.history) == len(stacks.history) + 1
    history.verify_stack_snapshot(
        stacks, history=(*stacks.history, after_stacks.history[-1])
    )
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert not document_is_dirty_for(canvas, before)
    history.verify_stack_snapshot(stacks, redo_stack=(after_stacks.history[-1],))
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == pasted
    assert selected_ids_for(canvas)[0] == set(canvas.model.atoms) - original_atoms
    assert len(canvas.runtime_state.selection_state.selected_notes) == note_count
    history.verify_stack_snapshot(after_stacks)


def test_failed_paste_reselection_restores_original_selection_and_allows_retry(canvas):
    controller, provider, original_atoms, _ = _paste_fixture(canvas, 1)
    history = canvas.services.history_service
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    original = snapshot()
    assert controller.paste_selection_from_clipboard(payload_provider=provider)
    history.undo()
    canvas.services.selection.select_all()
    before = set(canvas.scene().selectedItems())
    stacks = history.capture_stack_snapshot()
    select = controller.select_pasted_content

    def fail_after_select(*args):
        select(*args)
        raise RuntimeError("paste reselection failed")

    with mock.patch.object(controller, "select_pasted_content", fail_after_select):
        with pytest.raises(RuntimeError, match="paste reselection failed"):
            history.redo()
    assert snapshot() == original
    assert set(canvas.scene().selectedItems()) == before
    history.verify_stack_snapshot(stacks)
    history.redo()
    assert selected_ids_for(canvas)[0] == set(canvas.model.atoms) - original_atoms

    canvas.services.selection.clear_scene_selection()
    canvas.services.selection.clear_note_selection()
    history.undo()
    history.redo()
    assert not canvas.scene().selectedItems()
    assert not canvas.runtime_state.selection_state.selected_notes


@pytest.mark.parametrize("blocked", [False, True])
@pytest.mark.parametrize("suspended", [False, True])
def test_forward_paste_preserves_outer_selection_batch(canvas, blocked, suspended):
    controller, provider, _, _ = _paste_fixture(canvas, 3)
    style = canvas.runtime_state.selection_state
    style.suspend_outline = suspended
    canvas.scene().blockSignals(blocked)
    outline = _outline(canvas)
    try:
        with mock.patch.object(
            outline, "update_selection_outline", wraps=outline.update_selection_outline
        ) as refresh:
            assert controller.paste_selection_from_clipboard(payload_provider=provider)
        assert style.suspend_outline is suspended
        assert canvas.scene().signalsBlocked() is blocked
        assert refresh.call_count == (0 if suspended else 1)
        assert len(canvas.runtime_state.selection_state.selected_notes) == 3
    finally:
        style.suspend_outline = False
        canvas.scene().blockSignals(False)


@pytest.mark.parametrize(
    "phase, nested", [("note", False), ("note", True), ("refresh", False)]
)
def test_failed_forward_paste_restores_exact_scene_stacks_and_retry(
    canvas, phase, nested
):
    controller, provider, _, _ = _paste_fixture(canvas, 3)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    mark_document_clean_for(canvas, before)
    selected = set(canvas.scene().selectedItems())
    notes = list(canvas.runtime_state.selection_state.selected_notes)
    scene_items = set(canvas.scene().items())
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    clipboard = canvas.runtime_state.scene_clipboard_state
    paste_state = (clipboard.paste_source_json, clipboard.paste_count)
    style = canvas.runtime_state.selection_state
    style.suspend_outline = nested
    canvas.scene().blockSignals(nested)
    selection = canvas.services.selection
    owner, method = (
        (selection, "select_note")
        if phase == "note"
        else (_outline(canvas), "update_selection_outline")
    )
    original = getattr(owner, method)
    error = RuntimeError("paste selection failed after mutation")
    calls = 0

    def fail_after_mutation(*args, **kwargs):
        nonlocal calls
        result = original(*args, **kwargs)
        calls += 1
        if calls == (2 if phase == "note" else 1):
            assert len(canvas.model.atoms) == 36
            raise error
        return result

    try:
        with mock.patch.object(owner, method, side_effect=fail_after_mutation):
            with pytest.raises(RuntimeError) as caught:
                controller.paste_selection_from_clipboard(payload_provider=provider)
        assert style.suspend_outline is nested
        assert canvas.scene().signalsBlocked() is nested
    finally:
        style.suspend_outline = False
        canvas.scene().blockSignals(False)
    assert caught.value is error
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert not document_is_dirty_for(canvas, before)
    assert set(canvas.scene().selectedItems()) == selected
    assert list(canvas.runtime_state.selection_state.selected_notes) == notes
    assert set(canvas.scene().items()) == scene_items
    assert (clipboard.paste_source_json, clipboard.paste_count) == paste_state
    history.verify_stack_snapshot(stacks)
    assert not canvas.scene().signalsBlocked()
    assert not canvas.runtime_state.selection_state.suspend_outline
    assert controller.paste_selection_from_clipboard(payload_provider=provider)
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


def test_batch_refresh_publishes_final_selection_info_once(canvas):
    _chain(canvas, 8)
    info = canvas.runtime_state.selection_info_state
    observations = []
    info.callback = lambda *_: observations.append(len(canvas.model.atoms))
    assert canvas.services.selection.select_all()
    assert observations == [8]
    observations.clear()
    canvas.services.history_service.undo()
    assert observations == [0]


def test_real_canvas_keys_and_rotation_knob_keep_exact_history(canvas, app, tmp_path):
    from chemvas.ui.selection.selection_handles import ROTATION_HANDLE_TYPE

    _chain(canvas, 6, labels=True)
    for i in range(4):
        canvas.services.scene_item_controller.create_scene_item_from_state(
            {"kind": "note", "text": f"Step {i}", "x": i * 40, "y": 70}
        )
    canvas.resize(800, 600)
    canvas.show()
    canvas.centerOn(50, 20)
    canvas.setFocus()
    app.processEvents()
    canvas.services.tool_mode_controller.set_tool("select")
    before = canvas.services.canvas_document_session_service.snapshot_state()
    mark_document_clean_for(canvas, before)
    QTest.keyClick(canvas, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert len(canvas.runtime_state.selection_state.selected_notes) == 4
    assert canvas.grab().save(str(tmp_path / "selected-before.png"))
    knob = next(
        item for item in canvas.scene().items() if item.data(1) == ROTATION_HANDLE_TYPE
    )
    start = canvas.mapFromScene(knob.sceneBoundingRect().center())
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    for delta in (10, 20, 30):
        QTest.mouseMove(canvas.viewport(), start + QPoint(delta, 5))
    QTest.mouseRelease(
        canvas.viewport(), Qt.MouseButton.LeftButton, pos=start + QPoint(30, 5)
    )
    app.processEvents()
    after = canvas.services.canvas_document_session_service.snapshot_state()
    assert after != before
    assert canvas.grab().save(str(tmp_path / "rotated-after.png"))
    QTest.keyClick(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert not document_is_dirty_for(canvas, before)
    canvas.services.history_service.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


def test_select_structure_publishes_complete_selection_once(canvas):
    ids = _chain(canvas, 6, labels=True)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service.capture_stack_snapshot()
    outline = _outline(canvas)
    with mock.patch.object(
        outline, "selection_path_for_bond", wraps=outline.selection_path_for_bond
    ) as paths:
        assert canvas.services.selection.select_structure_for_item(
            canvas.runtime_state.atom_graphics_state.atom_items[ids[0]]
        )
    assert paths.call_count == 5
    selected_atoms, selected_bonds = selected_ids_for(canvas)
    assert selected_atoms == set(ids)
    assert selected_bonds == set(range(5))
    assert not canvas.scene().signalsBlocked()
    assert not canvas.runtime_state.selection_state.suspend_outline
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    canvas.services.history_service.verify_stack_snapshot(history)


@pytest.mark.parametrize("count", [6, 18])
def test_restore_ids_publishes_the_restored_selection_once(canvas, count):
    ids = _chain(canvas, count)
    bond_ids = set(range(len(canvas.model.bonds)))
    info = canvas.runtime_state.selection_info_state
    published = []
    info.callback = lambda *_: published.append(selected_ids_for(canvas))
    outline = _outline(canvas)
    with mock.patch.object(
        outline, "update_selection_outline", wraps=outline.update_selection_outline
    ) as refresh:
        canvas.services.selection.restore_ids(set(ids), bond_ids)
    assert refresh.call_count == 1
    assert published == [(set(ids), bond_ids)]
    assert not canvas.scene().signalsBlocked()
    assert not canvas.runtime_state.selection_state.suspend_outline


@pytest.mark.parametrize("ending", ["end", "cancel"])
@pytest.mark.parametrize("count", [6, 18])
def test_perspective_rotation_restores_its_selection_in_bounded_work(
    canvas, ending, count
):
    ids = _chain(canvas, count)
    assert canvas.services.selection.select_all()
    selected = set(canvas.scene().selectedItems())
    rotation = canvas.services.selection_rotation_controller
    assert rotation.begin_selection_3d_rotation()
    rotation.update_selection_3d_rotation(40.0, 10.0)
    outline = _outline(canvas)
    with mock.patch.object(
        outline, "update_selection_outline", wraps=outline.update_selection_outline
    ) as refresh:
        if ending == "end":
            rotation.end_selection_3d_rotation()
        else:
            rotation.cancel_selection_3d_rotation()
    # One refresh for the geometry and one for the restored selection, at any
    # size; restoring used to publish a partial selection per atom and bond.
    assert refresh.call_count == 2
    assert set(canvas.scene().selectedItems()) == selected
    assert selected_ids_for(canvas)[0] == set(ids)
