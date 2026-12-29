import math
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from tests.runtime_services import canvas_runtime_services
from tests.runtime_state import canvas_runtime_state
from tests.scene_render_context import attach_scene_render_context

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QFont, QPainterPath, QRawFont
from PyQt6.QtWidgets import QApplication, QGraphicsItem, QGraphicsScene

from chemvas.adapters.qt.renderer import Renderer
from chemvas.core.history import CompositeCommand
from chemvas.core.model_commands import (
    DeleteAtomsCommand,
    DeleteBondCommand,
    UpdateBondCommand,
)
from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.features.hover import HoverState
from chemvas.ui.canvas.canvas_atom_graphics_state import (
    CanvasAtomGraphicsState,
    set_atom_dots_for,
    set_atom_items_for,
)
from chemvas.ui.canvas.canvas_bond_graphics_state import (
    CanvasBondGraphicsState,
    set_bond_items_for,
)
from chemvas.ui.canvas.canvas_group_state import CanvasGroupState
from chemvas.ui.canvas.canvas_history_state import CanvasHistoryState
from chemvas.ui.canvas.canvas_view import CanvasView
from chemvas.ui.canvas.graphics_items import AtomLabelItem
from chemvas.ui.history.history_commands import ChangeAtomLabelCommand
from chemvas.ui.molecule.atom_coords_access import (
    CanvasAtomCoords3DState,
    set_atom_coords_3d_for,
)
from chemvas.ui.molecule.atom_label_service import AtomLabelService
from chemvas.ui.selection.selection_controller import SelectionController
from chemvas.ui.transactions.document import document_transaction


def _painted_atom_y(item: AtomLabelItem, normal_text: str) -> float:
    """Measure a normal glyph's painted baseline independently of placement."""
    outline = QPainterPath()
    outline.addText(QPointF(), item.font(), normal_text)
    baseline = (
        item.mapToScene(item.glyph_path()).boundingRect().top()
        - outline.boundingRect().top()
    )
    raw = QRawFont.fromFont(item.font())
    return baseline - (raw.pixelSize() - raw.descent()) / 2


class _FakeScene(QGraphicsScene):
    def __init__(self) -> None:
        super().__init__()
        self.added_items = []
        self.removed_items = []

    def addItem(self, item) -> None:
        if isinstance(item, QGraphicsItem):
            super().addItem(item)
        self.added_items.append(item)

    def removeItem(self, item) -> None:
        if isinstance(item, QGraphicsItem):
            super().removeItem(item)
        self.removed_items.append(item)


class _FakeGraphicsItem:
    def __init__(self, selected: bool = False) -> None:
        self._selected = selected

    def isSelected(self) -> bool:
        return self._selected

    def setSelected(self, selected: bool) -> None:
        self._selected = bool(selected)


class _FakeCanvas:
    def __init__(self) -> None:
        self.model = MoleculeModel()
        self.renderer = SimpleNamespace(
            style=SimpleNamespace(
                bond_length_px=20.0,
                atom_color="#223344",
                atom_label_offset_px=2.0,
                bond_line_width=1.0,
            ),
            atom_font=Mock(return_value=QFont()),
        )
        self.history_state = CanvasHistoryState()
        self.pushed_commands = []
        self.history_service = SimpleNamespace(
            state=self.history_state,
            push=self.push_command,
            operations=SimpleNamespace(),
        )
        self.runtime_state = canvas_runtime_state(
            atom_coords_3d_state=CanvasAtomCoords3DState(),
            atom_graphics_state=CanvasAtomGraphicsState(),
            bond_graphics_state=CanvasBondGraphicsState(),
            history_service=self.history_service,
            hover_preview_state=HoverState(),
            group_state=CanvasGroupState(),
        )
        set_atom_items_for(self, {})
        set_atom_dots_for(self, {})
        set_bond_items_for(self, {})

        self.scene_obj = _FakeScene()
        self.redraw_calls = []
        self.rebuild_bond_adjacency_calls = 0
        self.hover_refresh = Mock()
        self.services = canvas_runtime_services(
            history_service=self.history_service,
            graph_service=SimpleNamespace(
                rebuild_bond_adjacency=self.rebuild_bond_adjacency
            ),
            move_controller=SimpleNamespace(
                redraw_connected_bonds=self.redraw_connected_bonds
            ),
        )

    def scene(self) -> _FakeScene:
        return self.scene_obj

    @property
    def atom_items(self):
        return self.runtime_state.atom_graphics_state.atom_items

    @atom_items.setter
    def atom_items(self, value) -> None:
        set_atom_items_for(self, value)

    @property
    def atom_dots(self):
        return self.runtime_state.atom_graphics_state.atom_dots

    @atom_dots.setter
    def atom_dots(self, value) -> None:
        set_atom_dots_for(self, value)

    @property
    def bond_items(self):
        return self.runtime_state.bond_graphics_state.bond_items

    @bond_items.setter
    def bond_items(self, value) -> None:
        set_bond_items_for(self, value)

    def _atom_state_dict(self, atom_id: int) -> dict:
        return {"atom_id": atom_id}

    def _bond_state_dict(self, bond: Bond) -> dict:
        return {
            "a": bond.a,
            "b": bond.b,
            "order": bond.order,
            "style": bond.style,
            "color": bond.color,
        }

    def rebuild_bond_adjacency(self) -> None:
        self.rebuild_bond_adjacency_calls += 1

    def redraw_connected_bonds(
        self, atom_id: int, skip_bond_id: int | None = None
    ) -> None:
        self.redraw_calls.append(atom_id)

    def _uses_compact_label_hit_shape(self, text: str) -> bool:
        return len(text.strip()) <= 2

    def _make_selectable(self, item) -> None:
        if not hasattr(item, "setFlag"):
            return
        try:
            item.setFlag(item.GraphicsItemFlag.ItemIsSelectable, True)
        except AttributeError:
            return

    def push_command(self, command) -> None:
        self.pushed_commands.append(command)


def _atom_label_service(canvas: _FakeCanvas) -> AtomLabelService:
    attach_scene_render_context(canvas)
    selection = SelectionController(
        canvas, graph_service=canvas.services.graph_service, hit_testing_service=None
    )
    canvas.services.selection.set_items_selected = selection.set_items_selected
    return AtomLabelService.for_canvas(
        canvas,
        move_controller=canvas.services.move_controller,
        graph_service=canvas.services.graph_service,
        history_service=canvas.services.history_service,
        hover_refresh=canvas.hover_refresh,
    )


class AtomLabelServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_merge_overlapping_atoms_is_noop_without_nearby_atoms(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={
                1: Atom("C", 0.0, 0.0),
                2: Atom("O", 10.0, 0.0),
            }
        )
        service = _atom_label_service(canvas)

        merge_ids, merge_info = service.merge_overlapping_atoms(1)

        self.assertEqual(merge_ids, [])
        self.assertEqual(merge_info, {})
        self.assertEqual(canvas.rebuild_bond_adjacency_calls, 0)
        self.assertEqual(canvas.scene_obj.removed_items, [])

    def test_merge_overlapping_atoms_returns_early_for_missing_atom(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(atoms={1: Atom("C", 0.0, 0.0)})
        service = _atom_label_service(canvas)

        merge_ids, merge_info = service.merge_overlapping_atoms(99)

        self.assertEqual(merge_ids, [])
        self.assertEqual(merge_info, {})
        self.assertEqual(canvas.rebuild_bond_adjacency_calls, 0)
        self.assertEqual(canvas.scene_obj.removed_items, [])

    def test_prompt_atom_label_applies_dialog_result(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={
                1: Atom("C", 0.0, 0.0, explicit_label=False),
                2: Atom("O", 1.0, 0.0, explicit_label=True),
                3: Atom("c", 2.0, 0.0, explicit_label=False),
            }
        )
        service = _atom_label_service(canvas)
        service.add_or_update_atom_label = Mock()

        with patch(
            "chemvas.ui.dialogs.atom_label_prompt.prompt_atom_symbol",
            side_effect=[
                " N ",
                "   ",
                None,
                None,
            ],
        ) as get_text:
            service.prompt_atom_label(2)
            service.prompt_atom_label(1)
            service.prompt_atom_label(99)
            service.prompt_atom_label(2)
            service.prompt_atom_label(3)

        service.add_or_update_atom_label.assert_has_calls(
            [
                call(2, "N", record=True, show_carbon=True),
                call(1, "C", record=True, show_carbon=False),
            ]
        )
        self.assertEqual(get_text.call_args_list[-1].args[1], "")

    def test_merge_overlapping_atoms_deletes_self_loops_and_weaker_duplicates(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={
                1: Atom("C", 0.0, 0.0),
                2: Atom("O", 0.4, 0.3),
                3: Atom("N", 6.0, 0.0),
            },
            bonds=[
                Bond(1, 2, 1),
                Bond(1, 3, 1),
                Bond(2, 3, 2),
            ],
        )
        merged_label = _FakeGraphicsItem()
        merged_dot = _FakeGraphicsItem()
        deleted_self_loop_item = _FakeGraphicsItem()
        deleted_duplicate_item = _FakeGraphicsItem()
        canvas.atom_items[2] = merged_label
        canvas.atom_dots[2] = merged_dot
        set_atom_coords_3d_for(canvas, {2: (0.4, 0.3, 4.0)})
        set_bond_items_for(
            canvas,
            {
                0: [deleted_self_loop_item],
                1: [deleted_duplicate_item],
                2: [_FakeGraphicsItem()],
            },
        )
        service = _atom_label_service(canvas)

        merge_ids, merge_info = service.merge_overlapping_atoms(1)

        self.assertEqual(merge_ids, [2])
        self.assertEqual(
            merge_info["atom_states"],
            {
                2: {
                    "element": "O",
                    "x": 0.4,
                    "y": 0.3,
                    "color": "#000000",
                    "explicit_label": False,
                }
            },
        )
        self.assertEqual(merge_info["atom_coords_3d"], {2: (0.4, 0.3, 4.0)})
        self.assertEqual(set(merge_info["bond_before_states"]), {0, 1, 2})
        self.assertCountEqual(merge_info["deleted_bond_ids"], [0, 1])
        self.assertNotIn(2, canvas.model.atoms)
        self.assertIsNone(canvas.model.bonds[0])
        self.assertIsNone(canvas.model.bonds[1])
        self.assertEqual(canvas.model.bonds[2], Bond(1, 3, 2))
        self.assertEqual(canvas.rebuild_bond_adjacency_calls, 1)
        self.assertCountEqual(
            canvas.scene_obj.removed_items,
            [merged_label, merged_dot, deleted_self_loop_item, deleted_duplicate_item],
        )

    def test_multiple_merged_atoms_preserve_loop_then_duplicate_history_order(self):
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={i: Atom("C", float(i), 0.0) for i in range(4)},
            bonds=[Bond(0, 3), None, Bond(2, 1), Bond(1, 3, 2), Bond(0, 2), Bond(3, 2)],
        )
        merged, info = _atom_label_service(canvas).merge_overlapping_atoms(0, [2, 1])
        self.assertEqual(merged, [2, 1])
        self.assertEqual(info["deleted_bond_ids"], [2, 4, 0, 5])
        self.assertEqual(
            canvas.model.bonds, [None, None, None, Bond(0, 3, 2), None, None]
        )

    def test_merge_overlapping_atoms_cleans_3d_coords_and_history_round_trip_matches(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={
                1: Atom("C", 0.0, 0.0),
                2: Atom("O", 0.2, 0.2),
            }
        )
        set_atom_coords_3d_for(canvas, {2: (0.2, 0.2, 4.0)})

        merge_ids, merge_info = _atom_label_service(canvas).merge_overlapping_atoms(1)

        self.assertEqual(merge_ids, [2])
        self.assertEqual(merge_info["atom_coords_3d"], {2: (0.2, 0.2, 4.0)})
        after_merge_coords = dict(
            canvas.runtime_state.atom_coords_3d_state.atom_coords_3d
        )
        self.assertNotIn(2, after_merge_coords)

        command = DeleteAtomsCommand(
            atom_states=merge_info["atom_states"],
            before_next_atom_id=canvas.model.next_atom_id,
            after_next_atom_id=canvas.model.next_atom_id,
            remove_marks=False,
            atom_coords_3d=merge_info["atom_coords_3d"],
        )

        def restore_atom(atom_id, state) -> None:
            canvas.model.atoms[atom_id] = Atom(
                state["element"],
                state["x"],
                state["y"],
                color=state["color"],
                explicit_label=state["explicit_label"],
            )

        def restore_coords(_positions, *, coords_3d=None, **_kwargs) -> None:
            canvas.runtime_state.atom_coords_3d_state.atom_coords_3d.update(
                coords_3d or {}
            )

        def remove_atom(atom_id, *, remove_marks=True) -> None:
            del remove_marks
            canvas.model.atoms.pop(atom_id, None)
            canvas.runtime_state.atom_coords_3d_state.atom_coords_3d.pop(atom_id, None)

        history_port = SimpleNamespace(
            restore_atom_from_state_for_history=restore_atom,
            set_next_atom_id_for_history=lambda value: setattr(
                canvas.model, "next_atom_id", value
            ),
            set_atom_positions_for_history=restore_coords,
            remove_atom_for_history=remove_atom,
        )
        command.undo(history_port)
        self.assertEqual(
            canvas.runtime_state.atom_coords_3d_state.atom_coords_3d[2], (0.2, 0.2, 4.0)
        )
        command.redo(history_port)

        self.assertEqual(
            canvas.runtime_state.atom_coords_3d_state.atom_coords_3d, after_merge_coords
        )

    def test_merge_overlapping_atoms_keeps_special_style_on_same_order_duplicate(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={
                1: Atom("C", 0.0, 0.0),
                2: Atom("C", 0.3, 0.2),
                3: Atom("O", 5.0, 0.0),
            },
            bonds=[
                Bond(1, 3, 1, style="single"),
                Bond(2, 3, 1, style="wedge"),
            ],
        )
        removed_standard_bond_item = _FakeGraphicsItem()
        kept_special_bond_item = _FakeGraphicsItem()
        set_bond_items_for(
            canvas,
            {
                0: [removed_standard_bond_item],
                1: [kept_special_bond_item],
            },
        )
        service = _atom_label_service(canvas)

        merge_ids, merge_info = service.merge_overlapping_atoms(1)

        self.assertEqual(merge_ids, [2])
        self.assertEqual(canvas.model.bonds[0], None)
        self.assertEqual(canvas.model.bonds[1], Bond(1, 3, 1, style="wedge"))
        self.assertEqual(merge_info["deleted_bond_ids"], [0])
        self.assertEqual(merge_info["bond_before_states"][0]["style"], "single")
        self.assertEqual(merge_info["bond_before_states"][1]["style"], "wedge")
        self.assertIn(removed_standard_bond_item, canvas.scene_obj.removed_items)
        self.assertNotIn(kept_special_bond_item, canvas.scene_obj.removed_items)

    def test_merge_overlapping_atoms_skips_none_bonds_and_discards_later_weaker_duplicate(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={
                1: Atom("C", 0.0, 0.0),
                2: Atom("C", 0.2, 0.3),
                3: Atom("O", 5.0, 0.0),
            },
            bonds=[
                None,
                Bond(1, 3, 1, style="wedge"),
                Bond(2, 3, 1, style="single"),
            ],
        )
        kept_special_bond_item = _FakeGraphicsItem()
        removed_weaker_bond_item = _FakeGraphicsItem()
        set_bond_items_for(
            canvas,
            {
                1: [kept_special_bond_item],
                2: [removed_weaker_bond_item],
            },
        )
        service = _atom_label_service(canvas)

        merge_ids, merge_info = service.merge_overlapping_atoms(1)

        self.assertEqual(merge_ids, [2])
        self.assertIsNone(canvas.model.bonds[0])
        self.assertEqual(canvas.model.bonds[1], Bond(1, 3, 1, style="wedge"))
        self.assertIsNone(canvas.model.bonds[2])
        self.assertEqual(merge_info["deleted_bond_ids"], [2])
        self.assertEqual(merge_info["bond_before_states"][2]["style"], "single")
        self.assertIn(removed_weaker_bond_item, canvas.scene_obj.removed_items)
        self.assertNotIn(kept_special_bond_item, canvas.scene_obj.removed_items)

    def test_atom_item_for_id_prefers_label_then_dot(self) -> None:
        canvas = _FakeCanvas()
        label_item = AtomLabelItem(hit_padding=0.5, hit_radius=None)
        dot_item = _FakeGraphicsItem()
        canvas.atom_items[1] = label_item
        canvas.atom_dots[1] = dot_item
        service = _atom_label_service(canvas)

        self.assertIs(service.atom_item_for_id(1), label_item)
        canvas.atom_items.pop(1)
        self.assertIs(service.atom_item_for_id(1), dot_item)
        self.assertIsNone(service.atom_item_for_id(99))

    def test_carbon_dot_helpers_position_label_and_restore_item_interaction(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(atoms={1: Atom("C", 4.0, 6.0)})
        service = _atom_label_service(canvas)

        service.ensure_carbon_dot(1)
        dot_item = canvas.atom_dots[1]
        self.assertEqual(dot_item.data(0), "atom")
        self.assertEqual(dot_item.data(1), 1)
        self.assertIn(dot_item, canvas.scene_obj.added_items)

        label_item = AtomLabelItem(hit_padding=0.5, hit_radius=None)
        label_item.setPlainText("NH")
        service.position_label(label_item, 10.0, 12.0)
        self.assertAlmostEqual(
            label_item.pos().x()
            + label_item.boundingRect().center().x()
            - canvas.renderer.style.atom_label_offset_px,
            10.0,
        )
        self.assertAlmostEqual(
            _painted_atom_y(label_item, "NH")
            + canvas.renderer.style.atom_label_offset_px,
            12.0,
        )

        replacement_item = _FakeGraphicsItem()
        canvas.atom_items[1] = replacement_item
        service.restore_atom_item_interaction(
            1, _FakeGraphicsItem(selected=True), was_selected=True, refresh_hover=True
        )
        self.assertTrue(replacement_item.isSelected())
        canvas.hover_refresh.assert_called_once_with()

        service.remove_carbon_dot(1)
        self.assertNotIn(1, canvas.atom_dots)
        self.assertIn(dot_item, canvas.scene_obj.removed_items)

    def test_ensure_carbon_dot_is_noop_for_existing_dot_and_missing_atom(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(atoms={1: Atom("C", 4.0, 6.0)})
        existing_dot = _FakeGraphicsItem()
        canvas.atom_dots[1] = existing_dot
        service = _atom_label_service(canvas)

        service.ensure_carbon_dot(1)
        service.ensure_carbon_dot(2)

        self.assertIs(canvas.atom_dots[1], existing_dot)
        self.assertEqual(canvas.scene_obj.added_items, [])

    def _label_hydride_with_neighbor(self, neighbor_x: float) -> str:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={1: Atom("C", neighbor_x, 0.0), 2: Atom("N", 0.0, 0.0)},
            bonds=[Bond(1, 2, 1, style="single")],
        )
        service = _atom_label_service(canvas)
        service.add_or_update_atom_label(2, "NH", record=False)
        return canvas.atom_items[2].toPlainText()

    def test_nh_label_keeps_hydrogen_away_from_a_left_bond(self) -> None:
        # Neighbour to the left -> N stays on the left by the bond, H trails right.
        self.assertEqual(self._label_hydride_with_neighbor(-20.0), "NH")

    def test_nh_label_flips_hydrogen_away_from_a_right_bond(self) -> None:
        # Neighbour to the right -> N moves right by the bond, H leads on the left.
        self.assertEqual(self._label_hydride_with_neighbor(20.0), "HN")

    def test_subscript_hydride_still_anchors_on_the_element(self) -> None:
        # "NH2" renders as a merged "NH" run plus a "2" subscript; the anchor must
        # still resolve to the N glyph (not the whole label) so trimming stays
        # shallow. Regression: the element used to go unmatched and fall back.
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={1: Atom("C", -20.0, 0.0), 2: Atom("N", 0.0, 0.0)},
            bonds=[Bond(1, 2, 1, style="single")],
        )
        service = _atom_label_service(canvas)
        service.add_or_update_atom_label(2, "NH2", record=False)
        item = canvas.atom_items[2]
        self.assertEqual(item.toPlainText(), "NH2")
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        self.assertLess(anchor.width(), item.sceneBoundingRect().width())

    def test_nh_between_two_horizontal_bonds_stacks_hydrogen_below(self) -> None:
        # C-NH-C: both horizontal sides carry a bond, so the open direction is
        # vertical. The bond sum cancels and the perpendicular fallback points
        # down, so the H stacks on its own line under the N (ChemDraw-style)
        # instead of falling back to a centred full-clearance label.
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={
                1: Atom("C", -20.0, 0.0),
                2: Atom("N", 0.0, 0.0),
                3: Atom("C", 20.0, 0.0),
            },
            bonds=[Bond(1, 2, 1, style="single"), Bond(2, 3, 1, style="single")],
        )
        service = _atom_label_service(canvas)
        service.add_or_update_atom_label(2, "NH", record=False)
        item = canvas.atom_items[2]
        self.assertEqual(item.toPlainText(), "NH")
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        # The anchored N glyph sits on the top line, hydrogens underneath.
        self.assertLess(anchor.center().y(), item.sceneBoundingRect().center().y())

    def test_nh_at_a_rising_two_bond_vertex_stacks_hydrogen_below(self) -> None:
        # A dimethylamine vertex: both bonds rise from the N, so the open side
        # (negative bond-vector sum) points straight down. ChemDraw stacks the H
        # directly under the N there; the H must not trail off horizontally.
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={
                1: Atom("C", -17.320508, -10.0),
                2: Atom("N", 0.0, 0.0),
                3: Atom("C", 17.320508, -10.0),
            },
            bonds=[Bond(1, 2, 1, style="single"), Bond(2, 3, 1, style="single")],
        )
        service = _atom_label_service(canvas)
        service.add_or_update_atom_label(2, "NH", record=False)
        item = canvas.atom_items[2]
        self.assertEqual(item.toPlainText(), "NH")
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        self.assertLess(anchor.center().y(), item.sceneBoundingRect().center().y())

    def test_nh_with_hexagon_ring_bonds_stacks_hydrogen_above(self) -> None:
        # A regular top-of-hexagon N-H has ring bonds near (+-0.866, 0.5), so
        # the open side points straight up: the H stacks on its own line above
        # the N, and the anchor stays on the element glyph for bond trimming.
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={
                1: Atom("C", -17.320508, 10.0),
                2: Atom("N", 0.0, 0.0),
                3: Atom("C", 17.320508, 10.0),
            },
            bonds=[Bond(1, 2, 1, style="single"), Bond(2, 3, 1, style="single")],
        )
        service = _atom_label_service(canvas)
        service.add_or_update_atom_label(2, "NH", record=False)
        item = canvas.atom_items[2]
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        # The anchored N glyph sits on the bottom line, hydrogens on top.
        self.assertGreater(anchor.center().y(), item.sceneBoundingRect().center().y())

    def test_explicit_oh_with_a_vertical_bond_stays_literal_and_horizontal(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={
                1: Atom("C", 0.0, -20.0),
                2: Atom("OH", 0.0, 0.0, explicit_label=True),
            },
            bonds=[Bond(1, 2, 1, style="single")],
        )
        service = _atom_label_service(canvas)

        service.add_or_update_atom_label(2, "OH", record=False)

        item = canvas.atom_items[2]
        self.assertEqual(item.toPlainText(), "OH")
        self.assertIsNone(item.anchor_scene_rect())
        self.assertTrue(canvas.model.atoms[2].explicit_label)

    def test_hiding_an_explicit_carbon_label_clears_the_explicit_flag(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={1: Atom("C", 0.0, 0.0), 2: Atom("C", 20.0, 0.0)},
            bonds=[Bond(1, 2, 1, style="single")],
        )
        service = _atom_label_service(canvas)
        service.add_or_update_atom_label(2, "C", show_carbon=True, record=False)
        self.assertTrue(canvas.model.atoms[2].explicit_label)
        self.assertIn(2, canvas.atom_items)

        service.add_or_update_atom_label(2, "C", show_carbon=False, record=False)

        self.assertFalse(canvas.model.atoms[2].explicit_label)
        self.assertNotIn(2, canvas.atom_items)

    def test_terminal_hydride_stays_on_one_line_at_every_bond_angle(self) -> None:
        # IUPAC 2008 GR-2.1.7: no multi-line label on an atom with one bond.
        # GR-2.1.6: the element comes first unless the bond is on its right.
        for text, turned in (("OH", "HO"), ("NH2", "H2N"), ("CH3", "H3C")):
            for degrees in range(0, 360, 15):
                neighbor_x = 20.0 * math.cos(math.radians(degrees))
                neighbor_y = 20.0 * math.sin(math.radians(degrees))
                with self.subTest(text=text, degrees=degrees):
                    item = self._multi_part_label_item(text, neighbor_x, neighbor_y)
                    bond_on_the_right = degrees < 90 or degrees > 270
                    self.assertEqual(
                        item.toPlainText(), turned if bond_on_the_right else text
                    )
                    self.assertIsNone(item._stack)
                    self.assertIsNotNone(item.anchor_scene_rect())

    def test_upright_bond_with_a_slight_lean_keeps_the_element_first(self) -> None:
        for neighbor_y in (-20.0, 20.0):
            for lean in (-0.5, -1e-9, 0.0, 1e-9, 0.5):
                with self.subTest(neighbor_y=neighbor_y, lean=lean):
                    item = self._multi_part_label_item("OH", lean, neighbor_y)
                    self.assertEqual(item.toPlainText(), "OH")

    def _multi_part_label_item(self, text: str, neighbor_x: float, neighbor_y: float):
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={1: Atom("C", neighbor_x, neighbor_y), 2: Atom("C", 0.0, 0.0)},
            bonds=[Bond(1, 2, 1, style="single")],
        )
        service = _atom_label_service(canvas)
        service.add_or_update_atom_label(2, text, record=False)
        return canvas.atom_items[2]

    def test_cf3_with_a_left_bond_anchors_on_the_leading_carbon(self) -> None:
        # R-CF3: the C glyph sits on the atom, F3 trails into the open right
        # side, so the bond trims at the C cell instead of the whole label box.
        item = self._multi_part_label_item("CF3", -20.0, 0.0)
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        box = item.sceneBoundingRect()
        self.assertLess(anchor.width(), box.width())
        self.assertLess(anchor.center().x(), box.center().x())
        # position_label must put the anchored C cell (not the label midpoint)
        # on the atom coordinates, up to the small global label offset.
        offset = 2.0  # _FakeCanvas atom_label_offset_px
        self.assertAlmostEqual(anchor.center().x(), 0.0 + offset, delta=0.6)
        self.assertAlmostEqual(_painted_atom_y(item, "CF"), 0.0 - offset)

    def test_ph3p_with_a_right_bond_anchors_on_the_trailing_phosphorus(self) -> None:
        # Ph3P-R: the P glyph sits on the atom, Ph3 trails into the open left
        # side, mirroring how the user typed the attachment order.
        item = self._multi_part_label_item("Ph3P", 20.0, 0.0)
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        box = item.sceneBoundingRect()
        self.assertLess(anchor.width(), box.width())
        self.assertGreater(anchor.center().x(), box.center().x())

    def test_cf3_with_a_right_bond_reverses_to_f3c(self) -> None:
        # The typed order cannot face a bond from the right (the trailing "3"
        # is not an element token), so the display flips group-wise and the
        # carbon anchors on the bond side. The stored label stays "CF3".
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={1: Atom("C", 20.0, 0.0), 2: Atom("C", 0.0, 0.0)},
            bonds=[Bond(1, 2, 1, style="single")],
        )
        service = _atom_label_service(canvas)
        service.add_or_update_atom_label(2, "CF3", record=False)
        item = canvas.atom_items[2]
        self.assertEqual(canvas.model.atoms[2].element, "CF3")
        self.assertEqual(item.toPlainText(), "F3C")
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        self.assertGreater(anchor.center().x(), item.sceneBoundingRect().center().x())

    def test_pph3_with_a_right_bond_reverses_to_ph3p(self) -> None:
        # "PPh3" left of a bond renders "Ph3P" with the P on the bond side,
        # matching how a chemist flips the nickname by hand.
        item = self._multi_part_label_item("PPh3", 20.0, 0.0)
        self.assertEqual(item.toPlainText(), "Ph3P")
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        self.assertGreater(anchor.center().x(), item.sceneBoundingRect().center().x())

    def test_ots_with_a_right_bond_reverses_to_tso(self) -> None:
        # The alias table knows "OTs" attaches at the O, so left of a bond it
        # renders "TsO" with the O on the bond side.
        item = self._multi_part_label_item("OTs", 20.0, 0.0)
        self.assertEqual(item.toPlainText(), "TsO")
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        self.assertGreater(anchor.center().x(), item.sceneBoundingRect().center().x())

    def test_ph3p_with_a_left_bond_reverses_to_pph3(self) -> None:
        # "Ph3P" is the flipped form of the alias "PPh3": a bond from the left
        # flips it back so the P faces the bond.
        item = self._multi_part_label_item("Ph3P", -20.0, 0.0)
        self.assertEqual(item.toPlainText(), "PPh3")
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        self.assertLess(anchor.center().x(), item.sceneBoundingRect().center().x())

    def test_isolated_multi_part_label_preserves_typed_order(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(atoms={2: Atom("C", 0.0, 0.0)})
        service = _atom_label_service(canvas)

        service.add_or_update_atom_label(2, "Ph3P", record=False)

        item = canvas.atom_items[2]
        self.assertEqual(item.toPlainText(), "Ph3P")
        self.assertIsNone(item.anchor_scene_rect())

    def test_relayout_recomputes_display_order_after_geometry_changes(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={1: Atom("C", 20.0, 0.0), 2: Atom("C", 0.0, 0.0)},
            bonds=[Bond(1, 2, 1, style="single")],
        )
        service = _atom_label_service(canvas)
        service.add_or_update_atom_label(2, "CF3", record=False)
        item = canvas.atom_items[2]
        self.assertEqual(item.toPlainText(), "F3C")

        canvas.model.atoms[1].x = -20.0
        service.relayout_atom_labels({2})
        first_position = item.pos()
        service.relayout_atom_labels({2})

        self.assertEqual(item.toPlainText(), "CF3")
        self.assertEqual(item.pos(), first_position)
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        self.assertLess(anchor.center().x(), item.sceneBoundingRect().center().x())

    def test_merge_relayouts_alias_after_removing_its_last_bond(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={1: Atom("C", 0.0, 0.0), 2: Atom("C", 0.5, 0.0)},
            bonds=[Bond(1, 2, 1, style="single")],
        )
        service = _atom_label_service(canvas)

        service.add_or_update_atom_label(1, "CF3", record=False)

        item = canvas.atom_items[1]
        self.assertEqual(item.toPlainText(), "CF3")
        self.assertIsNone(item.anchor_scene_rect())
        self.assertIsNone(canvas.model.bonds[0])
        self.assertNotIn(2, canvas.model.atoms)

    def test_bond_geometry_refresh_relayouts_both_endpoint_labels(self) -> None:
        canvas = CanvasView(renderer=Renderer())
        services = canvas.services
        atom_mutation = services.canvas_atom_mutation_service
        bond_mutation = services.canvas_bond_mutation_service
        move_controller = services.move_controller
        label_id = atom_mutation.add_atom("CF3", 0.0, 0.0)
        neighbor_id = atom_mutation.add_atom("C", 20.0, 0.0)
        bond_id = bond_mutation.add_bond(label_id, neighbor_id)
        canvas.bond_renderer.add_bond_graphics(bond_id)
        item = canvas.runtime_state.atom_graphics_state.atom_items[label_id]
        self.assertEqual(item.toPlainText(), "F3C")

        move_controller.move_atoms({neighbor_id}, -40.0, 0.0)

        self.assertEqual(item.toPlainText(), "CF3")
        self.assertEqual(canvas.model.atoms[label_id].element, "CF3")

        move_controller.move_atoms({neighbor_id}, 40.0, 0.0)
        self.assertEqual(item.toPlainText(), "F3C")
        bond_mutation.remove_bond_by_id(bond_id)

        self.assertEqual(item.toPlainText(), "CF3")
        self.assertIsNone(item.anchor_scene_rect())
        canvas.deleteLater()

    def test_multibond_relayout_refreshes_surviving_bond_once(self) -> None:
        canvas = CanvasView(renderer=Renderer())
        services = canvas.services
        atom_mutation = services.canvas_atom_mutation_service
        bond_mutation = services.canvas_bond_mutation_service
        move_controller = services.move_controller
        label_service = services.atom_label_service
        label_id = atom_mutation.add_atom("CF3", 0.0, 0.0)
        left_id = atom_mutation.add_atom("C", -20.0, 0.0)
        right_id = atom_mutation.add_atom("C", 20.0, 0.0)
        left_bond_id = bond_mutation.add_bond(label_id, left_id)
        canvas.bond_renderer.add_bond_graphics(left_bond_id)

        def left_segment() -> tuple[float, float, float, float]:
            # A dependency redraw may replace the item; inspect the live owner.
            line = canvas.runtime_state.bond_graphics_state.bond_items[left_bond_id][
                0
            ].line()
            return line.x1(), line.y1(), line.x2(), line.y2()

        def expected_left_segment() -> tuple[float, float, float, float]:
            bond = canvas.model.bonds[left_bond_id]
            assert bond is not None
            atom_a = canvas.model.atoms[bond.a]
            atom_b = canvas.model.atoms[bond.b]
            primitive = canvas.bond_renderer.geometry_planner.primitives_for_bond(
                bond,
                atom_a,
                atom_b,
                topology_count=1,
            )[0]
            return primitive.segment

        one_bond_segment = left_segment()
        with patch.object(
            canvas.bond_renderer,
            "update_bond_geometry",
            wraps=canvas.bond_renderer.update_bond_geometry,
        ) as update_geometry:
            right_bond_id = bond_mutation.add_bond(label_id, right_id)
        two_bond_segment = left_segment()

        self.assertEqual(
            [entry.args[0] for entry in update_geometry.call_args_list],
            [left_bond_id],
        )
        self.assertNotEqual(two_bond_segment, one_bond_segment)
        self.assertEqual(two_bond_segment, expected_left_segment())
        self.assertIsNone(
            canvas.runtime_state.atom_graphics_state.atom_items[
                label_id
            ].anchor_scene_rect()
        )
        canvas.bond_renderer.add_bond_graphics(right_bond_id)

        with patch.object(
            canvas.bond_renderer,
            "redraw_bond",
            wraps=canvas.bond_renderer.redraw_bond,
        ) as redraw:
            move_controller.move_atoms({right_id}, -20.0, -20.0)
        moved_segment = left_segment()

        self.assertCountEqual(
            [entry.args[0] for entry in redraw.call_args_list],
            [left_bond_id, right_bond_id],
        )
        self.assertNotEqual(moved_segment, two_bond_segment)
        self.assertEqual(moved_segment, expected_left_segment())
        self.assertIsNotNone(
            canvas.runtime_state.atom_graphics_state.atom_items[
                label_id
            ].anchor_scene_rect()
        )

        move_controller.move_atoms({right_id}, 20.0, 20.0)
        self.assertEqual(left_segment(), two_bond_segment)
        with patch.object(
            canvas.bond_renderer,
            "update_bond_geometry",
            wraps=canvas.bond_renderer.update_bond_geometry,
        ) as update_geometry:
            bond_mutation.remove_bond_by_id(right_bond_id)
        deleted_segment = left_segment()

        self.assertEqual(
            [entry.args[0] for entry in update_geometry.call_args_list],
            [left_bond_id],
        )
        self.assertNotEqual(deleted_segment, two_bond_segment)
        self.assertEqual(deleted_segment, expected_left_segment())
        self.assertIsNotNone(
            canvas.runtime_state.atom_graphics_state.atom_items[
                label_id
            ].anchor_scene_rect()
        )

        with patch.object(
            canvas.bond_renderer,
            "update_bond_geometry",
            wraps=canvas.bond_renderer.update_bond_geometry,
        ) as update_geometry:
            label_service.relayout_atom_labels({label_id})

        update_geometry.assert_not_called()
        self.assertEqual(left_segment(), deleted_segment)
        canvas.deleteLater()

    def test_propagated_refresh_relayouts_other_endpoint_before_geometry(self) -> None:
        canvas = CanvasView(renderer=Renderer())
        services = canvas.services
        atom_mutation = services.canvas_atom_mutation_service
        bond_mutation = services.canvas_bond_mutation_service
        label_service = services.atom_label_service
        first_id = atom_mutation.add_atom("CF3", 0.0, 0.0)
        second_id = atom_mutation.add_atom("CF3", 20.0, 0.0)
        bond_id = bond_mutation.add_bond(first_id, second_id)
        canvas.bond_renderer.add_bond_graphics(bond_id)
        first_label = canvas.runtime_state.atom_graphics_state.atom_items[first_id]
        second_label = canvas.runtime_state.atom_graphics_state.atom_items[second_id]
        bond_item = canvas.runtime_state.bond_graphics_state.bond_items.get(
            bond_id, []
        )[0]
        self.assertEqual(first_label.toPlainText(), "F3C")
        self.assertEqual(second_label.toPlainText(), "CF3")

        # Simulate an upstream geometry writer. Relayout is initially requested
        # for only one endpoint; refreshing its incident bond must synchronously
        # canonicalize the other endpoint before calculating the new segment.
        canvas.model.atoms[second_id].x = -20.0
        with patch.object(
            canvas.bond_renderer,
            "update_bond_geometry",
            wraps=canvas.bond_renderer.update_bond_geometry,
        ) as update_geometry:
            label_service.relayout_atom_labels({first_id})

        bond = canvas.model.bonds[bond_id]
        assert bond is not None
        primitive = canvas.bond_renderer.geometry_planner.primitives_for_bond(
            bond,
            canvas.model.atoms[bond.a],
            canvas.model.atoms[bond.b],
            topology_count=1,
        )[0]
        line = bond_item.line()
        self.assertEqual(first_label.toPlainText(), "CF3")
        self.assertEqual(second_label.toPlainText(), "F3C")
        self.assertEqual(
            (line.x1(), line.y1(), line.x2(), line.y2()),
            primitive.segment,
        )
        self.assertEqual(
            [entry.args[0] for entry in update_geometry.call_args_list],
            [bond_id],
        )
        canvas.deleteLater()

    def test_failed_transaction_restores_exact_relayout_state(self) -> None:
        canvas = CanvasView(renderer=Renderer())
        services = canvas.services
        atom_mutation = services.canvas_atom_mutation_service
        bond_mutation = services.canvas_bond_mutation_service
        label_service = services.atom_label_service
        label_id = atom_mutation.add_atom("NH2", 0.0, 0.0)
        neighbor_id = atom_mutation.add_atom("C", 0.0, -20.0)
        bond_id = bond_mutation.add_bond(label_id, neighbor_id)
        canvas.bond_renderer.add_bond_graphics(bond_id)
        # Hydrogens go on their own line only between two bonds.
        second_id = atom_mutation.add_atom("C", 10.0, -17.0)
        second_bond_id = bond_mutation.add_bond(label_id, second_id)
        canvas.bond_renderer.add_bond_graphics(second_bond_id)
        label_service.relayout_atom_label(label_id)
        item = canvas.runtime_state.atom_graphics_state.atom_items[label_id]
        before_anchor = item.anchor_scene_rect()
        before_stack_rect = item._stack_element_rect

        self.assertEqual(item.toPlainText(), "NH2")
        self.assertEqual(item._raw_text, "NH2")
        self.assertIsNone(item._anchor_element)
        self.assertFalse(item._anchor_at_end)
        self.assertEqual(item._stack, ("N", 2, True))
        self.assertIsNotNone(before_anchor)
        self.assertIsNotNone(before_stack_rect)

        with (
            self.assertRaisesRegex(RuntimeError, "injected post-relayout failure"),
            patch.object(
                canvas.bond_renderer,
                "update_bond_geometry",
                side_effect=RuntimeError("injected rollback redraw failure"),
            ),
        ):
            with document_transaction(canvas):
                canvas.model.atoms[neighbor_id].x = 20.0
                canvas.model.atoms[neighbor_id].y = 0.0
                label_service.relayout_atom_label(label_id)

                self.assertEqual(item.toPlainText(), "H2N")
                self.assertEqual(item._raw_text, "H2N")
                self.assertEqual(item._anchor_element, "N")
                self.assertTrue(item._anchor_at_end)
                self.assertIsNone(item._stack)
                raise RuntimeError("injected post-relayout failure")

        self.assertEqual(item.toPlainText(), "NH2")
        self.assertEqual(item._raw_text, "NH2")
        self.assertIsNone(item._anchor_element)
        self.assertFalse(item._anchor_at_end)
        self.assertEqual(item._stack, ("N", 2, True))
        self.assertEqual(item.anchor_scene_rect(), before_anchor)
        self.assertEqual(item._stack_element_rect, before_stack_rect)
        canvas.deleteLater()

    def test_ambiguous_label_anchors_as_typed_without_reversal(self) -> None:
        # "NCS" may be bonded through N or S, so the typed order stands and the
        # letter facing the bond anchors (no flip to "SCN").
        item = self._multi_part_label_item("NCS", 20.0, 0.0)
        self.assertEqual(item.toPlainText(), "NCS")
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        self.assertGreater(anchor.center().x(), item.sceneBoundingRect().center().x())

    def test_unreversible_label_with_a_right_bond_keeps_the_centred_layout(
        self,
    ) -> None:
        # "NH4+" cannot flip (the charge sign is not an atom group), so the
        # centred full-clearance fallback stays.
        item = self._multi_part_label_item("NH4+", 20.0, 0.0)
        self.assertEqual(item.toPlainText(), "NH4+")
        self.assertIsNone(item.anchor_scene_rect())

    def test_multi_part_label_with_a_vertical_bond_anchors_on_attachment(
        self,
    ) -> None:
        # A vertical bond still attaches to C, not the CF3 string midpoint.
        item = self._multi_part_label_item("CF3", 0.0, -20.0)
        self.assertEqual(item.toPlainText(), "CF3")
        anchor = item.anchor_scene_rect()
        self.assertIsNotNone(anchor)
        self.assertAlmostEqual(anchor.center().x(), 2.0, delta=0.6)
        self.assertAlmostEqual(_painted_atom_y(item, "CF"), -2.0)

    def test_record_label_change_builds_composite_single_and_noop_commands(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={5: Atom("N", 1.0, 2.0, explicit_label=True)},
            bonds=[
                Bond(5, 6, 2, style="double", color="#112233"),
                None,
            ],
        )
        canvas.model.next_atom_id = 8
        service = _atom_label_service(canvas)

        service.record_label_change(
            atom_id=5,
            before_element="C",
            before_explicit_label=False,
            merge_ids=[7],
            merge_info={
                "bond_before_states": {
                    0: {
                        "a": 5,
                        "b": 6,
                        "order": 1,
                        "style": "single",
                        "color": "#000000",
                    },
                    1: {
                        "a": 7,
                        "b": 8,
                        "order": 1,
                        "style": "single",
                        "color": "#abcdef",
                    },
                },
                "deleted_bond_ids": [1],
                "atom_states": {7: {"element": "C"}},
                "atom_coords_3d": {7: (1.0, 2.0, 3.0)},
            },
        )

        self.assertEqual(len(canvas.pushed_commands), 1)
        composite = canvas.pushed_commands.pop()
        self.assertIsInstance(composite, CompositeCommand)
        self.assertEqual(
            [type(command) for command in composite.commands],
            [
                ChangeAtomLabelCommand,
                UpdateBondCommand,
                DeleteBondCommand,
                DeleteAtomsCommand,
            ],
        )
        self.assertFalse(composite.commands[-1].remove_marks)
        self.assertEqual(composite.commands[-1].atom_coords_3d, {7: (1.0, 2.0, 3.0)})

        service.record_label_change(
            atom_id=5,
            before_element="C",
            before_explicit_label=True,
            merge_ids=[],
            merge_info={},
        )
        self.assertIsInstance(canvas.pushed_commands.pop(), ChangeAtomLabelCommand)

        service.record_label_change(
            atom_id=5,
            before_element="N",
            before_explicit_label=True,
            merge_ids=[],
            merge_info={},
        )
        self.assertEqual(canvas.pushed_commands, [])

    def test_record_label_change_skips_none_and_unchanged_bond_states(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={5: Atom("N", 1.0, 2.0, explicit_label=True)},
            bonds=[
                None,
                Bond(5, 6, 2, style="double", color="#112233"),
            ],
        )
        service = _atom_label_service(canvas)

        service.record_label_change(
            atom_id=5,
            before_element="N",
            before_explicit_label=True,
            merge_ids=[7],
            merge_info={
                "bond_before_states": {
                    0: {
                        "a": 7,
                        "b": 8,
                        "order": 1,
                        "style": "single",
                        "color": "#abcdef",
                    },
                    1: {
                        "a": 5,
                        "b": 6,
                        "order": 2,
                        "style": "double",
                        "color": "#112233",
                    },
                },
                "deleted_bond_ids": [],
            },
        )

        self.assertEqual(canvas.pushed_commands, [])

    def test_add_or_update_atom_label_removes_label_to_carbon_dot_and_records_change(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={1: Atom("C", 1.0, 2.0, explicit_label=True)}
        )
        existing_label = _FakeGraphicsItem(selected=True)
        canvas.atom_items[1] = existing_label
        service = _atom_label_service(canvas)

        service.add_or_update_atom_label(1, "")

        self.assertEqual(canvas.model.atoms[1].element, "C")
        self.assertFalse(canvas.model.atoms[1].explicit_label)
        self.assertNotIn(1, canvas.atom_items)
        self.assertIn(1, canvas.atom_dots)
        self.assertEqual(canvas.redraw_calls, [1])
        self.assertIn(existing_label, canvas.scene_obj.removed_items)
        self.assertEqual(len(canvas.pushed_commands), 1)
        command = canvas.pushed_commands[0]
        self.assertIsInstance(command, ChangeAtomLabelCommand)
        self.assertEqual(command.atom_id, 1)
        self.assertFalse(command.after_explicit_label)

    def test_add_or_update_atom_label_creates_explicit_carbon_label_and_removes_dot(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(atoms={1: Atom("C", 1.0, 2.0)})
        existing_dot = _FakeGraphicsItem()
        canvas.atom_dots[1] = existing_dot
        service = _atom_label_service(canvas)

        service.add_or_update_atom_label(
            1, "C", show_carbon=True, allow_merge=False, record=False
        )

        self.assertEqual(canvas.model.atoms[1].element, "C")
        self.assertTrue(canvas.model.atoms[1].explicit_label)
        self.assertNotIn(1, canvas.atom_dots)
        self.assertIn(existing_dot, canvas.scene_obj.removed_items)
        self.assertIn(1, canvas.atom_items)
        self.assertIsInstance(canvas.atom_items[1], AtomLabelItem)
        self.assertEqual(canvas.atom_items[1].toPlainText(), "C")
        self.assertEqual(canvas.pushed_commands, [])

    def test_add_or_update_atom_label_replaces_non_label_atom_item(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(atoms={1: Atom("N", 1.0, 2.0)})
        existing_item = _FakeGraphicsItem(selected=True)
        canvas.atom_items[1] = existing_item
        service = _atom_label_service(canvas)

        service.add_or_update_atom_label(1, "Cl", allow_merge=False, record=False)

        self.assertIsInstance(canvas.atom_items[1], AtomLabelItem)
        self.assertEqual(canvas.atom_items[1].toPlainText(), "Cl")
        self.assertIn(existing_item, canvas.scene_obj.removed_items)
        self.assertTrue(canvas.atom_items[1].isSelected())

    def test_add_or_update_atom_label_reuses_existing_atom_label_item(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(atoms={1: Atom("N", 1.0, 2.0)})
        existing_item = AtomLabelItem(hit_padding=0.5, hit_radius=None)
        canvas.atom_items[1] = existing_item
        service = _atom_label_service(canvas)

        service.add_or_update_atom_label(1, "NH", allow_merge=False, record=False)

        self.assertIs(canvas.atom_items[1], existing_item)
        self.assertEqual(existing_item.toPlainText(), "NH")
        self.assertEqual(existing_item.data(0), "atom")
        self.assertEqual(existing_item.data(1), 1)
        self.assertEqual(canvas.scene_obj.removed_items, [])

    def test_add_or_update_atom_label_adds_carbon_dot_without_existing_label(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(atoms={1: Atom("C", 1.0, 2.0)})
        service = _atom_label_service(canvas)

        service.add_or_update_atom_label(1, "", record=False)

        self.assertNotIn(1, canvas.atom_items)
        self.assertIn(1, canvas.atom_dots)
        self.assertEqual(canvas.redraw_calls, [1])
        self.assertEqual(canvas.scene_obj.removed_items, [])

    def test_add_or_update_atom_label_replaces_label_with_lowercase_carbon_dot(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={1: Atom("N", 1.0, 2.0, explicit_label=True)}
        )
        existing_label = _FakeGraphicsItem(selected=True)
        canvas.atom_items[1] = existing_label
        service = _atom_label_service(canvas)

        service.add_or_update_atom_label(1, "c", allow_merge=False, record=False)

        self.assertEqual(canvas.model.atoms[1].element, "c")
        self.assertFalse(canvas.model.atoms[1].explicit_label)
        self.assertNotIn(1, canvas.atom_items)
        self.assertIn(1, canvas.atom_dots)
        self.assertTrue(canvas.atom_dots[1].isSelected())
        self.assertIn(existing_label, canvas.scene_obj.removed_items)

    def test_add_or_update_atom_label_removes_non_carbon_label_without_dot_when_record_disabled(
        self,
    ) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(
            atoms={1: Atom("N", 1.0, 2.0, explicit_label=True)}
        )
        existing_label = _FakeGraphicsItem()
        canvas.atom_items[1] = existing_label
        service = _atom_label_service(canvas)

        service.add_or_update_atom_label(1, "", record=False)

        self.assertNotIn(1, canvas.atom_items)
        self.assertNotIn(1, canvas.atom_dots)
        self.assertEqual(canvas.pushed_commands, [])
        self.assertIn(existing_label, canvas.scene_obj.removed_items)

    def test_add_or_update_atom_label_records_merge_context_for_history(self) -> None:
        canvas = _FakeCanvas()
        canvas.model = MoleculeModel(atoms={1: Atom("C", 1.0, 2.0)})
        service = _atom_label_service(canvas)
        merge_info = {
            "bond_before_states": {3: {"a": 1, "b": 2}},
            "deleted_bond_ids": [3],
        }
        service.merge_overlapping_atoms = Mock(return_value=([7], merge_info))

        service.add_or_update_atom_label(1, "N")

        self.assertEqual(canvas.model.atoms[1].element, "N")
        self.assertFalse(canvas.model.atoms[1].explicit_label)
        self.assertEqual(canvas.atom_items[1].toPlainText(), "N")
        self.assertEqual(len(canvas.pushed_commands), 1)
        composite = canvas.pushed_commands[0]
        self.assertIsInstance(composite, CompositeCommand)
        self.assertEqual(
            [type(command) for command in composite.commands],
            [ChangeAtomLabelCommand, DeleteBondCommand],
        )
        service.merge_overlapping_atoms.assert_called_once_with(1, [])
