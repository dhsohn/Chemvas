import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGraphicsRectItem,
    QPushButton,
)

from chemvas.bootstrap.main_window import build_main_window
from chemvas.ui.canvas.sheet_setup_access import set_sheet_setup_for, sheet_setup_for
from chemvas.ui.window.main_window_document_dialogs import (
    FigureExportOptions,
    SheetSetupSelection,
    prompt_export_options,
    prompt_sheet_setup,
    prompt_zoom_percent,
)
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    history_service_for_window,
)


class MainWindowDocumentDialogsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        self.window = build_main_window()

    def tearDown(self) -> None:
        document_service = self.window.services.canvas_document_service
        for canvas in self.window.tab_references.all_canvases():
            document_service.mark_clean(canvas)
        self.window.close()
        self.app.processEvents()

    def test_prompt_export_options_returns_selected_values_and_syncs_dpi(self) -> None:
        def drive_dialog(dialog: QDialog):
            self.assertEqual(dialog.windowTitle(), "Export Figure")

            format_combo = dialog.findChild(QComboBox, "exportFormatCombo")
            size_combo = dialog.findChild(QComboBox, "exportSizeCombo")
            scope_combo = dialog.findChild(QComboBox, "exportScopeCombo")
            background_combo = dialog.findChild(QComboBox, "exportBackgroundCombo")
            dpi_combo = dialog.findChild(QComboBox, "exportDpiCombo")
            editable_check = dialog.findChild(QCheckBox, "exportEditableSvgCheck")
            export_button = next(
                button
                for button in dialog.findChildren(QPushButton)
                if button.text() == "Export"
            )
            cancel_button = next(
                button
                for button in dialog.findChildren(QPushButton)
                if button.text() == "Cancel"
            )

            self.assertIsNotNone(format_combo)
            self.assertIsNotNone(size_combo)
            self.assertIsNotNone(scope_combo)
            self.assertIsNotNone(background_combo)
            self.assertIsNotNone(dpi_combo)
            self.assertIsNone(editable_check)
            self.assertFalse(dpi_combo.isEnabled())

            format_combo.setCurrentIndex(format_combo.findData("png"))
            self.assertTrue(dpi_combo.isEnabled())
            size_combo.setCurrentIndex(size_combo.findData("col2"))
            scope_combo.setCurrentIndex(scope_combo.findData("selection"))
            background_combo.setCurrentIndex(background_combo.findData("white"))
            dpi_combo.setCurrentIndex(dpi_combo.findData(600))

            self.assertEqual(export_button.text(), "Export")
            self.assertEqual(cancel_button.text(), "Cancel")
            export_button.click()
            return QDialog.DialogCode.Accepted

        with mock.patch(
            "chemvas.ui.window.main_window_document_dialogs.QDialog.exec",
            new=drive_dialog,
        ):
            options = prompt_export_options(self.window)

        self.assertEqual(
            options,
            FigureExportOptions(
                fmt="png",
                sizing="col2",
                scope="selection",
                dpi=600,
                background="white",
            ),
        )

    def test_export_limits_are_opt_in_and_default_options_are_unchanged(self) -> None:
        def drive_dialog(dialog: QDialog):
            for name in ("exportWidthSpin", "exportMaxHeightSpin", "exportMinFontSpin"):
                self.assertFalse(dialog.findChild(QDoubleSpinBox, name).isEnabled())
            for name in ("exportMaxHeightCheck", "exportMinFontCheck"):
                self.assertFalse(dialog.findChild(QCheckBox, name).isChecked())
            return QDialog.DialogCode.Accepted

        with mock.patch(
            "chemvas.ui.window.main_window_document_dialogs.QDialog.exec",
            new=drive_dialog,
        ):
            self.assertEqual(
                prompt_export_options(self.window),
                FigureExportOptions(
                    fmt="svg",
                    sizing="bond",
                    scope="sheet",
                    dpi=300,
                    background="transparent",
                ),
            )

    def test_export_custom_width_and_optional_limits_retain_fractional_values(self):
        def drive_dialog(dialog: QDialog):
            sizing = dialog.findChild(QComboBox, "exportSizeCombo")
            sizing.setCurrentIndex(sizing.findData("custom"))
            width = dialog.findChild(QDoubleSpinBox, "exportWidthSpin")
            self.assertTrue(width.isEnabled())
            width.setValue(83.75)
            for check, spin, value in (
                ("exportMaxHeightCheck", "exportMaxHeightSpin", 123.45),
                ("exportMinFontCheck", "exportMinFontSpin", 7.25),
            ):
                dialog.findChild(QCheckBox, check).setChecked(True)
                control = dialog.findChild(QDoubleSpinBox, spin)
                self.assertTrue(control.isEnabled())
                control.setValue(value)
            return QDialog.DialogCode.Accepted

        with mock.patch(
            "chemvas.ui.window.main_window_document_dialogs.QDialog.exec",
            new=drive_dialog,
        ):
            options = prompt_export_options(self.window)
        self.assertEqual(options.sizing, "custom")
        self.assertEqual(options.target_width_mm, 83.75)
        self.assertEqual(options.max_height_mm, 123.45)
        self.assertEqual(options.min_font_pt, 7.25)

    def test_export_font_check_disables_and_clears_unsupported_format_or_scope(self):
        def drive_dialog(dialog: QDialog):
            fmt = dialog.findChild(QComboBox, "exportFormatCombo")
            scope = dialog.findChild(QComboBox, "exportScopeCombo")
            check = dialog.findChild(QCheckBox, "exportMinFontCheck")
            font = dialog.findChild(QDoubleSpinBox, "exportMinFontSpin")
            for unsupported_fmt in ("pdf", "tiff"):
                fmt.setCurrentIndex(fmt.findData("svg"))
                check.setChecked(True)
                fmt.setCurrentIndex(fmt.findData(unsupported_fmt))
                self.assertFalse(check.isEnabled())
                self.assertFalse(check.isChecked())
                self.assertFalse(font.isEnabled())
            fmt.setCurrentIndex(fmt.findData("png"))
            self.assertTrue(check.isEnabled())
            check.setChecked(True)
            scope.setCurrentIndex(scope.findData("selection"))
            self.assertFalse(check.isEnabled())
            self.assertFalse(check.isChecked())
            self.assertFalse(font.isEnabled())
            return QDialog.DialogCode.Accepted

        with mock.patch(
            "chemvas.ui.window.main_window_document_dialogs.QDialog.exec",
            new=drive_dialog,
        ):
            self.assertIsNone(prompt_export_options(self.window).min_font_pt)

    def test_export_preset_ignores_previously_entered_custom_width(self):
        def drive_dialog(dialog: QDialog):
            sizing = dialog.findChild(QComboBox, "exportSizeCombo")
            sizing.setCurrentIndex(sizing.findData("custom"))
            dialog.findChild(QDoubleSpinBox, "exportWidthSpin").setValue(150)
            sizing.setCurrentIndex(sizing.findData("col1"))
            return QDialog.DialogCode.Accepted

        with mock.patch(
            "chemvas.ui.window.main_window_document_dialogs.QDialog.exec",
            new=drive_dialog,
        ):
            options = prompt_export_options(self.window)
        self.assertEqual(options.sizing, "col1")
        self.assertIsNone(options.target_width_mm)

    def test_prompt_sheet_setup_uses_current_settings_and_returns_confirmed_value(
        self,
    ) -> None:
        set_sheet_setup_for(active_canvas_for_window(self.window), "A4", "landscape")

        def drive_dialog(dialog: QDialog):
            self.assertEqual(dialog.windowTitle(), "Canvas Size")

            size_combo = dialog.findChild(QComboBox, "sheetSizeCombo")
            orientation_combo = dialog.findChild(QComboBox, "sheetOrientationCombo")
            ok_button = next(
                button
                for button in dialog.findChildren(QPushButton)
                if button.text() == "OK"
            )

            self.assertIsNotNone(size_combo)
            self.assertIsNotNone(orientation_combo)
            self.assertEqual(
                [size_combo.itemText(index) for index in range(size_combo.count())],
                [
                    "A0",
                    "A1",
                    "A2",
                    "A3",
                    "A4",
                    "A5",
                    "Letter",
                    "Legal",
                    "Tabloid",
                    "Custom",
                ],
            )
            self.assertEqual(size_combo.currentText(), "A4")
            self.assertEqual(orientation_combo.currentData(), "landscape")

            portrait_index = orientation_combo.findData("portrait")
            self.assertGreaterEqual(portrait_index, 0)
            orientation_combo.setCurrentIndex(portrait_index)
            ok_button.click()

            return QDialog.DialogCode.Accepted

        with mock.patch(
            "chemvas.ui.window.main_window_document_dialogs.QDialog.exec",
            new=drive_dialog,
        ):
            selection = prompt_sheet_setup(
                self.window,
                current_size="A4",
                current_orientation="landscape",
            )

        self.assertEqual(
            selection, SheetSetupSelection(size="A4", orientation="portrait")
        )

    def _choose_sheet_orientation(
        self, orientation: str, *, accepted: bool = True
    ) -> None:
        def drive_dialog(dialog: QDialog):
            combo = dialog.findChild(QComboBox, "sheetOrientationCombo")
            self.assertIsNotNone(combo)
            index = combo.findData(orientation)
            self.assertGreaterEqual(index, 0)
            combo.setCurrentIndex(index)
            if accepted:
                dialog.accept()
                return QDialog.DialogCode.Accepted
            dialog.reject()
            return QDialog.DialogCode.Rejected

        file_menu = next(
            menu
            for action in self.window.menuBar().actions()
            if (menu := action.menu()) is not None and menu.title() == "File"
        )
        canvas_size = next(
            action
            for action in file_menu.actions()
            if action.text() == "Canvas Size..."
        )
        with mock.patch(
            "chemvas.ui.window.main_window_document_dialogs.QDialog.exec",
            new=drive_dialog,
        ):
            canvas_size.trigger()

    def test_confirmed_sheet_change_updates_document_chrome_with_one_undo_step(
        self,
    ) -> None:
        canvas = active_canvas_for_window(self.window)
        services = self.window.services
        history = history_service_for_window(self.window).state
        before_history = (tuple(history.history), tuple(history.redo_stack))
        self.window.statusBar().showMessage("Keep this feedback")

        self._choose_sheet_orientation("portrait")

        self.assertEqual(sheet_setup_for(canvas), ("A4", "portrait", None))
        self.assertTrue(services.canvas_document_service.is_dirty(canvas))
        self.assertTrue(self.window.isWindowModified())
        self.assertEqual(
            self.window.tab_references.canvas_tabs.tabText(0), "● Canvas 1"
        )
        self.assertEqual(
            services.status_service.status_context_texts()["sheet"],
            "Canvas: ● Canvas 1",
        )
        self.assertEqual(self.window.statusBar().currentMessage(), "Keep this feedback")
        self.assertEqual(tuple(history.history[:-1]), before_history[0])
        self.assertEqual(len(history.history), len(before_history[0]) + 1)
        self.assertEqual(tuple(history.redo_stack), ())
        history_service_for_window(self.window).undo()
        self.assertEqual(sheet_setup_for(canvas), ("A4", "landscape", None))
        self.assertFalse(services.canvas_document_service.is_dirty(canvas))
        self.assertFalse(self.window.isWindowModified())
        self.assertEqual(tuple(history.history), before_history[0])
        self.assertEqual(self.window.statusBar().currentMessage(), "Keep this feedback")
        history_service_for_window(self.window).redo()
        self.assertEqual(sheet_setup_for(canvas), ("A4", "portrait", None))
        self.assertTrue(services.canvas_document_service.is_dirty(canvas))

    def test_sheet_change_chrome_tracks_saved_orientation_checkpoint(self) -> None:
        services = self.window.services
        canvas = active_canvas_for_window(self.window)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "portrait.cdxml")
            self._choose_sheet_orientation("portrait")
            self.assertTrue(
                services.document_action_service.save_canvas_to_path(self.window, path)
            )
            self.assertFalse(self.window.isWindowModified())

            self._choose_sheet_orientation("landscape")
            self.assertTrue(self.window.isWindowModified())
            self.assertTrue(services.canvas_document_service.is_dirty(canvas))

            self._choose_sheet_orientation("portrait")
            self.assertFalse(self.window.isWindowModified())
            self.assertFalse(services.canvas_document_service.is_dirty(canvas))
            self.assertEqual(
                services.status_service.status_context_texts()["sheet"],
                "Canvas: portrait.cdxml",
            )

    def test_same_sheet_settings_and_cancel_preserve_document_and_chrome(self) -> None:
        canvas = active_canvas_for_window(self.window)
        status = self.window.services.status_service
        before_document = (
            canvas.services.canvas_document_session_service.snapshot_state()
        )
        before_status = status.status_context_texts()
        before_title = self.window.windowTitle()
        for orientation, accepted in (("landscape", True), ("portrait", False)):
            with self.subTest(orientation=orientation, accepted=accepted):
                self._choose_sheet_orientation(orientation, accepted=accepted)
                self.assertEqual(
                    canvas.services.canvas_document_session_service.snapshot_state(),
                    before_document,
                )
                self.assertEqual(status.status_context_texts(), before_status)
                self.assertEqual(self.window.windowTitle(), before_title)
                self.assertFalse(self.window.isWindowModified())

    def test_export_remembers_last_accepted_format_and_cancel_preserves_it(self):
        for expected, choice, accepted in (
            ("svg", "png", True),
            ("png", "pdf", False),
            ("png", "tiff", True),
            ("tiff", "svg", False),
        ):
            with self.subTest(expected=expected, choice=choice):

                def drive_dialog(
                    dialog, expected=expected, choice=choice, accepted=accepted
                ):
                    combo = dialog.findChild(QComboBox, "exportFormatCombo")
                    self.assertEqual(combo.currentData(), expected)
                    dpi = dialog.findChild(QComboBox, "exportDpiCombo")
                    self.assertEqual(dpi.isEnabled(), expected in ("png", "tiff"))
                    combo.setCurrentIndex(combo.findData(choice))
                    return (
                        QDialog.DialogCode.Accepted
                        if accepted
                        else QDialog.DialogCode.Rejected
                    )

                with mock.patch(
                    "chemvas.ui.window.main_window_document_dialogs.QDialog.exec",
                    new=drive_dialog,
                ):
                    options = prompt_export_options(self.window)
                self.assertEqual(
                    options.fmt if options else None, choice if accepted else None
                )

    def _action_prompts(self):
        return (
            ("Export", "exportFormatCombo", self._prompt_export),
            ("OK", "sheetOrientationCombo", self._prompt_sheet),
            ("OK", None, self._prompt_zoom),
        )

    def _prompt_export(self) -> FigureExportOptions | None:
        scene = active_canvas_for_window(self.window).render_context.scene
        item = QGraphicsRectItem(0, 0, 100, 50)
        item.setData(0, "shape")
        scene.addItem(item)
        try:
            return prompt_export_options(self.window)
        finally:
            scene.removeItem(item)

    def _prompt_sheet(self):
        return prompt_sheet_setup(
            self.window, current_size="A4", current_orientation="landscape"
        )

    def _prompt_zoom(self):
        return prompt_zoom_percent(self.window, 100)

    @staticmethod
    def _drive(prompt, drive):
        with mock.patch(
            "chemvas.ui.window.main_window_document_dialogs.QDialog.exec", new=drive
        ):
            return prompt()

    @staticmethod
    def _button_roles(box: QDialogButtonBox):
        layout = box.layout()
        widgets = [layout.itemAt(index).widget() for index in range(layout.count())]
        return [box.buttonRole(w) for w in widgets if isinstance(w, QPushButton)]

    def test_action_buttons_use_native_button_box_order_labels_and_default(self):
        reference = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        native_roles = self._button_roles(reference)
        self.assertEqual(len(native_roles), 2)

        for accept_label, _focus, prompt in self._action_prompts():
            with self.subTest(accept_label=accept_label, prompt=prompt.__name__):

                def drive_dialog(dialog: QDialog, accept_label=accept_label):
                    boxes = dialog.findChildren(QDialogButtonBox)
                    self.assertEqual(len(boxes), 1)
                    box = boxes[0]
                    self.assertEqual(self._button_roles(box), native_roles)
                    by_text = {button.text(): button for button in box.buttons()}
                    self.assertEqual(set(by_text), {accept_label, "Cancel"})
                    self.assertEqual(
                        box.buttonRole(by_text[accept_label]),
                        QDialogButtonBox.ButtonRole.AcceptRole,
                    )
                    self.assertEqual(
                        box.buttonRole(by_text["Cancel"]),
                        QDialogButtonBox.ButtonRole.RejectRole,
                    )
                    self.assertTrue(by_text[accept_label].isDefault())
                    self.assertFalse(by_text["Cancel"].isDefault())
                    return QDialog.DialogCode.Rejected

                self.assertIsNone(self._drive(prompt, drive_dialog))

    def test_action_buttons_accept_and_cancel_through_the_button_box(self):
        for accept_label, _focus, prompt in self._action_prompts():
            for accepted in (True, False):
                with self.subTest(prompt=prompt.__name__, accepted=accepted):

                    def drive_dialog(
                        dialog: QDialog, accept_label=accept_label, accepted=accepted
                    ):
                        box = dialog.findChild(QDialogButtonBox)
                        label = accept_label if accepted else "Cancel"
                        next(b for b in box.buttons() if b.text() == label).click()
                        return QDialog.DialogCode(dialog.result())

                    result = self._drive(prompt, drive_dialog)
                    self.assertEqual(result is not None, accepted)

    def test_cancel_button_does_not_remember_export_options(self):
        runtime_state = self.window.runtime_state
        before = (runtime_state.last_export_format, runtime_state.last_export_options)

        def drive_dialog(dialog: QDialog):
            combo = dialog.findChild(QComboBox, "exportFormatCombo")
            combo.setCurrentIndex(combo.findData("png"))
            box = dialog.findChild(QDialogButtonBox)
            next(b for b in box.buttons() if b.text() == "Cancel").click()
            return QDialog.DialogCode(dialog.result())

        self.assertIsNone(self._drive(self._prompt_export, drive_dialog))
        self.assertEqual(
            (runtime_state.last_export_format, runtime_state.last_export_options),
            before,
        )

    def test_enter_accepts_and_escape_cancels_through_default_button(self):
        for _label, focus_name, prompt in self._action_prompts():
            if focus_name is None:
                continue
            for key, accepted in (
                (Qt.Key.Key_Return, True),
                (Qt.Key.Key_Enter, True),
                (Qt.Key.Key_Escape, False),
            ):
                with self.subTest(prompt=prompt.__name__, key=key.name):

                    def drive_dialog(dialog: QDialog, focus_name=focus_name, key=key):
                        dialog.show()
                        combo = dialog.findChild(QComboBox, focus_name)
                        combo.setFocus()
                        QTest.keyClick(combo, key)
                        return QDialog.DialogCode(dialog.result())

                    result = self._drive(prompt, drive_dialog)
                    self.assertEqual(result is not None, accepted)
