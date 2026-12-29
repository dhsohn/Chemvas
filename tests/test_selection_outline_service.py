import os
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.runtime_services import canvas_runtime_services

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsLineItem,
    QGraphicsScene,
)

from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.ui.canvas.canvas_bond_graphics_state import set_bond_items_for
from chemvas.ui.selection.selection_outline_service import SelectionOutlineService
from chemvas.ui.selection.selection_state import (
    SelectionState,
    set_selection_outlines_for,
)
from tests.selection_support import (
    _FakeCanvas,
    _FakeItem,
    _FakeScene,
    _make_canvas,
)


def _outline_service(canvas):
    graph_service = getattr(getattr(canvas, "services", None), "graph_service", None)
    if graph_service is None:
        graph_service = SimpleNamespace(
            graph=SimpleNamespace(atom_bond_ids={}),
            connected_components=lambda atom_ids: [set(atom_ids)] if atom_ids else [],
        )
    elif getattr(graph_service, "graph", None) is None:
        graph_service.graph = SimpleNamespace(atom_bond_ids={})

    def active_tool_name() -> str | None:
        active_tool = getattr(
            getattr(canvas.services, "tool_controller", None), "active", None
        )
        name = getattr(active_tool, "name", None)
        return str(name) if name else None

    return SelectionOutlineService(
        canvas,
        graph_service=graph_service,
        active_tool_name_provider=active_tool_name,
    )


class SelectionOutlineServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_update_selection_outline_draws_group_box_for_notes_only_selection(
        self,
    ) -> None:
        # A notes-only group has no QGraphicsScene-selected items, but its
        # dashed group box must still be drawn after Ctrl+G.
        scene = _FakeScene([])
        canvas = _make_canvas(scene=scene)
        service = _outline_service(canvas)
        service.add_selection_group_overlay = mock.Mock()
        group_rect = QRectF(0.0, 0.0, 30.0, 20.0)
        with mock.patch(
            "chemvas.ui.selection.selection_outline_service.selected_group_rects_for",
            return_value=[group_rect],
        ):
            service.update_selection_outline()

        service.add_selection_group_overlay.assert_called_once_with(group_rect)
        canvas.selection_info_callback.assert_called_once()

    def test_update_selection_outline_handles_suspend_clear_and_overlay_dispatch(
        self,
    ) -> None:
        suspended_canvas = _make_canvas(
            selection_state=SelectionState(suspend_outline=True)
        )
        _outline_service(suspended_canvas).update_selection_outline()
        suspended_canvas.selection_info_callback.assert_not_called()

        empty_outline = _FakeItem("selection_outline")
        empty_scene = _FakeScene([])
        empty_canvas = _make_canvas(
            scene=empty_scene, selection_outlines=[empty_outline]
        )
        _outline_service(empty_canvas).update_selection_outline()
        self.assertEqual(empty_scene.removed_items, [empty_outline])
        self.assertEqual(empty_canvas.runtime_state.selection_state.outlines, [])
        empty_canvas.selection_info_callback.assert_called_once_with()

        atom_item = _FakeItem("atom", data1=1)
        bond_item = _FakeItem("bond", data1=0)
        object_item = _FakeItem("arrow")
        old_outline = _FakeItem("selection_outline")
        active_scene = _FakeScene([atom_item, bond_item, object_item])
        graph_connected_components = mock.Mock(return_value=[{1, 2}])
        canvas = _make_canvas(
            scene=active_scene,
            selection_outlines=[old_outline],
            model=MoleculeModel(
                atoms={1: Atom("C", 0.0, 0.0), 2: Atom("C", 2.0, 0.0)},
                bonds=[Bond(1, 2, 1)],
            ),
            graph_service=SimpleNamespace(
                graph=SimpleNamespace(atom_bond_ids={1: {0}, 2: {0}}),
                connected_components=graph_connected_components,
            ),
        )
        service = _outline_service(canvas)
        service.add_selection_component_overlay = mock.Mock()
        service.selection_center_for_atoms = mock.Mock(return_value=QPointF(1.0, 0.0))
        service.selection_center_marker_enabled = mock.Mock(return_value=True)
        service.add_selection_center_marker = mock.Mock()
        service.add_selection_object_overlay = mock.Mock()
        service.selection_frame_rect = mock.Mock(
            return_value=QRectF(0.0, 0.0, 4.0, 2.0)
        )
        service.add_selection_frame_overlay = mock.Mock()

        service.update_selection_outline()

        self.assertEqual(active_scene.removed_items, [old_outline])
        service.add_selection_component_overlay.assert_called_once()
        self.assertEqual(
            service.add_selection_component_overlay.call_args.args[0], {1, 2}
        )
        self.assertEqual(service.add_selection_component_overlay.call_args.args[1], {0})
        service.add_selection_center_marker.assert_called_once_with(QPointF(1.0, 0.0))
        service.add_selection_object_overlay.assert_called_once_with(
            object_item, mock.ANY
        )
        # Two atoms and a rotatable arrow: the frame and its knob are drawn
        # around the atoms and the arrow.
        service.selection_frame_rect.assert_called_once_with({1, 2}, [object_item])
        service.add_selection_frame_overlay.assert_called_once_with(
            QRectF(0.0, 0.0, 4.0, 2.0)
        )
        canvas.selection_info_callback.assert_called_once_with()

    def test_update_selection_outline_uses_adjacency_without_iterating_all_bonds(
        self,
    ) -> None:
        class IndexOnlyBonds:
            def __init__(self, bonds) -> None:
                self._bonds = bonds

            def __getitem__(self, bond_id: int):
                return self._bonds[bond_id]

            def __iter__(self):
                raise AssertionError(
                    "selection outline must not scan the full bond collection"
                )

        atom_items = [_FakeItem("atom", data1=1), _FakeItem("atom", data1=2)]
        bonds = IndexOnlyBonds(
            [
                Bond(1, 2, 1),
                Bond(2, 3, 1),
                None,
                Bond(4, 5, 1),
            ]
        )
        connected_components = mock.Mock(return_value=[{1, 2}])
        canvas = _make_canvas(
            scene=_FakeScene(atom_items),
            model=MoleculeModel(
                atoms={
                    1: Atom("C", 0.0, 0.0),
                    2: Atom("C", 2.0, 0.0),
                    3: Atom("C", 4.0, 0.0),
                },
                bonds=bonds,
            ),
            graph_service=SimpleNamespace(
                graph=SimpleNamespace(
                    atom_bond_ids={
                        1: {-1, 0, 2, 3, 99},
                        2: {0, 1},
                    }
                ),
                connected_components=connected_components,
            ),
        )
        service = _outline_service(canvas)
        service.add_selection_component_overlay = mock.Mock()
        service.selection_center_for_atoms = mock.Mock(return_value=None)
        service.add_selection_frame_overlay = mock.Mock()

        service.update_selection_outline()

        service.selection_center_for_atoms.assert_not_called()
        connected_components.assert_called_once_with({1, 2})
        service.add_selection_component_overlay.assert_called_once()
        self.assertEqual(
            service.add_selection_component_overlay.call_args.args[0], {1, 2}
        )
        self.assertEqual(service.add_selection_component_overlay.call_args.args[1], {0})

    def test_outline_uses_one_scene_selection_for_atoms_and_objects(self) -> None:
        scene = _FakeScene()
        arrow = _FakeItem("arrow")
        scene.selectedItems = mock.Mock(
            side_effect=[
                [_FakeItem("atom", data1=1), arrow],
                [_FakeItem("atom", data1=2)],
            ]
        )
        canvas = _make_canvas(
            scene=scene,
            graph_connected_components=lambda ids: [ids],
            model=MoleculeModel(atoms={1: Atom("C", 0, 0), 2: Atom("O", 10, 0)}),
        )
        service = _outline_service(canvas)
        service.add_selection_component_overlay = mock.Mock()
        service.add_selection_object_overlay = mock.Mock()
        service.current_selection_frame_rect = mock.Mock(return_value=None)
        service.update_selection_outline()
        scene.selectedItems.assert_called_once_with()
        service.add_selection_component_overlay.assert_called_once_with(
            {1}, set(), mock.ANY
        )
        service.add_selection_object_overlay.assert_called_once_with(arrow, mock.ANY)

    def test_disconnected_selection_routes_bonds_once_in_component_order(self) -> None:
        components = [{i, i + 1, i + 2} for i in range(0, 96, 3)]
        bonds = []
        adjacency = {}
        expected = []
        for component in components:
            a, b, c = sorted(component)
            first = len(bonds)
            bonds.extend([Bond(b, a), Bond(b, c)])
            adjacency[a] = {first}
            adjacency[b] = {first, first + 1}
            adjacency[c] = {first + 1}
            expected.append(mock.call(component, {first, first + 1}, mock.ANY))

        # A stale graph can separate the endpoints of an explicit bond.
        # Neither component should draw it. Keep the isolated atom as well.
        items = [_FakeItem("atom", data1=i) for i in range(97)]
        items.append(_FakeItem("bond", data1=len(bonds)))
        bonds.append(Bond(2, 3))
        components.insert(1, {96})
        expected.insert(1, mock.call({96}, set(), mock.ANY))
        model = MoleculeModel(
            atoms={i: Atom("C", float(i), 0.0) for i in range(97)}, bonds=bonds
        )
        canvas = _make_canvas(
            scene=_FakeScene(items),
            model=model,
            graph_service=SimpleNamespace(
                graph=SimpleNamespace(atom_bond_ids=adjacency),
                connected_components=mock.Mock(return_value=components),
            ),
        )
        service = _outline_service(canvas)
        service.add_selection_component_overlay = mock.Mock()
        service.current_selection_frame_rect = mock.Mock(return_value=None)
        with mock.patch.object(model, "bond_for_id", wraps=model.bond_for_id) as lookup:
            service.update_selection_outline()

        self.assertEqual(
            service.add_selection_component_overlay.call_args_list, expected
        )
        # One pass to identify overlay bonds and at most one to distribute them.
        self.assertLessEqual(lookup.call_count, 2 * len(bonds))

    def test_rotation_frame_keeps_bond_endpoints_and_arrow_from_one_selection(
        self,
    ) -> None:
        scene = _FakeScene()
        arrow = _FakeItem("arrow")
        scene.selectedItems = mock.Mock(
            side_effect=[
                [_FakeItem("bond", data1=0), arrow],
                [_FakeItem("atom", data1=3)],
            ]
        )
        canvas = _make_canvas(
            scene=scene,
            model=MoleculeModel(
                atoms={i: Atom("C", i, 0) for i in (1, 2, 3)},
                bonds=[Bond(1, 2)],
            ),
        )
        service = _outline_service(canvas)
        service.selection_frame_rect = mock.Mock(return_value=None)
        service.current_selection_frame_rect()
        scene.selectedItems.assert_called_once_with()
        service.selection_frame_rect.assert_called_once_with({1, 2}, [arrow])

    def test_non_ring_hatches_are_stroked_once_each(self) -> None:
        items = [QGraphicsLineItem(x, -1, x, 1) for x in range(0, 20, 4)]
        canvas = _make_canvas(
            model=MoleculeModel(
                atoms={1: Atom("C", 0, 0), 2: Atom("C", 20, 0)},
                bonds=[Bond(1, 2, 1, "hash")],
            ),
            bond_items={0: items},
        )
        canvas.renderer.style.bond_spacing_px = 4.0
        service = _outline_service(canvas)
        with (
            mock.patch.object(
                service,
                "selection_line_stroke_path",
                wraps=service.selection_line_stroke_path,
            ) as stroke,
            mock.patch.object(
                canvas.model, "atom_for_id", wraps=canvas.model.atom_for_id
            ) as lookup,
        ):
            self.assertFalse(service.selection_path_for_bond(0).isEmpty())
            self.assertEqual(stroke.call_count, len(items))
            lookup.assert_not_called()

    def test_overlay_adders_append_scene_outlines(self) -> None:
        scene = QGraphicsScene()
        canvas = _FakeCanvas(
            renderer=SimpleNamespace(
                style=SimpleNamespace(
                    bond_line_width=1.0, bond_length_px=20.0, bond_spacing_px=4.0
                )
            ),
            scene=lambda: scene,
            model=MoleculeModel(atoms={1: Atom("C", 0.0, 0.0)}, bonds=[Bond(1, 1, 1)]),
            services=canvas_runtime_services(
                geometry_controller=SimpleNamespace(
                    ring_center_for_bond=lambda bond: None,
                    trim_line_for_labels=lambda *_args: (0.0, 1.0),
                ),
                tool_controller=SimpleNamespace(
                    active=SimpleNamespace(name="perspective")
                ),
            ),
        )
        set_bond_items_for(canvas, {0: [QGraphicsLineItem(0.0, 0.0, 10.0, 0.0)]})
        set_selection_outlines_for(canvas, [])
        service = _outline_service(canvas)
        service.selection_path_for_object_item = mock.Mock(
            return_value=service.selection_line_stroke_path(
                QPointF(0.0, 0.0), QPointF(5.0, 0.0), 3.0
            )
        )

        service.add_selection_object_overlay(_FakeItem("arrow"), QColor("#abcdef"))
        service.add_selection_component_overlay({1}, {0}, QColor("#334455"))
        service.add_selection_center_marker(QPointF(5.0, 5.0))

        self.assertEqual(len(canvas.runtime_state.selection_state.outlines), 4)
