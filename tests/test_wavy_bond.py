import math
import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QPolygonF
from PyQt6.QtWidgets import QApplication, QGraphicsPolygonItem

from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.domain.document.bond_compatibility import incompatible_bond_style_reason
from chemvas.domain.document.schema import VALID_BOND_STYLES
from chemvas.shell.icon_design import DESIGN_ICON_NAMES, has_design_icon
from chemvas.shell.icon_factory import MainWindowIconFactory
from chemvas.ui.molecule.bond_geometry_plan_service import (
    BondGeometryPlanService,
    BondPolygonPrimitive,
)
from chemvas.ui.molecule.bond_geometry_update_service import BondGeometryUpdateService
from chemvas.ui.molecule.bond_preview_access import _preview_geometry
from chemvas.ui.molecule.bond_preview_renderer import (
    build_bond_preview_items,
    update_bond_preview_items,
)
from chemvas.ui.molecule.structure_bond_build_service import StructureBondBuildService
from chemvas.ui.tools.bond_tool_logic import apply_active_bond_style
from chemvas.ui.window.main_window_config import BOND_MODIFIERS
from chemvas.ui.window.main_window_toolbar_logic import bond_style_from_label


def _plan_service() -> BondGeometryPlanService:
    context = SimpleNamespace(
        renderer=SimpleNamespace(bond_line_width=lambda: 1.0),
        state=SimpleNamespace(display_atom_positions={}),
    )
    renderer = SimpleNamespace(
        trim_line_for_labels=lambda *_args: (0.0, 1.0),
        graphics_drawer=SimpleNamespace(
            polygon_factory=list, point_factory=lambda x, y: (x, y)
        ),
    )
    return BondGeometryPlanService(context, renderer=renderer)


class WavyBondToolbarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_wavy_modifier_selects_single_wavy_bond_style(self) -> None:
        modifiers = {label: icon for label, icon, _tooltip in BOND_MODIFIERS}

        self.assertEqual(modifiers["Wavy"], "icon_bond_wavy")
        self.assertEqual(bond_style_from_label("Wavy"), ("wavy", 1))

    def test_wavy_bond_icon_is_its_own_design_icon(self) -> None:
        name = DESIGN_ICON_NAMES["icon_bond_wavy"]

        self.assertTrue(has_design_icon(name))
        self.assertNotEqual(name, "line_wavy")
        icon = MainWindowIconFactory(object()).icon_bond_wavy()
        self.assertFalse(icon.isNull())


class WavyBondSemanticsTest(unittest.TestCase):
    def test_wavy_is_a_persistable_single_bond_style_only(self) -> None:
        self.assertIn("wavy", VALID_BOND_STYLES)
        self.assertIsNone(incompatible_bond_style_reason("wavy", 1))
        self.assertIsNotNone(incompatible_bond_style_reason("wavy", 2))
        self.assertIsNotNone(incompatible_bond_style_reason("wavy", 3))

    def test_click_applies_wavy_single_to_existing_bonds(self) -> None:
        for bond in (
            Bond(1, 2, 1, "single"),
            Bond(1, 2, 2, "double"),
            Bond(1, 2, 1, "wedge"),
            Bond(1, 2, 2, "double_either"),
        ):
            with self.subTest(style=bond.style):
                apply_style = mock.Mock()
                cycle_style = mock.Mock()
                notify_error = mock.Mock()

                handled = apply_active_bond_style(
                    bond,
                    "wavy",
                    1,
                    apply_style=apply_style,
                    cycle_style=cycle_style,
                    notify_error=notify_error,
                )

                self.assertTrue(handled)
                apply_style.assert_called_once_with("wavy", 1)
                cycle_style.assert_not_called()
                notify_error.assert_not_called()

    def test_click_on_wavy_bond_records_no_edit(self) -> None:
        apply_style = mock.Mock()
        cycle_style = mock.Mock()

        handled = apply_active_bond_style(
            Bond(1, 2, 1, "wavy"),
            "wavy",
            1,
            apply_style=apply_style,
            cycle_style=cycle_style,
            notify_error=mock.Mock(),
        )

        self.assertTrue(handled)
        apply_style.assert_not_called()
        cycle_style.assert_not_called()

    def test_drag_over_existing_bond_replaces_it_with_wavy_single(self) -> None:
        bond = Bond(1, 2, 2, "double")
        canvas = SimpleNamespace(
            model=MoleculeModel(
                atoms={1: Atom("C", 0.0, 0.0), 2: Atom("C", 30.0, 0.0)},
                bonds=[bond],
            )
        )
        move_controller = SimpleNamespace(
            redraw_bond=mock.Mock(), redraw_connected_bonds=mock.Mock()
        )
        service = StructureBondBuildService(
            canvas,
            mock.Mock(),
            hit_testing_service=mock.Mock(),
            move_controller=move_controller,
            graph_service=mock.Mock(),
        )

        result = service._update_existing_bond(0, "wavy", 1, 1, 2, record=False)

        self.assertEqual(result, (1, 2))
        self.assertEqual((bond.style, bond.order), ("wavy", 1))
        move_controller.redraw_bond.assert_called_once_with(0)


class WavyBondGeometryTest(unittest.TestCase):
    def test_wavy_bond_plans_one_filled_wave_between_its_atoms(self) -> None:
        primitives = _plan_service().primitives_for_bond(
            Bond(1, 2, 1, "wavy"), Atom("C", 0.0, 0.0), Atom("C", 30.0, 0.0)
        )

        self.assertEqual(len(primitives), 1)
        (primitive,) = primitives
        self.assertIsInstance(primitive, BondPolygonPrimitive)
        self.assertFalse(primitive.outlined)
        xs = [x for x, _y in primitive.polygon]
        ys = [y for _x, y in primitive.polygon]
        self.assertAlmostEqual(min(xs), 0.0, delta=1.0)
        self.assertAlmostEqual(max(xs), 30.0, delta=1.0)
        # A wave, not a straight stroke: it swings well past the line width.
        self.assertGreater(max(ys), 1.4)
        self.assertLess(min(ys), -1.4)

    def test_wavy_wave_follows_bond_direction(self) -> None:
        (primitive,) = _plan_service().primitives_for_bond(
            Bond(1, 2, 1, "wavy"), Atom("C", 0.0, 0.0), Atom("C", 0.0, 30.0)
        )

        xs = [x for x, _y in primitive.polygon]
        ys = [y for _x, y in primitive.polygon]
        self.assertGreater(max(ys) - min(ys), 28.0)
        self.assertLess(max(xs) - min(xs), 5.0)
        self.assertTrue(all(math.isfinite(value) for value in xs + ys))


class WavyBondPreviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def _bond_renderer(self, primitive):
        primitives_for_bond = mock.Mock(return_value=(primitive,))
        return SimpleNamespace(
            context=SimpleNamespace(model=MoleculeModel(atoms={4: Atom("C", 0, 0)})),
            geometry_planner=SimpleNamespace(primitives_for_bond=primitives_for_bond),
            graphics_builder=SimpleNamespace(
                items_for_primitives=lambda plan: [("item", p) for p in plan]
            ),
            geometry_updater=BondGeometryUpdateService,
        )

    def test_preview_draws_the_committed_wavy_geometry(self) -> None:
        primitive = BondPolygonPrimitive(QPolygonF([QPointF(0, 0), QPointF(1, 1)]))
        bond_renderer = self._bond_renderer(primitive)

        items = build_bond_preview_items(
            QPointF(0.0, 0.0),
            QPointF(30.0, 0.0),
            style="wavy",
            order=1,
            a_id=4,
            b_id=None,
            canvas_renderer=mock.Mock(),
            bond_renderer=bond_renderer,
        )

        self.assertEqual(items, [("item", primitive)])
        planner_call = bond_renderer.geometry_planner.primitives_for_bond.call_args
        planned_bond = planner_call.args[0]
        self.assertEqual((planned_bond.style, planned_bond.order), ("wavy", 1))
        self.assertEqual(planned_bond.a, 4)

    def test_preview_update_reshapes_the_wave_in_place(self) -> None:
        polygon = QPolygonF([QPointF(0, 0), QPointF(5, 2), QPointF(10, 0)])
        bond_renderer = self._bond_renderer(BondPolygonPrimitive(polygon))
        item = QGraphicsPolygonItem()

        updated = update_bond_preview_items(
            [item],
            QPointF(0.0, 0.0),
            QPointF(10.0, 0.0),
            style="wavy",
            order=1,
            a_id=None,
            b_id=None,
            canvas_renderer=mock.Mock(),
            bond_renderer=bond_renderer,
        )

        self.assertTrue(updated)
        self.assertEqual(item.polygon(), polygon)

    def test_preview_over_existing_bond_shows_wavy_single(self) -> None:
        canvas = SimpleNamespace(
            model=MoleculeModel(
                atoms={1: Atom("C", 0.0, 0.0), 2: Atom("C", 30.0, 0.0)},
                bonds=[Bond(1, 2, 2, "double")],
            ),
            runtime_state=SimpleNamespace(
                graph_state=SimpleNamespace(atom_bond_ids={2: (0,)})
            ),
        )
        start, end = QPointF(30.0, 0.0), QPointF(0.0, 0.0)

        geometry = _preview_geometry(canvas, start, end, 2, 1, "wavy", 1)

        self.assertEqual(geometry, (end, start, 1, 2, "wavy", 1))


if __name__ == "__main__":
    unittest.main()
