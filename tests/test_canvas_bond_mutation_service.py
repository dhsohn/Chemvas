import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from chemvas.domain.document import Bond, MoleculeModel
from chemvas.features.graph import CanvasGraphState
from chemvas.ui.canvas.canvas_bond_graphics_state import (
    CanvasBondGraphicsState,
    set_bond_items_for,
)
from chemvas.ui.canvas.canvas_bond_mutation_service import CanvasBondMutationService
from tests.runtime_services import canvas_runtime_services, graph_service_for
from tests.runtime_state import canvas_runtime_state


class _FakeModel:
    def __init__(self, bonds=None) -> None:
        self.bonds = list(bonds or [])
        self.add_bond_calls = []

    def add_bond(self, a: int, b: int, order: int) -> int:
        self.add_bond_calls.append((a, b, order))
        bond_id = len(self.bonds)
        self.bonds.append(Bond(a, b, order))
        return bond_id

    def bond_for_id(self, bond_id):
        return self.bonds[bond_id] if 0 <= bond_id < len(self.bonds) else None


class _FakeScene:
    def __init__(self) -> None:
        self.removed_items = []

    def removeItem(self, item) -> None:
        self.removed_items.append(item)


def _graph_service(*, bond_id_between=None):
    return SimpleNamespace(
        bond_in_cycle=mock.Mock(return_value=False),
        bond_id_between=mock.Mock(return_value=bond_id_between),
        bond_id_between_with_repair=mock.Mock(return_value=bond_id_between),
        add_bond_neighbors=mock.Mock(),
        remove_bond_neighbors=mock.Mock(),
        add_bond_index=mock.Mock(),
        remove_bond_index=mock.Mock(),
    )


def _hit_testing_service():
    return SimpleNamespace(mark_spatial_index_dirty=mock.Mock())


def _services(*, graph=None, hit_testing=None, bond_mutation=None):
    return canvas_runtime_services(
        graph_service=graph,
        hit_testing_service=hit_testing,
        canvas_bond_mutation_service=bond_mutation,
    )


def _runtime_state():
    return canvas_runtime_state(
        bond_graphics_state=CanvasBondGraphicsState(), graph_state=CanvasGraphState()
    )


def _service_for(canvas) -> CanvasBondMutationService:
    return CanvasBondMutationService(
        SimpleNamespace(
            model=canvas.model,
            state=canvas.runtime_state,
            bonds=getattr(canvas, "bond_renderer", None),
            scene=canvas.scene() if hasattr(canvas, "scene") else None,
        ),
        hit_testing_service=canvas.services.hit_testing_service,
        graph_service=canvas.services.graph_service,
        atom_label_relayout=lambda _atom_ids, _bond_ids: None,
    )


class CanvasBondMutationServiceTest(unittest.TestCase):
    def test_add_bond_updates_model_and_graph_indexes(self) -> None:
        model = _FakeModel()
        graph = _graph_service()
        hit_testing = _hit_testing_service()
        canvas = SimpleNamespace(
            services=_services(graph=graph, hit_testing=hit_testing),
            model=model,
            runtime_state=_runtime_state(),
        )

        bond_id = _service_for(canvas).add_bond(1, 2, 2)

        self.assertEqual(bond_id, 0)
        self.assertEqual(model.add_bond_calls, [(1, 2, 2)])
        self.assertEqual(
            (model.bonds[0].a, model.bonds[0].b, model.bonds[0].order), (1, 2, 2)
        )
        graph.add_bond_neighbors.assert_called_once_with(1, 2)
        graph.add_bond_index.assert_called_once_with(0, 1, 2)
        hit_testing.mark_spatial_index_dirty.assert_called_once_with()

    def test_add_bond_noops_when_duplicate_bond_exists(self) -> None:
        model = _FakeModel([Bond(1, 2, 1)])
        graph = _graph_service(bond_id_between=7)
        hit_testing = _hit_testing_service()
        canvas = SimpleNamespace(
            services=_services(graph=graph, hit_testing=hit_testing),
            model=model,
            runtime_state=_runtime_state(),
        )

        bond_id = _service_for(canvas).add_bond(1, 2, 3)

        self.assertEqual(bond_id, 7)
        self.assertEqual(model.add_bond_calls, [])
        graph.add_bond_neighbors.assert_not_called()
        graph.add_bond_index.assert_not_called()
        hit_testing.mark_spatial_index_dirty.assert_not_called()

    def test_restore_bond_from_state_rewires_existing_adjacency_and_indexes(
        self,
    ) -> None:
        scene = _FakeScene()
        old_item = object()
        graph = _graph_service()
        hit_testing = _hit_testing_service()
        canvas = SimpleNamespace(
            services=_services(graph=graph, hit_testing=hit_testing),
            scene=lambda: scene,
            model=MoleculeModel(bonds=[Bond(1, 2, 1)]),
            bond_renderer=SimpleNamespace(
                redraw_bond=mock.Mock(), update_bond_geometry=mock.Mock()
            ),
            runtime_state=_runtime_state(),
        )
        set_bond_items_for(canvas, {0: [old_item]})

        _service_for(canvas).restore_bond_from_state(
            0,
            {"a": 2, "b": 3, "order": 2, "style": "double", "color": "#334455"},
        )

        # The refresh owner receives the existing graphics and their selection.
        self.assertEqual(scene.removed_items, [])
        self.assertEqual((canvas.model.bonds[0].a, canvas.model.bonds[0].b), (2, 3))
        graph.remove_bond_index.assert_called_once_with(0, 1, 2)
        graph.remove_bond_neighbors.assert_called_once_with(1, 2, skip_bond_id=0)
        graph.add_bond_neighbors.assert_called_once_with(2, 3)
        graph.add_bond_index.assert_called_once_with(0, 2, 3)
        canvas.bond_renderer.redraw_bond.assert_called_once_with(0)
        hit_testing.mark_spatial_index_dirty.assert_called_once_with()
        self.assertEqual(
            canvas.runtime_state.bond_graphics_state.bond_items[0], [old_item]
        )

    def test_reversing_bond_restores_direction_without_rechecking_cycles(self):
        graph = _graph_service()
        canvas = SimpleNamespace(
            services=_services(graph=graph, hit_testing=_hit_testing_service()),
            model=MoleculeModel(bonds=[Bond(1, 2, 1)]),
            bond_renderer=SimpleNamespace(redraw_bond=mock.Mock()),
            runtime_state=_runtime_state(),
        )
        service = _service_for(canvas)
        service.restore_bond_from_state(0, {"a": 2, "b": 1, "style": "bold_in"})
        graph.remove_bond_index.assert_called_once_with(0, 1, 2)
        graph.add_bond_index.assert_called_once_with(0, 2, 1)
        graph.bond_in_cycle.assert_not_called()
        self.assertEqual((canvas.model.bonds[0].a, canvas.model.bonds[0].b), (2, 1))

    def test_restore_bond_from_state_extends_sparse_bond_list(self) -> None:
        graph = _graph_service()
        hit_testing = _hit_testing_service()
        canvas = SimpleNamespace(
            services=_services(graph=graph, hit_testing=hit_testing),
            scene=lambda: _FakeScene(),
            model=MoleculeModel(bonds=[]),
            bond_renderer=SimpleNamespace(
                redraw_bond=mock.Mock(), update_bond_geometry=mock.Mock()
            ),
            runtime_state=_runtime_state(),
        )
        set_bond_items_for(canvas, {})

        _service_for(canvas).restore_bond_from_state(
            2,
            {"a": 8, "b": 9, "order": 1, "style": "single", "color": "#000000"},
        )

        self.assertEqual(len(canvas.model.bonds), 3)
        self.assertIsNone(canvas.model.bonds[0])
        self.assertIsNone(canvas.model.bonds[1])
        self.assertEqual((canvas.model.bonds[2].a, canvas.model.bonds[2].b), (8, 9))
        graph.remove_bond_index.assert_not_called()
        graph.remove_bond_neighbors.assert_not_called()
        graph.add_bond_neighbors.assert_called_once_with(8, 9)
        graph.add_bond_index.assert_called_once_with(2, 8, 9)
        canvas.bond_renderer.redraw_bond.assert_called_once_with(2)
        hit_testing.mark_spatial_index_dirty.assert_called_once_with()

    def test_remove_bond_by_id_cleans_graphics_and_indexes(self) -> None:
        scene = _FakeScene()
        old_item = object()
        graph = _graph_service()
        hit_testing = _hit_testing_service()
        canvas = SimpleNamespace(
            services=_services(graph=graph, hit_testing=hit_testing),
            model=MoleculeModel(bonds=[Bond(4, 5, 1)]),
            scene=lambda: scene,
            runtime_state=_runtime_state(),
        )
        set_bond_items_for(canvas, {0: [old_item]})

        service = _service_for(canvas)
        service.remove_bond_by_id(-1)
        service.remove_bond_by_id(0)

        self.assertEqual(scene.removed_items, [old_item])
        self.assertIsNone(canvas.model.bonds[0])
        graph.remove_bond_index.assert_called_once_with(0, 4, 5)
        graph.remove_bond_neighbors.assert_called_once_with(4, 5, skip_bond_id=0)
        hit_testing.mark_spatial_index_dirty.assert_called_once_with()
        self.assertNotIn(0, canvas.runtime_state.bond_graphics_state.bond_items)

    def test_remove_bond_by_id_skips_index_cleanup_for_none_bond(self) -> None:
        scene = _FakeScene()
        old_item = object()
        graph = _graph_service()
        hit_testing = _hit_testing_service()
        canvas = SimpleNamespace(
            services=_services(graph=graph, hit_testing=hit_testing),
            model=MoleculeModel(bonds=[None]),
            scene=lambda: scene,
            runtime_state=_runtime_state(),
        )
        set_bond_items_for(canvas, {0: [old_item]})

        _service_for(canvas).remove_bond_by_id(0)

        self.assertEqual(scene.removed_items, [old_item])
        self.assertIsNone(canvas.model.bonds[0])
        graph.remove_bond_index.assert_not_called()
        graph.remove_bond_neighbors.assert_not_called()
        hit_testing.mark_spatial_index_dirty.assert_called_once_with()

    def test_trim_bonds_to_length_removes_tail_cleanup(self) -> None:
        scene = _FakeScene()
        tail_item = object()
        graph = _graph_service()
        hit_testing = _hit_testing_service()
        canvas = SimpleNamespace(
            services=_services(graph=graph, hit_testing=hit_testing),
            model=MoleculeModel(bonds=[Bond(1, 2, 1), None, Bond(2, 3, 2)]),
            scene=lambda: scene,
            runtime_state=_runtime_state(),
        )
        set_bond_items_for(canvas, {1: [object()], 2: [tail_item]})

        service = _service_for(canvas)
        service.trim_bonds_to_length(-1)
        service.trim_bonds_to_length(3)
        service.trim_bonds_to_length(1)

        self.assertEqual(len(canvas.model.bonds), 1)
        self.assertEqual(len(scene.removed_items), 2)
        graph.remove_bond_index.assert_called_once_with(2, 2, 3)
        graph.remove_bond_neighbors.assert_called_once_with(2, 3, skip_bond_id=2)
        hit_testing.mark_spatial_index_dirty.assert_called_once_with()
        self.assertNotIn(1, canvas.runtime_state.bond_graphics_state.bond_items)
        self.assertNotIn(2, canvas.runtime_state.bond_graphics_state.bond_items)

    def test_restore_bond_from_state_ignores_empty_state(self) -> None:
        hit_testing = _hit_testing_service()
        canvas = SimpleNamespace(
            services=_services(graph=_graph_service(), hit_testing=hit_testing),
            scene=lambda: _FakeScene(),
            model=MoleculeModel(bonds=[]),
            bond_renderer=SimpleNamespace(add_bond_graphics=mock.Mock()),
            runtime_state=_runtime_state(),
        )
        set_bond_items_for(canvas, {})

        _service_for(canvas).restore_bond_from_state(0, {})
        canvas.bond_renderer.add_bond_graphics.assert_not_called()
        hit_testing.mark_spatial_index_dirty.assert_not_called()


class CanvasBondMutationServiceStaleIndexTest(unittest.TestCase):
    def test_add_bond_uses_self_repairing_index_lookup(self) -> None:
        # Bond creation is the write site where a stale index answer would
        # corrupt the model, so it must go through the graph service's
        # repairing lookup and return the bond it finds without duplicating.
        model = _FakeModel(bonds=[Bond(1, 2, 1)])
        graph = _graph_service()
        graph.bond_id_between_with_repair = mock.Mock(return_value=0)
        hit_testing = _hit_testing_service()
        canvas = SimpleNamespace(
            services=_services(graph=graph, hit_testing=hit_testing),
            model=model,
            runtime_state=_runtime_state(),
        )

        bond_id = _service_for(canvas).add_bond(1, 2, 1)

        self.assertEqual(bond_id, 0)
        self.assertEqual(model.add_bond_calls, [])
        self.assertEqual(len(model.bonds), 1)
        graph.bond_id_between_with_repair.assert_called_once_with(1, 2)

    def test_trim_bonds_to_length_does_not_repair_trimmed_parallel_bond_indexes(
        self,
    ) -> None:
        scene = _FakeScene()
        graph_state = CanvasGraphState(
            atom_neighbors={1: {2}, 2: {1}},
            atom_bond_ids={1: {0, 1}, 2: {0, 1}},
        )
        hit_testing = _hit_testing_service()
        canvas = SimpleNamespace(
            model=MoleculeModel(bonds=[Bond(1, 2, 1), Bond(1, 2, 2)]),
            scene=lambda: scene,
            runtime_state=canvas_runtime_state(
                bond_graphics_state=CanvasBondGraphicsState(),
                graph_state=graph_state,
            ),
        )
        graph = graph_service_for(canvas)
        canvas.services = _services(graph=graph, hit_testing=hit_testing)
        item_0 = object()
        item_1 = object()
        set_bond_items_for(canvas, {0: [item_0], 1: [item_1]})

        _service_for(canvas).trim_bonds_to_length(0)

        self.assertEqual(canvas.model.bonds, [])
        self.assertEqual(graph_state.atom_bond_ids, {1: set(), 2: set()})
        self.assertEqual(graph_state.atom_neighbors, {1: set(), 2: set()})
        self.assertEqual(scene.removed_items, [item_0, item_1])
        hit_testing.mark_spatial_index_dirty.assert_called_once_with()
