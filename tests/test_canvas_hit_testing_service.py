import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QTransform
from PyQt6.QtWidgets import QApplication

from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.features.hover import HoverState
from chemvas.features.selection import BondPickCache, nearest_bond_id
from chemvas.ui.canvas.canvas_bond_graphics_state import (
    CanvasBondGraphicsState,
    set_bond_items_for,
)
from chemvas.ui.canvas.canvas_hit_testing_service import CanvasHitTestingService
from chemvas.ui.canvas.spatial_index_state import CanvasSpatialIndexState
from chemvas.ui.selection.selection_handles import create_handle_item
from tests.runtime_state import canvas_runtime_state


class _FakeScene:
    def __init__(self, items_at_pos=None) -> None:
        self._items_at_pos = list(items_at_pos or [])

    def items(self, *_args, **_kwargs):
        return list(self._items_at_pos)


class _FakeItem:
    def __init__(self, kind, *, data1=None, data2=None) -> None:
        self._data = {0: kind, 1: data1, 2: data2}

    def data(self, key):
        return self._data.get(key)


def _renderer_double():
    return SimpleNamespace(style=SimpleNamespace(bond_length_px=20.0))


class CanvasHitTestingServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_item_lookup_returns_handle_before_structure(self) -> None:
        # Handles are drawn above everything and exist only while the user is
        # editing the selected item; the atom and near-bond priority must not
        # hijack a press on one, or curved-arrow endpoints touching the
        # structure become unreachable.
        handle_item = create_handle_item(QPointF(0.0, 0.0), "arrow_end", None)
        canvas = SimpleNamespace(
            renderer=_renderer_double(),
            viewportTransform=QTransform,
            scene=lambda: _FakeScene([_FakeItem("atom"), handle_item]),
            runtime_state=canvas_runtime_state(
                hover_preview_state=HoverState(),
                bond_graphics_state=CanvasBondGraphicsState(),
            ),
        )
        set_bond_items_for(canvas, {})
        service = CanvasHitTestingService(canvas, viewport_transform=QTransform)
        service.find_bond_near = mock.Mock(return_value=None)

        self.assertIs(service.item_at_scene_pos(QPointF(0.0, 0.0)), handle_item)

        near_bond_canvas = SimpleNamespace(
            renderer=_renderer_double(),
            viewportTransform=QTransform,
            scene=lambda: _FakeScene([handle_item]),
            runtime_state=canvas_runtime_state(
                hover_preview_state=HoverState(),
                bond_graphics_state=CanvasBondGraphicsState(),
            ),
        )
        set_bond_items_for(near_bond_canvas, {4: [_FakeItem("bond_graphic")]})
        near_bond_service = CanvasHitTestingService(
            near_bond_canvas, viewport_transform=QTransform
        )
        near_bond_service.find_bond_near = mock.Mock(return_value=4)

        self.assertIs(
            near_bond_service.item_at_scene_pos(QPointF(0.0, 0.0)), handle_item
        )

    def test_item_lookup_prefers_atom_and_falls_back_to_nearby_bond(self) -> None:
        atom_item = _FakeItem("atom")
        canvas = SimpleNamespace(
            renderer=_renderer_double(),
            viewportTransform=QTransform,
            scene=lambda: _FakeScene(
                [
                    _FakeItem("selection_outline"),
                    _FakeItem("note_select"),
                    _FakeItem("bond"),
                    _FakeItem("ring"),
                    atom_item,
                ]
            ),
            runtime_state=canvas_runtime_state(
                hover_preview_state=HoverState(),
                bond_graphics_state=CanvasBondGraphicsState(),
            ),
        )
        set_bond_items_for(canvas, {})
        service = CanvasHitTestingService(canvas, viewport_transform=QTransform)
        service.find_bond_near = mock.Mock(return_value=None)

        self.assertIs(service.item_at_scene_pos(QPointF(0.0, 0.0)), atom_item)

        nearby_bond_graphic = _FakeItem("bond_graphic")
        fallback_canvas = SimpleNamespace(
            renderer=_renderer_double(),
            viewportTransform=QTransform,
            scene=lambda: _FakeScene([_FakeItem("note_box"), _FakeItem("other")]),
            runtime_state=canvas_runtime_state(
                hover_preview_state=HoverState(),
                bond_graphics_state=CanvasBondGraphicsState(),
            ),
        )
        set_bond_items_for(fallback_canvas, {4: [nearby_bond_graphic]})
        fallback_service = CanvasHitTestingService(
            fallback_canvas, viewport_transform=QTransform
        )
        fallback_service.find_bond_near = mock.Mock(return_value=4)

        self.assertIs(
            fallback_service.item_at_scene_pos(QPointF(2.0, 2.0)), nearby_bond_graphic
        )

        empty_fallback_canvas = SimpleNamespace(
            renderer=_renderer_double(),
            viewportTransform=QTransform,
            scene=lambda: _FakeScene([_FakeItem("note_box"), _FakeItem("other")]),
            runtime_state=canvas_runtime_state(
                hover_preview_state=HoverState(),
                bond_graphics_state=CanvasBondGraphicsState(),
            ),
        )
        set_bond_items_for(empty_fallback_canvas, {4: []})
        empty_fallback_service = CanvasHitTestingService(
            empty_fallback_canvas, viewport_transform=QTransform
        )
        empty_fallback_service.find_bond_near = mock.Mock(return_value=4)

        self.assertEqual(
            empty_fallback_service.item_at_scene_pos(QPointF(2.0, 2.0)).data(0), "other"
        )

    def test_explicit_mark_preference_preserves_foreground_and_normal_selection(
        self,
    ) -> None:
        atom_item = _FakeItem("atom", data1=1)
        mark_item = _FakeItem("mark")
        point = QPointF(0.0, 0.0)
        for foreground_kind in (None, "handle", "note"):
            with self.subTest(foreground=foreground_kind):
                foreground = None
                if foreground_kind == "handle":
                    foreground = create_handle_item(point, "arrow_end", None)
                elif foreground_kind:
                    foreground = _FakeItem(foreground_kind)
                items = [atom_item, mark_item]
                if foreground is not None:
                    items.insert(0, foreground)
                canvas = SimpleNamespace(
                    runtime_state=canvas_runtime_state(
                        hover_preview_state=HoverState()
                    ),
                    model=MoleculeModel(atoms={1: Atom("N", 0.0, 0.0)}),
                    viewportTransform=QTransform,
                    scene=lambda items=items: _FakeScene(items),
                    services=SimpleNamespace(
                        scene_decoration_build_service=SimpleNamespace(
                            mark_center=lambda _item: point
                        )
                    ),
                )
                service = CanvasHitTestingService(
                    canvas,
                    scene_pos_mapper=lambda _event: point,
                    viewport_transform=QTransform,
                )
                self.assertIs(service.item_at_event(object()), foreground or atom_item)
                self.assertIs(
                    service.item_at_event(object(), prefer_marks=True),
                    foreground or mark_item,
                )

    def test_spatial_index_helpers_rebuild_and_find_atom_and_bond(self) -> None:
        index_state = CanvasSpatialIndexState()
        canvas = SimpleNamespace(
            renderer=SimpleNamespace(style=SimpleNamespace(bond_length_px=20.0)),
            model=MoleculeModel(
                atoms={
                    1: Atom("C", 0.0, 0.0),
                    2: Atom("O", 10.0, 0.0),
                    3: Atom("N", 50.0, 50.0),
                },
                bonds=[Bond(1, 2, 1), None],
            ),
            runtime_state=canvas_runtime_state(spatial_index_state=index_state),
        )
        service = CanvasHitTestingService(canvas, viewport_transform=QTransform)

        self.assertEqual(service.grid_cell_size(), 20.0)
        self.assertEqual(service.cell_coords(21.0, -1.0, 10.0), (2, -1))

        service.ensure_spatial_index()

        self.assertFalse(index_state.dirty)
        self.assertEqual(index_state.cell_size, 20.0)
        self.assertEqual(service.find_atom_near(1.0, 1.0, 5.0), 1)
        self.assertEqual(service.find_bond_near(QPointF(5.0, 2.0), 4.0), 0)
        self.assertIsNone(service.find_bond_near(QPointF(40.0, 40.0), 4.0))

        service.mark_spatial_index_dirty()
        self.assertTrue(index_state.dirty)

    def test_spatial_index_self_heals_when_dirty_mark_was_missed(self) -> None:
        # The dirty flag depends on every mutation path remembering to call
        # mark_spatial_index_dirty; if one forgets, a changed atom/bond count
        # must still trigger a rebuild instead of serving stale hits.
        canvas = SimpleNamespace(
            renderer=SimpleNamespace(style=SimpleNamespace(bond_length_px=20.0)),
            model=MoleculeModel(
                atoms={1: Atom("C", 0.0, 0.0)},
                bonds=[],
            ),
            runtime_state=canvas_runtime_state(
                spatial_index_state=CanvasSpatialIndexState()
            ),
        )
        service = CanvasHitTestingService(canvas, viewport_transform=QTransform)
        service.ensure_spatial_index()
        self.assertIsNone(service.find_atom_near(30.0, 0.0, 5.0))

        # Mutate the model WITHOUT marking the index dirty.
        canvas.model.atoms[2] = Atom("O", 30.0, 0.0)

        self.assertEqual(service.find_atom_near(30.0, 0.0, 5.0), 2)

    def test_spatial_index_and_nearest_helpers_cover_missing_sparse_and_zero_cell_paths(
        self,
    ) -> None:
        sparse_index_state = CanvasSpatialIndexState()
        sparse_canvas = SimpleNamespace(
            renderer=SimpleNamespace(style=SimpleNamespace(bond_length_px=20.0)),
            model=MoleculeModel(
                atoms={1: Atom("C", 0.0, 0.0)},
                bonds=[Bond(1, 99, 1)],
            ),
            runtime_state=canvas_runtime_state(spatial_index_state=sparse_index_state),
        )
        sparse_service = CanvasHitTestingService(
            sparse_canvas, viewport_transform=QTransform
        )
        sparse_service.rebuild_spatial_index(20.0)
        self.assertEqual(sparse_index_state.bond_grid, {})

        sparse_lookup_canvas = SimpleNamespace(
            renderer=SimpleNamespace(style=SimpleNamespace(bond_length_px=20.0)),
            model=MoleculeModel(
                atoms={1: Atom("C", 0.0, 0.0)}, bonds=[None, Bond(1, 99, 1)]
            ),
            runtime_state=canvas_runtime_state(
                spatial_index_state=CanvasSpatialIndexState(
                    dirty=False,
                    cell_size=20.0,
                    atom_grid={(0, 0): {9, 1}},
                    bond_grid={(0, 0): {5, 0, 1}},
                )
            ),
        )
        sparse_lookup_service = CanvasHitTestingService(
            sparse_lookup_canvas, viewport_transform=QTransform
        )
        self.assertEqual(sparse_lookup_service.find_atom_near(0.0, 0.0, 5.0), 1)
        self.assertIsNone(sparse_lookup_service.find_bond_near(QPointF(0.0, 0.0), 5.0))

    def test_bond_pick_ties_use_last_distinct_candidate_with_or_without_conversion(
        self,
    ):
        model = MoleculeModel(
            atoms={
                i: Atom("C", x, y)
                for i, (x, y) in enumerate(((0, 0), (4, 0), (0, 2), (4, 2)))
            },
            bonds=[Bond(0, 1), Bond(2, 3)],
        )
        for factory in (None, QPointF):
            for first, last in ((0, 1), (1, 0)):
                self.assertEqual(
                    nearest_bond_id(
                        model,
                        [first, last, first],
                        QPointF(2, 1),
                        1.0,
                        point_factory=factory,
                    ),
                    last,
                )

    def test_nearest_hit_helpers_and_bond_id_from_event_use_service_methods(
        self,
    ) -> None:
        canvas = SimpleNamespace(
            model=MoleculeModel(
                atoms={1: Atom("C", 3.0, 4.0), 2: Atom("O", 10.0, 0.0)},
                bonds=[Bond(1, 2, 1), None],
            ),
            renderer=SimpleNamespace(
                style=SimpleNamespace(bond_line_width=1.0, bond_length_px=20.0)
            ),
            runtime_state=canvas_runtime_state(hover_preview_state=HoverState()),
        )
        canvas.runtime_state.hover_preview_state.bond_id = 7
        service = CanvasHitTestingService(canvas, viewport_transform=QTransform)
        service.find_atom_near = mock.Mock(return_value=1)
        service.find_bond_near = mock.Mock(return_value=0)
        service.distance_point_to_segment = mock.Mock(return_value=2.5)
        service.scene_pos_from_event = mock.Mock(return_value=QPointF(3.0, 4.0))

        self.assertEqual(service.nearest_atom_hit(QPointF(0.0, 0.0)), (1, 5.0))
        self.assertEqual(service.nearest_bond_hit(QPointF(5.0, 2.0)), (0, 2.5))
        self.assertEqual(service.bond_id_from_event(object()), 0)
        service.find_bond_near.assert_called_with(QPointF(3.0, 4.0), 10.56)

        canvas.runtime_state.hover_preview_state.bond_id = None
        service.find_bond_near.return_value = 2
        self.assertEqual(service.bond_id_from_event(object()), 2)
        service.find_bond_near.assert_called_with(QPointF(3.0, 4.0), 10.56)


def test_long_diagonal_uses_local_grid_and_recovers_after_move():
    state = CanvasSpatialIndexState()
    model = MoleculeModel(
        atoms={
            0: Atom("C", -2000, -2000),
            1: Atom("O", 2000, 2000),
            2: Atom("C", -10, 10),
            3: Atom("C", 10, -10),
        },
        bonds=[Bond(0, 1), None, Bond(2, 3)],
    )
    canvas = SimpleNamespace(
        renderer=SimpleNamespace(style=SimpleNamespace(bond_length_px=20.0)),
        model=model,
        runtime_state=canvas_runtime_state(spatial_index_state=state),
    )
    service = CanvasHitTestingService(canvas, viewport_transform=QTransform)
    assert service.find_bond_near(QPointF(400, 400), 5) == 0
    assert isinstance(state.bond_grid, BondPickCache) and not state.dirty
    assert service.find_atom_near(-2000, -2000, 1) == 0
    assert service.find_bond_near(QPointF(0, 0), 5) == 2
    assert service.find_bond_near(QPointF(500, 400), 5) is None
    model.atoms[0].x = model.atoms[0].y = -20
    model.atoms[1].x = model.atoms[1].y = 20
    service.mark_spatial_index_dirty()
    assert service.find_bond_near(QPointF(0, 0), 5) == 2
    assert isinstance(state.bond_grid, dict)


def test_local_bond_cache_rechecks_distances_and_invalidates_on_grid_rebuild():
    state = CanvasSpatialIndexState()
    model = MoleculeModel(
        atoms={
            0: Atom("C", -2000, -2000),
            1: Atom("O", 2000, 2000),
            2: Atom("C", 0, 15),
            3: Atom("C", 20, 15),
        },
        bonds=[Bond(0, 1), Bond(2, 3)],
    )
    canvas = SimpleNamespace(
        renderer=SimpleNamespace(style=SimpleNamespace(bond_length_px=20.0)),
        model=model,
        runtime_state=canvas_runtime_state(spatial_index_state=state),
    )
    service = CanvasHitTestingService(canvas, viewport_transform=QTransform)
    with mock.patch.object(model, "atom_for_id", wraps=model.atom_for_id) as lookup:
        assert service.find_bond_near(QPointF(5, 5), 3) == 0
        lookup.reset_mock()
        assert service.find_bond_near(QPointF(5, 15), 3) == 1
        assert lookup.call_count == 4
    model.atoms[2].y = model.atoms[3].y = 100
    service.mark_spatial_index_dirty()
    assert service.find_bond_near(QPointF(5, 15), 3) is None
    model.atoms[2].y = model.atoms[3].y = 15
    service.mark_spatial_index_dirty()
    assert service.find_bond_near(QPointF(5, 15), 3) == 1
    assert service.find_bond_near(QPointF(5, 100), 3) is None


def test_mark_pick_measures_each_contender_once_and_keeps_first_direct_hit():
    marks = [_FakeItem("mark") for _ in range(5)]
    for item, x in zip(marks, (3, 4, 2, 0, 0), strict=True):
        item.export_scene_bounding_rect = mock.Mock(return_value=QRectF(x, 0, 1, 1))
    canvas = SimpleNamespace(
        viewportTransform=QTransform,
        scene=lambda: _FakeScene(marks),
        runtime_state=canvas_runtime_state(hover_preview_state=HoverState()),
    )
    service = CanvasHitTestingService(canvas, viewport_transform=QTransform)
    assert service.item_at_scene_pos(QPointF(0, 0)) is marks[3]
    assert [item.export_scene_bounding_rect.call_count for item in marks] == [
        1,
        1,
        1,
        1,
        0,
    ]
