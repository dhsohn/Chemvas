import os
import unittest
from itertools import pairwise
from types import SimpleNamespace
from unittest import mock

from tests.runtime_services import canvas_runtime_services

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QLineEdit,
    QMainWindow,
    QToolButton,
)

from chemvas.shell.theme import TOOLBAR_ICON_SIZE
from chemvas.ui.window.main_window_config import (
    TOOLBAR_TOOL_ACTION_ORDER,
    TOOLBAR_TOOL_GROUPS,
)
from chemvas.ui.window.main_window_panel_toolbar import (
    MainWindowPanelToolbarCallbacks,
    build_panel_toolbar,
)
from chemvas.ui.window.main_window_toolbar_logic import tool_display_name
from chemvas.ui.window.main_window_ui_assembly_service import (
    MainWindowUIAssemblyService,
)


class _HarnessCanvas:
    def __init__(self) -> None:
        self.insert_controller = SimpleNamespace()
        self.scene_transform_controller = SimpleNamespace(
            flip_selected_items=mock.Mock()
        )
        self.tool_mode_controller = SimpleNamespace(
            get_atom_symbol=mock.Mock(return_value="N"),
            set_atom_symbol=mock.Mock(),
        )
        self.history_service = SimpleNamespace(undo=mock.Mock(), redo=mock.Mock())
        self.services = canvas_runtime_services(
            insert_controller=self.insert_controller,
            scene_transform_controller=self.scene_transform_controller,
            tool_mode_controller=self.tool_mode_controller,
            history_service=self.history_service,
        )


class _HarnessWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.canvas = _HarnessCanvas()
        self.save_canvas = mock.Mock()
        self.save_canvas_as = mock.Mock()
        self.load_canvas = mock.Mock()
        self.export_figure = mock.Mock()
        self.set_bond_length = mock.Mock()
        self.setup_sheet = mock.Mock()
        self.apply_color_preset = mock.Mock()
        self.apply_ring_fill_preset = mock.Mock()
        self._icon_factory = SimpleNamespace(
            icon_flip_h=self._blank_icon,
            icon_flip_v=self._blank_icon,
            icon_rotate=self._blank_icon,
            icon_color=self._blank_icon,
            icon_ring_fill=self._blank_icon,
            icon_orbital=self._blank_icon,
        )
        self.ui_references = SimpleNamespace(
            require_icon_factory=lambda: self._icon_factory
        )

    def _blank_icon(self) -> QIcon:
        return QIcon()


def _build_tool_actions(window, tool_group) -> dict[str, QAction]:
    actions: dict[str, QAction] = {}
    for key in TOOLBAR_TOOL_ACTION_ORDER:
        action = QAction(key, window)
        action.setCheckable(True)
        tool_group.addAction(action)
        actions[key] = action
    return actions


class MainWindowPanelToolbarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        self.scene_transform_controller_for_window = mock.Mock(
            side_effect=lambda window: (
                window.canvas.services.scene_transform_controller
            ),
        )
        self.insert_controller_for_window = mock.Mock(
            side_effect=lambda window: window.canvas.services.insert_controller,
        )
        self.history_service_for_window = mock.Mock(
            side_effect=lambda window: window.canvas.services.history_service,
        )
        self.build_tool_actions = mock.Mock(side_effect=_build_tool_actions)
        self.panel_callbacks = MainWindowPanelToolbarCallbacks(
            save_canvas=mock.Mock(),
            save_canvas_as=mock.Mock(),
            load_canvas=mock.Mock(),
            export_figure=mock.Mock(),
            export_mol=mock.Mock(),
            new_canvas=mock.Mock(),
            show_rotate_options=mock.Mock(),
            set_note_font_family=mock.Mock(),
            open_recent_path=mock.Mock(),
        )
        self.button_service = MainWindowUIAssemblyService(
            build_tool_actions_for_window=mock.Mock(),
            panel_toolbar_callbacks=self.panel_callbacks,
        )

    def tearDown(self) -> None:
        self.app.processEvents()

    def _toolbar_widgets(self, toolbar):
        return [
            button.objectName()
            for button in toolbar.findChildren(QToolButton)
            if button.objectName().startswith("toolButton_")
        ]

    def test_tool_labels_fit_compact_windows_and_buttons_stay_bounded(self) -> None:
        window = _HarnessWindow()
        self.addCleanup(window.close)
        assembly = build_panel_toolbar(
            window,
            build_tool_actions=self.build_tool_actions,
            callbacks=self.panel_callbacks,
        )
        for key, action in assembly.tool_actions.items():
            action.setText(tool_display_name(key))
        window.addToolBar(assembly.panel_bar)
        window.resize(700, 400)
        window.show()
        self.app.processEvents()
        buttons = [
            assembly.panel_bar.findChild(QToolButton, f"toolButton_{key}")
            for key in TOOLBAR_TOOL_ACTION_ORDER
        ]
        for width in (700, 1100, 1600, 700):
            with self.subTest(width=width):
                window.resize(width, 400)
                self.app.processEvents()
                for button in buttons:
                    self.assertTrue(button.isVisible())
                    self.assertGreaterEqual(button.width(), button.sizeHint().width())
                    self.assertLessEqual(button.width(), 80)
                    self.assertEqual(button.height(), 42)
                for left, right in pairwise(buttons):
                    self.assertLess(left.geometry().right(), right.x())
                self.assertLessEqual(
                    buttons[-1].geometry().right(),
                    buttons[-1].parentWidget().width() - 1,
                )

        # A later label change must be measured again when the row resizes.
        assembly.tool_actions["line"].setText("Brackets")
        window.resize(701, 400)
        self.app.processEvents()
        line_button = assembly.panel_bar.findChild(QToolButton, "toolButton_line")
        self.assertGreaterEqual(line_button.width(), line_button.sizeHint().width())

        # At the narrowest supported row width every tool remains reachable.
        row = buttons[0].parentWidget()
        window.resize(row.minimumWidth(), 400)
        self.app.processEvents()
        for button in buttons:
            self.assertTrue(button.isVisible())
            self.assertGreaterEqual(button.width(), 26)
            self.assertTrue(row.rect().contains(button.geometry()))

    def test_group_captions_and_dividers_follow_window_resize(self) -> None:
        window = _HarnessWindow()
        self.addCleanup(window.close)
        assembly = build_panel_toolbar(
            window,
            build_tool_actions=self.build_tool_actions,
            callbacks=self.panel_callbacks,
        )
        bar = assembly.panel_bar
        window.addToolBar(bar)
        window.resize(1100, 400)
        window.show()
        labels = bar.findChildren(QLabel, "toolbarStage")
        dividers = bar.findChildren(QFrame, "toolbarDivider")
        self.assertEqual(
            [label.text() for label in labels],
            ["Edit", "Structure", "Symbols", "Style"],
        )
        self.assertEqual(len(dividers), 3)
        row = labels[0].parentWidget()
        for width in (1100, row.minimumWidth(), 1100):
            with self.subTest(width=width):
                window.resize(width, 400)
                self.app.processEvents()
                self.app.processEvents()  # Let the toolbar adopt the new row height.
                expanded = width == 1100
                self.assertEqual(row.height(), 60 if expanded else 42)
                self.assertTrue(bar.rect().contains(row.geometry()))
                for widget in (*labels, *dividers):
                    self.assertEqual(widget.isVisible(), expanded)
                if not expanded:
                    select = row.findChild(QToolButton, "toolButton_select")
                    self.assertEqual(select.y(), 0)
                    continue
                for label, group in zip(labels, TOOLBAR_TOOL_GROUPS, strict=True):
                    first = row.findChild(QToolButton, f"toolButton_{group[0]}")
                    last = row.findChild(QToolButton, f"toolButton_{group[-1]}")
                    self.assertEqual(first.y(), 18)
                    self.assertEqual(label.alignment(), Qt.AlignmentFlag.AlignCenter)
                    self.assertEqual(label.x(), first.x())
                    self.assertEqual(label.geometry().right(), last.geometry().right())
                    self.assertGreaterEqual(label.width(), label.sizeHint().width())
                    self.assertGreaterEqual(label.height(), label.sizeHint().height())
                    self.assertLess(label.geometry().bottom(), first.y())
                for line, (left, right) in zip(dividers, pairwise(labels), strict=True):
                    self.assertLess(left.geometry().right(), line.x())
                    self.assertLess(line.geometry().right(), right.x())
                    self.assertTrue(row.rect().contains(line.geometry()))

    def test_build_panel_toolbar_wires_actions_inputs_and_buttons(self) -> None:
        window = _HarnessWindow()
        self.addCleanup(window.close)

        assembly = build_panel_toolbar(
            window,
            build_tool_actions=self.build_tool_actions,
            callbacks=self.panel_callbacks,
        )

        self.assertEqual(assembly.panel_bar.objectName(), "topRoleToolbar")
        self.assertEqual(
            assembly.panel_bar.iconSize(), QSize(TOOLBAR_ICON_SIZE, TOOLBAR_ICON_SIZE)
        )
        self.assertEqual(list(assembly.tool_actions), TOOLBAR_TOOL_ACTION_ORDER)
        self.assertTrue(assembly.tool_actions["bond"].isChecked())
        # Document/history/preview commands moved to the menu bar; the toolbar
        # keeps only drawing-related controls.
        for removed_name in (
            "export_xyz_button",
            "setup_sheet_button",
            "new_canvas_button",
            "open_button",
            "preview_panel_button",
            "undo_button",
            "redo_button",
        ):
            self.assertIsNone(
                assembly.panel_bar.findChild(QToolButton, removed_name),
                removed_name,
            )
        self.assertEqual(sum(a.isSeparator() for a in assembly.panel_bar.actions()), 0)
        self.assertEqual(
            self._toolbar_widgets(assembly.panel_bar),
            [
                "toolButton_select",
                "toolButton_delete",
                "toolButton_bond",
                "toolButton_benzene",
                "toolButton_text",
                "toolButton_arrow",
                "toolButton_line",
                "toolButton_ts_bracket",
                "toolButton_mark",
                "toolButton_orbital",
                "toolButton_note",
                "toolButton_shape",
                "toolButton_color",
                "toolButton_ring_fill",
            ],
        )
        primary_button_names = (
            "toolButton_select",
            "toolButton_text",
            "toolButton_bond",
            "toolButton_benzene",
            "toolButton_arrow",
            "toolButton_ts_bracket",
        )
        primary_buttons = [
            assembly.panel_bar.findChild(QToolButton, name)
            for name in primary_button_names
        ]
        self.assertEqual(
            [button.text() for button in primary_buttons],
            ["select", "text", "bond", "benzene", "arrow", "ts_bracket"],
        )
        self.assertTrue(
            all(
                button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
                and button.height() == 42
                for button in primary_buttons
            )
        )
        note_button = assembly.panel_bar.findChild(QToolButton, "toolButton_note")
        self.assertIsNotNone(note_button.menu())
        self.assertIs(note_button.defaultAction(), assembly.tool_actions["note"])
        # Each font option is previewed in its own family.
        font_actions = note_button.menu().actions()
        self.assertTrue(font_actions)
        self.assertTrue(
            all(action.font().family() == action.text() for action in font_actions)
        )
        self.assertEqual(assembly.panel_bar.findChildren(QLineEdit), [])
        self.assertIsNone(assembly.panel_bar.findChild(QLineEdit, "atomInput"))
        # Section labels belong to the options bar only.
        self.assertEqual(
            assembly.panel_bar.findChildren(QLabel, "toolbarSectionLabel"), []
        )

        window.save_canvas.assert_not_called()
        window.load_canvas.assert_not_called()
        window.setup_sheet.assert_not_called()
        removed_tooltips = {"Bond Length"}
        self.assertFalse(
            any(
                button.toolTip() in removed_tooltips
                for button in assembly.panel_bar.findChildren(QToolButton)
            )
        )
        window.set_bond_length.assert_not_called()

        # Flip, rotate, align and distribute live on the Select options bar.
        self.assertEqual(
            [
                button.objectName()
                for button in assembly.panel_bar.findChildren(QToolButton)
                if button.toolTip().startswith(("Flip", "Rotate"))
            ],
            [],
        )
