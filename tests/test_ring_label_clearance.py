"""Graph-only rings and vertical label attachment must match editor rendering."""

import math

import pytest
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QPolygonF
from PyQt6.QtWidgets import QApplication

from chemvas.adapters.qt.renderer import Renderer
from chemvas.ui.canvas.canvas_view import CanvasView
from tests.test_atom_glyph_bond_clearance import _label_controller


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def canvas(app):
    view = CanvasView(renderer=Renderer())
    yield view
    view.close()
    view.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _ring(canvas, *, reverse=False, angle=0, closed=True):
    services = canvas.services
    atoms = services.canvas_atom_mutation_service
    bonds = services.canvas_bond_mutation_service
    ids = [
        atoms.add_atom(
            "C",
            40 * math.cos(math.radians(angle + i * 60)),
            40 * math.sin(math.radians(angle + i * 60)),
        )
        for i in range(6)
    ]
    edges = []
    for i in range(6 if closed else 5):
        a, b = ids[i], ids[(i + 1) % 6]
        edge = bonds.add_bond(
            *((b, a) if reverse != (i == 4) else (a, b)), 2 if i % 2 == 0 else 1
        )
        canvas.bond_renderer.add_bond_graphics(edge)
        edges.append(edge)
    return ids, edges


def _assert_inside(canvas, ids, edges):
    polygon = QPolygonF(
        [QPointF(canvas.model.atoms[i].x, canvas.model.atoms[i].y) for i in ids]
    )
    for edge in edges:
        bond = canvas.model.bonds[edge]
        if bond.order != 2:
            continue
        line = canvas.runtime_state.bond_graphics_state.bond_items.get(edge, [])[
            1
        ].line()
        for point in (line.p1(), line.center(), line.p2()):
            assert polygon.containsPoint(point, Qt.FillRule.OddEvenFill), (edge, point)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("angle", [0, 30, 90, 167])
def test_graph_only_benzene_double_strokes_are_inside(canvas, reverse, angle):
    ids, edges = _ring(canvas, reverse=reverse, angle=angle)
    assert not canvas.render_context.state.scene_items_state.ring_items
    _assert_inside(canvas, ids, edges)


def test_closing_opening_and_restoring_cycle_refreshes_remote_double(canvas):
    ids, edges = _ring(canvas, closed=False, reverse=True)
    mutation = canvas.services.canvas_bond_mutation_service
    middle = edges[2]
    geometry = canvas.render_context.geometry
    assert geometry.ring_center_for_bond(canvas.model.bonds[middle]) is None
    closing = mutation.add_bond(ids[-1], ids[0])
    canvas.bond_renderer.add_bond_graphics(closing)
    _assert_inside(canvas, ids, edges)
    assert geometry.ring_center_for_bond(canvas.model.bonds[middle]) is not None
    mutation.remove_bond_by_id(closing)
    assert geometry.ring_center_for_bond(canvas.model.bonds[middle]) is None
    mutation.restore_bond_from_state(closing, {"a": ids[-1], "b": ids[0]})
    _assert_inside(canvas, ids, edges)


@pytest.mark.parametrize("text", ["Ph", "H", "N"])
@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("size", [12, 24])
def test_vertical_bond_clears_label_body(app, text, sign, size):
    item, geometry = _label_controller(text, size=size)
    ink = item.mapToScene(item.glyph_path()).boundingRect()
    start, end = geometry.trim_line_for_labels(1, None, 0, 0, 0, sign * 100)
    boundary = ink.bottom() if sign > 0 else -ink.top()
    assert start * 100 > boundary
    assert end == 1
    reverse = geometry.trim_line_for_labels(None, 1, 0, sign * 100, 0, 0)
    assert reverse == pytest.approx((0, 1 - start))


def test_native_vertical_ph_line_clears_both_labels(canvas):
    services = canvas.services
    a = services.canvas_atom_mutation_service.add_atom("Ph", 0, 0)
    b = services.canvas_atom_mutation_service.add_atom("Ph", 0, 70)
    edge = services.canvas_bond_mutation_service.add_bond(a, b)
    canvas.bond_renderer.add_bond_graphics(edge)
    line = canvas.runtime_state.bond_graphics_state.bond_items.get(edge, [])[0].line()
    first, last = (
        canvas.runtime_state.atom_graphics_state.atom_items[i] for i in (a, b)
    )
    assert line.y1() > first.mapToScene(first.glyph_path()).boundingRect().bottom()
    assert line.y2() < last.mapToScene(last.glyph_path()).boundingRect().top()


@pytest.mark.parametrize("reverse", [False, True])
def test_exterior_substituents_do_not_pull_ring_double_outward(canvas, reverse):
    from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
    from chemvas.ui.canvas.canvas_document_state import snapshot_canvas_document_state

    ids, edges = _ring(canvas, reverse=reverse)
    services = canvas.services
    # Long substituent bonds make a neighbour-average heuristic point outside
    # the ring, as in the user's MeO/Ph-substituted phosphorus example.
    for atom_id in ids[:2]:
        atom = canvas.model.atoms[atom_id]
        outside = services.canvas_atom_mutation_service.add_atom(
            "O", atom.x + 100 * math.cos(math.pi / 6), atom.y + 50
        )
        edge = services.canvas_bond_mutation_service.add_bond(atom_id, outside)
        canvas.bond_renderer.add_bond_graphics(edge)
    _assert_inside(canvas, ids, edges)
    polygon = QPolygonF(
        [QPointF(canvas.model.atoms[i].x, canvas.model.atoms[i].y) for i in ids]
    )
    with offscreen_document_scene(
        snapshot_canvas_document_state(canvas), command="ring-substituent-test"
    ) as scene:
        for edge in edges[::2]:
            line = scene.state.bond_graphics_state.bond_items[edge][1].line()
            assert polygon.containsPoint(line.center(), Qt.FillRule.OddEvenFill)


def test_ring_queries_scan_topology_once_per_graph_revision(canvas, monkeypatch):
    from unittest.mock import Mock

    from chemvas.features import graph

    ids, edges = _ring(canvas)
    context = canvas.render_context
    geometry = context.geometry

    class CountedBonds(list):
        scans = 0

        def __iter__(self):
            self.scans += 1
            return super().__iter__()

    bonds = CountedBonds(canvas.model.bonds)
    canvas.model.bonds = bonds
    context.state.graph_state.bump_version()
    finder = Mock(wraps=graph.find_rings)
    monkeypatch.setattr(graph, "find_rings", finder)
    for _ in range(4):
        for edge in edges:
            assert geometry.ring_center_for_bond(bonds[edge]) is not None
            geometry.ring_center_3d_for_bond(bonds[edge])
    assert bonds.scans == 1
    assert finder.call_count == 1
    before = geometry.ring_center_for_bond(bonds[edges[0]])
    for atom_id in ids:
        canvas.model.atoms[atom_id].x += 12
    after = geometry.ring_center_for_bond(bonds[edges[0]])
    assert after.x() == pytest.approx(before.x() + 12)
    assert bonds.scans == 1
    # Graph reset can reuse the same revision number; its new neighbor map
    # must invalidate the cache even when the model object is retained.
    revision = context.state.graph_state.graph_version
    context.state.graph_state.reset()
    context.state.graph_state.graph_version = revision
    geometry.ring_center_for_bond(bonds[edges[0]])
    assert bonds.scans == 2
    assert finder.call_count == 2


def test_failed_ring_edit_then_different_cycle_does_not_reuse_topology(canvas):
    from chemvas.ui.transactions.document import document_transaction

    ids, edges = _ring(canvas, closed=False)
    mutation = canvas.services.canvas_bond_mutation_service
    for edge in edges:
        bond = canvas.model.bonds[edge]
        mutation.restore_bond_from_state(edge, {"a": bond.a, "b": bond.b, "order": 1})
    context = canvas.render_context
    version = context.state.graph_state.graph_version
    with pytest.raises(RuntimeError, match="injected") as failure:
        with document_transaction(canvas):
            closing = mutation.add_bond(ids[-1], ids[0], 2)
            canvas.bond_renderer.add_bond_graphics(closing)
            assert (
                context.geometry.ring_center_for_bond(canvas.model.bonds[closing])
                is not None
            )
            raise RuntimeError("injected")
    assert not getattr(failure.value, "__notes__", [])
    assert context.state.graph_state.graph_version == version
    chord = mutation.add_bond(ids[1], ids[4], 2)
    canvas.bond_renderer.add_bond_graphics(chord)
    center = context.geometry.ring_center_for_bond(canvas.model.bonds[chord])
    assert center is not None
    assert center.x() == pytest.approx(
        sum(canvas.model.atoms[i].x for i in ids[1:5]) / 4
    )
    assert center.y() == pytest.approx(
        sum(canvas.model.atoms[i].y for i in ids[1:5]) / 4
    )


def test_acyclic_growth_and_style_changes_do_not_refresh_remote_ring_bonds(
    canvas, monkeypatch
):
    ids, edges = _ring(canvas)
    mutation = canvas.services.canvas_bond_mutation_service
    atoms = canvas.services.canvas_atom_mutation_service

    class _Delegate:
        """Forward every attribute to the wrapped object except overrides."""

        def __init__(self, target, **overrides) -> None:
            self.__dict__["_target"] = target
            self.__dict__.update(overrides)

        def __getattr__(self, name):
            return getattr(self._target, name)

    class _ScannedBonds(_Delegate):
        """The model's live bond list, counting full scans by the service."""

        scan_count = 0

        def __iter__(self):
            self.__dict__["scan_count"] = self.scan_count + 1
            return iter(self._target)

        def __len__(self):
            return len(self._target)

        def __getitem__(self, index):
            return self._target[index]

        def __setitem__(self, index, value):
            self._target[index] = value

    # Only the mutation service's own view of the model is instrumented, so the
    # count reflects its remote ring-bond refresh rather than unrelated readers.
    scans = _ScannedBonds(canvas.model.bonds)
    monkeypatch.setattr(
        mutation,
        "context",
        _Delegate(canvas.render_context, model=_Delegate(canvas.model, bonds=scans)),
    )
    previous = ids[0]
    for index in range(30):
        atom = atoms.add_atom("C", 80 + index * 20, 0)
        edge = mutation.add_bond(previous, atom)
        canvas.bond_renderer.add_bond_graphics(edge)
        mutation.restore_bond_from_state(
            edge, {"a": previous, "b": atom, "order": 1, "color": "#123456"}
        )
        previous = atom
    assert scans.scan_count == 0
    # Retarget a cyclic edge at unchanged cycle rank: a different ring must
    # still refresh remote double-bond geometry.
    mutation.restore_bond_from_state(edges[-1], {"a": ids[-1], "b": ids[1], "order": 1})
    assert scans.scan_count == 1


def test_document_ring_order_stays_live_with_cached_topology(canvas):
    from chemvas.domain.document.ring_fills import RingFill

    ids, _edges = _ring(canvas)
    chord_id = canvas.services.canvas_bond_mutation_service.add_bond(ids[0], ids[3])
    bond = canvas.model.bonds[chord_id]
    geometry = canvas.render_context.geometry
    fallback = geometry._ring_atom_ids_for_bond(bond)
    first, second = ids[:4], [ids[0], *ids[3:]]
    records = canvas.render_context.state.ring_state
    records.records[100] = RingFill(tuple(first), None, 0)
    records.records[101] = RingFill(tuple(second), None, 0)
    records.add(100)
    records.add(101)
    revision = canvas.render_context.state.graph_state.graph_version
    assert geometry._ring_atom_ids_for_bond(bond) == first
    records.reorder([101, 100])
    assert geometry._ring_atom_ids_for_bond(bond) == second
    records.remove(101)
    assert geometry._ring_atom_ids_for_bond(bond) == first
    records.remove(100)
    assert geometry._ring_atom_ids_for_bond(bond) == fallback
    assert canvas.render_context.state.graph_state.graph_version == revision


def test_delete_undo_repaints_shared_double_after_restoring_ring_order(canvas):
    from chemvas.ui.history.history_commands import DeletedSceneItemOrder
    from chemvas.ui.history.history_operations import CanvasHistoryOperations

    services = canvas.services
    add = services.canvas_atom_mutation_service.add_atom
    left, right = add("C", -20, 0), add("C", 20, 0)
    top, bottom = add("C", 0, -20), add("C", 0, 20)
    edge = services.canvas_bond_mutation_service.add_bond(left, right, 2)
    canvas.bond_renderer.add_bond_graphics(edge)
    for other in (top, bottom):
        for endpoint in (left, right):
            index = services.canvas_bond_mutation_service.add_bond(other, endpoint)
            canvas.bond_renderer.add_bond_graphics(index)
        ids = [left, right, other]
        points = [
            QPointF(canvas.model.atoms[i].x, canvas.model.atoms[i].y) for i in ids
        ]
        item = services.canvas_ring_fill_scene_service.create_ring_fill_item(
            points, ids
        )
        services.scene_item_controller.attach_scene_item(item)

    def inner_y():
        return (
            canvas.runtime_state.bond_graphics_state.bond_items[edge][1]
            .line()
            .center()
            .y()
        )

    first, second = canvas.runtime_state.ring_state.order
    assert inner_y() < 0
    order = DeletedSceneItemOrder({"ring_items": [(0, second), (1, first)]}, [])
    CanvasHistoryOperations(canvas).restore_scene_item_order(order)
    assert inner_y() > 0
