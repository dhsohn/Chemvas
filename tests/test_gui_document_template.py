import os
import tempfile
import unittest
from functools import partial
from json import dumps
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QEventLoop, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox, QToolButton

from chemvas.bootstrap.main_window import build_main_window
from chemvas.core.document_io import DiskBaseline
from chemvas.ui.canvas.canvas_mark_registry import mark_registry_for
from chemvas.ui.canvas.canvas_text_style_state import set_text_style_for
from chemvas.ui.canvas.canvas_tool_settings_state import set_tool_setting_for
from chemvas.ui.export.cdxml_document_writer import serialize_cdxml_document
from chemvas.ui.molecule.structure_mutation_access import (
    add_bond_between_points_for,
    add_bond_for,
)
from chemvas.ui.molecule.structure_payload_access import build_mol_export_payload_for
from chemvas.ui.scene.scene_decoration_access import (
    add_mark_for_atom_for,
    add_ts_bracket_from_points_for,
)
from chemvas.ui.window.main_window_config import TEMPLATE_ENTRY_SPECS, TOOL_HINTS
from chemvas.ui.window.main_window_ports import active_canvas_for_window
from tests.confirm_helpers import patch_confirmations
from tests.document_file_helpers import read_document, write_payload_text


class GuiDocumentAndTemplateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        self.window = build_main_window()
        self.window.show()
        active_canvas_for_window(self.window).setFocus()
        for patcher in patch_confirmations():
            patcher.start()
            self.addCleanup(patcher.stop)
        self._drain_events()

    def tearDown(self) -> None:
        for canvas in self.window.tab_references.all_canvases():
            self.window.services.canvas_document_service.mark_clean(canvas)
        self.window.close()
        self._drain_events()

    def _drain_events(self) -> None:
        # QTest.qWait without its sleep: nothing these tests wait for runs on a
        # timer longer than 0 ms.
        self.app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def _set_current_file_path(self, path: str | None) -> None:
        self.window.services.canvas_document_service.set_file_path(
            active_canvas_for_window(self.window),
            path,
        )

    def _current_file_path(self) -> str | None:
        return active_canvas_for_window(
            self.window
        ).runtime_state.document_metadata_state.file_path

    def _hover_scene_point(self, point: QPointF) -> None:
        viewport_pos = active_canvas_for_window(self.window).mapFromScene(point)
        QTest.mouseMove(active_canvas_for_window(self.window).viewport(), viewport_pos)
        self.app.processEvents()
        if active_canvas_for_window(
            self.window
        ).runtime_state.insert_state.template_active:
            active_canvas_for_window(
                self.window
            ).services.insert_controller.render_template_preview(point)
        self._drain_events()

    def _click_scene_point(self, point: QPointF) -> None:
        viewport_pos = active_canvas_for_window(self.window).mapFromScene(point)
        QTest.mouseClick(
            active_canvas_for_window(self.window).viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            viewport_pos,
        )
        self._drain_events()

    def _press_key(self, key: int, modifiers=None) -> None:
        if modifiers is None:
            modifiers = Qt.KeyboardModifier.NoModifier
        QTest.keyClick(active_canvas_for_window(self.window), key, modifiers)
        self._drain_events()

    def _template_handler(self, label: str):
        ring_size, style = next(
            (spec_ring_size, spec_style)
            for spec_label, spec_ring_size, spec_style in TEMPLATE_ENTRY_SPECS
            if spec_label == label
        )
        insert_controller = active_canvas_for_window(
            self.window
        ).services.insert_controller
        return lambda: insert_controller.begin_ring_template_insert(
            ring_size, style=style
        )

    def _document_actions(self):
        return self.window.services.document_action_service

    def _save_canvas_as_at(self, path: Path, *, during_serialize=None):
        """Save As to ``path``, optionally mutating it inside CDXML serialization."""

        def serialize(canvas, state):
            if during_serialize is not None:
                during_serialize()
            return serialize_cdxml_document(canvas, state)

        with (
            patch(
                "chemvas.ui.window.main_window_document_action_service.QFileDialog.getSaveFileName",
                return_value=(str(path), ""),
            ),
            patch(
                "chemvas.ui.export.cdxml_document_writer.serialize_cdxml_document",
                side_effect=serialize,
            ),
            patch(
                "chemvas.ui.window.main_window_document_action_service.QMessageBox.warning"
            ) as warning,
            patch(
                "chemvas.ui.window.main_window_document_action_service.QMessageBox.question",
                return_value=QMessageBox.StandardButton.No,
            ) as question,
        ):
            saved = self._document_actions().save_canvas_as(self.window)
        return saved, warning, question

    @staticmethod
    def _canvas_note_text(canvas) -> str:
        return "\n".join(
            item.toPlainText() for item in canvas.runtime_state.note_items()
        )

    def test_save_canvas_appends_extension_and_writes_document_payload(self) -> None:
        active_canvas_for_window(
            self.window
        ).services.structure_build_service.add_benzene_ring(QPointF(0.0, 0.0))
        active_canvas_for_window(self.window).services.note_controller.create_text_note(
            QPointF(60.0, 10.0), "Scheme"
        )
        add_mark_for_atom_for(
            active_canvas_for_window(self.window),
            0,
            QPointF(20.0, 20.0),
            kind="plus",
        )
        active_canvas_for_window(
            self.window
        ).services.scene_decoration_service.add_arrow(
            QPointF(-40.0, -20.0), QPointF(40.0, -20.0), "reaction"
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            raw_path = Path(temp_dir) / "example"
            saved_path = Path(f"{raw_path}.cdxml")
            with patch(
                "chemvas.ui.window.main_window_document_action_service.QFileDialog.getSaveFileName",
                return_value=(str(raw_path), ""),
            ):
                self._document_actions().save_canvas(self.window)

            self.assertTrue(saved_path.exists())
            document = read_document(saved_path)

        self.assertEqual(self._current_file_path(), str(saved_path))
        self.assertEqual(
            self.window.statusBar().currentMessage(), f"Saved: {Path(saved_path).name}"
        )
        self.assertEqual(len(document.state["ring_fills"]), 1)
        self.assertEqual(len(document.state["notes"]), 1)
        self.assertEqual(len(document.state["marks"]), 1)
        self.assertEqual(len(document.state["arrows"]), 1)
        self.assertIsNone(document.state["last_smiles_input"])

    def test_load_canvas_restores_document_and_resets_history(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "roundtrip.cdxml"
            active_canvas_for_window(
                self.window
            ).services.structure_build_service.add_benzene_ring(QPointF(0.0, 0.0))
            active_canvas_for_window(
                self.window
            ).services.note_controller.create_text_note(
                QPointF(75.0, 10.0), "Roundtrip"
            )
            add_mark_for_atom_for(
                active_canvas_for_window(self.window),
                0,
                QPointF(20.0, 20.0),
                kind="minus",
            )
            active_canvas_for_window(
                self.window
            ).services.scene_decoration_service.add_arrow(
                QPointF(-50.0, -10.0), QPointF(50.0, -10.0), "equilibrium"
            )
            active_canvas_for_window(
                self.window
            ).services.canvas_document_session_service.save_to_file(str(path))

            active_canvas_for_window(
                self.window
            ).services.canvas_scene_reset_service.clear_scene()
            active_canvas_for_window(
                self.window
            ).services.history_service.state.history = ["dirty"]
            active_canvas_for_window(
                self.window
            ).services.history_service.state.redo_stack = ["dirty"]

            active_canvas_for_window(
                self.window
            ).services.insert_controller.begin_ring_template_insert(6)

            with patch(
                "chemvas.ui.window.main_window_document_action_service.QFileDialog.getOpenFileName",
                return_value=(str(path), ""),
            ):
                self._document_actions().load_canvas(self.window)

        self.assertEqual(self._current_file_path(), str(path))
        self.assertEqual(
            self.window.statusBar().currentMessage(), f"Opened: {Path(path).name}"
        )
        self.assertEqual(
            len(active_canvas_for_window(self.window).runtime_state.ring_items()), 1
        )
        self.assertEqual(
            len(active_canvas_for_window(self.window).runtime_state.note_items()), 1
        )
        self.assertEqual(
            len(active_canvas_for_window(self.window).runtime_state.mark_items()), 1
        )
        self.assertEqual(
            len(active_canvas_for_window(self.window).runtime_state.arrow_items()), 1
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).services.history_service.state.history,
            [],
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).services.history_service.state.redo_stack,
            [],
        )

    def test_snapshot_restore_reapplies_saved_settings_before_recreating_items(
        self,
    ) -> None:
        saved_weight = 77
        geometry_controller = active_canvas_for_window(
            self.window
        ).services.geometry_controller
        tool_mode_controller = active_canvas_for_window(
            self.window
        ).services.tool_mode_controller
        geometry_controller.set_bond_length(28.0)
        tool_mode_controller.set_arrow_line_width(3.6)
        tool_mode_controller.set_arrow_head_scale(0.55)
        tool_mode_controller.set_orbital_phase_enabled(True)
        set_text_style_for(active_canvas_for_window(self.window), "text_font_size", 18)
        set_text_style_for(
            active_canvas_for_window(self.window), "text_font_weight", saved_weight
        )
        set_text_style_for(active_canvas_for_window(self.window), "text_italic", True)
        active_canvas_for_window(self.window).services.note_controller.create_text_note(
            QPointF(30.0, 15.0), "Styled"
        )
        active_canvas_for_window(
            self.window
        ).services.scene_decoration_service.add_arrow(
            QPointF(-40.0, 0.0), QPointF(40.0, 0.0), "arrow"
        )

        state = active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service.snapshot_state()

        geometry_controller.set_bond_length(16.0)
        tool_mode_controller.set_arrow_line_width(1.1)
        tool_mode_controller.set_arrow_head_scale(0.2)
        tool_mode_controller.set_orbital_phase_enabled(False)
        set_text_style_for(active_canvas_for_window(self.window), "text_font_size", 10)
        set_text_style_for(
            active_canvas_for_window(self.window), "text_font_weight", 24
        )
        set_text_style_for(active_canvas_for_window(self.window), "text_italic", False)
        active_canvas_for_window(
            self.window
        ).services.canvas_scene_reset_service.clear_scene()

        active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service.restore_state(state)

        self.assertAlmostEqual(
            active_canvas_for_window(self.window).renderer.style.bond_length_px, 28.0
        )
        self.assertAlmostEqual(tool_mode_controller.get_arrow_line_width(), 3.6)
        self.assertAlmostEqual(tool_mode_controller.get_arrow_head_scale(), 0.55)
        self.assertTrue(
            active_canvas_for_window(
                self.window
            ).runtime_state.tool_settings_state.orbital_phase_enabled
        )
        note_items = active_canvas_for_window(self.window).runtime_state.note_items()
        self.assertEqual(len(note_items), 1)
        restored_font = note_items[0].font()
        self.assertEqual(restored_font.pointSize(), 18)
        self.assertEqual(restored_font.weight(), saved_weight)
        self.assertTrue(restored_font.italic())
        arrow_items = active_canvas_for_window(self.window).runtime_state.arrow_items()
        self.assertEqual(len(arrow_items), 1)
        self.assertAlmostEqual(arrow_items[0].pen().widthF(), 3.6)

    def test_snapshot_restore_preserves_atom_bound_mark_offsets(self) -> None:
        atom_id = active_canvas_for_window(
            self.window
        ).services.canvas_atom_mutation_service.add_atom("C", 12.0, -8.0)
        add_mark_for_atom_for(
            active_canvas_for_window(self.window),
            atom_id,
            QPointF(42.0, -20.0),
            kind="minus",
        )

        state = active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service.snapshot_state()
        self.assertEqual(len(state["marks"]), 1)
        saved_mark = state["marks"][0]

        active_canvas_for_window(
            self.window
        ).services.canvas_scene_reset_service.clear_scene()
        active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service.restore_state(state)

        marks_by_atom = mark_registry_for(active_canvas_for_window(self.window)).by_atom
        self.assertIn(atom_id, marks_by_atom)
        self.assertEqual(len(marks_by_atom[atom_id]), 1)
        restored_mark = marks_by_atom[atom_id][0]
        restored_data = restored_mark.data(1) or {}
        self.assertEqual(restored_data.get("kind"), "minus")
        self.assertEqual(restored_data.get("atom_id"), atom_id)
        self.assertAlmostEqual(restored_data.get("dx"), saved_mark["dx"])
        self.assertAlmostEqual(restored_data.get("dy"), saved_mark["dy"])
        restored_center = active_canvas_for_window(
            self.window
        ).services.scene_decoration_build_service.mark_center(restored_mark)
        self.assertAlmostEqual(restored_center.x(), saved_mark["x"])
        self.assertAlmostEqual(restored_center.y(), saved_mark["y"])

    def test_snapshot_restore_rebuilds_orbital_metadata_from_restored_settings(
        self,
    ) -> None:
        geometry_controller = active_canvas_for_window(
            self.window
        ).services.geometry_controller
        tool_mode_controller = active_canvas_for_window(
            self.window
        ).services.tool_mode_controller
        geometry_controller.set_bond_length(28.0)
        tool_mode_controller.set_orbital_phase_enabled(True)
        set_tool_setting_for(
            active_canvas_for_window(self.window), "active_orbital_type", "p"
        )
        active_canvas_for_window(
            self.window
        ).services.scene_decoration_service.add_orbital(QPointF(18.0, -12.0))
        orbital = active_canvas_for_window(self.window).runtime_state.orbital_items()[0]
        orbital.apply_orbital_state({"scale": 1.35, "rotation": 22.0})

        state = active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service.snapshot_state()

        geometry_controller.set_bond_length(16.0)
        tool_mode_controller.set_orbital_phase_enabled(False)
        active_canvas_for_window(
            self.window
        ).services.canvas_scene_reset_service.clear_scene()

        active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service.restore_state(state)

        orbital_items = active_canvas_for_window(
            self.window
        ).runtime_state.orbital_items()
        self.assertEqual(len(orbital_items), 1)
        restored = orbital_items[0]
        data = restored.data(1) or {}
        center = data.get("center")
        meta = restored.data(2) or {}
        self.assertTrue(
            active_canvas_for_window(
                self.window
            ).runtime_state.tool_settings_state.orbital_phase_enabled
        )
        self.assertEqual(meta.get("kind"), "p")
        self.assertAlmostEqual(
            active_canvas_for_window(self.window).renderer.style.bond_length_px, 28.0
        )
        self.assertAlmostEqual(data.get("base_handle_dist"), 22.4)
        self.assertAlmostEqual(center.x(), 18.0)
        self.assertAlmostEqual(center.y(), -12.0)
        self.assertAlmostEqual(restored.scale(), 1.35)
        self.assertAlmostEqual(restored.rotation(), 22.0)
        self.assertIs(restored.scene(), active_canvas_for_window(self.window).scene())

    def test_save_canvas_writes_only_active_canvas_state(self) -> None:
        add_bond_between_points_for(
            active_canvas_for_window(self.window),
            QPointF(-20.0, 0.0),
            QPointF(20.0, 0.0),
        )
        first_canvas_state = active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service.snapshot_state()

        self.window.services.canvas_document_service.new_canvas(self.window)
        active_canvas_for_window(
            self.window
        ).services.structure_build_service.add_benzene_ring(QPointF(0.0, 0.0))
        active_state = active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service.snapshot_state()

        with tempfile.TemporaryDirectory() as temp_dir:
            raw_path = Path(temp_dir) / "canvas"
            saved_path = Path(f"{raw_path}.cdxml")
            with patch(
                "chemvas.ui.window.main_window_document_action_service.QFileDialog.getSaveFileName",
                return_value=(str(raw_path), ""),
            ):
                self._document_actions().save_canvas(self.window)

            document = read_document(saved_path)

        self.assertNotIn("sheets", document.state)
        self.assertEqual(
            len(document.state["ring_fills"]), len(active_state["ring_fills"])
        )
        self.assertNotEqual(document.state["model"], first_canvas_state["model"])

    def test_load_canvas_rejects_workbook_payload(self) -> None:
        add_bond_between_points_for(
            active_canvas_for_window(self.window),
            QPointF(-20.0, 0.0),
            QPointF(20.0, 0.0),
        )
        original_state = active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service.snapshot_state()

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "workbook.cdxml"
            path.write_text(
                dumps(
                    {
                        "type": "chemvas",
                        "version": 2,
                        "state": {
                            "active_sheet_index": 1,
                            "sheets": [
                                {
                                    "name": "Reactant Canvas",
                                    "kind": "canvas",
                                    "content": original_state,
                                },
                                {
                                    "name": "Product Canvas",
                                    "kind": "canvas",
                                    "content": original_state,
                                },
                            ],
                        },
                    }
                ),
                encoding="utf-8",
            )
            with (
                patch(
                    "chemvas.ui.window.main_window_document_action_service.QFileDialog.getOpenFileName",
                    return_value=(str(path), ""),
                ),
                patch(
                    "chemvas.ui.window.main_window_document_action_service.QMessageBox.warning"
                ) as warning,
            ):
                self._document_actions().load_canvas(self.window)

        warning.assert_called_once()
        self.assertEqual(self.window.tab_references.canvas_count(), 1)
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).services.canvas_document_session_service.snapshot_state(),
            original_state,
        )

    def test_save_canvas_cancel_keeps_current_path_and_status_message(self) -> None:
        self._set_current_file_path(None)
        self.window.statusBar().showMessage("Idle")

        with patch(
            "chemvas.ui.window.main_window_document_action_service.QFileDialog.getSaveFileName",
            return_value=("", ""),
        ):
            self._document_actions().save_canvas(self.window)

        self.assertIsNone(self._current_file_path())
        self.assertEqual(self.window.statusBar().currentMessage(), "Idle")

    def test_save_canvas_reuses_current_path_without_opening_dialog(self) -> None:
        current_path = "/tmp/existing.cdxml"
        expected_path = os.path.abspath(current_path)
        self._set_current_file_path(current_path)
        doc_service = active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service

        with (
            patch.object(doc_service, "save_to_file", return_value=[]) as save_mock,
            patch(
                "chemvas.ui.window.main_window_document_action_service.QFileDialog.getSaveFileName"
            ) as dialog_mock,
            # This fixture binds a path without loading verified file bytes.
            patch(
                "chemvas.ui.window.main_window_document_action_service.QMessageBox.question",
                return_value=QMessageBox.StandardButton.Yes,
            ) as overwrite_question,
        ):
            self.assertFalse(
                hasattr(active_canvas_for_window(self.window), "save_to_file")
            )
            self._document_actions().save_canvas(self.window)

        # The bound path did not exist when the user consented to replace it.
        save_mock.assert_called_once_with(
            os.path.realpath(expected_path), baseline=DiskBaseline(None)
        )
        dialog_mock.assert_not_called()
        overwrite_question.assert_called_once()
        self.assertEqual(overwrite_question.call_args.args[1], "File Changed")
        self.assertIn(
            "no verified saved-file baseline", overwrite_question.call_args.args[2]
        )
        self.assertEqual(self._current_file_path(), expected_path)
        self.assertEqual(
            self.window.statusBar().currentMessage(),
            f"Saved: {Path(expected_path).name}",
        )

    def test_save_canvas_as_updates_current_path_and_status_message(self) -> None:
        add_bond_between_points_for(
            active_canvas_for_window(self.window),
            QPointF(-20.0, 0.0),
            QPointF(20.0, 0.0),
        )
        self._set_current_file_path("/tmp/original.cdxml")

        with tempfile.TemporaryDirectory() as temp_dir:
            raw_path = Path(temp_dir) / "renamed"
            saved_path = Path(f"{raw_path}.cdxml")
            with patch(
                "chemvas.ui.window.main_window_document_action_service.QFileDialog.getSaveFileName",
                return_value=(str(raw_path), ""),
            ):
                self._document_actions().save_canvas_as(self.window)

            self.assertTrue(saved_path.exists())

        self.assertEqual(self._current_file_path(), str(saved_path))
        self.assertEqual(
            self.window.statusBar().currentMessage(), f"Saved: {Path(saved_path).name}"
        )

    def test_save_canvas_as_cancel_keeps_current_path_and_status_message(self) -> None:
        self._set_current_file_path("/tmp/original.cdxml")
        self.window.statusBar().showMessage("Idle")

        with patch(
            "chemvas.ui.window.main_window_document_action_service.QFileDialog.getSaveFileName",
            return_value=("", ""),
        ):
            self._document_actions().save_canvas_as(self.window)

        self.assertEqual(self._current_file_path(), "/tmp/original.cdxml")
        self.assertEqual(self.window.statusBar().currentMessage(), "Idle")

    def test_save_canvas_as_failure_warns_and_preserves_current_path(self) -> None:
        self._set_current_file_path("/tmp/original.cdxml")
        self.window.statusBar().showMessage("Before save as")
        doc_service = active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service

        with tempfile.TemporaryDirectory() as temp_dir:
            dialog_path = str(Path(temp_dir) / "renamed.cdxml")
            # Absent Save As targets are baselined before serialization.
            attempted_path = os.path.realpath(os.path.abspath(dialog_path))
            with (
                patch(
                    "chemvas.ui.window.main_window_document_action_service.QFileDialog.getSaveFileName",
                    return_value=(dialog_path, ""),
                ),
                patch.object(
                    doc_service, "save_to_file", side_effect=OSError("disk full")
                ) as save_mock,
                patch(
                    "chemvas.ui.window.main_window_document_action_service.QMessageBox.warning"
                ) as warning,
            ):
                self.assertFalse(
                    hasattr(active_canvas_for_window(self.window), "save_to_file")
                )
                self._document_actions().save_canvas_as(self.window)

        save_mock.assert_called_once_with(attempted_path, baseline=DiskBaseline(None))
        warning.assert_called_once_with(
            self.window,
            "Save Error",
            'Chemvas could not save "renamed.cdxml". disk full. Your drawing is still '
            "open; choose File > Save As to save it somewhere else.",
        )
        self.assertEqual(self._current_file_path(), "/tmp/original.cdxml")
        self.assertEqual(self.window.statusBar().currentMessage(), "Before save as")

    def test_save_canvas_as_refuses_a_target_written_during_serialization(
        self,
    ) -> None:
        changed = (
            "This file changed outside Chemvas while it was being saved.\n"
            "Chemvas did not replace it, and your drawing is unchanged.\n"
            "Choose Save As and use a new name to keep both versions."
        )

        for name, original, external in (
            ("new.cdxml", None, b"created while Chemvas was serializing"),
            ("existing.cdxml", b"ORIGINAL", b"replaced while Chemvas was serializing"),
        ):
            with self.subTest(name=name):
                self._set_current_file_path("/tmp/original.cdxml")
                self.window.statusBar().showMessage("Before save as")
                canvas = active_canvas_for_window(self.window)
                session = canvas.services.canvas_document_session_service
                before = session.snapshot_state()

                with tempfile.TemporaryDirectory() as temp_dir:
                    saved_path = Path(temp_dir) / name
                    if original is not None:
                        saved_path.write_bytes(original)
                    saved, warning, question = self._save_canvas_as_at(
                        saved_path,
                        during_serialize=partial(saved_path.write_bytes, external),
                    )

                    self.assertFalse(saved)
                    self.assertEqual(saved_path.read_bytes(), external)
                    self.assertEqual(os.listdir(temp_dir), [name])

                question.assert_not_called()
                warning.assert_called_once_with(self.window, "File Changed", changed)
                self.assertEqual(self._current_file_path(), "/tmp/original.cdxml")
                self.assertEqual(
                    self.window.statusBar().currentMessage(), "Before save as"
                )
                self.assertEqual(session.snapshot_state(), before)

    def test_save_canvas_as_writes_a_stable_absent_or_existing_target(self) -> None:
        for kind in ("absent", "existing"):
            with self.subTest(kind=kind):
                self._set_current_file_path("/tmp/original.cdxml")
                self.window.statusBar().showMessage("Before save as")
                with tempfile.TemporaryDirectory() as temp_dir:
                    saved_path = Path(temp_dir) / "stable.cdxml"
                    original = b"ORIGINAL"
                    if kind == "existing":
                        saved_path.write_bytes(original)
                    saved, warning, question = self._save_canvas_as_at(saved_path)

                    self.assertTrue(saved)
                    self.assertTrue(saved_path.is_file())
                    if kind == "existing":
                        self.assertNotEqual(saved_path.read_bytes(), original)
                    document = read_document(saved_path)
                    self.assertIn("model", document.state)
                    self.assertEqual(os.listdir(temp_dir), ["stable.cdxml"])
                    self.assertEqual(self._current_file_path(), str(saved_path))
                    self.assertEqual(
                        self.window.statusBar().currentMessage(),
                        f"Saved: {Path(saved_path).name}",
                    )
                question.assert_not_called()
                warning.assert_not_called()

    def test_load_canvas_cancel_keeps_current_path_and_status_message(self) -> None:
        self._set_current_file_path("/tmp/original.cdxml")
        self.window.statusBar().showMessage("Idle")

        with patch(
            "chemvas.ui.window.main_window_document_action_service.QFileDialog.getOpenFileName",
            return_value=("", ""),
        ):
            self._document_actions().load_canvas(self.window)

        self.assertEqual(self._current_file_path(), "/tmp/original.cdxml")
        self.assertEqual(self.window.statusBar().currentMessage(), "Idle")

    def test_save_canvas_failure_warns_and_preserves_current_path(self) -> None:
        self._set_current_file_path("/tmp/original.cdxml")
        self.window.statusBar().showMessage("Before save")
        attempted_path = os.path.realpath("/tmp/original.cdxml")
        doc_service = active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service

        with (
            patch.object(
                doc_service, "save_to_file", side_effect=OSError("disk full")
            ) as save_mock,
            # Reach the write failure after consenting to this unverified path.
            patch(
                "chemvas.ui.window.main_window_document_action_service.QMessageBox.question",
                return_value=QMessageBox.StandardButton.Yes,
            ) as overwrite_question,
            patch(
                "chemvas.ui.window.main_window_document_action_service.QMessageBox.warning"
            ) as warning,
        ):
            self.assertFalse(
                hasattr(active_canvas_for_window(self.window), "save_to_file")
            )
            self._document_actions().save_canvas(self.window)

        save_mock.assert_called_once_with(attempted_path, baseline=DiskBaseline(None))
        overwrite_question.assert_called_once()
        self.assertEqual(overwrite_question.call_args.args[1], "File Changed")
        self.assertIn(
            "no verified saved-file baseline", overwrite_question.call_args.args[2]
        )
        warning.assert_called_once_with(
            self.window,
            "Save Error",
            'Chemvas could not save "original.cdxml". disk full. Your drawing is still '
            "open; choose File > Save As to save it somewhere else.",
        )
        self.assertEqual(self._current_file_path(), "/tmp/original.cdxml")
        self.assertEqual(self.window.statusBar().currentMessage(), "Before save")

    def test_load_canvas_failure_warns_and_preserves_existing_scene(self) -> None:
        active_canvas_for_window(
            self.window
        ).services.structure_build_service.add_benzene_ring(QPointF(0.0, 0.0))
        active_canvas_for_window(self.window).services.note_controller.create_text_note(
            QPointF(75.0, 10.0), "Keep me"
        )
        active_canvas_for_window(self.window).services.history_service.state.history = [
            "keep-history"
        ]
        active_canvas_for_window(
            self.window
        ).services.history_service.state.redo_stack = ["keep-redo"]
        self._set_current_file_path("/tmp/original.cdxml")
        self.window.statusBar().showMessage("Before load")

        with tempfile.TemporaryDirectory() as temp_dir:
            invalid_path = Path(temp_dir) / "invalid.cdxml"
            write_payload_text(invalid_path, dumps({"state": {}}), encoding="utf-8")

            with (
                patch(
                    "chemvas.ui.window.main_window_document_action_service.QFileDialog.getOpenFileName",
                    return_value=(str(invalid_path), ""),
                ),
                patch(
                    "chemvas.ui.window.main_window_document_action_service.QMessageBox.warning"
                ) as warning,
            ):
                self._document_actions().load_canvas(self.window)

        warning.assert_called_once_with(
            self.window,
            "Open Error",
            "Failed to open file:\nInvalid Chemvas file. version must be an integer.",
        )
        self.assertEqual(self._current_file_path(), "/tmp/original.cdxml")
        self.assertEqual(self.window.statusBar().currentMessage(), "Before load")
        self.assertEqual(
            len(active_canvas_for_window(self.window).runtime_state.ring_items()), 1
        )
        self.assertEqual(
            len(active_canvas_for_window(self.window).runtime_state.note_items()), 1
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).services.history_service.state.history,
            ["keep-history"],
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).services.history_service.state.redo_stack,
            ["keep-redo"],
        )

    def test_regular_template_preview_reuses_existing_preview_items(self) -> None:
        self._template_handler("Cyclopropane")()
        self.assertTrue(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_active
        )

        self._hover_scene_point(QPointF(-30.0, 0.0))
        self.assertEqual(
            len(
                active_canvas_for_window(
                    self.window
                ).runtime_state.insert_state.template_preview_lines
            ),
            3,
        )
        self.assertEqual(
            len(
                active_canvas_for_window(
                    self.window
                ).runtime_state.insert_state.template_preview_dots
            ),
            3,
        )
        preview_lines = list(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_preview_lines
        )
        first_line_before = preview_lines[0].line()

        self._hover_scene_point(QPointF(30.0, 20.0))

        self.assertEqual(
            len(
                active_canvas_for_window(
                    self.window
                ).runtime_state.insert_state.template_preview_lines
            ),
            3,
        )
        self.assertEqual(
            len(
                active_canvas_for_window(
                    self.window
                ).runtime_state.insert_state.template_preview_dots
            ),
            3,
        )
        self.assertIs(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_preview_lines[0],
            preview_lines[0],
        )
        self.assertNotEqual(
            active_canvas_for_window(self.window)
            .runtime_state.insert_state.template_preview_lines[0]
            .line(),
            first_line_before,
        )

    def test_large_regular_template_preview_uses_requested_ring_size(self) -> None:
        for label, ring_size in (("Cycloheptane", 7), ("Cyclooctane", 8)):
            with self.subTest(label=label):
                self._template_handler(label)()
                self.assertTrue(
                    active_canvas_for_window(
                        self.window
                    ).runtime_state.insert_state.template_active
                )
                self.assertEqual(
                    active_canvas_for_window(
                        self.window
                    ).runtime_state.insert_state.template_ring_size,
                    ring_size,
                )
                self.assertEqual(
                    active_canvas_for_window(
                        self.window
                    ).runtime_state.insert_state.template_ring_style,
                    "regular",
                )

                self._hover_scene_point(QPointF(20.0, 20.0))

                self.assertEqual(
                    len(
                        active_canvas_for_window(
                            self.window
                        ).runtime_state.insert_state.template_preview_lines
                    ),
                    ring_size,
                )
                self.assertEqual(
                    len(
                        active_canvas_for_window(
                            self.window
                        ).runtime_state.insert_state.template_preview_dots
                    ),
                    ring_size,
                )
                active_canvas_for_window(
                    self.window
                ).services.insert_controller.cancel_template_insert()

    def test_regular_template_commit_on_bond_merges_existing_endpoints(self) -> None:
        add_bond_between_points_for(
            active_canvas_for_window(self.window),
            QPointF(-20.0, 0.0),
            QPointF(20.0, 0.0),
        )
        canvas = active_canvas_for_window(self.window)
        before_atom_count = len(active_canvas_for_window(self.window).model.atoms)
        before_bond_count = sum(
            1
            for bond in active_canvas_for_window(self.window).model.bonds
            if bond is not None
        )
        before_ring_count = len(canvas.runtime_state.ring_items())

        self._template_handler("Cyclobutane")()
        self._hover_scene_point(QPointF(0.0, 0.0))
        self.assertEqual(
            len(
                active_canvas_for_window(
                    self.window
                ).runtime_state.insert_state.template_preview_lines
            ),
            4,
        )

        state = canvas.runtime_state.insert_state
        previous_preview = list(state.template_preview_items)
        self.assertTrue(previous_preview)
        self._click_scene_point(QPointF(0.0, 0.0))

        self.assertTrue(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_active
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_ring_size,
            4,
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_ring_style,
            "regular",
        )
        # Native mouse moves can already have redrawn the next preview while
        # the click helper drains events. The committed preview must be gone.
        self.assertTrue(all(item.scene() is None for item in previous_preview))
        document_after_commit = (
            canvas.services.canvas_document_session_service.snapshot_state()
        )
        history = canvas.runtime_state.history_service.state
        stacks_after_commit = (tuple(history.history), tuple(history.redo_stack))
        point = canvas.mapFromScene(QPointF(100.0, 80.0))
        self.app.sendEvent(
            canvas.viewport(),
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(point),
                QPointF(canvas.viewport().mapToGlobal(point)),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        self.assertEqual(len(state.template_preview_lines), 4)
        self.assertEqual(len(state.template_preview_dots), 4)
        self.assertTrue(
            all(item.scene() is canvas.scene() for item in state.template_preview_items)
        )
        self.assertEqual(
            canvas.services.canvas_document_session_service.snapshot_state(),
            document_after_commit,
        )
        self.assertEqual(
            (tuple(history.history), tuple(history.redo_stack)), stacks_after_commit
        )
        self.assertEqual(
            len(active_canvas_for_window(self.window).model.atoms),
            before_atom_count + 2,
        )
        self.assertEqual(
            sum(
                1
                for bond in active_canvas_for_window(self.window).model.bonds
                if bond is not None
            ),
            before_bond_count + 3,
        )
        self.assertEqual(len(canvas.runtime_state.ring_items()), before_ring_count + 1)
        added_ring = canvas.runtime_state.ring_items()[-1]
        added_ring_atom_ids = added_ring.data(2)
        self.assertIsInstance(added_ring_atom_ids, list)
        self.assertEqual(len(added_ring_atom_ids), 4)

        canvas.runtime_state.history_service.undo()
        self.assertEqual(len(canvas.runtime_state.ring_items()), before_ring_count)

        canvas.runtime_state.history_service.redo()
        self.assertEqual(len(canvas.runtime_state.ring_items()), before_ring_count + 1)
        self.assertIs(canvas.runtime_state.ring_items()[-1], added_ring)
        self.assertEqual(added_ring.data(2), added_ring_atom_ids)
        added_color = added_ring.brush().color().name()
        added_alpha = added_ring.brush().color().alphaF()

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "attached-template.cdxml"
            canvas.services.canvas_document_session_service.save_to_file(str(path))
            document = read_document(path)
            self.assertEqual(len(document.state["ring_fills"]), 1)
            self.assertEqual(
                document.state["ring_fills"][0]["atom_ids"], added_ring_atom_ids
            )
            canvas.services.canvas_scene_reset_service.clear_scene()
            canvas.services.canvas_document_session_service.restore_state(
                document.state
            )

        self.assertEqual(len(canvas.runtime_state.ring_items()), 1)
        restored_ring = canvas.runtime_state.ring_items()[0]
        self.assertEqual(restored_ring.data(2), added_ring_atom_ids)
        self.assertEqual(restored_ring.brush().color().name(), added_color)
        self.assertAlmostEqual(restored_ring.brush().color().alphaF(), added_alpha)

    def test_chair_template_commit_on_ring_bond_places_new_atoms_outside_existing_ring(
        self,
    ) -> None:
        active_canvas_for_window(
            self.window
        ).services.structure_build_service.add_benzene_ring(QPointF(0.0, 0.0))
        canvas = active_canvas_for_window(self.window)
        ring_item = active_canvas_for_window(self.window).runtime_state.ring_items()[0]
        before_ring_count = len(canvas.runtime_state.ring_items())
        original_polygon = ring_item.polygon()
        ring_atom_ids = ring_item.data(2)
        self.assertIsInstance(ring_atom_ids, list)
        original_atom_ids = set(active_canvas_for_window(self.window).model.atoms)
        bond_id = active_canvas_for_window(
            self.window
        ).services.graph_service.bond_id_between(ring_atom_ids[0], ring_atom_ids[1])
        self.assertIsNotNone(bond_id)
        atom_a = active_canvas_for_window(self.window).model.atoms[ring_atom_ids[0]]
        atom_b = active_canvas_for_window(self.window).model.atoms[ring_atom_ids[1]]
        midpoint = QPointF((atom_a.x + atom_b.x) / 2.0, (atom_a.y + atom_b.y) / 2.0)

        self._template_handler("Cyclohexane (Chair)")()
        self._hover_scene_point(midpoint)
        self.assertEqual(
            len(
                active_canvas_for_window(
                    self.window
                ).runtime_state.insert_state.template_preview_lines
            ),
            6,
        )

        self._click_scene_point(midpoint)

        self.assertTrue(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_active
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_ring_size,
            6,
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_ring_style,
            "chair",
        )
        new_atom_ids = (
            set(active_canvas_for_window(self.window).model.atoms) - original_atom_ids
        )
        self.assertEqual(len(new_atom_ids), 4)
        for atom_id in new_atom_ids:
            atom = active_canvas_for_window(self.window).model.atoms[atom_id]
            self.assertFalse(
                original_polygon.containsPoint(
                    QPointF(atom.x, atom.y), Qt.FillRule.WindingFill
                ),
            )
        self.assertEqual(len(canvas.runtime_state.ring_items()), before_ring_count + 1)
        chair_ring = canvas.runtime_state.ring_items()[-1]
        chair_atom_ids = chair_ring.data(2)
        self.assertIsInstance(chair_atom_ids, list)
        self.assertEqual(len(chair_atom_ids), 6)

        canvas.runtime_state.history_service.undo()
        self.assertEqual(len(canvas.runtime_state.ring_items()), before_ring_count)

        canvas.runtime_state.history_service.redo()
        self.assertEqual(len(canvas.runtime_state.ring_items()), before_ring_count + 1)
        self.assertIs(canvas.runtime_state.ring_items()[-1], chair_ring)
        self.assertEqual(chair_ring.data(2), chair_atom_ids)

    def test_escape_cancels_template_insert_and_prevents_commit(self) -> None:
        self._template_handler("Cyclopropane")()
        self._hover_scene_point(QPointF(25.0, 10.0))
        preview_items = list(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_preview_items
        )

        self.assertTrue(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_active
        )
        self.assertGreater(len(preview_items), 0)

        self._press_key(Qt.Key.Key_Escape)
        atom_count_before = len(active_canvas_for_window(self.window).model.atoms)
        bond_count_before = sum(
            1
            for bond in active_canvas_for_window(self.window).model.bonds
            if bond is not None
        )
        active_canvas_for_window(
            self.window
        ).services.insert_controller.commit_template_insert(QPointF(25.0, 10.0))

        self.assertFalse(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_active
        )
        self.assertIsNone(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_ring_size
        )
        self.assertIsNone(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_ring_style
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_preview_items,
            [],
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_preview_lines,
            [],
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).runtime_state.insert_state.template_preview_dots,
            [],
        )
        self.assertEqual(
            len(active_canvas_for_window(self.window).model.atoms), atom_count_before
        )
        self.assertEqual(
            sum(
                1
                for bond in active_canvas_for_window(self.window).model.bonds
                if bond is not None
            ),
            bond_count_before,
        )
        self.assertTrue(all(item.scene() is None for item in preview_items))

    def test_escape_cancels_ring_template_and_syncs_select_ui(self) -> None:
        canvas = active_canvas_for_window(self.window)
        self.window.ui_references.tool_actions["benzene"].trigger()
        benzene_button = next(
            widget
            for widget in self.window.findChildren(QToolButton)
            if widget.toolTip() == "Benzene"
        )
        self._hover_scene_point(QPointF(25.0, 10.0))

        self.assertTrue(self.window.ui_references.tool_actions["benzene"].isChecked())
        self.assertTrue(benzene_button.isChecked())
        self.assertEqual(
            self.window.statusBar().currentMessage(),
            TOOL_HINTS["benzene"],
        )

        self._press_key(Qt.Key.Key_Escape)

        self.assertFalse(canvas.runtime_state.insert_state.template_active)
        self.assertEqual(canvas.services.tool_controller.active.name, "select")
        self.assertTrue(self.window.ui_references.tool_actions["select"].isChecked())
        self.assertFalse(self.window.ui_references.tool_actions["benzene"].isChecked())
        self.assertFalse(benzene_button.isChecked())
        self.assertEqual(
            self.window.statusBar().currentMessage(),
            TOOL_HINTS["select"],
        )

        atom_count_before = len(canvas.model.atoms)
        self.window.ui_references.tool_actions["benzene"].trigger()
        self.assertTrue(canvas.runtime_state.insert_state.template_active)
        self._click_scene_point(QPointF(50.0, 10.0))
        self.assertGreater(len(canvas.model.atoms), atom_count_before)

    def test_escape_cancelled_template_undo_redo_and_reinsert_remain_usable(
        self,
    ) -> None:
        canvas = active_canvas_for_window(self.window)
        atom_before = len(canvas.model.atoms)
        history = canvas.runtime_state.history_service

        self.window.ui_references.tool_actions["benzene"].trigger()
        self._click_scene_point(QPointF(10.0, 0.0))
        after_first_place = len(canvas.model.atoms)
        self.assertGreater(after_first_place, atom_before)

        self.window.ui_references.tool_actions["benzene"].trigger()
        self._hover_scene_point(QPointF(30.0, 0.0))
        self._press_key(Qt.Key.Key_Escape)

        self.assertEqual(len(canvas.model.atoms), after_first_place)
        self.assertEqual(canvas.services.tool_controller.active.name, "select")

        history.undo()
        self.assertEqual(len(canvas.model.atoms), atom_before)
        history.redo()
        self.assertEqual(len(canvas.model.atoms), after_first_place)

        self.window.ui_references.tool_actions["benzene"].trigger()
        self.assertTrue(canvas.runtime_state.insert_state.template_active)
        self._click_scene_point(QPointF(50.0, 0.0))
        self.assertGreater(len(canvas.model.atoms), after_first_place)

    def test_build_mol_export_payload_ignores_scene_only_items_in_mixed_selection(
        self,
    ) -> None:
        left = active_canvas_for_window(
            self.window
        ).services.canvas_atom_mutation_service.add_atom("C", -20.0, 0.0)
        middle = active_canvas_for_window(
            self.window
        ).services.canvas_atom_mutation_service.add_atom("C", 0.0, 0.0)
        right = active_canvas_for_window(
            self.window
        ).services.canvas_atom_mutation_service.add_atom("O", 20.0, 0.0)
        add_bond_for(active_canvas_for_window(self.window), left, middle, 1)
        add_bond_for(active_canvas_for_window(self.window), middle, right, 1)
        active_canvas_for_window(self.window).bond_renderer.add_bond_graphics(0)
        active_canvas_for_window(self.window).bond_renderer.add_bond_graphics(1)
        arrow = active_canvas_for_window(
            self.window
        ).services.scene_decoration_service.add_arrow(
            QPointF(-40.0, -20.0), QPointF(40.0, -20.0), "reaction"
        )
        ts_bracket = add_ts_bracket_from_points_for(
            active_canvas_for_window(self.window),
            QPointF(-8.0, -28.0),
            QPointF(8.0, 28.0),
        )
        note = active_canvas_for_window(
            self.window
        ).services.note_controller.create_text_note(QPointF(55.0, 10.0), "Scheme")

        active_canvas_for_window(self.window).scene().clearSelection()
        active_canvas_for_window(
            self.window
        ).runtime_state.bond_graphics_state.bond_items.get(0, [])[0].setSelected(True)
        arrow.setSelected(True)
        ts_bracket.setSelected(True)
        note.setSelected(True)
        self._drain_events()

        export_model, atom_annotations = build_mol_export_payload_for(
            active_canvas_for_window(self.window)
        )

        self.assertEqual(len(export_model.atoms), 2)
        self.assertEqual(len(export_model.bonds), 1)
        self.assertEqual(atom_annotations, {})

    def test_build_mol_export_payload_uses_atom_bound_mark_selection(self) -> None:
        left = active_canvas_for_window(
            self.window
        ).services.canvas_atom_mutation_service.add_atom("N", -20.0, 0.0)
        active_canvas_for_window(
            self.window
        ).services.canvas_atom_mutation_service.add_atom("O", 20.0, 0.0)
        mark = add_mark_for_atom_for(
            active_canvas_for_window(self.window),
            left,
            QPointF(-12.0, -10.0),
            kind="plus",
        )
        arrow = active_canvas_for_window(
            self.window
        ).services.scene_decoration_service.add_arrow(
            QPointF(-40.0, -20.0), QPointF(40.0, -20.0), "reaction"
        )

        active_canvas_for_window(self.window).scene().clearSelection()
        mark.setSelected(True)
        arrow.setSelected(True)
        self._drain_events()

        export_model, atom_annotations = build_mol_export_payload_for(
            active_canvas_for_window(self.window)
        )

        self.assertEqual(len(export_model.atoms), 1)
        self.assertEqual(len(export_model.bonds), 0)
        self.assertEqual(atom_annotations, {0: {"formal_charge": 1}})

    def test_arrow_default_preset_matches_new_document_and_acs_stays_distinct(
        self,
    ) -> None:
        tool_mode_controller = active_canvas_for_window(
            self.window
        ).services.tool_mode_controller
        tool_state_service = self.window.services.tool_state_service
        default_width = tool_mode_controller.get_arrow_line_width()
        default_head = tool_mode_controller.get_arrow_head_scale()
        tool_mode_controller.set_arrow_line_width(4.0)
        tool_mode_controller.set_arrow_head_scale(0.6)

        tool_state_service.set_arrow_preset(self.window, "Default")
        self.assertAlmostEqual(
            tool_mode_controller.get_arrow_line_width(), default_width
        )
        self.assertAlmostEqual(default_width, 1.5)
        self.assertAlmostEqual(
            tool_mode_controller.get_arrow_head_scale(), default_head
        )

        tool_mode_controller.set_arrow_line_width(4.0)
        tool_mode_controller.set_arrow_head_scale(0.6)
        tool_state_service.set_arrow_preset(self.window, "ACS")
        self.assertAlmostEqual(tool_mode_controller.get_arrow_line_width(), 1.2)
        self.assertAlmostEqual(tool_mode_controller.get_arrow_head_scale(), 0.3)
