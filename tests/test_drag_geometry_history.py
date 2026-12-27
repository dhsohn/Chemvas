"""Drag history restores saved coordinates exactly, not by subtracting a delta."""

from types import SimpleNamespace
from unittest import mock

import pytest
from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtTest import QTest

from chemvas.ui.annotations.state import scene_item_state_for
from chemvas.ui.canvas.canvas_document_metadata_state import (
    document_is_dirty_for,
    mark_document_clean_for,
)
from chemvas.ui.molecule.structure_mutation_access import add_bond_for
from chemvas.ui.scene.scene_decoration_access import (
    add_mark_for,
    add_mark_for_atom_for,
    add_shape_for,
)
from tests.native_canvas_support import _plain_ring
from tests.native_canvas_support import app as app
from tests.native_canvas_support import canvas as canvas


def prepare(canvas):
    ids = [
        canvas.services.canvas_atom_mutation_service.add_atom("C", x, y)
        for x, y in [(-180.0, -52.666666666666664), (-140.0, -28.33333333333333)]
    ]
    add_bond_for(canvas, *ids)
    canvas.services.structure_build_service.render_model()
    arrow = canvas.services.scene_decoration_service.add_arrow(
        QPointF(10.0, -52.666666666666664), QPointF(90.0, -28.33333333333333), "arrow"
    )
    bound = add_mark_for_atom_for(canvas, ids[0], QPointF(-180.1, -75.3), kind="plus")
    free = add_mark_for(canvas, QPointF(20.1, 80.3), kind="minus")
    canvas.services.note_controller.create_text_note(QPointF(60.1, 40.3), "A note")
    # Existing Redo must survive a cancelled drag, but a committed drag replaces it.
    extra = canvas.services.scene_decoration_service.add_arrow(
        QPointF(130, 100), QPointF(170, 100), "arrow"
    )
    history = canvas.services.history_service
    history.undo()
    assert extra.scene() is None
    assert history.can_redo()
    return set(ids), arrow, bound, free


def drag(canvas, tool_name, scope):
    ids, arrow, bound, free = prepare(canvas)
    canvas.services.tool_mode_controller.set_tool(tool_name)
    tool = canvas.services.tool_controller.active
    atom_ids = ids if scope in {"atoms", "mixed"} else set()
    items = [arrow, free] if scope == "mixed" else [arrow] if scope == "arrow" else []
    assert tool._begin_selection_drag(atom_ids, items, QPointF())
    return tool


def frame(tool, delta):
    # Several real move-kernel frames give a different floating-point history
    # from subtracting one total. Coordinates and the dirty digest stay exact.
    tool._apply_drag_delta(QPointF(17.1, -11.3))
    tool._apply_drag_delta(QPointF(delta[0] - 17.1, delta[1] + 11.3))


@pytest.mark.parametrize("tool_name", ["select", "move"])
@pytest.mark.parametrize("scope", ["atoms", "arrow", "mixed"])
@pytest.mark.parametrize("delta", [(46.6, -43.9), (-13.7, 28.1), (0.1, 0.3)])
def test_drag_undo_restores_exact_document_and_clean_digest(
    canvas, tool_name, scope, delta
):
    tool = drag(canvas, tool_name, scope)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    mark_document_clean_for(canvas, before)
    history = canvas.services.history_service
    length = len(history.state.history)
    frame(tool, delta)
    tool._commit_selection_drag()
    after = canvas.services.canvas_document_session_service.snapshot_state()
    assert after != before
    assert len(history.state.history) == length + 1
    assert not history.can_redo()
    for _ in range(3):
        history.undo()
        assert (
            canvas.services.canvas_document_session_service.snapshot_state() == before
        )
        assert not document_is_dirty_for(
            canvas, canvas.services.canvas_document_session_service.snapshot_state()
        )
        history.redo()
        assert canvas.services.canvas_document_session_service.snapshot_state() == after


@pytest.mark.parametrize("finish", ["cancel", "return", "disabled"])
def test_uncommitted_drag_preserves_existing_redo(canvas, finish):
    tool = drag(canvas, "select", "mixed")
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    frame(tool, (46.6, -43.9))
    if finish == "cancel":
        tool._cancel_selection_drag()
    elif finish == "return":
        tool._apply_drag_delta(-tool._total_delta)
        tool._commit_selection_drag()
    else:
        with mock.patch.object(history.state, "enabled", False):
            with pytest.raises(RuntimeError, match="History is disabled"):
                tool._commit_selection_drag()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.verify_stack_snapshot(stacks)


@pytest.mark.parametrize("tool_name", ["select", "move"])
def test_actual_pointer_drag_roundtrip_is_exact(canvas, app, tool_name):
    prepare(canvas)
    canvas.services.selection.select_all()
    canvas.services.tool_mode_controller.set_tool(tool_name)
    canvas.scale(1.3, 1.3)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    mark_document_clean_for(canvas, before)
    start = canvas.mapFromScene(QPointF(-180.0, -52.666666666666664))
    end = start + QPoint(61, -57)
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    app.processEvents()
    after = canvas.services.canvas_document_session_service.snapshot_state()
    assert after != before
    canvas.services.history_service.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert not document_is_dirty_for(
        canvas, canvas.services.canvas_document_session_service.snapshot_state()
    )
    canvas.services.history_service.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


@pytest.mark.parametrize("kind", ["atom", "bond", "note", "shape"])
@pytest.mark.parametrize("zoom", [0.5, 2.85])
def test_selection_click_jitter_keeps_saved_geometry_and_redo(canvas, app, kind, zoom):
    if kind == "shape":
        add_shape_for(canvas, QRectF(-50, -15, 100, 30), shape_kind="rectangle")
    prepare(canvas)
    canvas.services.tool_mode_controller.set_tool("select")
    canvas.scene().clearSelection()
    canvas.scale(zoom, zoom)
    point = {
        "atom": QPointF(-180, -52.67),
        "bond": QPointF(-160, -40.5),
        "note": canvas.runtime_state.note_items()[0].sceneBoundingRect().center(),
        "shape": QPointF(0, 0),
    }[kind]
    canvas.centerOn(point)
    app.processEvents()
    start = canvas.mapFromScene(point)
    left = Qt.MouseButton.LeftButton
    viewport = canvas.viewport()
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    initial = snapshot()
    mark_document_clean_for(canvas, initial)
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    QTest.mousePress(viewport, left, pos=start)
    QTest.mouseMove(viewport, start + QPoint(1, 0))
    QTest.mouseRelease(viewport, left, pos=start + QPoint(1, 0))
    assert snapshot() == initial
    assert not document_is_dirty_for(canvas, snapshot())
    history.verify_stack_snapshot(stacks)
    if kind == "shape":
        assert canvas.runtime_state.handle_state.active_handles
    # A fast intentional drag can arrive with just the press and release.
    QTest.mousePress(viewport, left, pos=start)
    QTest.mouseRelease(viewport, left, pos=start + QPoint(app.startDragDistance(), 0))
    assert snapshot() != initial
    history.undo()
    assert snapshot() == initial


@pytest.mark.parametrize("tool_name", ["select", "move"])
@pytest.mark.parametrize("nearby", [False, True])
def test_drag_back_to_press_preserves_exact_geometry_and_redo(
    canvas, app, tool_name, nearby
):
    add = canvas.services.scene_decoration_service.add_arrow
    add(QPointF(-62, 22), QPointF(66, 22), "arrow")
    if nearby:
        add(QPointF(-110, 22), QPointF(-65, 22), "arrow")
    history = canvas.services.history_service
    add(QPointF(-30, 80), QPointF(70, 80), "line")
    history.undo()
    canvas.services.tool_mode_controller.set_tool(tool_name)
    canvas.scene().clearSelection()
    canvas.scale(2.85, 2.85)
    canvas.centerOn(0, 0)
    app.processEvents()
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    original = snapshot()
    mark_document_clean_for(canvas, original)
    stacks = history.capture_stack_snapshot()
    assert stacks.redo_stack
    start = canvas.mapFromScene(QPointF(23, 22))
    view = canvas.viewport()
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    for offset in (QPoint(71, 32), QPoint(-21, 53)):
        QTest.mouseMove(view, start + offset)
        QTest.qWait(25)  # Exercise each frame beyond the drag throttle.
    assert snapshot() != original
    if nearby:
        QTest.mouseMove(view, start)
    marker = canvas.services.tool_controller.active._connect_mark
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=start)
    assert marker is None
    assert snapshot() == original
    history.verify_stack_snapshot(stacks)
    assert not document_is_dirty_for(canvas, snapshot())


def test_direct_move_arrow_uses_exact_geometry(canvas):
    ids, arrow, bound, free = prepare(canvas)
    canvas.services.tool_mode_controller.set_tool("move")
    canvas.scene().clearSelection()
    tool = canvas.services.tool_controller.active
    point = arrow.sceneBoundingRect().center()
    event = SimpleNamespace(
        button=lambda: Qt.MouseButton.LeftButton,
        position=lambda: QPointF(canvas.mapFromScene(point)),
        modifiers=lambda: Qt.KeyboardModifier.NoModifier,
    )
    with mock.patch.object(tool.context, "item_at_event", return_value=arrow):
        assert tool.on_mouse_press(event)
    assert tool._drag_item is arrow
    assert not tool._drag_selection
    before = canvas.services.canvas_document_session_service.snapshot_state()
    frame(tool, (46.6, -43.9))
    tool._commit_direct_item_drag()
    after = canvas.services.canvas_document_session_service.snapshot_state()
    canvas.services.history_service.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    canvas.services.history_service.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


def test_drag_restores_exact_depth_inventory(canvas):
    tool = drag(canvas, "select", "atoms")
    coords = canvas.runtime_state.atom_coords_3d_state.atom_coords_3d
    # Both a stored coordinate and an absent entry must keep their identities.
    coords[0] = (-180.0, -52.666666666666664, 0.0)
    before = dict(coords)
    frame(tool, (46.6, -43.9))
    tool._commit_selection_drag()
    after = dict(coords)
    assert before != after
    canvas.services.history_service.undo()
    assert canvas.runtime_state.atom_coords_3d_state.atom_coords_3d == before
    canvas.services.history_service.redo()
    assert canvas.runtime_state.atom_coords_3d_state.atom_coords_3d == after


@pytest.mark.parametrize("kind", ["atom", "bond"])
def test_direct_move_updates_ring_fill_and_restores_exact_scene(canvas, app, kind):
    ids, bonds = _plain_ring(canvas, angle=0.17)
    canvas.services.selection.select_all()
    canvas.services.canvas_color_mutation_service.apply_ring_fill_color_to_items(
        canvas.scene().selectedItems(), QColor("#336699"), 0.3
    )
    assert len(canvas.runtime_state.ring_items()) == 1
    canvas.scene().clearSelection()
    canvas.services.tool_mode_controller.set_tool("move")
    atom = canvas.model.atoms[ids[0]]
    point = QPointF(atom.x, atom.y)
    if kind == "bond":
        other = canvas.model.atoms[ids[1]]
        point = (point + QPointF(other.x, other.y)) / 2
    start = canvas.mapFromScene(point)
    end = start + QPoint(47, 29)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    before_ring = scene_item_state_for(canvas, canvas.runtime_state.ring_items()[0])
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    tool = canvas.services.tool_controller.active
    assert tool._drag_item.data(0) == kind
    assert not tool._drag_selection
    QTest.mouseMove(canvas.viewport(), end, delay=20)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    after = canvas.services.canvas_document_session_service.snapshot_state()
    after_ring = scene_item_state_for(canvas, canvas.runtime_state.ring_items()[0])
    assert after != before
    assert after_ring["points"] != before_ring["points"]
    canvas.services.history_service.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert (
        scene_item_state_for(canvas, canvas.runtime_state.ring_items()[0])
        == before_ring
    )
    canvas.services.history_service.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    assert (
        scene_item_state_for(canvas, canvas.runtime_state.ring_items()[0]) == after_ring
    )
