import os
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QLineEdit, QMessageBox, QToolButton

from chemvas.bootstrap.main_window import build_main_window
from chemvas.core.document_io import ChemvasDocument
from chemvas.ui.window.main_window_ports import active_canvas_for_window


class MainWindowPanelActionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        self.window = build_main_window()

    def tearDown(self) -> None:
        for canvas in self.window.tab_references.all_canvases():
            self.window.services.canvas_document_service.mark_clean(canvas)
        self.window.close()
        self.app.processEvents()

    def _find_button(
        self, *, tool_tip: str | None = None, object_name: str | None = None
    ) -> QToolButton:
        for button in self.window.findChildren(QToolButton):
            if tool_tip is not None and button.toolTip() != tool_tip:
                continue
            if object_name is not None and button.objectName() != object_name:
                continue
            return button
        raise AssertionError(
            f"Could not find button with tool_tip={tool_tip!r} object_name={object_name!r}"
        )

    def _find_action(self, text: str):
        for menu_action in self.window.menuBar().actions():
            menu = menu_action.menu()
            if menu is None:
                continue
            for action in menu.actions():
                if action.text() == text:
                    return action
        raise AssertionError(f"Could not find menu action with text={text!r}")

    def _find_line_edit(self, placeholder: str) -> QLineEdit:
        for widget in self.window.findChildren(QLineEdit):
            if widget.placeholderText() == placeholder:
                return widget
        raise AssertionError(
            f"Could not find line edit with placeholder={placeholder!r}"
        )

    def test_save_action_prefers_current_path_and_falls_back_to_save_as(self) -> None:
        save_action = self._find_action("Save")
        save_as_called = mock.Mock()
        save_path = mock.Mock()
        document_service = self.window.services.document_action_service

        self.window.services.canvas_document_service.set_file_path(
            active_canvas_for_window(self.window),
            "/tmp/existing.cdxml",
        )
        document_service.save_canvas_to_path = save_path
        document_service.save_canvas_as = save_as_called
        save_action.trigger()
        save_path.assert_called_once_with(
            self.window, "/tmp/existing.cdxml", canvas=None
        )
        save_as_called.assert_not_called()

        save_path.reset_mock()
        save_as_called.reset_mock()
        self.window.services.canvas_document_service.set_file_path(
            active_canvas_for_window(self.window), None
        )
        save_action.trigger()
        save_as_called.assert_called_once_with(self.window, canvas=None)
        save_path.assert_not_called()

    def test_save_as_action_uses_default_dialog_path_and_normalizes_extension(
        self,
    ) -> None:
        save_as_action = self._find_action("Save As...")
        self.window.services.canvas_document_service.set_file_path(
            active_canvas_for_window(self.window),
            "/tmp/current.cdxml",
        )
        save_path = mock.Mock()
        document_service = self.window.services.document_action_service

        with mock.patch(
            "chemvas.ui.window.main_window_document_action_service.QFileDialog.getSaveFileName",
            return_value=("/tmp/new-drawing", ""),
        ) as dialog:
            document_service.save_canvas_to_path = save_path
            save_as_action.trigger()

        dialog.assert_called_once()
        self.assertEqual(dialog.call_args.args[2], "/tmp/current.cdxml")
        canvas = active_canvas_for_window(self.window)
        save_path.assert_called_once_with(
            self.window,
            str(Path("/tmp/new-drawing.cdxml")),
            canvas=canvas,
            message_box=QMessageBox,
        )

    def test_load_menu_action_uses_dialog_path_and_handles_failure(self) -> None:
        from chemvas.shell.window_registry import open_windows

        load_action = self._find_action("Open...")
        input_path = os.path.abspath("/tmp/input.cdxml")
        original_canvas = active_canvas_for_window(self.window)
        state = (
            original_canvas.services.canvas_document_session_service.snapshot_state()
        )
        source_sha256 = "a" * 64
        existing = set(open_windows())

        with (
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.QFileDialog.getOpenFileName",
                return_value=("/tmp/input.cdxml", ""),
            ) as dialog,
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.read_desktop_cdxml_document",
                return_value=ChemvasDocument(
                    payload={}, state=state, source_sha256=source_sha256
                ),
            ) as read_document,
        ):
            load_action.trigger()

        spawned = [window for window in open_windows() if window not in existing]
        for window in spawned:
            self.addCleanup(window.close)

        dialog.assert_called_once()
        read_document.assert_called_once_with(input_path)
        # Menu Open reuses an actually empty, clean, unbound canvas.
        self.assertEqual(spawned, [])
        loaded_window = self.window
        self.assertIs(active_canvas_for_window(loaded_window), original_canvas)
        self.assertEqual(
            active_canvas_for_window(
                loaded_window
            ).runtime_state.document_metadata_state.file_path,
            input_path,
        )
        self.assertEqual(
            active_canvas_for_window(
                loaded_window
            ).runtime_state.document_metadata_state.source_sha256,
            source_sha256,
        )
        self.assertEqual(
            loaded_window.statusBar().currentMessage(),
            f"Opened: {Path(input_path).name}",
        )

        with (
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.QFileDialog.getOpenFileName",
                return_value=("/tmp/broken.cdxml", ""),
            ),
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.read_desktop_cdxml_document",
                side_effect=RuntimeError("bad file"),
            ),
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.QMessageBox.warning"
            ) as warning,
        ):
            self.window.services.canvas_document_service.set_file_path(
                active_canvas_for_window(self.window),
                "/tmp/previous.cdxml",
            )
            load_action.trigger()

        warning.assert_called_once_with(
            self.window, "Open Error", "Failed to open file:\nbad file"
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).runtime_state.document_metadata_state.file_path,
            "/tmp/previous.cdxml",
        )

        with (
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.QFileDialog.getOpenFileName",
                return_value=("/tmp/restore-broken.cdxml", ""),
            ),
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.read_desktop_cdxml_document",
                return_value=ChemvasDocument(
                    payload={}, state={"model": {}}, source_sha256=source_sha256
                ),
            ),
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.QMessageBox.warning"
            ) as warning,
        ):
            self.window.services.canvas_document_service.set_file_path(
                active_canvas_for_window(self.window),
                "/tmp/previous.cdxml",
            )
            load_action.trigger()

        warning.assert_called_once()
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).runtime_state.document_metadata_state.file_path,
            "/tmp/previous.cdxml",
        )

    def test_undo_redo_and_flip_controls_call_canvas_and_controllers(
        self,
    ) -> None:
        undo_action = self._find_action("Undo")
        redo_action = self._find_action("Redo")
        flip_h_button = self._find_button(object_name="flip_horizontal_button")
        flip_v_button = self._find_button(object_name="flip_vertical_button")

        active_canvas_for_window(self.window).undo = mock.Mock(
            side_effect=AssertionError("canvas undo wrapper should not run")
        )
        active_canvas_for_window(self.window).redo = mock.Mock(
            side_effect=AssertionError("canvas redo wrapper should not run")
        )
        history_service = active_canvas_for_window(
            self.window
        ).runtime_state.history_service
        history_service.undo = mock.Mock()
        history_service.redo = mock.Mock()
        active_canvas_for_window(self.window).flip_horizontal = mock.Mock(
            side_effect=AssertionError("canvas flip wrapper should not run")
        )
        active_canvas_for_window(self.window).flip_vertical = mock.Mock(
            side_effect=AssertionError("canvas flip wrapper should not run")
        )
        scene_transform = active_canvas_for_window(
            self.window
        ).services.scene_transform_controller
        scene_transform.has_transformable_selection = mock.Mock(return_value=True)
        scene_transform.flip_selected_items = mock.Mock()
        self.assertFalse(undo_action.isEnabled())
        self.assertFalse(redo_action.isEnabled())
        active_canvas_for_window(self.window).services.history_service.state.history = [
            object()
        ]
        active_canvas_for_window(
            self.window
        ).services.history_service.state.redo_stack = [object()]
        self.window.services.action_availability_service.update_action_availability(
            self.window
        )
        self.assertTrue(undo_action.isEnabled())
        self.assertTrue(redo_action.isEnabled())

        undo_action.trigger()
        redo_action.trigger()
        flip_h_button.click()
        flip_v_button.click()

        history_service.undo.assert_called_once_with()
        history_service.redo.assert_called_once_with()
        active_canvas_for_window(self.window).undo.assert_not_called()
        active_canvas_for_window(self.window).redo.assert_not_called()
        scene_transform.flip_selected_items.assert_has_calls(
            [
                mock.call(horizontal=True),
                mock.call(horizontal=False),
            ]
        )
        active_canvas_for_window(self.window).flip_horizontal.assert_not_called()
        active_canvas_for_window(self.window).flip_vertical.assert_not_called()
