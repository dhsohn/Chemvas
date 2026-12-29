import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QListWidget,
    QMessageBox,
    QPushButton,
)

from chemvas.bootstrap.main_window import build_main_window
from chemvas.features import cdxml_page_files, cdxml_pages
from chemvas.shell.window_registry import register_window
from chemvas.ui.canvas.canvas_document_metadata_state import set_document_file_path_for
from chemvas.ui.window import (
    main_window_cdxml_pages_actions as pages_actions,
)
from chemvas.ui.window import (
    main_window_document_action_service as document_action_module,
)
from chemvas.ui.window.cdxml_page_dialog import prompt_cdxml_page
from chemvas.ui.window.main_window_cdxml_pages_actions import (
    extract_page_for_window,
    offer_multipage_open,
    replace_page_for_window,
)
from chemvas.ui.window.main_window_ports import active_canvas_for_window
from tests.confirm_helpers import patch_confirmations
from tests.test_cdxml_page_files import (
    MULTIPAGE,
    SINGLE,
    TEN_EMPTY_PAGES,
    TWO_PAGES,
    fake_replace_page,
    fake_split_pages,
    with_fonts,
)

CDXML_FILTER = "ChemDraw XML (*.cdxml)"


class _PageActionTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        self.window = build_main_window()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.source = self.directory / "set.cdxml"
        self.source.write_bytes(MULTIPAGE)
        for name, fake in (
            ("split_pages", fake_split_pages),
            ("replace_page", fake_replace_page),
        ):
            patcher = mock.patch.object(cdxml_page_files, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.file_dialog = mock.Mock()
        self.message_box = mock.Mock()
        self.open_path = mock.Mock(return_value=True)
        for patcher in patch_confirmations():
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        documents = self.window.services.canvas_document_service
        for canvas in self.window.tab_references.all_canvases():
            documents.mark_clean(canvas)
        self.window.close()
        self.app.processEvents()

    def choose(self, index: int | None) -> mock.Mock:
        return mock.Mock(return_value=index)

    def pick_open(self, *paths: Path) -> None:
        self.file_dialog.getOpenFileName.side_effect = [
            (str(path), "") for path in paths
        ]

    def pick_save(self, path: Path) -> None:
        self.file_dialog.getSaveFileName.return_value = (str(path), CDXML_FILTER)

    def warnings(self) -> list[str]:
        return [str(call.args[2]) for call in self.message_box.warning.call_args_list]


class ExtractPageTest(_PageActionTestCase):
    def extract(self, chooser: mock.Mock, **kwargs: Any) -> bool:
        return extract_page_for_window(
            self.window,
            open_path=self.open_path,
            file_dialog=self.file_dialog,
            message_box=self.message_box,
            choose_page=chooser,
            **kwargs,
        )

    def test_extracts_the_chosen_page_to_a_new_file_and_opens_it(self) -> None:
        self.pick_open(self.source)
        target = self.directory / "page2.cdxml"
        self.pick_save(target)
        chooser = self.choose(1)

        self.assertTrue(self.extract(chooser))

        self.assertEqual(target.read_bytes(), fake_split_pages(MULTIPAGE)[1])
        self.assertEqual(self.source.read_bytes(), MULTIPAGE)
        self.open_path.assert_called_once_with(str(target))
        self.assertEqual(chooser.call_args.kwargs["accept_text"], "Extract and Open")
        self.assertEqual(
            chooser.call_args.kwargs["labels"],
            [
                "Page 1 of 3  (29 bytes)",
                "Page 2 of 3  (29 bytes)",
                "Page 3 of 3  (29 bytes)",
            ],
        )
        self.assertEqual(self.warnings(), [])
        suggested = self.file_dialog.getSaveFileName.call_args.args[2]
        self.assertEqual(Path(suggested).name, "set - page 2.cdxml")

    def test_cancelling_at_any_prompt_creates_nothing(self) -> None:
        self.file_dialog.getOpenFileName.side_effect = [("", "")]
        self.assertFalse(self.extract(self.choose(0)))

        self.pick_open(self.source)
        self.assertFalse(self.extract(self.choose(None)))

        self.pick_open(self.source)
        self.file_dialog.getSaveFileName.return_value = ("", "")
        self.assertFalse(self.extract(self.choose(0)))

        self.open_path.assert_not_called()
        self.assertEqual(os.listdir(self.directory), ["set.cdxml"])

    def test_refuses_to_overwrite_and_reports_the_error(self) -> None:
        self.pick_open(self.source)
        existing = self.directory / "taken.cdxml"
        existing.write_bytes(b"precious")
        self.pick_save(existing)

        self.assertFalse(self.extract(self.choose(0)))

        self.assertEqual(existing.read_bytes(), b"precious")
        self.assertEqual(self.source.read_bytes(), MULTIPAGE)
        self.open_path.assert_not_called()
        self.assertIn("already exists", self.warnings()[0])

    def test_refuses_to_overwrite_the_source_itself(self) -> None:
        self.pick_open(self.source)
        self.pick_save(self.source)

        self.assertFalse(self.extract(self.choose(0)))

        self.assertEqual(self.source.read_bytes(), MULTIPAGE)
        self.open_path.assert_not_called()
        self.assertEqual(len(self.warnings()), 1)

    def test_extract_never_reuses_the_path_of_a_moved_open_page(self) -> None:
        register_window(self.window)
        target = self.directory / "set - page 2.cdxml"
        target.write_bytes(SINGLE)
        set_document_file_path_for(active_canvas_for_window(self.window), str(target))
        target.rename(self.directory / "archive.cdxml")
        self.pick_open(self.source)
        self.pick_save(target.with_suffix(""))

        self.assertFalse(self.extract(self.choose(1)))

        self.assertFalse(target.exists())
        self.open_path.assert_not_called()
        self.assertIn("open Chemvas document", self.warnings()[0])

    def test_extract_reports_a_missing_output_folder(self) -> None:
        self.pick_open(self.source)
        self.pick_save(self.directory / "missing" / "page.cdxml")

        self.assertFalse(self.extract(self.choose(0)))

        self.open_path.assert_not_called()
        self.assertIn("page.cdxml", self.warnings()[0])

    def test_requires_the_cdxml_extension_but_completes_a_missing_one(self) -> None:
        self.pick_open(self.source)
        self.pick_save(self.directory / "page.txt")
        self.assertFalse(self.extract(self.choose(0)))
        self.assertIn(".cdxml", self.warnings()[0])
        self.assertFalse((self.directory / "page.txt").exists())

        self.pick_open(self.source)
        self.pick_save(self.directory / "bare")
        self.assertTrue(self.extract(self.choose(0)))
        self.assertTrue((self.directory / "bare.cdxml").exists())

    def test_single_page_source_is_pointed_to_normal_open(self) -> None:
        single = self.directory / "single.cdxml"
        single.write_bytes(SINGLE)
        self.pick_open(single)

        self.assertFalse(self.extract(self.choose(0)))

        self.message_box.information.assert_called_once()
        self.assertIn("only one page", self.message_box.information.call_args.args[2])
        self.open_path.assert_not_called()

    def test_unreadable_pages_are_reported(self) -> None:
        bad = self.directory / "bad.cdxml"
        bad.write_bytes(b"BAD")
        self.pick_open(bad)

        self.assertFalse(self.extract(self.choose(0)))

        self.assertIn("not a CDXML document", self.warnings()[0])
        self.open_path.assert_not_called()

    def test_missing_source_is_reported(self) -> None:
        self.pick_open(self.directory / "missing.cdxml")

        self.assertFalse(self.extract(self.choose(0)))

        self.assertEqual(len(self.warnings()), 1)

    def test_oversized_source_is_refused_before_it_is_split(self) -> None:
        self.pick_open(self.source)
        with (
            mock.patch.object(cdxml_page_files, "MAX_DOCUMENT_BYTES", 8),
            mock.patch.object(cdxml_page_files, "split_pages") as split,
        ):
            self.assertFalse(self.extract(self.choose(0)))

        split.assert_not_called()
        self.assertIn("byte limit", self.warnings()[0])

    def test_open_failure_is_the_open_flows_to_report(self) -> None:
        self.pick_open(self.source)
        target = self.directory / "page1.cdxml"
        self.pick_save(target)
        self.open_path.return_value = False

        self.assertFalse(self.extract(self.choose(0)))

        self.assertTrue(target.exists())

    def test_preloaded_pages_skip_the_source_prompt_and_read(self) -> None:
        target = self.directory / "page3.cdxml"
        self.pick_save(target)

        with mock.patch.object(
            pages_actions, "read_document_pages", side_effect=AssertionError
        ):
            opened = self.extract(
                self.choose(2),
                source_path=str(self.source),
                preloaded_pages=fake_split_pages(MULTIPAGE),
            )

        self.assertTrue(opened)
        self.file_dialog.getOpenFileName.assert_not_called()
        self.assertEqual(target.read_bytes(), fake_split_pages(MULTIPAGE)[2])


class ReplacePageTest(_PageActionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.edited = self.directory / "edited.cdxml"
        self.edited.write_bytes(b"<CDXML><page>7</page></CDXML>")
        self.result = self.directory / "set (edited).cdxml"
        self.open_url = mock.Mock(return_value=True)

    def replace(self, chooser: mock.Mock) -> bool:
        return replace_page_for_window(
            self.window,
            file_dialog=self.file_dialog,
            message_box=self.message_box,
            choose_page=chooser,
            open_url=self.open_url,
        )

    def confirmation(self, click: str | None) -> mock.Mock:
        """Stand in for the confirmation box; ``click`` names the button pressed."""
        box = mock.Mock()
        buttons: dict[str, mock.Mock] = {}

        def add_button(*args: Any) -> mock.Mock:
            name = args[0] if isinstance(args[0], str) else "OK"
            buttons[name] = mock.Mock()
            return buttons[name]

        box.addButton.side_effect = add_button
        box.clickedButton.side_effect = lambda: buttons.get(click or "")
        self.message_box.return_value = box
        return box

    def replace_successfully(self) -> bool:
        self.pick_open(self.source, self.edited)
        self.pick_save(self.result)
        return self.replace(self.choose(1))

    def test_dirty_page_in_another_window_blocks_replacement_by_alias(self) -> None:
        editor = build_main_window()
        self.addCleanup(editor.close)
        register_window(editor)
        canvas = active_canvas_for_window(editor)
        documents = editor.services.canvas_document_service
        documents.set_file_path(canvas, str(self.edited))
        documents.mark_dirty(canvas)
        self.addCleanup(documents.mark_clean, canvas)
        alias = self.directory / "alias.cdxml"
        alias.hardlink_to(self.edited)
        edited_bytes = self.edited.read_bytes()
        self.pick_open(self.source, alias)
        self.pick_save(self.result)

        self.assertFalse(self.replace(self.choose(1)))

        self.file_dialog.getSaveFileName.assert_not_called()
        self.assertFalse(self.result.exists())
        self.assertTrue(documents.is_dirty(canvas))
        self.assertEqual(self.source.read_bytes(), MULTIPAGE)
        self.assertEqual(self.edited.read_bytes(), edited_bytes)
        self.assertIn(alias.name, self.warnings()[0])
        self.assertIn("unsaved changes", self.warnings()[0])
        self.assertIn("Save", self.warnings()[0])

    def test_clean_open_page_can_replace_a_page(self) -> None:
        register_window(self.window)
        canvas = active_canvas_for_window(self.window)
        documents = self.window.services.canvas_document_service
        documents.set_file_path(canvas, str(self.edited))
        documents.mark_clean(canvas)
        edited_bytes = self.edited.read_bytes()

        self.assertTrue(self.replace_successfully())

        self.assertEqual(self.warnings(), [])
        self.assertFalse(documents.is_dirty(canvas))
        self.assertEqual(self.result.read_bytes().split(b"|")[1], edited_bytes)
        self.assertEqual(self.source.read_bytes(), MULTIPAGE)
        self.assertEqual(self.edited.read_bytes(), edited_bytes)

    def test_writes_a_new_multipage_file_and_preserves_both_inputs(self) -> None:
        edited_bytes = self.edited.read_bytes()
        self.pick_open(self.source, self.edited)
        self.pick_save(self.result)
        chooser = self.choose(1)

        self.assertTrue(self.replace(chooser))

        pages = fake_split_pages(MULTIPAGE)
        self.assertEqual(
            self.result.read_bytes(), b"|".join([pages[0], edited_bytes, pages[2]])
        )
        self.assertEqual(self.source.read_bytes(), MULTIPAGE)
        self.assertEqual(self.edited.read_bytes(), edited_bytes)
        self.assertEqual(self.warnings(), [])
        self.assertEqual(chooser.call_args.kwargs["title"], "Replace Page")
        self.assertEqual(
            self.file_dialog.getOpenFileName.call_args_list[1].args[2],
            str(self.directory),
        )
        suggested = self.file_dialog.getSaveFileName.call_args.args[2]
        self.assertEqual(Path(suggested).name, "set (edited).cdxml")

    def test_cancelling_at_any_prompt_creates_nothing(self) -> None:
        self.file_dialog.getOpenFileName.side_effect = [("", "")]
        self.assertFalse(self.replace(self.choose(0)))

        self.pick_open(self.source)
        self.assertFalse(self.replace(self.choose(None)))

        self.file_dialog.getOpenFileName.side_effect = [
            (str(self.source), ""),
            ("", ""),
        ]
        self.assertFalse(self.replace(self.choose(0)))

        self.pick_open(self.source, self.edited)
        self.file_dialog.getSaveFileName.return_value = ("", "")
        self.assertFalse(self.replace(self.choose(0)))

        self.assertEqual(
            sorted(os.listdir(self.directory)), ["edited.cdxml", "set.cdxml"]
        )
        self.message_box.assert_not_called()
        self.open_url.assert_not_called()

    def test_success_confirmation_names_the_file_and_offers_the_folder(self) -> None:
        box = self.confirmation("OK")

        self.assertTrue(self.replace_successfully())

        self.message_box.assert_called_once_with(self.window)
        box.setText.assert_called_once_with("Saved set (edited).cdxml.")
        box.exec.assert_called_once_with()
        labels = [
            call.args[0]
            for call in box.addButton.call_args_list
            if isinstance(call.args[0], str)
        ]
        self.assertEqual(labels, ["Show in Folder"])
        self.assertEqual(len(box.addButton.call_args_list), 2)
        for text in (box.setText, box.setInformativeText, box.setWindowTitle):
            self.assertNotIn(str(self.directory), str(text.call_args))
        self.assertEqual(self.warnings(), [])

    def test_dismissing_the_confirmation_does_not_open_the_folder(self) -> None:
        for click in ("OK", None):
            with self.subTest(click=click):
                self.confirmation(click)
                self.result.unlink(missing_ok=True)

                self.assertTrue(self.replace_successfully())

                self.open_url.assert_not_called()
                self.assertEqual(self.warnings(), [])

    def test_show_in_folder_opens_the_parent_folder_of_the_new_file(self) -> None:
        self.confirmation("Show in Folder")

        self.assertTrue(self.replace_successfully())

        self.open_url.assert_called_once()
        url = self.open_url.call_args.args[0]
        self.assertIsInstance(url, QUrl)
        self.assertTrue(url.isLocalFile())
        self.assertEqual(Path(url.toLocalFile()), self.directory)
        self.assertEqual(self.warnings(), [])
        self.assertEqual(self.source.read_bytes(), MULTIPAGE)

    def test_folder_that_cannot_be_opened_is_reported_separately(self) -> None:
        self.confirmation("Show in Folder")
        self.open_url.return_value = False

        self.assertTrue(self.replace_successfully())

        self.assertTrue(self.result.exists())
        self.assertEqual(len(self.warnings()), 1)
        self.assertIn("Could not open the folder", self.warnings()[0])
        self.assertNotIn(str(self.directory), self.warnings()[0])

    def test_failed_save_shows_no_confirmation_and_opens_nothing(self) -> None:
        self.confirmation("Show in Folder")
        existing = self.directory / "taken.cdxml"
        existing.write_bytes(b"precious")
        self.pick_open(self.source, self.edited)
        self.pick_save(existing)

        self.assertFalse(self.replace(self.choose(0)))

        self.message_box.assert_not_called()
        self.open_url.assert_not_called()

    def test_replace_never_reuses_a_missing_protected_import_source(self) -> None:
        register_window(self.window)
        metadata = active_canvas_for_window(
            self.window
        ).runtime_state.document_metadata_state
        metadata.protected_import_source_path = str(self.result)

        self.assertFalse(self.replace_successfully())

        self.assertFalse(self.result.exists())
        self.message_box.assert_not_called()
        self.assertIn("import source", self.warnings()[0])

    def test_refuses_to_overwrite_an_existing_file(self) -> None:
        self.pick_open(self.source, self.edited)
        existing = self.directory / "taken.cdxml"
        existing.write_bytes(b"precious")
        self.pick_save(existing)

        self.assertFalse(self.replace(self.choose(0)))

        self.assertEqual(existing.read_bytes(), b"precious")
        self.assertEqual(self.source.read_bytes(), MULTIPAGE)
        self.assertIn("already exists", self.warnings()[0])

    def test_refuses_to_overwrite_the_source(self) -> None:
        self.pick_open(self.source, self.edited)
        self.pick_save(self.source)

        self.assertFalse(self.replace(self.choose(0)))

        self.assertEqual(self.source.read_bytes(), MULTIPAGE)

    def test_edited_file_must_not_be_the_multipage_source(self) -> None:
        self.pick_open(self.source, self.source)

        self.assertFalse(self.replace(self.choose(0)))

        self.file_dialog.getSaveFileName.assert_not_called()
        self.assertIn("multipage file itself", self.warnings()[0])

    def test_invalid_edited_page_is_reported_without_writing(self) -> None:
        self.pick_open(self.source, self.source.with_name("other.cdxml"))
        self.source.with_name("other.cdxml").write_bytes(MULTIPAGE)

        self.assertFalse(self.replace(self.choose(0)))

        self.file_dialog.getSaveFileName.assert_not_called()
        self.assertIn("exactly one page", self.warnings()[0])
        self.assertIn("page 1", self.warnings()[0])

    def test_missing_edited_file_is_reported_without_writing(self) -> None:
        self.pick_open(self.source, self.directory / "missing.cdxml")

        self.assertFalse(self.replace(self.choose(0)))

        self.file_dialog.getSaveFileName.assert_not_called()
        self.assertEqual(len(self.warnings()), 1)

    def test_unreadable_multipage_source_is_reported(self) -> None:
        bad = self.directory / "bad.cdxml"
        bad.write_bytes(b"BAD")
        self.pick_open(bad)
        chooser = self.choose(0)

        self.assertFalse(self.replace(chooser))

        chooser.assert_not_called()
        self.assertIn("not a CDXML document", self.warnings()[0])

    def test_result_too_large_to_reopen_is_refused_before_saving(self) -> None:
        self.pick_open(self.source, self.edited)
        with mock.patch.object(
            cdxml_page_files, "MAX_DOCUMENT_BYTES", len(MULTIPAGE) + 1
        ):
            self.assertFalse(self.replace(self.choose(0)))

        self.file_dialog.getSaveFileName.assert_not_called()
        self.assertEqual(len(self.warnings()), 1)


class RealReplacePageTest(_PageActionTestCase):
    """Replace Page with the real split and replace, not the fakes."""

    def setUp(self) -> None:
        super().setUp()
        for name, real in (
            ("split_pages", cdxml_pages.split_pages),
            ("replace_page", cdxml_pages.replace_page),
        ):
            patcher = mock.patch.object(cdxml_page_files, name, real)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.source.write_bytes(TWO_PAGES)
        self.edited = self.directory / "edited.cdxml"
        self.result = self.directory / "set (edited).cdxml"

    def replace(self, index: int) -> bool:
        self.pick_open(self.source, self.edited)
        self.pick_save(self.result)
        return replace_page_for_window(
            self.window,
            file_dialog=self.file_dialog,
            message_box=self.message_box,
            choose_page=self.choose(index),
        )

    def assert_refused(self, message: str) -> None:
        self.file_dialog.getSaveFileName.assert_not_called()
        self.assertFalse(self.result.exists())
        self.assertEqual(len(self.warnings()), 1)
        self.assertIn(message, self.warnings()[0])

    def test_extracted_page_goes_back_into_a_new_file(self) -> None:
        self.edited.write_bytes(cdxml_pages.split_pages(TWO_PAGES)[1])

        self.assertTrue(self.replace(1))

        self.assertEqual(self.warnings(), [])
        self.assertNotIn(b"ChemvasPageSource", self.result.read_bytes())
        self.assertEqual(self.source.read_bytes(), TWO_PAGES)

    def test_page_extracted_before_a_newer_source_edit_is_refused(self) -> None:
        self.edited.write_bytes(cdxml_pages.split_pages(TWO_PAGES)[0])
        newer = TWO_PAGES.replace(b'p="10 10"', b'p="15 10"')
        self.source.write_bytes(newer)

        self.assertFalse(self.replace(0))

        self.assert_refused("different version")
        self.assertEqual(self.source.read_bytes(), newer)

    def test_page_from_another_page_is_refused(self) -> None:
        self.edited.write_bytes(cdxml_pages.split_pages(TWO_PAGES)[1])

        self.assertFalse(self.replace(0))

        self.assert_refused("page 2, not page 1")

    def test_page_without_provenance_is_refused(self) -> None:
        self.edited.write_bytes(
            b'<CDXML BondLength="20"><page id="1"><fragment id="2">'
            b'<n id="3" p="12 10"/></fragment></page></CDXML>'
        )

        self.assertFalse(self.replace(0))

        self.assert_refused("Extract page 1 again")

    def test_result_that_cannot_be_split_again_is_refused(self) -> None:
        self.source.write_bytes(TEN_EMPTY_PAGES)
        with mock.patch.object(cdxml_pages, "MAX_DOCUMENT_BYTES", 2000):
            page = cdxml_pages.split_pages(TEN_EMPTY_PAGES)[0]
            self.edited.write_bytes(with_fonts(page, 20))

            self.assertFalse(self.replace(0))

        self.assert_refused("split into pages again")


class OfferMultipageOpenTest(_PageActionTestCase):
    def offer(self, path: Path, chooser: mock.Mock) -> bool | None:
        return offer_multipage_open(
            self.window,
            str(path),
            open_path=self.open_path,
            message_box=self.message_box,
            file_dialog=self.file_dialog,
            choose_page=chooser,
        )

    def test_single_page_and_unreadable_files_are_left_to_normal_open(self) -> None:
        single = self.directory / "single.cdxml"
        single.write_bytes(SINGLE)
        bad = self.directory / "bad.cdxml"
        bad.write_bytes(MULTIPAGE + b"BAD")
        chooser = self.choose(0)

        for path in (single, bad, self.directory / "missing.cdxml"):
            with self.subTest(path=path.name):
                self.assertIsNone(self.offer(path, chooser))

        self.message_box.question.assert_not_called()
        chooser.assert_not_called()

    def test_declining_leaves_everything_untouched(self) -> None:
        self.message_box.question.return_value = QMessageBox.StandardButton.No

        self.assertFalse(self.offer(self.source, self.choose(0)))

        self.open_path.assert_not_called()
        self.assertEqual(os.listdir(self.directory), ["set.cdxml"])

    def test_accepting_extracts_and_opens_the_chosen_page(self) -> None:
        self.message_box.question.return_value = QMessageBox.StandardButton.Yes
        target = self.directory / "first.cdxml"
        self.pick_save(target)

        self.assertTrue(self.offer(self.source, self.choose(0)))

        self.assertIn("3 pages", self.message_box.question.call_args.args[2])
        self.file_dialog.getOpenFileName.assert_not_called()
        self.open_path.assert_called_once_with(str(target))
        self.assertEqual(self.source.read_bytes(), MULTIPAGE)


class NormalOpenInterceptionTest(_PageActionTestCase):
    def open_with(self, **kwargs: Any) -> bool:
        return self.window.services.document_action_service.load_canvas_from_path(
            self.window, str(self.source), message_box=self.message_box, **kwargs
        )

    def test_default_open_offers_the_multipage_flow_first(self) -> None:
        with (
            mock.patch.object(
                document_action_module, "offer_multipage_open", return_value=True
            ) as offer,
            mock.patch.object(
                document_action_module, "read_desktop_cdxml_document"
            ) as reader,
        ):
            self.assertTrue(self.open_with())

        offer.assert_called_once()
        reader.assert_not_called()
        self.assertEqual(Path(offer.call_args.args[1]).name, "set.cdxml")

    def test_declined_offer_does_not_fall_through_to_the_single_page_reader(
        self,
    ) -> None:
        self.message_box.question.return_value = QMessageBox.StandardButton.No
        with mock.patch.object(
            document_action_module, "read_desktop_cdxml_document"
        ) as reader:
            self.assertFalse(self.open_with())

        reader.assert_not_called()
        self.message_box.warning.assert_not_called()

    def test_single_page_files_keep_the_normal_open_path(self) -> None:
        self.source.write_bytes(SINGLE)
        reader = mock.Mock(side_effect=ValueError("normal path"))
        with mock.patch.object(
            document_action_module, "read_desktop_cdxml_document", reader
        ):
            self.assertFalse(self.open_with())

        reader.assert_called_once()
        self.assertEqual(Path(reader.call_args.args[0]).name, "set.cdxml")
        self.message_box.question.assert_not_called()
        self.assertIn("normal path", self.warnings()[0])

    def test_caller_supplied_reader_bypasses_the_offer(self) -> None:
        reader = mock.Mock(side_effect=ValueError("custom reader"))
        with mock.patch.object(document_action_module, "offer_multipage_open") as offer:
            self.assertFalse(self.open_with(read_document=reader))

        offer.assert_not_called()
        reader.assert_called_once()
        self.assertEqual(Path(reader.call_args.args[0]).name, "set.cdxml")

    def test_mol_files_never_reach_the_offer(self) -> None:
        mol = self.directory / "x.mol"
        mol.write_bytes(b"")
        with (
            mock.patch.object(document_action_module, "offer_multipage_open") as offer,
            mock.patch.object(
                self.window.services.document_action_service,
                "_imported_molfile_state",
                side_effect=ValueError("mol path"),
            ),
        ):
            self.assertFalse(
                self.window.services.document_action_service.load_canvas_from_path(
                    self.window, str(mol), message_box=self.message_box
                )
            )

        offer.assert_not_called()


class MultipageMenuAndDialogTest(_PageActionTestCase):
    def test_file_menu_exposes_both_page_actions(self) -> None:
        file_menu = next(
            action.menu()
            for action in self.window.menuBar().actions()
            if action.text() == "File"
        )
        submenu = next(
            action.menu()
            for action in file_menu.actions()
            if action.text() == "Multipage CDXML"
        )

        self.assertEqual(
            [action.text() for action in submenu.actions()],
            ["Extract Page and Edit...", "Replace Page from Edited File..."],
        )
        titles = [action.text() for action in file_menu.actions()]
        self.assertEqual(titles.count("Open..."), 1)
        self.assertLess(titles.index("Open..."), titles.index("Multipage CDXML"))

    def test_menu_actions_run_the_page_flows(self) -> None:
        file_menu = next(
            action.menu()
            for action in self.window.menuBar().actions()
            if action.text() == "File"
        )
        submenu = next(
            action.menu()
            for action in file_menu.actions()
            if action.text() == "Multipage CDXML"
        )
        extract, replace = submenu.actions()
        menu_module = "chemvas.ui.window.cdxml_pages_menu"
        with (
            mock.patch(f"{menu_module}.extract_page_for_window") as extract_flow,
            mock.patch(f"{menu_module}.replace_page_for_window") as replace_flow,
        ):
            extract.trigger()
            replace.trigger()

        extract_flow.assert_called_once()
        self.assertIs(extract_flow.call_args.args[0], self.window)
        self.assertTrue(callable(extract_flow.call_args.kwargs["open_path"]))
        replace_flow.assert_called_once_with(self.window)

    def test_page_dialog_returns_the_selected_zero_based_page(self) -> None:
        def drive(dialog: QDialog) -> QDialog.DialogCode:
            page_list = dialog.findChild(QListWidget, "cdxmlPageList")
            self.assertEqual(dialog.windowTitle(), "Pick")
            self.assertEqual(page_list.count(), 3)
            self.assertEqual(page_list.currentRow(), 0)
            page_list.setCurrentRow(2)
            return QDialog.DialogCode.Accepted

        with mock.patch("chemvas.ui.window.cdxml_page_dialog.QDialog.exec", new=drive):
            chosen = prompt_cdxml_page(
                self.window,
                title="Pick",
                message="Choose",
                labels=["a", "b", "c"],
                accept_text="Go",
            )

        self.assertEqual(chosen, 2)

    def test_page_dialog_cancel_returns_none_and_labels_the_accept_button(
        self,
    ) -> None:
        seen: list[str] = []

        def drive(dialog: QDialog) -> QDialog.DialogCode:
            seen.extend(button.text() for button in dialog.findChildren(QPushButton))
            return QDialog.DialogCode.Rejected

        with mock.patch("chemvas.ui.window.cdxml_page_dialog.QDialog.exec", new=drive):
            chosen = prompt_cdxml_page(
                self.window,
                title="Pick",
                message="Choose",
                labels=["a", "b"],
                accept_text="Go",
            )

        self.assertIsNone(chosen)
        self.assertIn("Go", seen)


if __name__ == "__main__":
    unittest.main()
