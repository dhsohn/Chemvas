import unittest

from chemvas.ui.window.main_window_config import (
    ALT_DRAG,
    BOND_ORDER_SEGMENTS,
    SHIFT_DRAG,
    TOOL_ACTION_SPECS,
    TOOL_HINTS,
    shortcut_text,
)
from chemvas.ui.window.main_window_toolbar_logic import (
    arrow_preset_from_label,
    bond_style_from_label,
    orbital_type_from_label,
    tool_display_name,
    tool_hint_text,
)


class MainWindowToolbarLogicTest(unittest.TestCase):
    def test_mapping_helpers_use_expected_defaults(self) -> None:
        self.assertEqual(bond_style_from_label("Bold"), ("bold_in", 1))
        self.assertEqual(bond_style_from_label("Unknown"), ("single", 1))
        self.assertEqual(orbital_type_from_label("sp2"), "sp2")
        self.assertEqual(orbital_type_from_label("Unknown"), "s")
        self.assertEqual(arrow_preset_from_label("Bold"), (2.2, 0.4))
        self.assertEqual(arrow_preset_from_label("Unknown"), (1.5, 0.3))
        self.assertEqual(tool_display_name("text"), "Atom")
        self.assertEqual(tool_display_name("note"), "Text")
        self.assertEqual(tool_display_name("benzene"), "Ring")
        self.assertEqual(tool_display_name("mystery"), "Mystery")

    def test_drag_modifier_hints_reach_tooltips_and_status_guidance(self) -> None:
        self.assertEqual(SHIFT_DRAG, "Shift+drag")
        self.assertIn(ALT_DRAG, ("Alt+drag", "Option+drag"))
        tooltips = {spec[0]: spec[4] for spec in TOOL_ACTION_SPECS}
        self.assertIn(f"{SHIFT_DRAG} chains, Single only", tooltips["bond"])
        self.assertIn(f"{ALT_DRAG} lasso", tooltips["select"])
        self.assertIn("Shortcut: Space", tooltips["select"])
        self.assertIn("Backspace or Delete removes the selection", tooltips["select"])
        self.assertIn("double-click arrows/lines for labels", tooltips["select"])
        self.assertIn("Shortcut: X", tooltips["bond"])
        self.assertIn(shortcut_text("Alt+D"), tooltips["perspective"])
        self.assertIn(f"{SHIFT_DRAG} locks X/Y", tooltips["perspective"])
        self.assertIn(shortcut_text("Shift+T"), tooltips["ts_bracket"])
        single = next(
            tip for label, _icon, tip in BOND_ORDER_SEGMENTS if label == "Single"
        )
        self.assertIn("(1)", single)
        self.assertIn(SHIFT_DRAG, single)
        self.assertIn(f"{SHIFT_DRAG} chains (Single)", tool_hint_text("bond"))
        select_hint = tool_hint_text("select")
        self.assertTrue(select_hint.startswith(f"{ALT_DRAG} lasso"))
        self.assertIn("Delete", select_hint)
        self.assertIn("double-click", select_hint)
        self.assertIn("labels", select_hint)

    def test_status_hints_stay_compact(self) -> None:
        self.assertLess(len(TOOL_HINTS["select"]), 62)
        self.assertLessEqual(len(TOOL_HINTS["bond"]), 110)
