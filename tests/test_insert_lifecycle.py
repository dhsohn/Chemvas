from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

import pytest
from PyQt6.QtCore import QCoreApplication, QEvent, QPointF, Qt
from PyQt6.QtGui import QCursor, QKeySequence
from PyQt6.QtTest import QTest

from chemvas.domain.document import Atom, Bond
from chemvas.features.insertion import (
    TemplateInsertRequest,
    TemplateInsertResolution,
    plan_template_preview,
)
from chemvas.ui.molecule.structure_mutation_access import add_bond_between_points_for
from tests.canvas_factory import build_canvas_view
from tests.test_insert_controller import _controller_for, _FakeCanvas


class _FakeStructureItem:
    def __init__(self, kind: str, item_id: int) -> None:
        self._data = {0: kind, 1: item_id}

    def data(self, key):
        return self._data.get(key)


def test_insert_controller_template_request_uses_direct_atom_hit() -> None:
    canvas = _FakeCanvas()
    canvas.insert_state.template_active = True
    canvas.insert_state.template_ring_size = 5
    hit_testing = SimpleNamespace(
        item_at_scene_pos=mock.Mock(return_value=_FakeStructureItem("atom", 3)),
        find_bond_near=mock.Mock(return_value=7),
    )
    controller = _controller_for(canvas, hit_testing_service=hit_testing)

    request = controller.template_insert_request(QPointF(1.0, 2.0))

    assert request == TemplateInsertRequest(5, (1.0, 2.0), None, "regular", 3)
    hit_testing.item_at_scene_pos.assert_called_once_with(QPointF(1.0, 2.0))
    hit_testing.find_bond_near.assert_not_called()


def test_insert_controller_template_request_prefers_endpoint_atom_over_bond() -> None:
    canvas = _FakeCanvas()
    canvas.model.atoms = {1: Atom("N", 0.0, 0.0), 2: Atom("C", 10.0, 0.0)}
    canvas.model.bonds = [Bond(1, 2)]
    canvas.insert_state.template_active = True
    canvas.insert_state.template_ring_size = 6
    hit_testing = SimpleNamespace(
        item_at_scene_pos=mock.Mock(return_value=None),
        nearest_atom_hit=mock.Mock(return_value=(1, 0.0)),
        nearest_bond_hit=mock.Mock(return_value=(0, 0.0)),
        find_bond_near=mock.Mock(return_value=0),
    )
    controller = _controller_for(canvas, hit_testing_service=hit_testing)

    request = controller.template_insert_request(QPointF(0.0, 0.0))

    assert request == TemplateInsertRequest(6, (0.0, 0.0), None, "regular", 1)
    hit_testing.find_bond_near.assert_called_once_with(QPointF(0.0, 0.0), 7.0)


def test_insert_controller_render_benzene_preview_requests_aromatic_geometry() -> None:
    canvas = _FakeCanvas()
    controller = _controller_for(canvas)
    request = TemplateInsertRequest(6, (4.0, 5.0), ring_style="benzene")
    plan = plan_template_preview(request)
    assert plan is not None
    resolution = TemplateInsertResolution(
        plan=plan,
        points=[(1.0, 0.0), (2.0, 0.0), (3.0, 1.0), (2.0, 2.0), (1.0, 2.0), (0.0, 1.0)],
    )

    with (
        mock.patch(
            "chemvas.ui.insert.insert_controller.plan_template_preview",
            return_value=plan,
        ),
        mock.patch(
            "chemvas.ui.insert.template_geometry_resolver_service.TemplateGeometryResolverService.resolve_insert",
            return_value=resolution,
        ),
        mock.patch(
            "chemvas.ui.insert.insert_controller.plan_template_preview_update",
            return_value=SimpleNamespace(action="update", geometry={"segments": 9}),
        ) as plan_update,
        mock.patch(
            "chemvas.ui.insert.insert_controller.apply_template_preview_geometry",
            return_value=(["items"], ["lines"], ["dots"]),
        ),
    ):
        controller.template_insert_request = mock.Mock(return_value=request)
        controller.render_template_preview(QPointF(4.0, 5.0))

    assert plan_update.call_args.kwargs == {"aromatic": True, "bond_orders": None}


@pytest.fixture
def canvas(qt_application):
    view = build_canvas_view()
    try:
        yield view
    finally:
        view.services.canvas_scene_reset_service.clear_scene()
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(view, QEvent.Type.DeferredDelete)


def test_ring_placement_repeats_with_undo_redo(
    canvas,
) -> None:

    controller = canvas.services.insert_controller
    history = canvas.services.history_service
    state = canvas.runtime_state.insert_state
    before = canvas.services.canvas_document_session_service.snapshot_state()
    controller.begin_ring_template_insert(5)
    for pos in (QPointF(-150.0, 0.0), QPointF(150.0, 0.0)):
        controller.render_template_preview(pos)
        assert state.template_preview_items
        controller.commit_template_insert(pos)
        assert state.template_active
        assert not state.template_preview_items
    assert len(canvas.model.atoms) == 10
    rings = canvas.services.canvas_document_session_service.snapshot_state()
    after = rings
    history.undo()
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    for _ in range(2):
        history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


@pytest.mark.parametrize(
    ("size", "style"),
    [(6, "benzene"), (5, "regular"), (6, "chair"), (6, "chair_flip")],
)
def test_rejected_fusion_keeps_the_ring_ready_for_another_click(canvas, size, style):
    controller = canvas.services.insert_controller
    history = canvas.services.history_service
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    state = canvas.runtime_state.insert_state
    canvas.services.tool_mode_controller.set_tool("benzene")
    controller.commit_template_insert(QPointF(0, 0))
    bond = canvas.model.bonds[1]
    a, b = canvas.model.atoms[bond.a], canvas.model.atoms[bond.b]
    midpoint = QPointF((a.x + b.x) / 2, (a.y + b.y) / 2)
    controller.commit_template_insert(midpoint)
    assert len(canvas.model.atoms) == 10
    before = snapshot()
    stack = history.capture_stack_snapshot()

    # Both sides of the shared edge are now occupied. A quick click can
    # still arrive while the preview shows a different, available position.
    controller.begin_ring_template_insert(size, style)
    free = QPointF(120, 0)
    controller.render_template_preview(free)
    assert len(state.template_preview_dots) == size
    controller.commit_template_insert(midpoint)
    assert snapshot() == before
    history.verify_stack_snapshot(stack)
    assert not state.template_preview_items
    assert state.template_active
    assert (state.template_ring_size, state.template_ring_style) == (size, style)

    controller.render_template_preview(free)
    assert len(state.template_preview_dots) == size
    controller.commit_template_insert(free)
    assert len(canvas.model.atoms) == 10 + size
    after = snapshot()
    history.undo()
    assert snapshot() == before
    history.redo()
    assert snapshot() == after


@pytest.mark.parametrize(
    "action,size,style,target,atom_count",
    [
        (QKeySequence.StandardKey.Undo, 6, "benzene", QPointF(0, 2), 6),
        (QKeySequence.StandardKey.Redo, 5, "regular", QPointF(0, 2), 5),
        (QKeySequence.StandardKey.Redo, 5, "regular", QPointF(10, 0), 6),
    ],
)
def test_ring_preview_matches_placement_after_history_under_a_still_pointer(
    canvas, monkeypatch, action, size, style, target, atom_count
):
    canvas.resize(800, 560)
    canvas.show()
    assert QTest.qWaitForWindowExposed(canvas)
    canvas.centerOn(0, 0)
    add_bond_between_points_for(canvas, QPointF(-10, 0), QPointF(10, 0))
    redoing = action == QKeySequence.StandardKey.Redo
    if redoing:
        canvas.services.history_service.undo()
    pos = canvas.mapFromScene(target)
    cursor = canvas.viewport().mapToGlobal(pos)
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda: cursor))
    canvas.services.tool_mode_controller.set_tool("benzene")
    controller = canvas.services.insert_controller
    controller.begin_ring_template_insert(size, style)
    controller.render_template_preview(canvas.mapToScene(pos))
    state = canvas.runtime_state.insert_state
    assert len(state.template_preview_dots) == size

    # Removing or restoring the bond switches between free and attached rings.
    QTest.keySequence(canvas, QKeySequence(action))
    assert len(canvas.model.atoms) == (2 if redoing else 0)
    preview = [dot.sceneBoundingRect().center() for dot in state.template_preview_dots]
    assert len(preview) == size
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert len(canvas.model.atoms) == atom_count
    for point in preview:
        assert any(
            (point - QPointF(atom.x, atom.y)).manhattanLength() < 1e-6
            for atom in canvas.model.atoms.values()
        )


@pytest.mark.parametrize("event_type", [QEvent.Type.Leave, QEvent.Type.Hide])
def test_leaving_canvas_clears_fusion_preview_but_keeps_ring_tool(canvas, event_type):
    controller = canvas.services.insert_controller
    history = canvas.services.history_service
    state = canvas.runtime_state.insert_state
    canvas.services.tool_mode_controller.set_tool("benzene")
    controller.commit_template_insert(QPointF(0, 0))
    bond = canvas.model.bonds[1]
    a, b = canvas.model.atoms[bond.a], canvas.model.atoms[bond.b]
    midpoint = QPointF((a.x + b.x) / 2, (a.y + b.y) / 2)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    stack = history.capture_stack_snapshot()
    controller.render_template_preview(midpoint)
    preview = list(state.template_preview_items)
    assert preview and len(state.template_preview_dots) == 6

    QCoreApplication.sendEvent(canvas.viewport(), QEvent(event_type))

    assert not state.template_preview_items
    assert not state.template_preview_lines and not state.template_preview_dots
    assert all(item.scene() is None for item in preview)
    assert state.template_active and state.template_ring_style == "benzene"
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.verify_stack_snapshot(stack)
    controller.begin_ring_template_insert(5)
    controller.render_template_preview(midpoint)
    assert len(state.template_preview_dots) == 5
    controller.commit_template_insert(midpoint)
    assert len(canvas.model.atoms) == 9
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
