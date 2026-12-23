import os
import unittest
from types import SimpleNamespace
from unittest import mock

from chemvas.ui.annotations.materialize import create_scene_item_from_state
from tests.ring_support import make_ring
from tests.runtime_services import canvas_runtime_services
from tests.runtime_state import canvas_runtime_state
from tests.scene_render_context import attach_scene_render_context

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from chemvas.core.history import CompositeCommand
from chemvas.core.model_commands import (
    DeleteAtomsCommand,
    DeleteBondCommand,
)
from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.features.graph import CanvasGraphState
from chemvas.ui.canvas.canvas_atom_graphics_state import CanvasAtomGraphicsState
from chemvas.ui.canvas.canvas_bond_graphics_state import (
    CanvasBondGraphicsState,
    set_bond_items_for,
)
from chemvas.ui.canvas.canvas_group_state import CanvasGroupState
from chemvas.ui.canvas.canvas_mark_registry import CanvasMarkRegistry
from chemvas.ui.canvas.canvas_scene_items_state import CanvasSceneItemsState
from chemvas.ui.history.history_commands import DeleteSceneItemsCommand
from chemvas.ui.history.history_operations import CanvasHistoryOperations
from chemvas.ui.molecule.atom_coords_access import CanvasAtomCoords3DState
from chemvas.ui.scene.scene_delete_controller import SceneDeleteController
from chemvas.ui.scene.scene_transform_controller import SceneTransformController


class _FakeScene:
    def __init__(self) -> None:
        self.removeItem = mock.Mock()


class _FakeSelectableItem:
    def __init__(self, *, selected: bool = False) -> None:
        self._selected = selected

    def isSelected(self) -> bool:
        return self._selected

    def setSelected(self, selected: bool) -> None:
        self._selected = selected


def _scene_delete_controller_for(view) -> SceneDeleteController:
    services = getattr(view, "services", SimpleNamespace())
    return SceneDeleteController(
        view,
        move_controller=getattr(services, "move_controller", None),
        atom_mutation_service=getattr(services, "canvas_atom_mutation_service", None),
        bond_mutation_service=getattr(services, "canvas_bond_mutation_service", None),
        style_controller=getattr(services, "style_controller", None),
        history_service=getattr(services, "history_service", None),
    )


def _scene_transform_controller_for(view) -> SceneTransformController:
    services = getattr(view, "services", SimpleNamespace())
    return SceneTransformController(
        view,
        move_controller=getattr(services, "move_controller", None),
        graph_service=getattr(services, "graph_service", None),
        history_service=getattr(services, "history_service", None),
    )


class CanvasViewDeleteAndBondStyleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_scene_ops_delete_atom_keeps_marks_in_scene_command_without_bonds(
        self,
    ) -> None:
        def remove_atom_only(atom_id: int, remove_marks: bool = True) -> None:
            del view.model.atoms[atom_id]
            view.model.next_atom_id = 4

        remove_bond_by_id = mock.Mock()
        atom_mutation_service = SimpleNamespace(
            remove_atom_only=mock.Mock(side_effect=remove_atom_only)
        )
        move_controller = SimpleNamespace(redraw_connected_bonds=mock.Mock())
        model = MoleculeModel(atoms={1: Atom("C", 0.0, 0.0)}, bonds=[])
        model.next_atom_id = 5
        view = SimpleNamespace(
            model=model,
            runtime_state=canvas_runtime_state(
                mark_registry=CanvasMarkRegistry(),
                group_state=CanvasGroupState(),
                atom_graphics_state=CanvasAtomGraphicsState(),
                atom_coords_3d_state=CanvasAtomCoords3DState(),
                scene_items_state=CanvasSceneItemsState(),
            ),
            _bond_state_dict=mock.Mock(),
            services=canvas_runtime_services(
                canvas_atom_mutation_service=atom_mutation_service,
                canvas_bond_mutation_service=SimpleNamespace(
                    remove_bond_by_id=remove_bond_by_id
                ),
                move_controller=move_controller,
                scene_item_controller=SimpleNamespace(remove_scene_item=mock.Mock()),
            ),
            push_command=mock.Mock(),
        )
        context = attach_scene_render_context(view)
        mark_item = create_scene_item_from_state(
            context,
            {"kind": "mark", "mark_kind": "plus", "atom_id": 1, "x": 3.0, "y": 4.0},
        )
        view.runtime_state.mark_registry.by_atom[1] = [mark_item]
        expected_mark = {
            **mark_item.mark_state(),
            "item_pos": (mark_item.pos().x(), mark_item.pos().y()),
            "_z_value": mark_item.zValue(),
            "_selected": False,
        }
        view.services.history_service = SimpleNamespace(
            push=view.push_command, operations=CanvasHistoryOperations(view)
        )
        controller = _scene_delete_controller_for(view)

        self.assertIsNone(controller.delete_atom("bad"))
        self.assertIsNone(controller.delete_atom(9))

        command = controller.delete_atom(1)

        self.assertIsInstance(command, CompositeCommand)
        mark_command, atom_command = command.commands
        self.assertIsInstance(mark_command, DeleteSceneItemsCommand)
        self.assertIsInstance(atom_command, DeleteAtomsCommand)
        self.assertEqual(mark_command.item_ids, [item.data(3) for item in [mark_item]])
        self.assertEqual(mark_command.item_states, [expected_mark])
        self.assertEqual(
            atom_command.atom_states,
            {
                1: {
                    "element": "C",
                    "x": 0.0,
                    "y": 0.0,
                    "color": "#000000",
                    "explicit_label": False,
                }
            },
        )
        self.assertEqual(atom_command.mark_states, [])
        self.assertFalse(atom_command.remove_marks)
        self.assertEqual(atom_command.before_next_atom_id, 5)
        self.assertEqual(atom_command.after_next_atom_id, 4)
        remove_bond_by_id.assert_not_called()
        view.push_command.assert_called_once_with(command)

    def test_scene_ops_delete_atom_builds_composite_command_for_connected_bonds(
        self,
    ) -> None:
        def remove_atom_only(atom_id: int, remove_marks: bool = True) -> None:
            view.model.atoms.pop(atom_id, None)
            view.model.next_atom_id = 9

        bonds = [Bond(1, 2, 1), Bond(3, 1, 2), None]
        remove_bond_by_id = mock.Mock()
        atom_mutation_service = SimpleNamespace(
            remove_atom_only=mock.Mock(side_effect=remove_atom_only)
        )
        move_controller = SimpleNamespace(redraw_connected_bonds=mock.Mock())
        view = SimpleNamespace(
            model=MoleculeModel(
                atoms={
                    1: Atom("C", 0.0, 0.0),
                    2: Atom("O", 1.0, 0.0),
                    3: Atom("N", -1.0, 0.0),
                },
                bonds=bonds,
                next_atom_id=10,
            ),
            runtime_state=canvas_runtime_state(
                mark_registry=CanvasMarkRegistry({1: []}),
                group_state=CanvasGroupState(),
                atom_graphics_state=CanvasAtomGraphicsState(),
                atom_coords_3d_state=CanvasAtomCoords3DState(),
                scene_items_state=CanvasSceneItemsState(),
            ),
            _atom_state_dict=mock.Mock(return_value={"atom": 1}),
            _bond_state_dict=mock.Mock(
                side_effect=lambda bond: {"a": bond.a, "b": bond.b, "order": bond.order}
            ),
            services=canvas_runtime_services(
                canvas_atom_mutation_service=atom_mutation_service,
                canvas_bond_mutation_service=SimpleNamespace(
                    remove_bond_by_id=remove_bond_by_id
                ),
                move_controller=move_controller,
            ),
            push_command=mock.Mock(),
        )
        view.services.history_service = SimpleNamespace(
            push=view.push_command, operations=CanvasHistoryOperations(view)
        )
        controller = _scene_delete_controller_for(view)

        command = controller.delete_atom(1, record=False)

        self.assertIsInstance(command, CompositeCommand)
        self.assertEqual(
            [type(child) for child in command.commands],
            [DeleteBondCommand, DeleteBondCommand, DeleteAtomsCommand],
        )
        self.assertEqual([child.bond_id for child in command.commands[:2]], [1, 0])
        remove_bond_by_id.assert_has_calls([mock.call(1), mock.call(0)])
        move_controller.redraw_connected_bonds.assert_has_calls(
            [
                mock.call(3, skip_bond_id=None),
                mock.call(1, skip_bond_id=None),
                mock.call(1, skip_bond_id=None),
                mock.call(2, skip_bond_id=None),
            ]
        )
        view.push_command.assert_not_called()

    def test_scene_ops_delete_bond_handles_invalid_none_and_valid_paths(self) -> None:
        bonds = [Bond(1, 2, 1), None]
        remove_bond_by_id = mock.Mock()
        move_controller = SimpleNamespace(redraw_connected_bonds=mock.Mock())
        view = SimpleNamespace(
            model=MoleculeModel(bonds=bonds),
            runtime_state=canvas_runtime_state(
                mark_registry=CanvasMarkRegistry(),
                group_state=CanvasGroupState(),
                scene_items_state=CanvasSceneItemsState(),
            ),
            _bond_state_dict=mock.Mock(return_value={"bond": 0}),
            services=canvas_runtime_services(
                canvas_bond_mutation_service=SimpleNamespace(
                    remove_bond_by_id=remove_bond_by_id
                ),
                move_controller=move_controller,
            ),
            push_command=mock.Mock(),
        )
        view.services.history_service = SimpleNamespace(
            push=view.push_command, operations=CanvasHistoryOperations(view)
        )
        controller = _scene_delete_controller_for(view)

        self.assertIsNone(controller.delete_bond(None))
        self.assertIsNone(controller.delete_bond(-1))
        self.assertIsNone(controller.delete_bond(1))

        command = controller.delete_bond(0, record=False)

        self.assertIsInstance(command, DeleteBondCommand)
        self.assertEqual(command.bond_id, 0)
        remove_bond_by_id.assert_called_once_with(0)
        move_controller.redraw_connected_bonds.assert_has_calls(
            [mock.call(1, skip_bond_id=None), mock.call(2, skip_bond_id=None)]
        )
        view.push_command.assert_not_called()

    def test_scene_ops_delete_ring_builds_delete_scene_items_command(self) -> None:
        scene_item_controller = SimpleNamespace(remove_scene_item=mock.Mock())
        view = SimpleNamespace(
            runtime_state=canvas_runtime_state(
                mark_registry=CanvasMarkRegistry(),
                group_state=CanvasGroupState(),
                scene_items_state=CanvasSceneItemsState(),
            ),
            services=canvas_runtime_services(
                scene_item_controller=scene_item_controller
            ),
            push_command=mock.Mock(),
        )
        view.model = MoleculeModel()
        ring_item = make_ring(canvas=view)
        expected_ring = {
            **ring_item.ring_state(),
            "_z_value": ring_item.zValue(),
            "_selected": False,
        }
        view.services.history_service = SimpleNamespace(
            push=view.push_command, operations=CanvasHistoryOperations(view)
        )
        controller = _scene_delete_controller_for(view)

        command = controller.delete_ring(ring_item, record=False)

        self.assertIsInstance(command, DeleteSceneItemsCommand)
        self.assertEqual(command.item_states, [expected_ring])
        self.assertEqual(command.item_ids, [item.data(3) for item in [ring_item]])
        scene_item_controller.remove_scene_item.assert_called_once_with(ring_item)
        view.push_command.assert_not_called()

    def test_scene_ops_flip_bond_direction_requires_directional_style_and_updates_graphics(
        self,
    ) -> None:
        scene = _FakeScene()
        wedge_bond = Bond(1, 2, 1, style="wedge")
        plain_bond = Bond(3, 4, 1, style="single")
        replacement_item = _FakeSelectableItem()
        original_selected_item = _FakeSelectableItem(selected=True)
        move_controller = SimpleNamespace(redraw_connected_bonds=mock.Mock())
        record_bond_update = mock.Mock()
        view = SimpleNamespace(
            model=MoleculeModel(bonds=[wedge_bond, plain_bond]),
            scene=lambda: scene,
            runtime_state=canvas_runtime_state(
                mark_registry=CanvasMarkRegistry(),
                graph_state=CanvasGraphState(),
                bond_graphics_state=CanvasBondGraphicsState(),
            ),
            _bond_state_dict=mock.Mock(
                side_effect=lambda bond: {"a": bond.a, "b": bond.b, "style": bond.style}
            ),
            services=canvas_runtime_services(
                history_service=SimpleNamespace(push=mock.Mock()),
                move_controller=move_controller,
                canvas_history_recording_service=SimpleNamespace(
                    record_bond_update=record_bond_update
                ),
            ),
        )
        set_bond_items_for(view, {0: [original_selected_item, "old-b"], 1: ["old-c"]})
        view.bond_renderer = SimpleNamespace(
            add_bond_graphics=mock.Mock(
                side_effect=lambda bond_id: (
                    view.runtime_state.bond_graphics_state.bond_items.__setitem__(
                        bond_id, [replacement_item]
                    )
                )
            )
        )
        controller = _scene_transform_controller_for(view)

        controller.flip_bond_direction(9)
        controller.flip_bond_direction(1)
        controller.flip_bond_direction(0)

        self.assertEqual((wedge_bond.a, wedge_bond.b), (2, 1))
        self.assertEqual(
            view.runtime_state.bond_graphics_state.bond_items[0], [replacement_item]
        )
        self.assertTrue(replacement_item.isSelected())
        scene.removeItem.assert_has_calls(
            [mock.call(original_selected_item), mock.call("old-b")]
        )
        view.bond_renderer.add_bond_graphics.assert_called_once_with(0)
        move_controller.redraw_connected_bonds.assert_has_calls(
            [mock.call(2, skip_bond_id=0), mock.call(1, skip_bond_id=0)]
        )
        record_bond_update.assert_called_once()

    def test_scene_ops_apply_and_cycle_bond_style_refresh_graphics_and_record_update(
        self,
    ) -> None:
        scene = _FakeScene()
        styled_bond = Bond(1, 2, 1, style="single")
        cycled_bond = Bond(3, 4, 1, style="single")
        styled_replacement = _FakeSelectableItem()
        cycled_replacement = _FakeSelectableItem()
        original_style_item = _FakeSelectableItem(selected=True)
        original_cycle_item = _FakeSelectableItem(selected=True)
        move_controller = SimpleNamespace(redraw_connected_bonds=mock.Mock())
        record_bond_update = mock.Mock()
        view = SimpleNamespace(
            model=MoleculeModel(bonds=[styled_bond, cycled_bond]),
            scene=lambda: scene,
            runtime_state=canvas_runtime_state(
                mark_registry=CanvasMarkRegistry(),
                graph_state=CanvasGraphState(),
                bond_graphics_state=CanvasBondGraphicsState(),
            ),
            _bond_state_dict=mock.Mock(
                side_effect=lambda bond: {
                    "a": bond.a,
                    "b": bond.b,
                    "style": bond.style,
                    "order": bond.order,
                }
            ),
            services=canvas_runtime_services(
                history_service=SimpleNamespace(push=mock.Mock()),
                move_controller=move_controller,
                canvas_history_recording_service=SimpleNamespace(
                    record_bond_update=record_bond_update
                ),
            ),
        )
        set_bond_items_for(view, {0: [original_style_item], 1: [original_cycle_item]})
        view.bond_renderer = SimpleNamespace(
            add_bond_graphics=mock.Mock(
                side_effect=lambda bond_id: (
                    view.runtime_state.bond_graphics_state.bond_items.__setitem__(
                        bond_id,
                        [styled_replacement if bond_id == 0 else cycled_replacement],
                    )
                )
            )
        )
        controller = _scene_transform_controller_for(view)

        controller.apply_bond_style(0, "double", 2)

        self.assertEqual((styled_bond.style, styled_bond.order), ("double", 2))
        self.assertEqual(
            view.runtime_state.bond_graphics_state.bond_items[0], [styled_replacement]
        )
        self.assertTrue(styled_replacement.isSelected())
        view.bond_renderer.add_bond_graphics.assert_called_once_with(0)
        move_controller.redraw_connected_bonds.assert_has_calls(
            [mock.call(1, skip_bond_id=0), mock.call(2, skip_bond_id=0)]
        )

        with mock.patch(
            "chemvas.ui.scene.scene_single_item_mutation_logic.cycle_plain_bond_style",
            return_value=("aromatic", 3),
        ) as cycle_style:
            controller.cycle_bond_style(1)

        cycle_style.assert_called_once_with("single", 1, allow_double_variants=False)
        self.assertEqual((cycled_bond.style, cycled_bond.order), ("aromatic", 3))
        self.assertEqual(
            view.runtime_state.bond_graphics_state.bond_items[1], [cycled_replacement]
        )
        self.assertTrue(cycled_replacement.isSelected())
        self.assertEqual(
            view.bond_renderer.add_bond_graphics.call_args_list[-1], mock.call(1)
        )
        self.assertEqual(record_bond_update.call_count, 2)

    def test_scene_ops_apply_wavy_bond_style_redraws_and_records_update(self) -> None:
        scene = _FakeScene()
        bond = Bond(1, 2, 2, style="double")
        replacement = _FakeSelectableItem()
        move_controller = SimpleNamespace(redraw_connected_bonds=mock.Mock())
        record_bond_update = mock.Mock()
        view = SimpleNamespace(
            model=MoleculeModel(bonds=[bond]),
            scene=lambda: scene,
            runtime_state=canvas_runtime_state(
                mark_registry=CanvasMarkRegistry(),
                graph_state=CanvasGraphState(),
                bond_graphics_state=CanvasBondGraphicsState(),
            ),
            _bond_state_dict=mock.Mock(
                side_effect=lambda recorded: {
                    "a": recorded.a,
                    "b": recorded.b,
                    "style": recorded.style,
                    "order": recorded.order,
                }
            ),
            services=canvas_runtime_services(
                history_service=SimpleNamespace(push=mock.Mock()),
                move_controller=move_controller,
                canvas_history_recording_service=SimpleNamespace(
                    record_bond_update=record_bond_update
                ),
            ),
        )
        set_bond_items_for(view, {0: [_FakeSelectableItem(selected=True)]})
        view.bond_renderer = SimpleNamespace(
            add_bond_graphics=mock.Mock(
                side_effect=lambda bond_id: (
                    view.runtime_state.bond_graphics_state.bond_items.__setitem__(
                        bond_id, [replacement]
                    )
                )
            )
        )
        controller = _scene_transform_controller_for(view)

        controller.apply_bond_style(0, "wavy", 1)

        self.assertEqual((bond.style, bond.order), ("wavy", 1))
        self.assertEqual(
            view.runtime_state.bond_graphics_state.bond_items[0], [replacement]
        )
        view.bond_renderer.add_bond_graphics.assert_called_once_with(0)
        record_bond_update.assert_called_once()
