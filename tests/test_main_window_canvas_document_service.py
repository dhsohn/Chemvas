import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QCoreApplication, QEvent, QPointF
from PyQt6.QtWidgets import QApplication

from chemvas.bootstrap.main_window import build_main_window
from chemvas.ui.molecule.structure_mutation_access import add_bond_between_points_for
from chemvas.ui.window.main_window_ports import active_canvas_for_window


class MainWindowCanvasDocumentServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.window = build_main_window()
        self.window.show()
        self.app.processEvents()
        self.service = self.window.services.canvas_document_service

    def tearDown(self) -> None:
        for canvas in self.window.tab_references.all_canvases():
            self.service.mark_clean(canvas)
        self.window.close()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_bootstrap_creates_clean_canvas_one(self) -> None:
        canvas = active_canvas_for_window(self.window)

        self.assertEqual(self.window.tab_references.canvas_count(), 1)
        self.assertEqual(self.window.tab_references.canvas_tabs.tabText(0), "Canvas 1")
        self.assertEqual(self.window.windowTitle(), "Canvas 1 — Chemvas[*]")
        self.assertIsNone(canvas.runtime_state.document_metadata_state.file_path)
        self.assertFalse(self.service.is_dirty(canvas))

    def test_new_canvas_creates_independent_clean_canvas_with_template_settings(
        self,
    ) -> None:
        first = active_canvas_for_window(self.window)
        first.renderer.set_bond_length(42.0)

        second = self.service.new_canvas(self.window)

        self.assertIsNot(first, second)
        self.assertEqual(self.window.tab_references.canvas_count(), 2)
        self.assertEqual(self.window.tab_references.canvas_tabs.tabText(1), "Canvas 2")
        self.assertEqual(self.window.windowTitle(), "Canvas 2 — Chemvas[*]")
        self.assertIs(self.window.tab_references.canvas_tabs.currentWidget(), second)
        self.assertEqual(second.renderer.style.bond_length_px, 42.0)
        self.assertFalse(self.service.is_dirty(second))

    def test_title_and_modified_flag_follow_active_canvas(self) -> None:
        first = active_canvas_for_window(self.window)
        add_bond_between_points_for(first, QPointF(-20, 0), QPointF(20, 0))
        second = self.service.new_canvas(self.window)
        tabs = self.window.tab_references.canvas_tabs
        self.service.refresh_tab_title(self.window, first)
        self.assertEqual(self.window.windowTitle(), "Canvas 2 — Chemvas[*]")
        self.assertFalse(self.window.isWindowModified())

        tabs.setCurrentWidget(first)
        self.assertEqual(self.window.windowTitle(), "Canvas 1 — Chemvas[*]")
        self.assertTrue(self.window.isWindowModified())
        tabs.setCurrentWidget(second)
        self.assertEqual(self.window.windowTitle(), "Canvas 2 — Chemvas[*]")
        self.assertFalse(self.window.isWindowModified())

        self.service.remove_canvas(self.window, second)
        self.assertEqual(self.window.windowTitle(), "Canvas 1 — Chemvas[*]")
        self.assertTrue(self.window.isWindowModified())

    def test_reuse_rejects_clean_structure_without_serializing_it(self) -> None:
        canvas = active_canvas_for_window(self.window)
        add_bond_between_points_for(canvas, QPointF(-20, 0), QPointF(20, 0))
        self.service.mark_clean(canvas)
        session = canvas.services.canvas_document_session_service
        with mock.patch.object(session, "snapshot_state", side_effect=AssertionError):
            self.assertIsNone(self.service.reusable_open_target(self.window))

    def test_reuse_preserves_unsaved_settings_on_empty_canvas(self) -> None:
        canvas = active_canvas_for_window(self.window)
        self.assertIs(self.service.reusable_open_target(self.window), canvas)
        canvas.renderer.set_bond_length(42.0)
        self.assertIsNone(self.service.reusable_open_target(self.window))

    def test_open_state_reuses_only_clean_untitled_single_canvas(self) -> None:
        first = active_canvas_for_window(self.window)
        add_bond_between_points_for(first, QPointF(-20.0, 0.0), QPointF(20.0, 0.0))
        state = first.services.canvas_document_session_service.snapshot_state()
        self.assertTrue(
            self.window.services.document_action_service.save_canvas_to_path(
                self.window,
                str(self.directory / "first.cdxml"),
            )
        )

        opened_path = str(self.directory / "opened.cdxml")
        opened = self.service.open_state(
            self.window, state=state, file_path=opened_path
        )

        self.assertIsNot(opened, first)
        self.assertEqual(self.window.tab_references.canvas_count(), 2)
        self.assertEqual(
            self.window.tab_references.canvas_tabs.tabText(1), "opened.cdxml"
        )
        self.assertEqual(self.window.windowTitle(), "opened.cdxml — Chemvas[*]")
        self.assertEqual(
            opened.runtime_state.document_metadata_state.file_path, opened_path
        )

    def test_document_service_rejects_noncanonical_backing_paths(self) -> None:
        canvas = active_canvas_for_window(self.window)
        state = canvas.services.canvas_document_session_service.snapshot_state()

        with self.assertRaisesRegex(ValueError, r"\.cdxml filename extension"):
            self.service.set_file_path(canvas, "/tmp/retired.json")
        self.assertIsNone(canvas.runtime_state.document_metadata_state.file_path)

        with self.assertRaisesRegex(ValueError, r"\.cdxml filename extension"):
            self.service.open_state(
                self.window,
                state=state,
                file_path="/tmp/retired.json",
            )
        self.assertIsNone(canvas.runtime_state.document_metadata_state.file_path)
        self.assertEqual(self.window.tab_references.canvas_count(), 1)

        with self.assertRaisesRegex(ValueError, r"\.cdxml filename extension"):
            self.service.add_canvas(
                self.window,
                state=state,
                file_path="/tmp/retired.json",
            )
        self.assertEqual(self.window.tab_references.canvas_count(), 1)

    def test_recovered_dirty_status_skips_snapshot_until_saved(self) -> None:
        canvas = active_canvas_for_window(self.window)
        session = canvas.services.canvas_document_session_service
        self.service.mark_dirty(canvas)
        with mock.patch.object(
            session, "snapshot_state", wraps=session.snapshot_state
        ) as snapshot:
            self.assertTrue(self.service.is_dirty(canvas))
            snapshot.assert_not_called()
            self.service.mark_clean(canvas)
            snapshot.reset_mock()
            self.assertFalse(self.service.is_dirty(canvas))
            snapshot.assert_called_once_with()

    def test_dirty_state_uses_snapshot_digest(self) -> None:
        canvas = active_canvas_for_window(self.window)
        self.assertFalse(self.service.is_dirty(canvas))

        add_bond_between_points_for(canvas, QPointF(-20.0, 0.0), QPointF(20.0, 0.0))

        self.assertTrue(self.service.is_dirty(canvas))
        self.service.mark_clean(canvas)
        self.assertFalse(self.service.is_dirty(canvas))

    def test_remove_canvas_clears_selected_graphics_before_deferred_delete(
        self,
    ) -> None:
        canvas = active_canvas_for_window(self.window)
        add_bond_between_points_for(
            canvas,
            QPointF(-20.0, 0.0),
            QPointF(20.0, 0.0),
        )
        bond_item = canvas.runtime_state.bond_graphics_state.bond_items.get(0, [])[0]
        bond_item.setSelected(True)
        scene = canvas.scene()
        selection_events: list[None] = []
        scene.selectionChanged.connect(lambda: selection_events.append(None))
        selection_events.clear()

        self.service.remove_canvas(self.window, canvas)

        self.assertTrue(scene.signalsBlocked())
        self.assertEqual(scene.items(), [])
        self.assertEqual(selection_events, [])
        QCoreApplication.sendPostedEvents(canvas, QEvent.Type.DeferredDelete)
        with self.assertRaises(RuntimeError):
            canvas.scene()
