import contextlib
import math
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPointF
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from chemvas.bootstrap.main_window import build_main_window
from chemvas.core.molfile import parse_molfile, write_molfile
from chemvas.domain.document import CANVAS_FILE_VERSION, MoleculeModel
from chemvas.features.export.errors import MinimumFontSizeError
from chemvas.shell.window_registry import (
    forget_window,
    open_windows,
    register_window,
)
from chemvas.ui.canvas.canvas_mark_registry import mark_registry_for
from chemvas.ui.molecule.structure_mutation_access import add_bond_between_points_for
from chemvas.ui.molecule.structure_payload_access import build_mol_export_payload_for
from chemvas.ui.scene.mark_item_access import mark_kinds_by_atom_for
from chemvas.ui.scene.scene_decoration_access import add_mark_for_atom_for
from chemvas.ui.window import (
    main_window_document_action_service as document_action_module,
)
from chemvas.ui.window.main_window_document_dialogs import FigureExportOptions
from chemvas.ui.window.main_window_path_logic import (
    resolve_save_as_path,
    resolve_save_path,
)
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    history_service_for_window,
)
from tests.confirm_helpers import patch_confirmations
from tests.document_file_helpers import write_document


class MainWindowDocumentActionServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        self.window = build_main_window()
        self.window.show()
        self.app.processEvents()
        self.service = self.window.services.document_action_service
        for patcher in patch_confirmations():
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        for canvas in self.window.tab_references.all_canvases():
            self.window.services.canvas_document_service.mark_clean(canvas)
        self.window.close()
        self.app.processEvents()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_close_shortcut_preserves_dirty_document_when_cancelled(self) -> None:
        add_bond_between_points_for(
            active_canvas_for_window(self.window),
            QPointF(-20.0, 0.0),
            QPointF(20.0, 0.0),
        )
        file_menu = next(
            action.menu()
            for action in self.window.menuBar().actions()
            if action.text() == "File"
        )
        action = next(a for a in file_menu.actions() if a.text() == "Close Window")
        self.assertEqual(
            action.shortcuts(), QKeySequence.keyBindings(QKeySequence.StandardKey.Close)
        )
        with mock.patch(
            "chemvas.ui.window.main_window_document_action_service.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Cancel,
        ) as question:
            QTest.keySequence(self.window, action.shortcut())
            self.app.processEvents()
        question.assert_called_once()
        self.assertTrue(self.window.isVisible())
        self.assertTrue(
            self.window.services.canvas_document_service.is_dirty(
                active_canvas_for_window(self.window)
            )
        )

    def test_save_canvas_to_path_updates_only_active_canvas_path_title_and_clean_state(
        self,
    ) -> None:
        add_bond_between_points_for(
            active_canvas_for_window(self.window),
            QPointF(-20.0, 0.0),
            QPointF(20.0, 0.0),
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "new.cdxml"
            result = self.service.save_canvas_to_path(self.window, str(path))

            self.assertTrue(result)
            self.assertTrue(path.exists())
            canvas = active_canvas_for_window(self.window)
            self.assertEqual(
                canvas.runtime_state.document_metadata_state.file_path, str(path)
            )
            self.assertEqual(
                self.window.tab_references.canvas_tabs.tabText(0), "new.cdxml"
            )
            self.assertFalse(
                self.window.services.canvas_document_service.is_dirty(canvas)
            )

    def test_save_as_keeps_sheet_status_current_without_tool_switch(self) -> None:
        canvas = active_canvas_for_window(self.window)
        status = self.window.services.status_service
        add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
        other_status = status.status_context_texts()

        with tempfile.TemporaryDirectory() as temp_dir:
            for name in ("first.cdxml", "renamed.cdxml"):
                with self.subTest(name=name):
                    path = str(Path(temp_dir) / name)
                    file_dialog = mock.Mock()
                    file_dialog.getSaveFileName.return_value = (path, "")

                    self.assertTrue(
                        self.service.save_canvas_as(
                            self.window, file_dialog=file_dialog
                        )
                    )

                    self.assertEqual(
                        self.window.tab_references.canvas_tabs.tabText(0), name
                    )
                    self.assertEqual(
                        self.window.statusBar().currentMessage(),
                        f"Saved: {Path(path).name}",
                    )
                    self.assertEqual(
                        status.status_context_texts(),
                        other_status,
                    )

    def test_document_name_follows_edit_undo_redo_and_save(self) -> None:
        canvas = active_canvas_for_window(self.window)
        tabs = self.window.tab_references.canvas_tabs
        history = history_service_for_window(self.window)
        self.window.statusBar().showMessage("Keep this feedback")

        add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
        self.assertEqual(tabs.tabText(0), "● Canvas 1")
        history.undo()
        self.assertEqual(tabs.tabText(0), "Canvas 1")
        history.redo()
        self.assertEqual(tabs.tabText(0), "● Canvas 1")
        self.assertEqual(self.window.statusBar().currentMessage(), "Keep this feedback")

        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "saved.cdxml")
            self.assertTrue(self.service.save_canvas_to_path(self.window, path))
            self.assertEqual(tabs.tabText(0), "saved.cdxml")

    def test_failed_save_preserves_sheet_status_and_document_state(self) -> None:
        canvas = active_canvas_for_window(self.window)
        status = self.window.services.status_service
        with tempfile.TemporaryDirectory() as temp_dir:
            original_path = Path(temp_dir) / "original.cdxml"
            failed_path = Path(temp_dir) / "failed.cdxml"
            self.assertTrue(
                self.service.save_canvas_to_path(self.window, str(original_path))
            )
            original_bytes = original_path.read_bytes()
            add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
            before_document = (
                canvas.services.canvas_document_session_service.snapshot_state()
            )
            before_status = status.status_context_texts()
            message_box = mock.Mock()

            with mock.patch.object(
                canvas.services.canvas_document_session_service,
                "save_to_file",
                side_effect=OSError("write failed"),
            ):
                result = self.service.save_canvas_to_path(
                    self.window, str(failed_path), message_box=message_box
                )

            self.assertFalse(result)
            self.assertFalse(failed_path.exists())
            self.assertEqual(original_path.read_bytes(), original_bytes)
            self.assertEqual(
                canvas.runtime_state.document_metadata_state.file_path,
                str(original_path),
            )
            self.assertEqual(
                canvas.services.canvas_document_session_service.snapshot_state(),
                before_document,
            )
            self.assertEqual(status.status_context_texts(), before_status)
            self.assertTrue(
                self.window.services.canvas_document_service.is_dirty(canvas)
            )
            message_box.warning.assert_called_once()

    def test_save_confirms_external_replacement_and_cancel_keeps_both_versions(self):
        canvas = active_canvas_for_window(self.window)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "shared.cdxml"
            self.assertTrue(self.service.save_canvas_to_path(self.window, str(path)))
            add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
            external_bytes = path.read_bytes() + b"\n"
            path.write_bytes(external_bytes)
            before = canvas.services.canvas_document_session_service.snapshot_state()
            message_box = mock.Mock()
            message_box.question.return_value = QMessageBox.StandardButton.No

            self.assertFalse(
                self.service.save_canvas_to_path(
                    self.window, str(path), message_box=message_box
                )
            )
            message_box.question.assert_called_once()
            self.assertEqual(path.read_bytes(), external_bytes)
            self.assertEqual(
                canvas.services.canvas_document_session_service.snapshot_state(), before
            )
            message_box.question.return_value = QMessageBox.StandardButton.Yes
            self.assertTrue(
                self.service.save_canvas_to_path(
                    self.window, str(path), message_box=message_box
                )
            )
            message_box.question.reset_mock()
            self.assertTrue(
                self.service.save_canvas_to_path(
                    self.window, str(path), message_box=message_box
                )
            )
            message_box.question.assert_not_called()

    def test_save_does_not_adopt_another_writers_post_save_bytes(self) -> None:

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "shared.cdxml"

            session_service = active_canvas_for_window(
                self.window
            ).services.canvas_document_session_service
            real_save_to_file = session_service.save_to_file

            def write_then_external_change(write_path, **kwargs):
                warnings = real_save_to_file(write_path, **kwargs)
                path.write_bytes(path.read_bytes() + b"\n")
                return warnings

            with mock.patch.object(
                session_service,
                "save_to_file",
                side_effect=write_then_external_change,
            ):
                self.assertTrue(
                    self.service.save_canvas_to_path(self.window, str(path))
                )
            external_bytes = path.read_bytes()
            message_box = mock.Mock()
            message_box.question.return_value = QMessageBox.StandardButton.No
            self.assertFalse(
                self.service.save_canvas_to_path(
                    self.window,
                    str(path),
                    message_box=message_box,
                )
            )
            message_box.question.assert_called_once()
            self.assertEqual(path.read_bytes(), external_bytes)

    def test_open_records_source_bytes_and_recovery_requires_confirmation(self):
        canvas = active_canvas_for_window(self.window)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "shared.cdxml"
            write_document(
                path,
                canvas.services.canvas_document_session_service.snapshot_state(),
                CANVAS_FILE_VERSION,
            )
            self.assertTrue(self.service.load_canvas_from_path(self.window, str(path)))
            message_box = mock.Mock()
            message_box.question.return_value = QMessageBox.StandardButton.No
            self.assertTrue(
                self.service.save_canvas_to_path(
                    self.window, str(path), message_box=message_box
                )
            )
            message_box.question.assert_not_called()
            # Recovery opens a state, not the original file bytes. Its baseline
            # is unknown, so Save must never silently replace the bound path.
            documents = self.window.services.canvas_document_service
            documents.replace_canvas_with_state(
                self.window,
                canvas,
                state=canvas.services.canvas_document_session_service.snapshot_state(),
                file_path=str(path),
            )
            documents.mark_dirty(canvas)
            self.assertFalse(
                self.service.save_canvas_to_path(
                    self.window, str(path), message_box=message_box
                )
            )
            message_box.question.assert_called_once()

    def test_save_refuses_stale_or_invalid_plan_without_replacing_destination(
        self,
    ) -> None:
        from chemvas.ui.canvas.canvas_calculation_plan_state import (
            calculation_plan_for,
            set_calculation_plan_for,
        )
        from tests.calculation_plan_support import _document_state, _plan

        canvas = active_canvas_for_window(self.window)
        documents = self.window.services.canvas_document_service
        for kind in ("stale", "invalid"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp_dir:
                documents.replace_canvas_with_state(
                    self.window,
                    canvas,
                    state=_document_state(),
                    file_path=None,
                    display_name="draft",
                )
                plan = _plan()
                if kind == "stale":
                    plan["states"][0]["members"][0]["component_atom_ids"] = [999]
                else:
                    plan["states"][0]["multiplicity"] = 0
                set_calculation_plan_for(canvas, plan)
                documents.mark_dirty(canvas)
                message_box = mock.Mock()
                path = Path(temp_dir) / "draft.cdxml"
                path.write_bytes(b"existing document")
                self.assertFalse(
                    self.service.save_canvas_to_path(
                        self.window, str(path), message_box=message_box
                    )
                )
                self.assertEqual(path.read_bytes(), b"existing document")
                self.assertEqual(list(path.parent.iterdir()), [path])
                self.assertEqual(calculation_plan_for(canvas), plan)
                self.assertTrue(documents.is_dirty(canvas))
                message_box.question.assert_not_called()
                message_box.warning.assert_called_once()
                self.assertIn(
                    "Chemvas keeps that plan unchanged",
                    message_box.warning.call_args.args[2],
                )

    def test_save_preserves_legacy_charge_metadata_without_prompt(self) -> None:
        from chemvas.ui.canvas.canvas_calculation_plan_state import (
            set_calculation_plan_for,
        )
        from tests.calculation_plan_support import _document_state, _plan
        from tests.document_file_helpers import read_document

        canvas = active_canvas_for_window(self.window)
        self.window.services.canvas_document_service.replace_canvas_with_state(
            self.window, canvas, state=_document_state(), file_path=None
        )
        plan = _plan()
        plan["states"][0]["charge"] = 1
        set_calculation_plan_for(canvas, plan)
        message_box = mock.Mock()
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "legacy.cdxml"
            self.assertTrue(
                self.service.save_canvas_to_path(
                    self.window, str(path), message_box=message_box
                )
            )
            self.assertEqual(read_document(path).state["calculation_plan"], plan)
        message_box.question.assert_not_called()
        message_box.warning.assert_not_called()

    def test_save_as_protects_another_windows_unbound_import_across_prompt(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "working.cdxml"
            path.write_bytes(b"original")
            dialog = mock.Mock()
            dialog.getSaveFileName.return_value = (str(path.with_suffix("")), "")
            other = mock.Mock()
            metadata = other.runtime_state.document_metadata_state
            metadata.file_path = None
            metadata.protected_import_source_path = str(path)
            window = mock.Mock()
            window.tab_references.all_canvases.return_value = [other]
            windows = [window]
            messages = mock.Mock()

            def claim_during_prompt(*args):
                windows.append(window)
                return QMessageBox.StandardButton.Yes

            messages.question.side_effect = claim_during_prompt
            with mock.patch(
                "chemvas.ui.session.open_document_lookup.open_windows",
                return_value=windows,
            ):
                for already_open in (True, False):
                    if not already_open:
                        windows.clear()
                    self.assertFalse(
                        self.service.save_canvas_as(
                            self.window, file_dialog=dialog, message_box=messages
                        )
                    )
                    self.assertEqual(
                        messages.question.call_count, int(not already_open)
                    )
                    self.assertEqual(path.read_bytes(), b"original")

    def test_figure_all_files_refuses_mol_before_export(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "working.MOL"
            path.write_bytes(b"original")
            dialog = mock.Mock()
            dialog.getSaveFileName.return_value = (str(path), "All Files (*)")
            messages = mock.Mock()
            with (
                mock.patch.object(
                    document_action_module,
                    "prompt_export_options",
                    return_value=SimpleNamespace(fmt="svg"),
                ),
                mock.patch.object(
                    document_action_module, "document_session_service_for_window"
                ) as session,
            ):
                self.service.export_figure(
                    self.window, file_dialog=dialog, message_box=messages
                )
            session.assert_not_called()
            messages.question.assert_not_called()
            messages.warning.assert_called_once()
            self.assertEqual(path.read_bytes(), b"original")

    def test_save_canvas_to_path_rejects_a_path_owned_by_another_canvas(
        self,
    ) -> None:
        canvas = active_canvas_for_window(self.window)
        other_canvas = object()
        other_window = object()
        message_box = mock.Mock()
        owned_path = os.path.abspath("/tmp/owned.cdxml")

        with (
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.find_open_document",
                return_value=(other_window, other_canvas),
            ) as find_open_document,
            mock.patch.object(
                canvas.services.canvas_document_session_service, "save_to_file"
            ) as save_to_file,
        ):
            result = self.service.save_canvas_to_path(
                self.window,
                owned_path,
                canvas=canvas,
                message_box=message_box,
            )

        self.assertFalse(result)
        find_open_document.assert_called_once_with(owned_path, exclude_canvas=canvas)
        save_to_file.assert_not_called()
        message_box.warning.assert_called_once_with(
            self.window,
            "Save Error",
            "This file is already open in another Chemvas window.\n"
            "Close that document before saving here.",
        )

    def test_save_canvas_to_path_updates_a_symlink_target_without_replacing_link(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "target.cdxml"
            alias = Path(temp_dir) / "alias.cdxml"
            target.write_text("old", encoding="utf-8")
            alias.symlink_to(target)

            result = self.service.save_canvas_to_path(self.window, str(alias))

            self.assertTrue(result)
            self.assertTrue(alias.is_symlink())
            self.assertNotEqual(target.read_text(encoding="utf-8"), "old")
            self.assertEqual(
                active_canvas_for_window(
                    self.window
                ).runtime_state.document_metadata_state.file_path,
                str(alias),
            )

    @unittest.skipUnless(os.name == "posix", "POSIX directory traversal")
    def test_save_rejects_invalid_parent_traversal_without_rebinding(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "file").write_text("regular file")
            victim = root / "drawing.cdxml"
            victim.write_bytes(b"original")
            canvas = active_canvas_for_window(self.window)
            add_bond_between_points_for(canvas, QPointF(0, 0), QPointF(20, 0))
            for component in ("missing", "file"):
                with self.subTest(component=component):
                    path = root / component / ".." / victim.name
                    dialog = mock.Mock()
                    self.assertFalse(
                        self.service.save_canvas_to_path(
                            self.window, str(path), message_box=dialog
                        )
                    )
                    dialog.warning.assert_called_once()
                    self.assertEqual(victim.read_bytes(), b"original")
                    self.assertIsNone(self.service.current_file_path(self.window))
                    self.assertTrue(
                        self.window.services.canvas_document_service.is_dirty(canvas)
                    )

    def test_directory_symlink_dotdot_opens_and_saves_the_target_parent(
        self,
    ) -> None:
        """``link/../file`` is the symlink target's sibling, not the link's.

        A final file symlink keeps its own name in the stored document path.
        """
        add_bond_between_points_for(
            active_canvas_for_window(self.window),
            QPointF(-20.0, 0.0),
            QPointF(20.0, 0.0),
        )
        state = active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service.snapshot_state()

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            real = root / "real"
            sub = real / "sub"
            sub.mkdir(parents=True)
            link = root / "link"
            target = real / "target.cdxml"
            alias = real / "alias.cdxml"
            write_document(target, state, CANVAS_FILE_VERSION)
            try:
                link.symlink_to(sub, target_is_directory=True)
                alias.symlink_to(target)
            except OSError as exc:
                self.skipTest(f"symlinks are unavailable: {exc}")

            if not (link / "..").samefile(real):
                self.skipTest("OS collapses parent components before resolving links")

            decoy_saved = root / "saved.cdxml"
            decoy_saved.write_bytes(b"do-not-touch")
            saved = self.service.save_canvas_to_path(
                self.window, os.path.join(temp_dir, "link", "..", "saved.cdxml")
            )
            self.assertTrue(saved)
            correct_saved = real / "saved.cdxml"
            self.assertTrue(correct_saved.is_file())
            self.assertEqual(decoy_saved.read_bytes(), b"do-not-touch")
            stored = self._stored_file_path()
            self.assertEqual(Path(stored).name, "saved.cdxml")
            self.assertTrue(os.path.samefile(stored, correct_saved))
            self.assertTrue(os.path.samefile(Path(stored).parent, real))

            wrong_open = root / "opened.cdxml"
            right_open = real / "opened.cdxml"
            write_document(wrong_open, state, CANVAS_FILE_VERSION)
            write_document(right_open, state, CANVAS_FILE_VERSION)
            opened = self.service.load_canvas_from_path(
                self.window, os.path.join(temp_dir, "link", "..", "opened.cdxml")
            )
            self.assertTrue(opened)
            stored = self._stored_file_path()
            self.assertTrue(os.path.samefile(stored, right_open))
            self.assertTrue(os.path.samefile(Path(stored).parent, real))
            self.assertFalse(os.path.samefile(stored, wrong_open))

            wrong_alias = root / "alias.cdxml"
            write_document(wrong_alias, state, CANVAS_FILE_VERSION)
            wrong_alias_bytes = wrong_alias.read_bytes()
            opened_alias = self.service.load_canvas_from_path(
                self.window, os.path.join(temp_dir, "link", "..", "alias.cdxml")
            )
            self.assertTrue(opened_alias)
            stored = self._stored_file_path()
            self.assertEqual(Path(stored).name, "alias.cdxml")
            self.assertTrue(os.path.samefile(Path(stored).parent, real))
            self.assertTrue(alias.is_symlink())

            add_bond_between_points_for(
                active_canvas_for_window(self.window),
                QPointF(40.0, 0.0),
                QPointF(80.0, 0.0),
            )
            target_before = target.read_bytes()
            saved_alias = self.service.save_canvas_to_path(
                self.window, os.path.join(temp_dir, "link", "..", "alias.cdxml")
            )
            self.assertTrue(saved_alias)
            self.assertTrue(alias.is_symlink())
            self.assertNotEqual(target.read_bytes(), target_before)
            self.assertEqual(wrong_alias.read_bytes(), wrong_alias_bytes)
            self.assertEqual(Path(self._stored_file_path()).name, "alias.cdxml")

    def _stored_file_path(self) -> str:
        path = active_canvas_for_window(
            self.window
        ).runtime_state.document_metadata_state.file_path
        self.assertIsNotNone(path)
        assert path is not None
        return path

    def test_save_canvas_to_path_refuses_to_split_a_hard_link(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "target.cdxml"
            alias = Path(temp_dir) / "alias.cdxml"
            target.write_text("old", encoding="utf-8")
            os.link(target, alias)
            message_box = mock.Mock()

            result = self.service.save_canvas_to_path(
                self.window, str(alias), message_box=message_box
            )

            self.assertFalse(result)
            self.assertTrue(os.path.samefile(target, alias))
            self.assertEqual(target.read_text(encoding="utf-8"), "old")
            message_box.warning.assert_called_once_with(
                self.window,
                "Save Error",
                "This file has multiple hard-link names.\n"
                "Use Save As with a new path to preserve atomic saves.",
            )

    @unittest.skipUnless(os.name == "posix", "POSIX traversal semantics")
    def test_invalid_parent_cannot_activate_an_open_file(self) -> None:
        register_window(self.window)
        self.addCleanup(forget_window, self.window)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "open.cdxml"
            self.assertTrue(self.service.save_canvas_to_path(self.window, str(path)))
            (root / "ordinary").touch()
            with mock.patch.object(document_action_module, "record_recent") as recent:
                for parent in ("missing", "ordinary"):
                    messages = mock.Mock()
                    invalid = root / parent / ".." / path.name
                    self.assertFalse(
                        self.service.load_canvas_from_path(
                            self.window, str(invalid), message_box=messages
                        )
                    )
                    messages.warning.assert_called_once()
                recent.assert_not_called()
                (root / "directory").mkdir()
                valid = root / "directory" / ".." / path.name
                self.assertTrue(
                    self.service.load_canvas_from_path(self.window, str(valid))
                )
                recent.assert_called_once_with(str(valid))

    def test_load_canvas_from_path_switches_to_an_already_open_document(self) -> None:
        register_window(self.window)
        self.addCleanup(lambda: forget_window(self.window))
        add_bond_between_points_for(
            active_canvas_for_window(self.window),
            QPointF(-20.0, 0.0),
            QPointF(20.0, 0.0),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "dup.cdxml")
            self.assertTrue(self.service.save_canvas_to_path(self.window, path))
            windows_before = set(open_windows())
            spawned: list = []
            message_box = mock.Mock()

            with mock.patch(
                "chemvas.ui.window.main_window_document_action_service.record_recent"
            ) as recent:
                result = self.service.load_canvas_from_path(
                    self.window,
                    path,
                    message_box=message_box,
                    target_provider=lambda: spawned.append(object()),
                )
            recent.assert_called_once_with(path)

            self.assertTrue(result)
            self.assertEqual(spawned, [])  # no duplicate window opened
            self.assertEqual(set(open_windows()), windows_before)
            self.assertEqual(self.window.tab_references.canvas_count(), 1)
            message_box.warning.assert_not_called()
            self.assertIn("Already open", self.window.statusBar().currentMessage())

    def _write_open_fixture(self, temp_dir: str, name: str = "reenter.cdxml") -> str:
        path = str(Path(temp_dir) / name)
        write_document(
            path,
            active_canvas_for_window(
                self.window
            ).services.canvas_document_session_service.snapshot_state(),
            CANVAS_FILE_VERSION,
        )
        return path

    def test_open_ignores_reentry_for_same_file_during_external_warning(self) -> None:
        register_window(self.window)
        self.addCleanup(forget_window, self.window)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = self._write_open_fixture(temp_dir)
            alias = str(Path(temp_dir) / "." / "reenter.cdxml")
            real = document_action_module.read_desktop_cdxml_document(path)
            reads: list[str] = []
            nested: list[bool] = []

            def read(raw_path):
                reads.append(raw_path)
                return SimpleNamespace(
                    state=real.state,
                    protected_import_source_path=None,
                    bare_external=True,
                    source_sha256=real.source_sha256,
                )

            message_box = mock.Mock()

            def reenter(*args):
                nested.append(
                    self.service.load_canvas_from_path(
                        self.window,
                        alias,
                        message_box=message_box,
                        read_document=read,
                        target_provider=lambda: self.window,
                    )
                )

            with mock.patch.object(
                document_action_module, "_warn_about_external_cdxml", reenter
            ):
                self.assertTrue(
                    self.service.load_canvas_from_path(
                        self.window,
                        path,
                        message_box=message_box,
                        read_document=read,
                        target_provider=lambda: self.window,
                    )
                )
            self.assertEqual(nested, [False])
            self.assertEqual(len(reads), 1)
            self.assertEqual(self.window.tab_references.canvas_count(), 1)
            self.assertEqual(document_action_module._OPENING_PATHS, [])
            # Once finished, the file is simply "already open" again.
            self.assertTrue(
                self.service.load_canvas_from_path(
                    self.window, path, message_box=message_box
                )
            )

    def test_open_ignores_reentry_during_protected_question_and_cleans_up(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = self._write_open_fixture(temp_dir)
            real = document_action_module.read_desktop_cdxml_document(path)
            reads: list[str] = []
            nested: list[bool] = []
            answers = [QMessageBox.StandardButton.Cancel]

            def read(raw_path):
                reads.append(raw_path)
                return SimpleNamespace(
                    state=real.state,
                    protected_import_source_path=path,
                    bare_external=False,
                    source_sha256=real.source_sha256,
                )

            message_box = mock.Mock()

            def question(*args):
                nested.append(
                    self.service.load_canvas_from_path(
                        self.window,
                        path,
                        message_box=message_box,
                        read_document=read,
                        target_provider=lambda: self.window,
                    )
                )
                return answers[0]

            message_box.question.side_effect = question
            # Cancel: nothing opens and the guard is released.
            self.assertFalse(
                self.service.load_canvas_from_path(
                    self.window,
                    path,
                    message_box=message_box,
                    read_document=read,
                    target_provider=lambda: self.window,
                )
            )
            self.assertEqual(nested, [False])
            self.assertEqual(len(reads), 1)
            self.assertEqual(document_action_module._OPENING_PATHS, [])
            # A later attempt is not blocked by the cancelled one.
            answers[0] = QMessageBox.StandardButton.Open
            self.assertTrue(
                self.service.load_canvas_from_path(
                    self.window,
                    path,
                    message_box=message_box,
                    read_document=read,
                    target_provider=lambda: self.window,
                )
            )
            self.assertEqual(nested, [False, False])
            self.assertEqual(len(reads), 2)
            self.assertEqual(document_action_module._OPENING_PATHS, [])

    def test_open_failure_releases_reentry_guard(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = self._write_open_fixture(temp_dir)
            message_box = mock.Mock()
            self.assertFalse(
                self.service.load_canvas_from_path(
                    self.window,
                    path,
                    message_box=message_box,
                    read_document=mock.Mock(side_effect=ValueError("boom")),
                )
            )
            message_box.warning.assert_called_once()
            self.assertEqual(document_action_module._OPENING_PATHS, [])
            self.assertTrue(
                self.service.load_canvas_from_path(
                    self.window,
                    path,
                    message_box=message_box,
                    target_provider=lambda: self.window,
                )
            )

    def test_load_canvas_from_path_stores_an_absolute_file_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            abs_path = str(Path(temp_dir) / "rel.cdxml")
            write_document(
                abs_path,
                active_canvas_for_window(
                    self.window
                ).services.canvas_document_session_service.snapshot_state(),
                CANVAS_FILE_VERSION,
            )
            cwd = os.getcwd()
            os.chdir(temp_dir)
            try:
                ok = self.service.load_canvas_from_path(
                    self.window, "rel.cdxml", target_provider=lambda: self.window
                )
            finally:
                os.chdir(cwd)

        self.assertTrue(ok)
        stored = active_canvas_for_window(
            self.window
        ).runtime_state.document_metadata_state.file_path
        # A relative CLI path must be resolved so the session/recent entries
        # survive a restore from a different working directory.
        self.assertIsNotNone(stored)
        assert stored is not None
        self.assertTrue(os.path.isabs(stored))
        self.assertTrue(stored.endswith("rel.cdxml"))

    def test_load_canvas_from_path_refreshes_the_autosave_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "open.cdxml")
            write_document(
                path,
                active_canvas_for_window(
                    self.window
                ).services.canvas_document_session_service.snapshot_state(),
                CANVAS_FILE_VERSION,
            )
            calls: list[int] = []
            with mock.patch(
                "chemvas.ui.window.main_window_document_action_service.request_snapshot",
                lambda: calls.append(1),
            ):
                ok = self.service.load_canvas_from_path(
                    self.window, path, target_provider=lambda: self.window
                )
        # Opening a file must nudge the session so it survives a quit before the
        # next timer tick, symmetric with Save.
        self.assertTrue(ok)
        self.assertEqual(calls, [1])

    def test_close_canvas_tab_refreshes_the_autosave_snapshot(self) -> None:
        self.window.services.canvas_document_service.new_canvas(self.window)
        calls: list[int] = []
        with mock.patch(
            "chemvas.ui.window.main_window_document_action_service.request_snapshot",
            lambda: calls.append(1),
        ):
            closed = self.service.close_canvas_tab(self.window, 0)
        # Closing a document must drop it from the session so a clean quit does
        # not reopen it.
        self.assertTrue(closed)
        self.assertEqual(calls, [1])

    def test_save_canvas_to_path_refreshes_the_autosave_snapshot(self) -> None:
        calls: list[int] = []
        with mock.patch(
            "chemvas.ui.window.main_window_document_action_service.request_snapshot",
            lambda: calls.append(1),
        ):
            with tempfile.TemporaryDirectory() as temp_dir:
                path = str(Path(temp_dir) / "snap.cdxml")
                self.assertTrue(self.service.save_canvas_to_path(self.window, path))
        # A save must nudge the session manifest so a path change is captured
        # before any clean-exit flag is written.
        self.assertEqual(calls, [1])

    def test_save_canvas_to_path_rejects_noncanonical_document_suffix(self) -> None:
        message_box = mock.Mock()

        with mock.patch.object(
            active_canvas_for_window(
                self.window
            ).services.canvas_document_session_service,
            "save_to_file",
        ) as save_to_file:
            result = self.service.save_canvas_to_path(
                self.window,
                "/tmp/legacy.json",
                message_box=message_box,
            )

        self.assertFalse(result)
        save_to_file.assert_not_called()
        message_box.warning.assert_called_once_with(
            self.window,
            "Save Error",
            "Chemvas documents must use the .cdxml filename extension.",
        )

    def test_save_canvas_to_path_reports_document_adjustments(self) -> None:
        message_box = mock.Mock()

        with mock.patch.object(
            active_canvas_for_window(
                self.window
            ).services.canvas_document_session_service,
            "save_to_file",
            return_value=["1 invalid bond was omitted."],
        ):
            result = self.service.save_canvas_to_path(
                self.window,
                "/tmp/adjusted.cdxml",
                message_box=message_box,
            )

        self.assertTrue(result)
        message_box.warning.assert_called_once()
        self.assertIn(
            "1 invalid bond was omitted.", message_box.warning.call_args.args[2]
        )

    def test_save_canvas_prefers_current_path_and_falls_back_to_save_as(self) -> None:
        canvas = active_canvas_for_window(self.window)
        self.window.services.canvas_document_service.set_file_path(
            canvas, "/tmp/existing.cdxml"
        )

        with (
            mock.patch.object(
                self.service, "save_canvas_to_path", return_value=True
            ) as save_canvas_to_path,
            mock.patch.object(
                self.service, "save_canvas_as", return_value=True
            ) as save_canvas_as,
        ):
            self.assertTrue(
                self.service.save_canvas(
                    self.window, resolve_save_path=resolve_save_path
                )
            )

        save_canvas_to_path.assert_called_once_with(
            self.window, "/tmp/existing.cdxml", canvas=None
        )
        save_canvas_as.assert_not_called()

        self.window.services.canvas_document_service.set_file_path(canvas, None)
        with (
            mock.patch.object(
                self.service, "save_canvas_to_path", return_value=True
            ) as save_canvas_to_path,
            mock.patch.object(
                self.service, "save_canvas_as", return_value=False
            ) as save_canvas_as,
        ):
            self.assertFalse(
                self.service.save_canvas(
                    self.window, resolve_save_path=resolve_save_path
                )
            )

        save_canvas_as.assert_called_once_with(self.window, canvas=None)
        save_canvas_to_path.assert_not_called()

    def test_save_canvas_as_uses_default_dialog_path_and_normalizes_extension(
        self,
    ) -> None:
        canvas = active_canvas_for_window(self.window)
        self.window.services.canvas_document_service.set_file_path(
            canvas, "/tmp/current.cdxml"
        )
        file_dialog = mock.Mock()
        file_dialog.getSaveFileName.return_value = ("/tmp/new-drawing", "")

        with mock.patch.object(
            self.service, "save_canvas_to_path", return_value=True
        ) as save_canvas_to_path:
            self.assertTrue(
                self.service.save_canvas_as(
                    self.window,
                    file_dialog=file_dialog,
                    resolve_save_as_path=resolve_save_as_path,
                )
            )

        file_dialog.getSaveFileName.assert_called_once()
        self.assertEqual(
            file_dialog.getSaveFileName.call_args.args[2], "/tmp/current.cdxml"
        )
        self.assertEqual(
            file_dialog.getSaveFileName.call_args.args[3],
            "ChemDraw XML (*.cdxml);;All Files (*)",
        )
        canvas = active_canvas_for_window(self.window)
        save_canvas_to_path.assert_called_once_with(
            self.window,
            str(Path("/tmp/new-drawing.cdxml")),
            canvas=canvas,
            message_box=QMessageBox,
        )

    def test_save_canvas_as_confirms_overwrite_when_normalization_retargets(
        self,
    ) -> None:
        # The dialog's own overwrite prompt covers the typed name only; when
        # suffix normalization redirects the write to an existing .cdxml
        # file, that file was never confirmed and must not be replaced
        # silently.
        with tempfile.TemporaryDirectory() as temp_dir:
            existing = Path(temp_dir) / "aspirin.cdxml"
            existing.write_text("sentinel")
            for typed in ("aspirin", "aspirin.v2"):
                with self.subTest(typed=typed):
                    file_dialog = mock.Mock()
                    file_dialog.getSaveFileName.return_value = (
                        str(Path(temp_dir) / typed),
                        "",
                    )
                    message_box = mock.Mock()
                    message_box.question.return_value = QMessageBox.StandardButton.No

                    with mock.patch.object(
                        self.service, "save_canvas_to_path", return_value=True
                    ) as save_canvas_to_path:
                        self.assertFalse(
                            self.service.save_canvas_as(
                                self.window,
                                file_dialog=file_dialog,
                                resolve_save_as_path=resolve_save_as_path,
                                message_box=message_box,
                            )
                        )
                    save_canvas_to_path.assert_not_called()
                    message_box.question.assert_called_once()

                    message_box.question.return_value = QMessageBox.StandardButton.Yes
                    with mock.patch.object(
                        self.service, "save_canvas_to_path", return_value=True
                    ) as save_canvas_to_path:
                        self.assertTrue(
                            self.service.save_canvas_as(
                                self.window,
                                file_dialog=file_dialog,
                                resolve_save_as_path=resolve_save_as_path,
                                message_box=message_box,
                            )
                        )
                    save_canvas_to_path.assert_called_once_with(
                        self.window,
                        str(existing),
                        canvas=active_canvas_for_window(self.window),
                        message_box=message_box,
                    )

    def test_save_as_cdxml_filter_confirms_extensionless_existing_target(self) -> None:
        canvas = active_canvas_for_window(self.window)
        before = canvas.services.canvas_document_session_service.snapshot_state()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "drawing.cdxml"
            target.write_text("existing document")
            file_dialog = mock.Mock()
            file_dialog.getSaveFileName.return_value = (
                str(target.with_suffix("")),
                "ChemDraw XML (*.cdxml)",
            )
            message_box = mock.Mock()
            message_box.question.return_value = QMessageBox.StandardButton.No
            self.assertFalse(
                self.service.save_canvas_as(
                    self.window, file_dialog=file_dialog, message_box=message_box
                )
            )
            self.assertEqual(target.read_text(), "existing document")
            self.assertEqual(
                canvas.services.canvas_document_session_service.snapshot_state(), before
            )
            self.assertIsNone(canvas.runtime_state.document_metadata_state.file_path)
            message_box.question.assert_called_once()

            message_box.question.return_value = QMessageBox.StandardButton.Yes
            self.assertTrue(
                self.service.save_canvas_as(
                    self.window, file_dialog=file_dialog, message_box=message_box
                )
            )
            self.assertNotEqual(target.read_text(), "existing document")
            self.assertEqual(
                canvas.runtime_state.document_metadata_state.file_path, str(target)
            )

    def test_save_canvas_as_does_not_reprompt_a_dialog_confirmed_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            existing = Path(temp_dir) / "confirmed.cdxml"
            existing.write_text("sentinel")
            file_dialog = mock.Mock()
            file_dialog.getSaveFileName.return_value = (str(existing), "")
            message_box = mock.Mock()

            with mock.patch.object(
                self.service, "save_canvas_to_path", return_value=True
            ) as save_canvas_to_path:
                self.assertTrue(
                    self.service.save_canvas_as(
                        self.window,
                        file_dialog=file_dialog,
                        resolve_save_as_path=resolve_save_as_path,
                        message_box=message_box,
                    )
                )
            save_canvas_to_path.assert_called_once_with(
                self.window,
                str(existing),
                canvas=active_canvas_for_window(self.window),
                message_box=message_box,
            )
            message_box.question.assert_not_called()

    def test_selected_mol_export_requires_structure_before_asking_for_a_path(
        self,
    ) -> None:
        canvas = active_canvas_for_window(self.window)
        add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
        arrow = canvas.services.scene_decoration_service.add_arrow(
            QPointF(0, 50), QPointF(80, 50), "arrow"
        )
        canvas.scene().clearSelection()
        before = canvas.services.canvas_document_session_service.snapshot_state()
        self.window.statusBar().showMessage("Keep this feedback")

        for annotation_selected in (False, True):
            with self.subTest(annotation_selected=annotation_selected):
                arrow.setSelected(annotation_selected)
                file_dialog = mock.Mock()
                file_dialog.getSaveFileName.return_value = ("", "")
                message_box = mock.Mock()
                status_sink = mock.Mock()
                with mock.patch.object(
                    document_action_module, "document_session_service_for_window"
                ) as session_service:
                    self.service.export_mol(
                        self.window,
                        selected_only=True,
                        file_dialog=file_dialog,
                        message_box=message_box,
                        dialog_parent=canvas,
                        status_sink=status_sink,
                    )

                file_dialog.getSaveFileName.assert_not_called()
                session_service.assert_not_called()
                message = "Select a molecular structure on the canvas first."
                message_box.warning.assert_called_once_with(
                    canvas, "Export Error", message
                )
                status_sink.assert_called_once_with(f"Export failed: {message}")
                self.assertEqual(
                    canvas.services.canvas_document_session_service.snapshot_state(),
                    before,
                )
                self.assertEqual(
                    self.window.statusBar().currentMessage(), "Keep this feedback"
                )

    def test_mol_export_preserves_atom_bond_and_atom_mark_selection(self) -> None:
        canvas = active_canvas_for_window(self.window)
        add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
        atom_id = min(canvas.model.atoms)
        mark = add_mark_for_atom_for(canvas, atom_id, QPointF(-20, -10), kind="plus")
        self.assertIsNotNone(mark)
        before = canvas.services.canvas_document_session_service.snapshot_state()

        with tempfile.TemporaryDirectory() as temp_dir:
            for kind, expected_atoms, expected_bonds in (
                ("atom", 1, 0),
                ("bond", 2, 1),
                ("mark", 1, 0),
                ("all", 2, 1),
            ):
                with self.subTest(selection_controller=kind):
                    canvas.scene().clearSelection()
                    if kind != "all":
                        item = next(
                            item
                            for item in canvas.scene().items()
                            if item.data(0) == kind
                            and (kind != "atom" or item.data(1) == atom_id)
                        )
                        item.setSelected(True)
                    path = Path(temp_dir) / f"{kind}.mol"
                    file_dialog = mock.Mock()
                    file_dialog.getSaveFileName.return_value = (str(path), "")
                    message_box = mock.Mock()

                    self.service.export_mol(
                        self.window,
                        selected_only=kind != "all",
                        file_dialog=file_dialog,
                        message_box=message_box,
                    )

                    file_dialog.getSaveFileName.assert_called_once()
                    message_box.warning.assert_not_called()
                    exported = parse_molfile(path.read_text(encoding="utf-8"))
                    self.assertEqual(len(exported.atoms), expected_atoms)
                    self.assertEqual(len(exported.bonds), expected_bonds)
                    self.assertEqual(
                        list(exported.atom_annotations.values()), [{"formal_charge": 1}]
                    )
                    self.assertEqual(
                        canvas.services.canvas_document_session_service.snapshot_state(),
                        before,
                    )

    def _export_mol_through_dialog(self, dialog_path, *, selected_only=False):
        file_dialog = mock.Mock()
        file_dialog.getSaveFileName.return_value = (str(dialog_path), "")
        message_box = mock.Mock()
        message_box.question.return_value = QMessageBox.StandardButton.Yes
        self.service.export_mol(
            self.window,
            selected_only=selected_only,
            file_dialog=file_dialog,
            message_box=message_box,
        )
        return message_box

    def test_mol_export_refuses_non_mol_extensions_without_writing(self) -> None:
        canvas = active_canvas_for_window(self.window)
        add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
        with tempfile.TemporaryDirectory() as temp_dir:
            for name in ("doc.cdxml", "DOC.CDXML", "notes.txt"):
                for selected_only in (False, True):
                    with self.subTest(name=name, selected_only=selected_only):
                        target = Path(temp_dir) / name
                        target.write_bytes(b"precious")
                        if selected_only:
                            canvas.services.selection.select_all()
                        message_box = self._export_mol_through_dialog(
                            target, selected_only=selected_only
                        )
                        message_box.warning.assert_called_once()
                        self.assertIn(".mol", message_box.warning.call_args.args[2])
                        message_box.question.assert_not_called()
                        self.assertEqual(target.read_bytes(), b"precious")

    def test_mol_export_adds_mol_extension_to_extensionless_name(self) -> None:
        self.assertEqual(
            self.service.normalize_mol_export_path("/x/name"),
            str(Path("/x/name.mol")),
        )
        self.assertEqual(
            self.service.normalize_mol_export_path("/x/NAME.MOL"),
            str(Path("/x/NAME.MOL")),
        )
        with self.assertRaises(ValueError):
            self.service.normalize_mol_export_path("/x/name.cdxml")

    def _hard_link_or_skip(self, source: Path, link: Path) -> None:
        try:
            os.link(source, link)
        except (OSError, NotImplementedError):
            self.skipTest("hard links unavailable")

    def test_mol_export_refuses_alias_of_current_document(self) -> None:
        canvas = active_canvas_for_window(self.window)
        add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
        with tempfile.TemporaryDirectory() as temp_dir:
            doc = Path(temp_dir) / "doc.cdxml"
            self.assertTrue(self.service.save_canvas_to_path(self.window, str(doc)))
            before = doc.read_bytes()
            alias = Path(temp_dir) / "alias.mol"
            self._hard_link_or_skip(doc, alias)
            for selected_only in (False, True):
                with self.subTest(selected_only=selected_only):
                    if selected_only:
                        canvas.services.selection.select_all()
                    message_box = self._export_mol_through_dialog(
                        alias, selected_only=selected_only
                    )
                    message_box.warning.assert_called_once()
                    self.assertEqual(doc.read_bytes(), before)
                    self.assertEqual(alias.read_bytes(), before)

    def test_mol_export_refuses_alias_of_document_open_in_another_window(
        self,
    ) -> None:
        other = build_main_window()
        register_window(other)
        register_window(self.window)
        self.addCleanup(forget_window, self.window)
        self.addCleanup(forget_window, other)
        self.addCleanup(other.close)
        other_canvas = active_canvas_for_window(other)
        add_bond_between_points_for(other_canvas, QPointF(-20, 0), QPointF(20, 0))
        add_bond_between_points_for(
            active_canvas_for_window(self.window), QPointF(-20, 0), QPointF(20, 0)
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            doc = Path(temp_dir) / "other.cdxml"
            self.assertTrue(
                other.services.document_action_service.save_canvas_to_path(
                    other, str(doc)
                )
            )
            before = doc.read_bytes()
            alias = Path(temp_dir) / "alias.mol"
            self._hard_link_or_skip(doc, alias)
            message_box = self._export_mol_through_dialog(alias)
            message_box.warning.assert_called_once()
            self.assertEqual(alias.read_bytes(), before)
            for canvas in other.tab_references.all_canvases():
                other.services.canvas_document_service.mark_clean(canvas)

    def test_mol_export_refuses_alias_of_protected_import_source(self) -> None:
        canvas = active_canvas_for_window(self.window)
        add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "external.cdxml"
            source.write_bytes(b"<CDXML/>")
            alias = Path(temp_dir) / "alias.mol"
            self._hard_link_or_skip(source, alias)
            metadata = canvas.runtime_state.document_metadata_state
            metadata.protected_import_source_path = str(source)
            self.addCleanup(setattr, metadata, "protected_import_source_path", None)
            message_box = self._export_mol_through_dialog(alias)
            message_box.warning.assert_called_once()
            self.assertEqual(alias.read_bytes(), b"<CDXML/>")

    def test_export_paths_do_not_reprompt_a_dialog_confirmed_target(self) -> None:
        add_bond_between_points_for(
            active_canvas_for_window(self.window), QPointF(-20, 0), QPointF(20, 0)
        )
        # The normalizers round-trip through Path(), so the returned string can
        # differ from the typed one (collapsed slashes here, backslashes on
        # Windows) while naming the same file the dialog already confirmed —
        # the guard must compare path identity, not strings.
        with tempfile.TemporaryDirectory() as temp_dir:
            existing = Path(temp_dir) / "target.mol"
            existing.write_text("sentinel")
            file_dialog = mock.Mock()
            file_dialog.getSaveFileName.return_value = (
                f"{temp_dir}//./target.mol",
                "",
            )
            message_box = mock.Mock()
            session_service = mock.Mock()

            with mock.patch.object(
                document_action_module,
                "document_session_service_for_window",
                return_value=session_service,
            ):
                self.service.export_mol(
                    self.window,
                    file_dialog=file_dialog,
                    message_box=message_box,
                )
            message_box.question.assert_not_called()
            session_service.export_mol.assert_called_once()

    def test_export_figure_confirms_replacing_the_file_the_format_retargets_to(
        self,
    ) -> None:
        # Typing another format's extension retargets the write, so the file
        # that gets replaced is not the name the save dialog confirmed.
        with tempfile.TemporaryDirectory() as temp_dir:
            existing = Path(temp_dir) / "target.svg"
            existing.write_text("sentinel")
            file_dialog = mock.Mock()
            file_dialog.getSaveFileName.return_value = (
                str(Path(temp_dir) / "target.pdf"),
                "",
            )
            message_box = mock.Mock()
            message_box.question.return_value = QMessageBox.StandardButton.No
            session_service = mock.Mock()

            with contextlib.ExitStack() as stack:
                stack.enter_context(
                    mock.patch.object(
                        document_action_module,
                        "document_session_service_for_window",
                        return_value=session_service,
                    )
                )
                stack.enter_context(
                    mock.patch(
                        "chemvas.ui.window.main_window_document_action_service."
                        "prompt_export_options",
                        return_value=SimpleNamespace(
                            fmt="svg",
                            scope="sheet",
                            dpi=300,
                            background="transparent",
                            sizing="bond",
                        ),
                    )
                )
                self.service.export_figure(
                    self.window,
                    file_dialog=file_dialog,
                    message_box=message_box,
                )
            session_service.export_figure.assert_not_called()
            message_box.question.assert_called_once()
            self.assertEqual(existing.read_text(), "sentinel")

    def test_normalized_confirmation_is_bound_to_destination_and_bytes(self) -> None:
        add_bond_between_points_for(
            active_canvas_for_window(self.window), QPointF(-20, 0), QPointF(20, 0)
        )
        for action, fmt in (
            ("save_canvas_as", "cdxml"),
            ("export_mol", "mol"),
            ("export_figure", "svg"),
            ("export_figure", "cdxml"),
        ):
            for retarget in (False, True):
                with self.subTest(action=action, fmt=fmt, retarget=retarget):
                    self._check_overwrite_race(action, fmt, retarget)

    def _check_overwrite_race(self, action: str, fmt: str, retarget: bool) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chosen = root / f"out.{fmt}"
            first = root / f"a.{fmt}" if retarget else chosen
            second = root / f"b.{fmt}"
            first.write_bytes(b"original")
            second.write_bytes(b"original")
            if retarget:
                try:
                    chosen.symlink_to(first)
                except OSError as exc:
                    self.skipTest(str(exc))

            def accept(*args):
                if retarget:
                    chosen.unlink()
                    chosen.symlink_to(second)
                else:
                    first.write_bytes(b"external")
                return QMessageBox.StandardButton.Yes

            dialog = mock.Mock()
            dialog.getSaveFileName.return_value = (str(root / "out"), "")
            messages = mock.Mock()
            messages.question.side_effect = accept
            options = FigureExportOptions(
                fmt=fmt, scope="sheet", dpi=300, background="transparent", sizing="bond"
            )
            with (
                mock.patch.object(
                    document_action_module,
                    "prompt_export_options",
                    return_value=options,
                ),
                mock.patch.object(self.service, "save_canvas_to_path") as save,
                mock.patch.object(
                    document_action_module, "document_session_service_for_window"
                ) as session,
            ):
                getattr(self.service, action)(
                    self.window, file_dialog=dialog, message_box=messages
                )
            messages.question.assert_called_once()
            messages.warning.assert_called_once()
            save.assert_not_called()
            session.return_value.export_mol.assert_not_called()
            session.return_value.export_figure.assert_not_called()
            self.assertEqual(
                first.read_bytes(), b"original" if retarget else b"external"
            )
            self.assertEqual(second.read_bytes(), b"original")

    def test_export_paths_confirm_overwrite_when_normalization_retargets(
        self,
    ) -> None:
        add_bond_between_points_for(
            active_canvas_for_window(self.window), QPointF(-20, 0), QPointF(20, 0)
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            cases = (
                ("target.mol", "export_mol", "export_mol"),
                ("target.svg", "export_figure", "export_figure"),
            )
            for existing_name, method_name, session_method in cases:
                with self.subTest(surface=method_name):
                    existing = Path(temp_dir) / existing_name
                    existing.write_text("sentinel")
                    file_dialog = mock.Mock()
                    file_dialog.getSaveFileName.return_value = (
                        str(Path(temp_dir) / "target"),
                        "",
                    )
                    message_box = mock.Mock()
                    message_box.question.return_value = QMessageBox.StandardButton.No
                    session_service = mock.Mock()

                    with contextlib.ExitStack() as stack:
                        stack.enter_context(
                            mock.patch.object(
                                document_action_module,
                                "document_session_service_for_window",
                                return_value=session_service,
                            )
                        )
                        if method_name == "export_figure":
                            stack.enter_context(
                                mock.patch(
                                    "chemvas.ui.window.main_window_document_action_service."
                                    "prompt_export_options",
                                    return_value=SimpleNamespace(
                                        fmt="svg",
                                        scope="sheet",
                                        dpi=300,
                                        background="transparent",
                                        sizing="bond",
                                    ),
                                )
                            )
                        getattr(self.service, method_name)(
                            self.window,
                            file_dialog=file_dialog,
                            message_box=message_box,
                        )
                    getattr(session_service, session_method).assert_not_called()
                    message_box.question.assert_called_once()

    def test_export_figure_forwards_limits_and_reports_guard_failure(self) -> None:
        file_dialog = mock.Mock()
        file_dialog.getSaveFileName.return_value = ("figure.svg", "")
        message_box = mock.Mock()
        session = mock.Mock()
        session.export_figure.side_effect = MinimumFontSizeError(
            5.762193,
            7.25,
            {"kind": "arrow", "index": 1, "part": "label", "script": True},
        )
        options = FigureExportOptions(
            fmt="svg",
            sizing="custom",
            scope="sheet",
            dpi=300,
            background="transparent",
            target_width_mm=83.75,
            max_height_mm=120.25,
            min_font_pt=7.25,
        )
        with (
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.prompt_export_options",
                return_value=options,
            ),
            mock.patch.object(
                document_action_module,
                "document_session_service_for_window",
                return_value=session,
            ),
        ):
            self.service.export_figure(
                self.window, file_dialog=file_dialog, message_box=message_box
            )
        session.export_figure.assert_called_once_with(
            "figure.svg",
            fmt="svg",
            scope="sheet",
            dpi=300,
            background="transparent",
            sizing="custom",
            target_width_mm=83.75,
            max_height_mm=120.25,
            min_font_pt=7.25,
        )
        message_box.warning.assert_called_once()
        message = message_box.warning.call_args.args[2]
        self.assertIn("5.76 pt", message)
        self.assertIn("7.25 pt", message)
        self.assertIn("Increase the export width", message)
        self.assertIn("No file was written", message)
        self.assertNotIn("--min-font-pt", message)
        self.assertNotIn("'kind'", message)
        self.assertNotIn("Exported:", self.window.statusBar().currentMessage())

    def test_export_height_failure_explains_gui_controls_and_preserves_destination(
        self,
    ) -> None:
        canvas = active_canvas_for_window(self.window)
        add_bond_between_points_for(canvas, QPointF(-20, -30), QPointF(20, 30))
        before = canvas.services.canvas_document_session_service.snapshot_state()
        with tempfile.TemporaryDirectory() as temp_dir:
            for fmt in ("svg", "pdf", "png", "tiff"):
                for existing in (False, True):
                    with self.subTest(fmt=fmt, existing=existing):
                        path = Path(temp_dir) / f"figure-{existing}.{fmt}"
                        sentinel = b"previous successful export"
                        if existing:
                            path.write_bytes(sentinel)
                        options = FigureExportOptions(
                            fmt=fmt,
                            sizing="custom",
                            scope="sheet",
                            dpi=300,
                            background="white",
                            target_width_mm=84,
                            max_height_mm=1,
                        )
                        file_dialog = mock.Mock()
                        file_dialog.getSaveFileName.return_value = (str(path), "")
                        message_box = mock.Mock()
                        with mock.patch(
                            "chemvas.ui.window.main_window_document_action_service."
                            "prompt_export_options",
                            return_value=options,
                        ):
                            self.service.export_figure(
                                self.window,
                                file_dialog=file_dialog,
                                message_box=message_box,
                            )
                        message_box.warning.assert_called_once()
                        message = message_box.warning.call_args.args[2]
                        self.assertIn("The exported figure is", message)
                        self.assertIn("the maximum is 1 mm", message)
                        self.assertIn("Reduce the export width", message)
                        self.assertIn("Maximum height", message)
                        self.assertIn("No file was written or resized", message)
                        self.assertNotIn("--max-height-mm", message)
                        self.assertNotIn(
                            "Exported:", self.window.statusBar().currentMessage()
                        )
                        if existing:
                            self.assertEqual(path.read_bytes(), sentinel)
                        else:
                            self.assertFalse(path.exists())
                        self.assertEqual(
                            canvas.services.canvas_document_session_service.snapshot_state(),
                            before,
                        )

    def test_export_figure_cancel_does_not_request_path_or_session(self) -> None:
        file_dialog = mock.Mock()
        with (
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.prompt_export_options",
                return_value=None,
            ),
            mock.patch.object(
                document_action_module, "document_session_service_for_window"
            ) as session,
        ):
            self.service.export_figure(self.window, file_dialog=file_dialog)
        file_dialog.getSaveFileName.assert_not_called()
        session.assert_not_called()

    def test_export_figure_cancelled_destination_does_not_call_session(self) -> None:
        file_dialog = mock.Mock()
        file_dialog.getSaveFileName.return_value = ("", "")
        options = FigureExportOptions(
            fmt="svg",
            sizing="custom",
            scope="sheet",
            dpi=300,
            background="transparent",
            target_width_mm=84,
            min_font_pt=7,
        )
        with (
            mock.patch(
                "chemvas.ui.window.main_window_document_action_service.prompt_export_options",
                return_value=options,
            ),
            mock.patch.object(
                document_action_module, "document_session_service_for_window"
            ) as session,
        ):
            self.service.export_figure(self.window, file_dialog=file_dialog)
        file_dialog.getSaveFileName.assert_called_once()
        session.assert_not_called()

    def _assert_directory_style_output_refused(self, run, *, title, suffixes=None):
        for suffix in suffixes or ("/", "/.", "/./", "/.."):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as raw:
                root = Path(raw)
                message_box = mock.Mock()
                with mock.patch.object(
                    document_action_module, "document_session_service_for_window"
                ) as session:
                    run(str(root / "out") + suffix, message_box)
                session.assert_not_called()
                message_box.warning.assert_called_once()
                self.assertEqual(message_box.warning.call_args.args[1], title)
                self.assertIn("not a directory", message_box.warning.call_args.args[2])
                self.assertEqual(list(root.iterdir()), [])

    def test_save_as_refuses_directory_style_dialog_text_before_normalizing(
        self,
    ) -> None:
        def run(raw, message_box):
            file_dialog = mock.Mock()
            file_dialog.getSaveFileName.return_value = (raw, "")
            with mock.patch.object(
                self.service, "save_canvas_to_path"
            ) as save_canvas_to_path:
                self.assertFalse(
                    self.service.save_canvas_as(
                        self.window, file_dialog=file_dialog, message_box=message_box
                    )
                )
            save_canvas_to_path.assert_not_called()

        self._assert_directory_style_output_refused(run, title="Save Error")

    def test_save_to_path_refuses_directory_style_text_without_writing(self) -> None:
        for suffix in ("/", "/."):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as raw:
                root = Path(raw)
                message_box = mock.Mock()
                self.assertFalse(
                    self.service.save_canvas_to_path(
                        self.window,
                        str(root / "out.cdxml") + suffix,
                        message_box=message_box,
                    )
                )
                message_box.warning.assert_called_once()
                self.assertEqual(message_box.warning.call_args.args[1], "Save Error")
                self.assertIn("not a directory", message_box.warning.call_args.args[2])
                self.assertEqual(list(root.iterdir()), [])

    def test_export_mol_refuses_directory_style_dialog_text(self) -> None:
        add_bond_between_points_for(
            active_canvas_for_window(self.window), QPointF(-20, 0), QPointF(20, 0)
        )

        def run(raw, message_box):
            file_dialog = mock.Mock()
            file_dialog.getSaveFileName.return_value = (raw, "")
            self.service.export_mol(
                self.window, file_dialog=file_dialog, message_box=message_box
            )

        self._assert_directory_style_output_refused(run, title="Export Error")

    def test_export_figure_refuses_directory_style_dialog_text(self) -> None:
        options = FigureExportOptions(
            fmt="svg",
            sizing="custom",
            scope="sheet",
            dpi=300,
            background="transparent",
            target_width_mm=84,
            min_font_pt=7,
        )

        def run(raw, message_box):
            file_dialog = mock.Mock()
            file_dialog.getSaveFileName.return_value = (raw, "")
            with mock.patch(
                "chemvas.ui.window.main_window_document_action_service.prompt_export_options",
                return_value=options,
            ):
                self.service.export_figure(
                    self.window, file_dialog=file_dialog, message_box=message_box
                )

        self._assert_directory_style_output_refused(run, title="Export Error")

    def test_load_canvas_dialog_advertises_only_public_document_suffixes(
        self,
    ) -> None:
        file_dialog = mock.Mock()
        file_dialog.getOpenFileName.return_value = ("", "")

        self.assertFalse(self.service.load_canvas(self.window, file_dialog=file_dialog))

        file_dialog.getOpenFileName.assert_called_once()
        self.assertEqual(
            file_dialog.getOpenFileName.call_args.args[3],
            (
                "CDXML / MDL Molfile (*.cdxml *.mol);;ChemDraw XML (*.cdxml);;"
                "MDL Molfile (*.mol);;All Files (*)"
            ),
        )

    def test_load_canvas_from_path_reuses_clean_untitled_canvas(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "input.cdxml"
            state = active_canvas_for_window(
                self.window
            ).services.canvas_document_session_service.snapshot_state()
            write_document(path, state, version=CANVAS_FILE_VERSION)

            result = self.service.load_canvas_from_path(self.window, str(path))

        self.assertTrue(result)
        self.assertEqual(self.window.tab_references.canvas_count(), 1)
        self.assertEqual(
            self.window.tab_references.canvas_tabs.tabText(0), "input.cdxml"
        )
        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).runtime_state.document_metadata_state.file_path,
            str(path),
        )

    def test_load_canvas_from_path_rejects_legacy_json_document(self) -> None:
        message_box = mock.Mock()
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "recent-legacy.json"
            state = active_canvas_for_window(
                self.window
            ).services.canvas_document_session_service.snapshot_state()
            write_document(path, state, version=CANVAS_FILE_VERSION)

            with mock.patch(
                "chemvas.ui.window.main_window_document_action_service.default_read_document"
            ) as read_document:
                result = self.service.load_canvas_from_path(
                    self.window, str(path), message_box=message_box
                )

        self.assertFalse(result)
        read_document.assert_not_called()
        message_box.warning.assert_called_once_with(
            self.window,
            "Open Error",
            "Unsupported file type. Open a .cdxml or .mol file.",
        )
        self.assertIsNone(
            active_canvas_for_window(
                self.window
            ).runtime_state.document_metadata_state.file_path
        )

    def test_load_canvas_from_path_rejects_svg_without_changing_document(self) -> None:
        message_box = mock.Mock()
        canvas = active_canvas_for_window(self.window)
        before = canvas.services.canvas_document_session_service.snapshot_state()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "figure.svg"
            contents = '<svg xmlns="http://www.w3.org/2000/svg"/>'
            path.write_text(contents)
            self.assertFalse(
                self.service.load_canvas_from_path(
                    self.window, str(path), message_box=message_box
                )
            )
            self.assertEqual(path.read_text(), contents)
        self.assertEqual(
            canvas.services.canvas_document_session_service.snapshot_state(), before
        )
        message_box.warning.assert_called_once_with(
            self.window,
            "Open Error",
            "Unsupported file type. Open a .cdxml or .mol file.",
        )

    def test_mol_inherits_settings_without_copying_the_active_drawing(self) -> None:
        canvas = active_canvas_for_window(self.window)
        add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
        session = canvas.services.canvas_document_session_service
        expected = session.snapshot_state()["settings"]
        source = MoleculeModel()
        source.add_atom("O", 0, 0)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "oxygen.mol"
            path.write_text(write_molfile(source))
            with mock.patch.object(
                session, "snapshot_state", side_effect=AssertionError
            ):
                imported = self.service._imported_molfile_state(self.window, str(path))
        self.assertEqual(imported["settings"], expected)
        self.assertEqual(imported["model"]["bonds"], [])
        self.assertEqual(len(imported["model"]["atoms"]), 1)

    def test_mol_round_trips_keep_unbonded_ions_at_the_same_distance(self) -> None:
        source = MoleculeModel()
        source.add_atom("Na", -2.25, -0.75)
        source.add_atom("Cl", 2.25, 0.75)
        charges = {0: {"formal_charge": 1}, 1: {"formal_charge": -1}}
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "salt.mol"
            path.write_text(write_molfile(source, atom_annotations=charges))
            for index in range(3):
                self.assertTrue(
                    self.service.load_canvas_from_path(
                        self.window, str(path), target_provider=lambda: self.window
                    )
                )
                canvas = active_canvas_for_window(self.window)
                length = canvas.renderer.style.bond_length_px
                a, b = canvas.model.atoms.values()
                self.assertAlmostEqual(b.x - a.x, 3 * length)
                self.assertAlmostEqual(b.y - a.y, length)
                canvas.services.selection.select_all()
                path = Path(temp_dir) / f"salt-{index}.mol"
                messages = self._export_mol_through_dialog(path, selected_only=True)
                messages.warning.assert_not_called()
                exported = parse_molfile(path.read_text())
                self.assertEqual(exported.atom_annotations, charges)
                self.assertEqual(exported.bonds, [])
                a, b = exported.atoms.values()
                self.assertAlmostEqual(b.x - a.x, 4.5)
                self.assertAlmostEqual(b.y - a.y, 1.5)

    def test_mol_isolated_carbon_is_visible_and_exportable(self) -> None:
        source = MoleculeModel()
        source.add_atom("C", 0.0, 0.0)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "carbon.mol"
            path.write_text(write_molfile(source))
            self.assertTrue(
                self.service.load_canvas_from_path(
                    self.window, str(path), target_provider=lambda: self.window
                )
            )
            canvas = active_canvas_for_window(self.window)
            self.assertIn(0, canvas.runtime_state.atom_graphics_state.atom_items)
            canvas.services.selection.select_all()
            svg = path.with_suffix(".svg")
            canvas.services.canvas_document_session_service.export_figure(
                str(svg), fmt="svg", scope="selection"
            )
            self.assertIn("<svg", svg.read_text(encoding="utf-8"))

    def test_mol_shows_annotated_isolated_carbons_and_keeps_bonded_carbons_implicit(
        self,
    ) -> None:
        source = MoleculeModel()
        for x in range(4):
            source.add_atom("C", x * 30.0, 0.0)
        source.add_bond(1, 2)
        annotations = {0: {"formal_charge": -1}, 3: {"radical_electrons": 2}}
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "mixed.mol"
            path.write_text(write_molfile(source, atom_annotations=annotations))
            self.assertTrue(
                self.service.load_canvas_from_path(
                    self.window, str(path), target_provider=lambda: self.window
                )
            )
            canvas = active_canvas_for_window(self.window)
            self.assertEqual(
                set(canvas.runtime_state.atom_graphics_state.atom_items), {0, 3}
            )
            self.assertEqual(canvas.model.atom_annotations, annotations)

    def test_load_canvas_from_path_imports_mol_as_untitled_document(self) -> None:
        source = MoleculeModel()
        a = source.add_atom("C", 0.0, 0.0)
        b = source.add_atom("N", 30.0, 0.0)
        c = source.add_atom("O", 60.0, 0.0)
        source.add_bond(a, b, 1)
        source.add_bond(b, c, 1)
        message_box = mock.Mock()

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "ethanol.mol"
            path.write_text(
                write_molfile(
                    source,
                    atom_annotations={
                        b: {"formal_charge": 2, "radical_electrons": 2},
                        c: {"formal_charge": -1},
                    },
                ),
                encoding="utf-8",
            )
            with mock.patch(
                "chemvas.ui.window.main_window_document_action_service.record_recent"
            ) as record_recent:
                result = self.service.load_canvas_from_path(
                    self.window,
                    str(path),
                    message_box=message_box,
                    target_provider=lambda: self.window,
                )

        self.assertTrue(result)
        message_box.warning.assert_not_called()
        # The import has no backing .cdxml document: it must stay untitled
        # (Save prompts for a new path instead of overwriting the .mol) and
        # must not enter the recent-files list.
        record_recent.assert_not_called()
        canvas = active_canvas_for_window(self.window)
        self.assertIsNone(canvas.runtime_state.document_metadata_state.file_path)
        self.assertEqual(
            self.window.tab_references.canvas_tabs.tabText(0), "ethanol.mol"
        )
        model = canvas.model
        self.assertEqual(
            sorted(atom.element for atom in model.atoms.values()), ["C", "N", "O"]
        )
        expected_annotations = {
            b: {"formal_charge": 2, "radical_electrons": 2},
            c: {"formal_charge": -1},
        }
        self.assertEqual(model.atom_annotations, expected_annotations)
        self.assertEqual(
            mark_kinds_by_atom_for(canvas),
            {b: ["plus", "plus", "radical", "radical"], c: ["minus"]},
        )
        base_mark_distance = canvas.renderer.style.bond_length_px * 0.2
        for atom_id in (b, c):
            for mark in mark_registry_for(canvas).get_for_atom(atom_id) or ():
                mark_data = mark.data(1)
                self.assertGreater(
                    math.hypot(mark_data["dx"], mark_data["dy"]),
                    base_mark_distance,
                )
        export_model, export_annotations = build_mol_export_payload_for(canvas)
        self.assertEqual(export_annotations, expected_annotations)
        reparsed = parse_molfile(
            write_molfile(export_model, atom_annotations=export_annotations)
        )
        self.assertEqual(reparsed.atom_annotations, expected_annotations)
        self.assertFalse(self.window.services.canvas_document_service.is_dirty(canvas))
        self.assertTrue(
            all(
                "_auto_position" not in mark
                for mark in canvas.services.canvas_document_session_service.snapshot_state()[
                    "marks"
                ]
            )
        )
        live_bonds = [bond for bond in model.bonds if bond is not None]
        self.assertEqual(len(live_bonds), 2)
        # The structure is rescaled to the canvas bond length and centred on
        # the sheet (the sheet is centred on the scene origin).
        for bond in live_bonds:
            self.assertAlmostEqual(
                math.hypot(
                    model.atoms[bond.a].x - model.atoms[bond.b].x,
                    model.atoms[bond.a].y - model.atoms[bond.b].y,
                ),
                canvas.renderer.style.bond_length_px,
                delta=0.1,
            )
        min_x, min_y, max_x, max_y = model.bounds()
        self.assertAlmostEqual(min_x + (max_x - min_x) / 2.0, 0.0, delta=0.1)
        self.assertAlmostEqual(min_y + (max_y - min_y) / 2.0, 0.0, delta=0.1)

    def test_mol_headers_accept_non_utf8_bytes_without_changing_structure(self) -> None:
        self.assertTrue(QTest.qWaitForWindowExposed(self.window, 5000))
        source = MoleculeModel()
        a = source.add_atom("C", 0.0, 0.0)
        b = source.add_atom("O", 30.0, 0.0)
        source.add_bond(a, b)
        original = write_molfile(source).encode("utf-8")
        with tempfile.TemporaryDirectory() as temp_dir:
            for ending in (b"\n", b"\r\n", b"\r"):
                for header_index in range(3):
                    with self.subTest(ending=ending, header=header_index):
                        lines = original.split(b"\n")
                        lines[header_index] = b"Ester \xc5\x0b\x85 title"
                        raw = ending.join(lines)
                        path = Path(temp_dir) / "header.mol"
                        path.write_bytes(raw)
                        message_box = mock.Mock()
                        self.assertTrue(
                            self.service.load_canvas_from_path(
                                self.window,
                                str(path),
                                message_box=message_box,
                                target_provider=lambda: self.window,
                            )
                        )
                        message_box.warning.assert_not_called()
                        canvas = active_canvas_for_window(self.window)
                        self.assertEqual(
                            [atom.element for atom in canvas.model.atoms.values()],
                            ["C", "O"],
                        )
                        self.assertEqual(len(canvas.model.bonds), 1)
                        self.assertIsNone(
                            canvas.runtime_state.document_metadata_state.file_path
                        )
                        self.assertEqual(path.read_bytes(), raw)

    def test_mol_structural_encoding_error_preserves_drawing_and_redo(self) -> None:
        canvas = active_canvas_for_window(self.window)
        add_bond_between_points_for(canvas, QPointF(0, 0), QPointF(20, 0))
        history = history_service_for_window(self.window)
        history.undo()
        self.assertTrue(history.can_redo())
        before = canvas.services.canvas_document_session_service.snapshot_state()
        stacks = history.capture_stack_snapshot()
        lines = write_molfile(MoleculeModel()).encode().split(b"\n")
        lines[3] += b"\xff"
        raw = b"\n".join(lines)
        message_box, target_provider = mock.Mock(), mock.Mock()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid-body.mol"
            path.write_bytes(raw)
            self.assertFalse(
                self.service.load_canvas_from_path(
                    self.window,
                    str(path),
                    message_box=message_box,
                    target_provider=target_provider,
                )
            )
            self.assertEqual(path.read_bytes(), raw)
        target_provider.assert_not_called()
        message_box.warning.assert_called_once()
        self.assertIn(
            "structural data on line 4 is not valid UTF-8",
            message_box.warning.call_args.args[2],
        )
        self.assertEqual(
            canvas.services.canvas_document_session_service.snapshot_state(), before
        )
        history.verify_stack_snapshot(stacks)

    def test_mol_annotation_mark_failure_restores_the_previous_document(self) -> None:
        canvas = active_canvas_for_window(self.window)
        before = canvas.services.canvas_document_session_service.snapshot_state()
        source = MoleculeModel()
        atom_id = source.add_atom("N", 0.0, 0.0)
        message_box = mock.Mock()
        mark_calls = 0

        from chemvas.ui.annotations.materialize import create_scene_item_from_state

        def fail_second_mark(*args, **kwargs):
            nonlocal mark_calls
            if args[1]["kind"] == "mark":
                mark_calls += 1
                if mark_calls == 2:
                    return None
            return create_scene_item_from_state(*args, **kwargs)

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "charged.mol"
            path.write_text(
                write_molfile(source, atom_annotations={atom_id: {"formal_charge": 2}}),
                encoding="utf-8",
            )
            with mock.patch(
                "chemvas.ui.canvas.document_scene.create_scene_item_from_state",
                side_effect=fail_second_mark,
            ):
                result = self.service.load_canvas_from_path(
                    self.window,
                    str(path),
                    message_box=message_box,
                    target_provider=lambda: self.window,
                )

        self.assertFalse(result)
        self.assertEqual(mark_calls, 2)
        message_box.warning.assert_called_once()
        self.assertIn("atom annotation", message_box.warning.call_args.args[2])
        self.assertEqual(
            canvas.services.canvas_document_session_service.snapshot_state(), before
        )

    def test_load_canvas_from_path_rejects_invalid_mol_without_a_new_window(
        self,
    ) -> None:
        message_box = mock.Mock()
        spawned: list[object] = []

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "broken.mol"
            path.write_text(
                write_molfile(MoleculeModel()).replace("V2000", "V3000"),
                encoding="utf-8",
            )
            result = self.service.load_canvas_from_path(
                self.window,
                str(path),
                message_box=message_box,
                target_provider=lambda: spawned.append(object()),
            )

        self.assertFalse(result)
        # The file is rejected before a destination window is resolved, so a
        # broken .mol never spawns an empty window.
        self.assertEqual(spawned, [])
        message_box.warning.assert_called_once()
        self.assertIn("V3000", message_box.warning.call_args.args[2])
        self.assertEqual(self.window.tab_references.canvas_count(), 1)

    def test_failed_restore_closes_only_the_new_destination_window(self) -> None:
        from chemvas.bootstrap.file_open import document_open_target

        source = active_canvas_for_window(self.window)
        add_bond_between_points_for(source, QPointF(-20, 0), QPointF(20, 0))
        before = source.services.canvas_document_session_service.snapshot_state()
        previous = open_windows()
        spawned = []

        def target_provider():
            target = document_open_target(self.window)
            spawned.append(target)
            return target

        with (
            mock.patch(
                "chemvas.ui.window.main_window_canvas_document_service."
                "MainWindowCanvasDocumentService.open_state",
                side_effect=ValueError("Invalid embedded image"),
            ),
            mock.patch.object(self.service, "confirm_close_window") as confirm,
        ):
            result = self.service.load_canvas_from_path(
                self.window,
                "/tmp/failed-open.cdxml",
                message_box=mock.Mock(),
                read_document=mock.Mock(return_value=SimpleNamespace(state=before)),
                target_provider=target_provider,
            )
            confirm.assert_not_called()
        self.assertFalse(result)
        self.assertEqual(len(spawned), 1)
        self.assertNotEqual(spawned[0], self.window)
        self.assertEqual(open_windows(), previous)
        self.assertTrue(self.window.isVisible())
        self.assertEqual(
            source.services.canvas_document_session_service.snapshot_state(), before
        )

    def test_load_canvas_rejects_workbook_payload_without_importing(self) -> None:
        state = active_canvas_for_window(
            self.window
        ).services.canvas_document_session_service.snapshot_state()
        read_document = mock.Mock(
            return_value=SimpleNamespace(
                state={
                    "active_sheet_index": 0,
                    "sheets": [
                        {"name": "Canvas 1", "kind": "canvas", "content": state}
                    ],
                }
            )
        )
        message_box = mock.Mock()

        result = self.service.load_canvas_from_path(
            self.window,
            "/tmp/workbook.cdxml",
            message_box=message_box,
            read_document=read_document,
        )

        self.assertFalse(result)
        self.assertEqual(self.window.tab_references.canvas_count(), 1)
        message_box.warning.assert_called_once()

    def test_confirm_close_canvas_handles_save_discard_and_cancel(self) -> None:
        canvas = active_canvas_for_window(self.window)
        add_bond_between_points_for(canvas, QPointF(-20.0, 0.0), QPointF(20.0, 0.0))
        message_box = mock.Mock()
        message_box.question.return_value = QMessageBox.StandardButton.Cancel

        self.assertFalse(
            self.service.confirm_close_canvas(
                self.window, canvas, message_box=message_box
            )
        )

        message_box.question.return_value = QMessageBox.StandardButton.Discard
        self.assertTrue(
            self.service.confirm_close_canvas(
                self.window, canvas, message_box=message_box
            )
        )

        message_box.question.return_value = QMessageBox.StandardButton.Save
        with mock.patch.object(
            self.service, "save_canvas", return_value=True
        ) as save_canvas:
            self.assertTrue(
                self.service.confirm_close_canvas(
                    self.window, canvas, message_box=message_box
                )
            )
        save_canvas.assert_called_once_with(self.window, canvas=canvas)
