import os
import unittest
from itertools import pairwise

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtWidgets import QApplication

from chemvas.ui.annotations.state import arrow_state_dict_for
from chemvas.ui.canvas.canvas_atom_graphics_state import visible_atom_item_for
from chemvas.ui.molecule.structure_mutation_access import add_bond_for
from chemvas.ui.scene.scene_align_logic import align_deltas, distribute_deltas
from chemvas.ui.scene.scene_group_operations import group_selection_for
from tests.canvas_factory import build_canvas_view


class AlignLogicTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rects = [
            QRectF(0.0, 0.0, 10.0, 10.0),
            QRectF(30.0, 20.0, 20.0, 5.0),
            QRectF(5.0, 50.0, 40.0, 30.0),
        ]

    def test_align_modes_line_up_the_requested_edge_or_center(self) -> None:
        expected = {
            "left": [(0.0, 0.0), (-30.0, 0.0), (-5.0, 0.0)],
            "right": [(40.0, 0.0), (0.0, 0.0), (5.0, 0.0)],
            "center": [(20.0, 0.0), (-15.0, 0.0), (0.0, 0.0)],
            "top": [(0.0, 0.0), (0.0, -20.0), (0.0, -50.0)],
            "bottom": [(0.0, 70.0), (0.0, 55.0), (0.0, 0.0)],
            "middle": [(0.0, 35.0), (0.0, 17.5), (0.0, -25.0)],
        }
        for mode, deltas in expected.items():
            with self.subTest(mode=mode):
                self.assertEqual(align_deltas(self.rects, mode), deltas)

    def test_align_needs_two_rects_and_rejects_unknown_modes(self) -> None:
        self.assertEqual(align_deltas(self.rects[:1], "left"), [(0.0, 0.0)])
        with self.assertRaises(ValueError):
            align_deltas(self.rects, "diagonal")

    def test_distribute_equalizes_gaps_and_keeps_the_outer_rects(self) -> None:
        rects = [
            QRectF(0.0, 0.0, 10.0, 10.0),
            QRectF(12.0, 0.0, 10.0, 10.0),
            QRectF(90.0, 0.0, 10.0, 10.0),
        ]
        deltas = distribute_deltas(rects, "horizontal")
        # Free space 100 - 30 = 70, two gaps of 35: the middle box moves to x=45.
        self.assertEqual(deltas, [(0.0, 0.0), (33.0, 0.0), (0.0, 0.0)])

        vertical = [QRectF(0.0, y, 10.0, 10.0) for y in (0.0, 5.0, 100.0)]
        self.assertEqual(
            distribute_deltas(vertical, "vertical"),
            [(0.0, 0.0), (0.0, 45.0), (0.0, 0.0)],
        )

    def test_distribute_orders_by_center_and_needs_three_rects(self) -> None:
        rects = [
            QRectF(90.0, 0.0, 10.0, 10.0),
            QRectF(0.0, 0.0, 10.0, 10.0),
            QRectF(12.0, 0.0, 10.0, 10.0),
        ]
        self.assertEqual(
            distribute_deltas(rects, "horizontal"),
            [(0.0, 0.0), (0.0, 0.0), (33.0, 0.0)],
        )
        self.assertEqual(distribute_deltas(rects[:2], "horizontal"), [(0.0, 0.0)] * 2)
        with self.assertRaises(ValueError):
            distribute_deltas(rects, "diagonal")


class AlignGuiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        self.canvas = build_canvas_view()

    def tearDown(self) -> None:
        self.canvas.deleteLater()
        self.app.processEvents()

    def _select(self, *items) -> None:
        self.canvas.scene().clearSelection()
        for item in items:
            item.setSelected(True)
        self.app.processEvents()

    def test_align_moves_structures_and_items_as_units_with_one_undo(self) -> None:
        canvas = self.canvas
        atom_a = canvas.services.canvas_atom_mutation_service.add_atom("C", 100.0, 40.0)
        atom_b = canvas.services.canvas_atom_mutation_service.add_atom("O", 120.0, 40.0)
        add_bond_for(canvas, atom_a, atom_b)
        arrow = canvas.services.scene_decoration_service.add_arrow(
            QPointF(0.0, 0.0), QPointF(40.0, 0.0), "arrow"
        )
        line = canvas.services.scene_decoration_service.add_arrow(
            QPointF(30.0, 90.0), QPointF(70.0, 90.0), "line"
        )
        self._select(
            visible_atom_item_for(canvas, atom_a),
            visible_atom_item_for(canvas, atom_b),
            arrow,
            line,
        )
        controller = canvas.services.scene_transform_controller
        history = canvas.runtime_state.history_service
        before_gap = (
            canvas.model.atom_for_id(atom_b).x - canvas.model.atom_for_id(atom_a).x
        )

        self.assertTrue(controller.align_selected_items("left"))

        # The structure kept its shape and every object now starts at the
        # arrow's left edge; the arrow itself did not move.
        self.assertAlmostEqual(
            canvas.model.atom_for_id(atom_b).x - canvas.model.atom_for_id(atom_a).x,
            before_gap,
        )
        self.assertEqual(arrow_state_dict_for(canvas, arrow)["start"], (0.0, 0.0))
        self.assertAlmostEqual(
            arrow_state_dict_for(canvas, line)["start"][0], 0.0, places=6
        )
        self.assertLess(canvas.model.atom_for_id(atom_a).x, 100.0)
        self.assertEqual(arrow_state_dict_for(canvas, line)["start"][1], 90.0)
        # Structures align by their ink, on the same ruler as the items.
        self.assertAlmostEqual(
            visible_atom_item_for(canvas, atom_a).sceneBoundingRect().left(),
            arrow.sceneBoundingRect().left(),
            places=6,
        )

        history.undo()
        self.assertEqual(canvas.model.atom_for_id(atom_a).x, 100.0)
        self.assertEqual(arrow_state_dict_for(canvas, line)["start"], (30.0, 90.0))
        history.redo()
        self.assertAlmostEqual(
            arrow_state_dict_for(canvas, line)["start"][0], 0.0, places=6
        )

    def test_partially_selected_molecule_moves_whole(self) -> None:
        canvas = self.canvas
        chain = [
            canvas.services.canvas_atom_mutation_service.add_atom("C", x, 0.0)
            for x in (100.0, 120.0, 140.0)
        ]
        add_bond_for(canvas, chain[0], chain[1])
        add_bond_for(canvas, chain[1], chain[2])
        arrow = canvas.services.scene_decoration_service.add_arrow(
            QPointF(0.0, 60.0), QPointF(40.0, 60.0), "arrow"
        )
        # Only the two outer atoms are selected; the middle one must follow.
        self._select(
            visible_atom_item_for(canvas, chain[0]),
            visible_atom_item_for(canvas, chain[2]),
            arrow,
        )
        controller = canvas.services.scene_transform_controller

        self.assertTrue(controller.align_selected_items("left"))

        xs = [canvas.model.atom_for_id(atom_id).x for atom_id in chain]
        self.assertAlmostEqual(xs[1] - xs[0], 20.0)
        self.assertAlmostEqual(xs[2] - xs[1], 20.0)
        self.assertLess(xs[0], 100.0)

    def test_group_moves_as_one_object(self) -> None:
        canvas = self.canvas
        arrow = canvas.services.scene_decoration_service.add_arrow(
            QPointF(0.0, 0.0), QPointF(40.0, 0.0), "arrow"
        )
        note_line = canvas.services.scene_decoration_service.add_arrow(
            QPointF(60.0, 30.0), QPointF(100.0, 30.0), "line"
        )
        far = canvas.services.scene_decoration_service.add_arrow(
            QPointF(200.0, 100.0), QPointF(240.0, 100.0), "arrow"
        )
        self._select(arrow, note_line)
        self.assertTrue(group_selection_for(canvas))
        self._select(arrow, note_line, far)
        controller = canvas.services.scene_transform_controller

        self.assertTrue(controller.align_selected_items("right"))

        # The pair kept its internal offset and moved together toward "far".
        self.assertAlmostEqual(
            arrow_state_dict_for(canvas, note_line)["start"][0]
            - arrow_state_dict_for(canvas, arrow)["start"][0],
            60.0,
        )
        self.assertAlmostEqual(
            arrow_state_dict_for(canvas, note_line)["end"][0], 240.0, places=6
        )
        self.assertEqual(arrow_state_dict_for(canvas, far)["start"], (200.0, 100.0))

    def test_align_and_distribute_use_rotated_orbital_outlines(self) -> None:
        canvas = self.canvas
        canvas.services.tool_mode_controller.set_orbital_type("s")
        add = canvas.services.scene_decoration_service.add_orbital
        left = add(QPointF(-80, -24))
        middle = add(QPointF(-32, 12))
        right = add(QPointF(70, 31))
        controller = canvas.services.scene_transform_controller
        self._select(right)
        controller.rotate_selected_items(45)
        before = [item.orbital_state() for item in (left, middle, right)]
        self._select(left, middle, right)
        self.assertTrue(controller.align_selected_items("top"))
        self.assertTrue(controller.distribute_selected_items("horizontal"))

        def check_layout():
            rects = [i.export_scene_bounding_rect() for i in (left, middle, right)]
            a, b, c = rects
            self.assertAlmostEqual(a.top(), c.top(), places=6)
            self.assertAlmostEqual(b.left() - a.right(), c.left() - b.right(), places=6)

        check_layout()
        self.assertFalse(controller.align_selected_items("top"))
        self.assertFalse(controller.distribute_selected_items("horizontal"))
        history = canvas.runtime_state.history_service
        history.undo()
        history.undo()
        self.assertEqual([i.orbital_state() for i in (left, middle, right)], before)
        history.redo()
        history.redo()
        check_layout()

    def test_align_group_uses_rotated_orbital_outline(self) -> None:
        canvas = self.canvas
        canvas.services.tool_mode_controller.set_orbital_type("s")
        add = canvas.services.scene_decoration_service.add_orbital
        left = add(QPointF(-80, -24))
        top = add(QPointF(70, 31))
        bottom = add(QPointF(70, 61))
        controller = canvas.services.scene_transform_controller
        self._select(top)
        controller.rotate_selected_items(45)
        self._select(top, bottom)
        self.assertTrue(group_selection_for(canvas))
        self._select(left, top, bottom)
        self.assertTrue(controller.align_selected_items("top"))
        self.assertAlmostEqual(
            left.export_scene_bounding_rect().top(),
            top.export_scene_bounding_rect().top(),
            places=6,
        )
        self.assertAlmostEqual(
            bottom.orbital_state()["center"][1] - top.orbital_state()["center"][1], 30
        )

    def test_note_frame_aligns_and_distributes_by_its_visible_edges(self) -> None:
        canvas = self.canvas
        note = canvas.services.scene_item_controller.create_scene_item_from_state(
            {"kind": "note", "text": "EtOH", "x": -102, "y": -33}
        )
        canvas.services.style_controller.set_note_appearance(
            {
                "note_border_enabled": True,
                "note_padding": 11.5,
                "note_border_width": 1.0,
            }
        )
        frame = note.data(20)
        add = canvas.services.scene_decoration_service.add_arrow
        middle = add(QPointF(-18, 20), QPointF(2, 20), "line")
        right = add(QPointF(80, 3), QPointF(110, 3), "line")
        self._select(note, middle, right)
        controller = canvas.services.scene_transform_controller
        self.assertTrue(controller.align_selected_items("top"))
        self.assertTrue(controller.distribute_selected_items("horizontal"))
        a, b, c = [item.sceneBoundingRect() for item in (frame, middle, right)]
        self.assertAlmostEqual(a.top(), b.top())
        self.assertAlmostEqual(a.top(), c.top())
        self.assertAlmostEqual(b.left() - a.right(), c.left() - b.right())
        self.assertFalse(controller.align_selected_items("top"))
        self.assertFalse(controller.distribute_selected_items("horizontal"))

    def test_note_fill_counts_for_group_alignment_only_while_visible(self) -> None:
        canvas = self.canvas
        note = canvas.services.scene_item_controller.create_scene_item_from_state(
            {"kind": "note", "text": "EtOH", "x": -102, "y": -33}
        )
        line = canvas.services.scene_decoration_service.add_arrow(
            QPointF(-80, 20), QPointF(20, 20), "line"
        )
        self._select(note, line)
        self.assertTrue(group_selection_for(canvas))
        controller = canvas.services.scene_transform_controller
        for enabled, alpha in [(True, 0.5), (True, 0.0), (False, 0.5)]:
            with self.subTest(enabled=enabled, alpha=alpha):
                canvas.services.style_controller.set_note_appearance(
                    {
                        "note_box_enabled": enabled,
                        "note_box_alpha": alpha,
                        "note_padding": 12.0,
                    }
                )
                self._select(note, line)
                (group,) = controller.alignment_objects()
                expected = note.data(20) if enabled and alpha else note
                self.assertAlmostEqual(
                    group.rect.top(), expected.sceneBoundingRect().top()
                )

    def test_distribute_spreads_three_arrows_evenly_and_ignores_pairs(self) -> None:
        canvas = self.canvas
        arrows = [
            canvas.services.scene_decoration_service.add_arrow(
                QPointF(x, 0.0), QPointF(x + 20.0, 0.0), "arrow"
            )
            for x in (0.0, 25.0, 200.0)
        ]
        controller = canvas.services.scene_transform_controller

        self._select(arrows[0], arrows[1])
        self.assertFalse(controller.distribute_selected_items("horizontal"))

        self._select(*arrows)
        self.assertTrue(controller.distribute_selected_items("horizontal"))
        starts = sorted(
            arrow_state_dict_for(canvas, item)["start"][0]
            for item in canvas.runtime_state.arrow_items()
        )
        gaps = [b - a for a, b in pairwise(starts)]
        self.assertAlmostEqual(gaps[0], gaps[1], places=6)
        self.assertEqual(starts[0], 0.0)
        self.assertEqual(starts[-1], 200.0)

    def test_align_and_distribute_include_attached_reaction_conditions(self) -> None:
        canvas = self.canvas
        service = canvas.services.scene_decoration_service
        left, middle, right = arrows = [
            service.add_arrow(QPointF(x, 0), QPointF(x + 50, 0), "arrow")
            for x in (-240, 60, 200)
        ]
        service.set_arrow_labels(left, {"above": "K_{2}CO_{3}, 1 equiv in DMSO"})
        service.set_arrow_labels(middle, {"above": "MeOH\nreflux"})
        note = canvas.services.note_controller.create_text_note(QPointF(-235, 15), "1a")
        self._select(left, note)
        self.assertTrue(group_selection_for(canvas))
        self._select(*arrows, note)
        controller = canvas.services.scene_transform_controller
        snapshot = canvas.services.canvas_document_session_service.snapshot_state
        before = snapshot()
        self.assertTrue(controller.align_selected_items("top"))
        self.assertTrue(controller.distribute_selected_items("horizontal"))

        def bounds(arrow):
            (label,) = arrow.childItems()
            return arrow.sceneBoundingRect().united(label.export_scene_bounding_rect())

        a, b, c = (
            bounds(left).united(note.sceneBoundingRect()),
            bounds(middle),
            right.sceneBoundingRect(),
        )
        self.assertAlmostEqual(a.top(), b.top())
        self.assertAlmostEqual(a.top(), c.top())
        self.assertAlmostEqual(b.left() - a.right(), c.left() - b.right())
        self.assertFalse(controller.align_selected_items("top"))
        self.assertFalse(controller.distribute_selected_items("horizontal"))
        after = snapshot()
        history = canvas.services.history_service
        history.undo()
        history.undo()
        self.assertEqual(snapshot(), before)
        history.redo()
        history.redo()
        self.assertEqual(snapshot(), after)
