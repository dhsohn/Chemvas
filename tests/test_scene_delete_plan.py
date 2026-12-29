import os
import unittest

from tests.ring_support import make_ring

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from chemvas.core.history import CompositeCommand
from chemvas.core.model_commands import (
    DeleteAtomsCommand,
    DeleteBondCommand,
)
from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.ui.history.history_commands import (
    ClearSelectionOnDeleteUndoCommand,
    DeleteSceneItemsCommand,
    RestoreDeletedStructureSelectionCommand,
)
from chemvas.ui.scene.scene_delete_plan import (
    build_delete_selection_plan,
    classify_delete_selection,
    hover_delete_target,
)
from tests.scene_operation_support import (
    _FakeCanvas,
    _make_note_item,
    _make_rect_item,
    _make_ring_item,
    scene_delete_controller_for,
)


class SceneDeletePlanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        clipboard = QApplication.clipboard()
        clipboard.clear(mode=clipboard.Mode.Clipboard)

    def tearDown(self) -> None:
        clipboard = QApplication.clipboard()
        clipboard.clear(mode=clipboard.Mode.Clipboard)

    def test_annotation_delete_and_unlabelled_hover_skip_bond_scan(self):
        class UnusedBonds(list):
            def __iter__(self):
                raise AssertionError("unnecessary bond scan")

        bonds = UnusedBonds([Bond(0, 1)])
        note = _make_note_item("Keep order", 12.0, 18.0)
        plan = build_delete_selection_plan(
            classify_delete_selection([note]),
            bonds=bonds,
            marks_by_atom={},
            atom_has_visible_label=lambda _: False,
        )
        self.assertEqual(plan.scene_items, [note])
        self.assertEqual(
            hover_delete_target(
                0, None, bonds=bonds, atom_has_visible_label=lambda _: False
            ),
            ("atom", 0),
        )

    def test_classify_delete_selection_groups_supported_items_and_ignores_ui_only_items(
        self,
    ) -> None:
        atom_item = _make_rect_item("atom", data1=1)
        bond_item = _make_rect_item("bond", data1=2)
        ring_item = _make_ring_item()
        note_item = _make_note_item("Mechanism", 12.0, 18.0)
        mark_item = _make_rect_item(
            "mark", data1={"atom_id": None}, state={"kind": "mark"}
        )
        arrow_item = _make_rect_item("arrow", state={"kind": "arrow"})
        ts_bracket_item = _make_rect_item("ts_bracket", state={"kind": "ts_bracket"})
        orbital_item = _make_rect_item("orbital", state={"kind": "orbital"})
        other_item = _make_rect_item("other", state={"kind": "other"})
        ignored_items = [
            _make_rect_item("handle"),
            _make_rect_item("note_box"),
            _make_rect_item("note_select"),
        ]

        buckets = classify_delete_selection(
            [
                atom_item,
                bond_item,
                ring_item,
                note_item,
                mark_item,
                arrow_item,
                ts_bracket_item,
                orbital_item,
                other_item,
                *ignored_items,
            ]
        )

        self.assertEqual(buckets.atom_ids, {1})
        self.assertEqual(buckets.bond_ids, {2})
        self.assertEqual(buckets.ring_items, [ring_item])
        self.assertEqual(buckets.note_items, [note_item])
        self.assertEqual(buckets.mark_items, [mark_item])
        self.assertEqual(buckets.arrow_items, [arrow_item])
        self.assertEqual(buckets.ts_bracket_items, [ts_bracket_item])
        self.assertEqual(buckets.orbital_items, [orbital_item])
        self.assertEqual(buckets.other_items, [other_item])

    def test_classify_delete_selection_skips_wrong_typed_core_items(self) -> None:
        buckets = classify_delete_selection(
            [
                _make_rect_item("atom", data1="bad"),
                _make_rect_item("bond", data1="bad"),
                _make_rect_item("ring"),
                _make_rect_item("note"),
            ]
        )

        self.assertEqual(buckets.atom_ids, set())
        self.assertEqual(buckets.bond_ids, set())
        self.assertEqual(buckets.ring_items, [])
        self.assertEqual(buckets.note_items, [])
        self.assertEqual(buckets.other_items, [])

    def test_single_bond_plan_includes_orphan_cleanup(self) -> None:
        bond_item = _make_rect_item("bond", data1=0)
        selection = classify_delete_selection(
            [
                bond_item,
                _make_rect_item("handle"),
                _make_rect_item("note_box"),
                _make_rect_item("note_select"),
            ]
        )

        plan = build_delete_selection_plan(
            selection,
            bonds=[Bond(1, 2, 1)],
            marks_by_atom={},
            atom_has_visible_label=lambda atom_id: False,
        )

        self.assertEqual(plan.bond_ids_to_remove, [0])
        self.assertEqual(plan.atom_ids, [1, 2])
        self.assertEqual(plan.scene_items, [])

    def test_single_bond_plan_skips_missing_bond(
        self,
    ) -> None:
        selection = classify_delete_selection([_make_rect_item("bond", data1=0)])

        plan = build_delete_selection_plan(
            selection,
            bonds=[None],
            marks_by_atom={},
            atom_has_visible_label=lambda atom_id: False,
        )

        self.assertEqual(plan.bond_ids_to_remove, [])
        self.assertEqual(plan.atom_ids, [])

    def test_build_delete_selection_plan_skips_none_and_unrelated_bonds(self) -> None:
        selection = classify_delete_selection([_make_rect_item("atom", data1=1)])

        plan = build_delete_selection_plan(
            selection,
            bonds=[None, Bond(2, 3, 1)],
            marks_by_atom={},
            atom_has_visible_label=lambda atom_id: False,
        )

        self.assertEqual(plan.bond_ids_to_remove, [])
        self.assertEqual(plan.atom_ids, [1])

    def test_build_delete_selection_plan_includes_each_bound_mark_once_and_requests_handle_clear(
        self,
    ) -> None:
        atom_item = _make_rect_item("atom", data1=1)
        linked_mark = _make_rect_item(
            "mark",
            data1={"atom_id": 1},
            state={"kind": "mark", "atom_id": 1, "x": 4.0, "y": -5.0},
        )
        sibling_mark = _make_rect_item(
            "mark",
            data1={"atom_id": 1},
            state={"kind": "mark", "atom_id": 1, "x": -2.0, "y": 7.0},
        )
        free_mark = _make_rect_item(
            "mark",
            data1={"atom_id": None},
            state={"kind": "mark", "atom_id": None, "x": 80.0, "y": 5.0},
        )
        arrow_item = _make_rect_item("arrow", state={"kind": "arrow"})
        ts_bracket_item = _make_rect_item("ts_bracket", state={"kind": "ts_bracket"})
        orbital_item = _make_rect_item("orbital", state={"kind": "orbital"})
        other_item = _make_rect_item("other", state={"kind": "other"})

        selection = classify_delete_selection(
            [
                atom_item,
                linked_mark,
                free_mark,
                arrow_item,
                ts_bracket_item,
                orbital_item,
                other_item,
            ]
        )
        plan = build_delete_selection_plan(
            selection,
            bonds=[Bond(1, 2, 2)],
            marks_by_atom={1: [linked_mark, sibling_mark]},
            atom_has_visible_label=lambda atom_id: atom_id == 2,
        )

        self.assertEqual(plan.bond_ids_to_remove, [0])
        self.assertEqual(plan.atom_ids, [1])
        self.assertEqual(
            plan.scene_items,
            [
                linked_mark,
                free_mark,
                sibling_mark,
                arrow_item,
                ts_bracket_item,
                orbital_item,
                other_item,
            ],
        )
        self.assertTrue(plan.clear_handles)

    def test_build_delete_selection_plan_deletes_invisible_orphaned_endpoints(
        self,
    ) -> None:
        bond_item = _make_rect_item("bond", data1=0)
        note_item = _make_note_item("Mechanism", 12.0, 18.0)
        selection = classify_delete_selection([bond_item, note_item])

        plan = build_delete_selection_plan(
            selection,
            bonds=[Bond(1, 2, 1), Bond(2, 3, 1)],
            marks_by_atom={},
            atom_has_visible_label=lambda atom_id: False,
        )

        self.assertEqual(plan.bond_ids_to_remove, [0])
        self.assertEqual(plan.atom_ids, [1])
        self.assertEqual(plan.scene_items, [note_item])

    def test_build_delete_selection_plan_keeps_marked_orphan_endpoint(self) -> None:
        for with_note in (False, True):
            with self.subTest(with_note=with_note):
                orphan_mark = _make_rect_item(
                    "mark",
                    data1={"atom_id": 1},
                    state={"kind": "mark", "atom_id": 1, "x": 4.0, "y": -5.0},
                )
                selection = classify_delete_selection(
                    [_make_rect_item("bond", data1=0)]
                    + ([_make_note_item("Note", 12.0, 18.0)] if with_note else [])
                )

                plan = build_delete_selection_plan(
                    selection,
                    bonds=[Bond(1, 2, 1), Bond(2, 3, 1)],
                    marks_by_atom={1: [orphan_mark]},
                    atom_has_visible_label=lambda atom_id: False,
                )

                self.assertEqual(plan.bond_ids_to_remove, [0])
                self.assertEqual(plan.atom_ids, [])
                self.assertNotIn(orphan_mark, plan.scene_items)

    def test_build_delete_selection_plan_ignores_marks_deleted_with_the_selection(
        self,
    ) -> None:
        orphan_mark = _make_rect_item(
            "mark",
            data1={"atom_id": 1},
            state={"kind": "mark", "atom_id": 1, "x": 4.0, "y": -5.0},
        )
        selection = classify_delete_selection(
            [_make_rect_item("bond", data1=0), orphan_mark]
        )

        plan = build_delete_selection_plan(
            selection,
            bonds=[Bond(1, 2, 1), Bond(2, 3, 1)],
            marks_by_atom={1: [orphan_mark]},
            atom_has_visible_label=lambda atom_id: False,
        )

        # The selected mark dies with this deletion, so it cannot protect
        # atom 1; both the atom and its original mark are removed.
        self.assertEqual(plan.bond_ids_to_remove, [0])
        self.assertEqual(plan.atom_ids, [1])
        self.assertEqual(plan.scene_items, [orphan_mark])
        self.assertEqual(plan.mark_owner_ids, set())

    def test_build_delete_selection_plan_keeps_labeled_orphan_endpoint(self) -> None:
        for with_note in (False, True):
            with self.subTest(with_note=with_note):
                selection = classify_delete_selection(
                    [_make_rect_item("bond", data1=0)]
                    + ([_make_note_item("Note", 12.0, 18.0)] if with_note else [])
                )

                plan = build_delete_selection_plan(
                    selection,
                    bonds=[Bond(1, 2, 1)],
                    marks_by_atom={},
                    atom_has_visible_label=lambda atom_id: atom_id == 2,
                )

                self.assertEqual(plan.bond_ids_to_remove, [0])
                self.assertEqual(plan.atom_ids, [1])

    def test_build_delete_selection_plan_removes_invisible_far_endpoint_of_atom_swept_bond(
        self,
    ) -> None:
        selection = classify_delete_selection([_make_rect_item("atom", data1=1)])

        plan = build_delete_selection_plan(
            selection,
            bonds=[Bond(1, 2, 1)],
            marks_by_atom={},
            atom_has_visible_label=lambda atom_id: False,
        )

        self.assertEqual(plan.bond_ids_to_remove, [0])
        self.assertEqual(plan.atom_ids, [1, 2])

    def test_build_delete_selection_plan_orphans_endpoint_shared_by_selected_bonds(
        self,
    ) -> None:
        selection = classify_delete_selection(
            [
                _make_rect_item("bond", data1=0),
                _make_rect_item("bond", data1=1),
            ]
        )

        plan = build_delete_selection_plan(
            selection,
            bonds=[Bond(1, 2, 1), Bond(2, 3, 1)],
            marks_by_atom={},
            atom_has_visible_label=lambda atom_id: False,
        )

        self.assertEqual(plan.bond_ids_to_remove, [1, 0])
        self.assertEqual(plan.atom_ids, [1, 2, 3])

    def test_delete_selected_items_uses_single_bond_fast_path_with_only_ignored_ui_items(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model.atoms = {
            1: Atom("C", 0.0, 0.0),
            2: Atom("O", 30.0, 0.0),
        }
        canvas.model.bonds = [Bond(1, 2, 1)]
        bond_item = _make_rect_item("bond", data1=0)
        handle_item = _make_rect_item("handle")
        note_box_item = _make_rect_item("note_box")
        note_select_item = _make_rect_item("note_select")
        for item in (bond_item, handle_item, note_box_item, note_select_item):
            canvas.add_item(item, selected=True)

        controller = scene_delete_controller_for(canvas)

        self.assertTrue(controller.delete_selected_items())
        self.assertEqual(canvas.delete_bond_calls, [])
        self.assertEqual(canvas.remove_bond_calls, [0])
        # The oxygen keeps its element label, so only the invisible carbon
        # follows the bond out.
        self.assertEqual(canvas.remove_atom_calls, [(1, False)])
        self.assertEqual(canvas.removed_scene_items, [])
        self.assertEqual(canvas.clear_handles_calls, 0)
        self.assertEqual(len(canvas.pushed_commands), 1)
        command = canvas.pushed_commands[0]
        self.assertIsInstance(command, CompositeCommand)
        self.assertEqual(
            command.commands[0], RestoreDeletedStructureSelectionCommand(set(), {0})
        )
        self.assertIsInstance(command.commands[1], DeleteBondCommand)
        self.assertEqual(
            [
                set(child.atom_states)
                for child in command.commands[2:]
                if isinstance(child, DeleteAtomsCommand)
            ],
            [{1}],
        )
        self.assertIn(2, canvas.model.atoms)
        self.assertEqual(sorted(canvas.redraw_connected_bonds_calls), [1, 2])
        self.assertEqual(canvas.suspend_selection_outline_calls, [True, False])
        self.assertEqual(canvas.update_selection_outline_calls, 1)

    def test_delete_selected_items_rolls_back_scene_item_when_history_push_fails(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        note_item = _make_note_item("Mechanism", 12.0, 18.0)
        canvas.add_item(note_item, selected=True)

        def fail_push(_command) -> None:
            raise RuntimeError("history")

        canvas.history_service.push = fail_push
        controller = scene_delete_controller_for(canvas)

        with self.assertRaisesRegex(RuntimeError, "history"):
            controller.delete_selected_items()

        self.assertIs(note_item.scene(), canvas.scene())
        self.assertEqual(canvas.removed_scene_items, [note_item])
        self.assertEqual(canvas.pushed_commands, [])

    def test_delete_selected_items_keeps_atom_bound_marks_in_scene_history(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={
                1: Atom("C", 0.0, 0.0),
                2: Atom("O", 24.0, 0.0),
            },
            bonds=[Bond(1, 2, 2)],
            next_atom_id=3,
        )
        atom_item = _make_rect_item("atom", data1=1)
        bond_item = _make_rect_item("bond", data1=0)
        ring_item = make_ring(canvas=canvas)
        note_item = _make_note_item("Mechanism", 40.0, 10.0)
        linked_mark = _make_rect_item(
            "mark",
            data1={"atom_id": 1},
            state={"kind": "mark", "atom_id": 1, "x": 4.0, "y": -5.0},
        )
        sibling_mark = _make_rect_item(
            "mark",
            data1={"atom_id": 1},
            state={"kind": "mark", "atom_id": 1, "x": -2.0, "y": 7.0},
        )
        free_mark = _make_rect_item(
            "mark",
            data1={"atom_id": None},
            state={"kind": "mark", "atom_id": None, "x": 80.0, "y": 5.0},
        )
        arrow_item = _make_rect_item(
            "arrow",
            canvas=canvas,
            state={"kind": "arrow", "start": (0.0, 0.0), "end": (10.0, 5.0)},
        )
        ts_bracket_item = _make_rect_item(
            "ts_bracket",
            canvas=canvas,
            state={
                "kind": "ts_bracket",
                "bracket_kind": "square_pair",
                "left": 1.0,
                "top": 2.0,
                "right": 3.0,
                "bottom": 4.0,
            },
        )
        orbital_item = _make_rect_item(
            "orbital",
            canvas=canvas,
            state={"kind": "orbital", "center": (12.0, 9.0), "rotation": 15.0},
        )
        other_item = _make_rect_item("other", state={"kind": "other", "value": 1})
        handle_item = _make_rect_item("handle", state={"kind": "handle"})
        note_box_item = _make_rect_item("note_box", state={"kind": "note_box"})
        note_select_item = _make_rect_item("note_select", state={"kind": "note_select"})

        for item in (
            atom_item,
            bond_item,
            ring_item,
            note_item,
            linked_mark,
            free_mark,
            arrow_item,
            ts_bracket_item,
            orbital_item,
            other_item,
            handle_item,
            note_box_item,
            note_select_item,
        ):
            canvas.add_item(item, selected=True)
        canvas.add_item(sibling_mark, selected=False)
        canvas.mark_registry.by_atom[1] = [linked_mark, sibling_mark]

        controller = scene_delete_controller_for(canvas)

        self.assertTrue(controller.delete_selected_items())
        self.assertEqual(len(canvas.pushed_commands), 1)
        command = canvas.pushed_commands[0]
        self.assertIsInstance(command, CompositeCommand)
        self.assertEqual(canvas.clear_handles_calls, 1)
        self.assertEqual(canvas.remove_bond_calls, [0])
        self.assertEqual(sorted(canvas.redraw_connected_bonds_calls), [1, 2])
        # The oxygen endpoint keeps its element label and survives orphaning.
        self.assertEqual(canvas.remove_atom_calls, [(1, False)])

        delete_bond_commands = [
            child for child in command.commands if isinstance(child, DeleteBondCommand)
        ]
        self.assertEqual(len(delete_bond_commands), 1)
        self.assertEqual(delete_bond_commands[0].bond_id, 0)
        self.assertEqual(delete_bond_commands[0].bond_state["order"], 2)

        delete_atom_commands = [
            child for child in command.commands if isinstance(child, DeleteAtomsCommand)
        ]
        self.assertEqual(len(delete_atom_commands), 1)
        atom_delete = delete_atom_commands[0]
        self.assertEqual(set(atom_delete.atom_states), {1})
        self.assertEqual(atom_delete.mark_states, [])
        self.assertFalse(atom_delete.remove_marks)

        delete_scene_item_commands = [
            child
            for child in command.commands
            if isinstance(child, DeleteSceneItemsCommand)
        ]
        self.assertEqual(len(delete_scene_item_commands), 1)
        scene_delete = delete_scene_item_commands[0]
        self.assertEqual(
            [state.get("kind") for state in scene_delete.item_states],
            [
                "ring",
                "note",
                "mark",
                "mark",
                "mark",
                "arrow",
                "ts_bracket",
                "orbital",
                None,
            ],
        )
        self.assertEqual(scene_delete.item_ids.count(linked_mark.data(3)), 1)
        self.assertEqual(scene_delete.item_ids.count(sibling_mark.data(3)), 1)
        self.assertIn(free_mark.data(3), scene_delete.item_ids)
        self.assertNotIn(handle_item.data(3), scene_delete.item_ids)
        self.assertNotIn(note_box_item.data(3), scene_delete.item_ids)
        self.assertNotIn(note_select_item.data(3), scene_delete.item_ids)
        self.assertEqual(canvas.suspend_selection_outline_calls, [True, False])
        self.assertEqual(canvas.update_selection_outline_calls, 1)

    def test_delete_selected_items_keeps_supported_and_ignored_items_separated_from_scene_delete_plan(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        note_item = _make_note_item("Solo", 12.0, 14.0)
        ring_item = make_ring(canvas=canvas)
        handle_item = _make_rect_item("handle")
        note_box_item = _make_rect_item("note_box")
        note_select_item = _make_rect_item("note_select")
        other_item = _make_rect_item("other", state={"kind": "other", "tag": "x"})

        for item in (
            note_item,
            ring_item,
            handle_item,
            note_box_item,
            note_select_item,
            other_item,
        ):
            canvas.add_item(item, selected=True)

        controller = scene_delete_controller_for(canvas)

        self.assertTrue(controller.delete_selected_items())
        self.assertEqual(canvas.clear_handles_calls, 0)
        self.assertEqual(canvas.remove_atom_calls, [])
        self.assertEqual(canvas.remove_bond_calls, [])
        self.assertEqual(len(canvas.pushed_commands), 1)
        self.assertIsInstance(canvas.pushed_commands[0], CompositeCommand)
        scene_delete, clear = canvas.pushed_commands[0].commands
        self.assertIsInstance(scene_delete, DeleteSceneItemsCommand)
        self.assertIsInstance(clear, ClearSelectionOnDeleteUndoCommand)
        self.assertEqual(
            [state.get("kind") for state in scene_delete.item_states],
            ["ring", "note", None],
        )
        self.assertIn(note_item.data(3), scene_delete.item_ids)
        self.assertIn(ring_item.data(3), scene_delete.item_ids)
        self.assertIn(other_item.data(3), scene_delete.item_ids)
        self.assertNotIn(handle_item.data(3), scene_delete.item_ids)
        self.assertNotIn(note_box_item.data(3), scene_delete.item_ids)
        self.assertNotIn(note_select_item.data(3), scene_delete.item_ids)
