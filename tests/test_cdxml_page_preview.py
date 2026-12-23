import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication, QDialog, QGraphicsScene, QListWidget, QWidget

from chemvas.features.cdxml_pages import split_pages
from chemvas.ui.window import cdxml_page_preview as preview_module
from chemvas.ui.window import main_window_cdxml_pages_actions as pages_actions
from chemvas.ui.window.cdxml_page_dialog import prompt_cdxml_page
from chemvas.ui.window.cdxml_page_preview import (
    BLANK_MESSAGE,
    MAX_PREVIEW_PAGE_BYTES,
    NO_PAGE_MESSAGE,
    OVERSIZE_MESSAGE,
    PREVIEW_EDGE_PX,
    UNSUPPORTED_MESSAGE,
    CdxmlPagePreview,
    render_page_preview,
)

BOND_BODY = (
    b'<page id="1"><fragment id="2">'
    b'<n id="3" p="100 100"/><n id="4" p="140 100"/>'
    b'<b id="5" B="3" E="4"/>'
    b"</fragment></page>"
)
TRIANGLE_BODY = (
    b'<page id="6"><fragment id="7">'
    b'<n id="8" p="100 100"/><n id="9" p="140 100"/><n id="10" p="120 135"/>'
    b'<b id="11" B="8" E="9"/><b id="12" B="9" E="10"/><b id="13" B="10" E="8"/>'
    b"</fragment></page>"
)
BLANK_BODY = b'<page id="14"/>'


def document(body: bytes) -> bytes:
    return b'<CDXML BondLength="20">' + body + b"</CDXML>"


BOND = document(BOND_BODY)
TRIANGLE = document(TRIANGLE_BODY)
BLANK = document(BLANK_BODY)
INVALID = b"<CDXML><page>"
NOT_TEXT = b"\xff\xfe\x00"


def blank_image() -> QImage:
    image = QImage(PREVIEW_EDGE_PX, PREVIEW_EDGE_PX, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    return image


class _QtTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def assert_picture(self, image: QImage | None) -> QImage:
        self.assertIsNotNone(image)
        assert image is not None
        self.assertEqual(image.deviceIndependentSize().width(), PREVIEW_EDGE_PX)
        self.assertEqual(image.deviceIndependentSize().height(), PREVIEW_EDGE_PX)
        self.assertEqual(image.pixelColor(0, 0), QColor("white"))
        self.assertNotEqual(image, blank_image())
        return image


class RenderPagePreviewTest(_QtTestCase):
    def test_valid_pages_render_distinct_bounded_white_images(self) -> None:
        bond = self.assert_picture(render_page_preview(BOND).image)
        triangle = self.assert_picture(render_page_preview(TRIANGLE).image)

        self.assertNotEqual(bond, triangle)
        self.assertEqual(render_page_preview(BOND).image, bond)

    def test_retina_preview_keeps_logical_size_and_bounds_physical_pixels(self):
        image = self.assert_picture(render_page_preview(BOND, pixel_ratio=3).image)
        self.assertEqual(image.width(), PREVIEW_EDGE_PX * 2)
        self.assertEqual(image.devicePixelRatio(), 2)

    def test_invalid_pages_give_a_message_and_no_image(self) -> None:
        for page in (INVALID, NOT_TEXT, b"", b"<CDXML/>"):
            with self.subTest(page=page):
                result = render_page_preview(page)

                self.assertIsNone(result.image)
                self.assertEqual(result.message, UNSUPPORTED_MESSAGE)

    def test_a_multipage_document_is_unsupported_not_previewed(self) -> None:
        result = render_page_preview(document(BOND_BODY + TRIANGLE_BODY))

        self.assertIsNone(result.image)
        self.assertEqual(result.message, UNSUPPORTED_MESSAGE)

    def test_oversize_page_is_refused_before_any_parsing(self) -> None:
        page = BOND + b" " * MAX_PREVIEW_PAGE_BYTES

        with mock.patch.object(preview_module, "parse_cdxml_document") as parse:
            result = render_page_preview(page)

        parse.assert_not_called()
        self.assertIsNone(result.image)
        self.assertEqual(result.message, OVERSIZE_MESSAGE)

    def test_page_with_nothing_to_draw_is_blank(self) -> None:
        @contextmanager
        def empty_scene(_state: dict):
            yield SimpleNamespace(scene=QGraphicsScene())

        with mock.patch.object(preview_module, "detached_document_scene", empty_scene):
            result = render_page_preview(BOND)

        self.assertIsNone(result.image)
        self.assertEqual(result.message, BLANK_MESSAGE)

    def test_an_empty_page_never_produces_a_picture(self) -> None:
        result = render_page_preview(BLANK)

        self.assertIsNone(result.image)
        self.assertTrue(result.message)

    def test_a_scene_that_cannot_be_built_is_unsupported(self) -> None:
        with mock.patch.object(
            preview_module,
            "detached_document_scene",
            side_effect=RuntimeError("Failed to materialize a document scene item."),
        ):
            result = render_page_preview(BOND)

        self.assertIsNone(result.image)
        self.assertEqual(result.message, UNSUPPORTED_MESSAGE)


class CdxmlPagePreviewWidgetTest(_QtTestCase):
    def test_starts_with_a_prompt_and_no_picture(self) -> None:
        widget = CdxmlPagePreview()

        self.assertEqual(widget.text(), NO_PAGE_MESSAGE)
        self.assertTrue(widget.pixmap().isNull())
        self.assertIsNone(widget.image)

    def test_switching_pages_never_leaves_a_stale_preview(self) -> None:
        widget = CdxmlPagePreview()

        widget.show_page(BOND)
        bond = self.assert_picture(widget.image)
        self.assertFalse(widget.pixmap().isNull())
        self.assertEqual(widget.text(), "")

        widget.show_page(INVALID)
        self.assertIsNone(widget.image)
        self.assertTrue(widget.pixmap().isNull())
        self.assertEqual(widget.text(), UNSUPPORTED_MESSAGE)

        widget.show_page(TRIANGLE)
        triangle = self.assert_picture(widget.image)
        self.assertNotEqual(triangle, bond)
        self.assertEqual(widget.text(), "")

        widget.show_page(BLANK)
        self.assertIsNone(widget.image)
        self.assertTrue(widget.pixmap().isNull())

        widget.show_page(None)
        self.assertEqual(widget.text(), NO_PAGE_MESSAGE)
        self.assertTrue(widget.pixmap().isNull())


class PageDialogPreviewTest(_QtTestCase):
    labels = ("one", "two", "three")

    def prompt(self, drive, pages: list[bytes] | None) -> int | None:
        with mock.patch("chemvas.ui.window.cdxml_page_dialog.QDialog.exec", new=drive):
            return prompt_cdxml_page(
                None,
                title="Pick",
                message="Choose",
                labels=self.labels,
                accept_text="Go",
                pages=pages,
            )

    def test_repeated_choosers_release_pages_while_parent_stays_open(self):
        parent = QWidget()
        for result in (QDialog.DialogCode.Rejected, QDialog.DialogCode.Accepted):
            with mock.patch.object(QDialog, "exec", return_value=result):
                prompt_cdxml_page(
                    parent,
                    title="Page",
                    message="Choose",
                    labels=self.labels,
                    accept_text="Choose",
                    pages=[BOND, TRIANGLE, BLANK],
                )
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.assertEqual(parent.findChildren(QDialog), [])

    def test_selection_drives_the_preview_and_bad_pages_stay_selectable(self) -> None:
        seen: list[tuple[int, bool, str]] = []

        def drive(dialog: QDialog) -> QDialog.DialogCode:
            page_list = dialog.findChild(QListWidget, "cdxmlPageList")
            preview = dialog.findChild(CdxmlPagePreview, "cdxmlPagePreview")
            self.assertIsNotNone(preview)
            seen.append((0, preview.image is not None, preview.text()))
            for row in (1, 2, 1):
                page_list.setCurrentRow(row)
                seen.append((row, preview.image is not None, preview.text()))
            return QDialog.DialogCode.Accepted

        chosen = self.prompt(drive, [BOND, INVALID, TRIANGLE])

        self.assertEqual(chosen, 1)
        self.assertEqual(
            seen,
            [
                (0, True, ""),
                (1, False, UNSUPPORTED_MESSAGE),
                (2, True, ""),
                (1, False, UNSUPPORTED_MESSAGE),
            ],
        )

    def test_only_the_selected_page_is_rendered(self) -> None:
        rendered: list[bytes] = []
        real = preview_module.render_page_preview

        def counting(page: bytes, **kwargs: int):
            rendered.append(page)
            return real(page, **kwargs)

        def drive(dialog: QDialog) -> QDialog.DialogCode:
            dialog.findChild(QListWidget, "cdxmlPageList").setCurrentRow(2)
            return QDialog.DialogCode.Rejected

        with mock.patch.object(preview_module, "render_page_preview", counting):
            self.assertIsNone(self.prompt(drive, [BOND, INVALID, TRIANGLE]))

        self.assertEqual(rendered, [BOND, TRIANGLE])

    def test_without_pages_the_dialog_has_no_preview(self) -> None:
        found: list[object] = []

        def drive(dialog: QDialog) -> QDialog.DialogCode:
            found.append(dialog.findChild(CdxmlPagePreview))
            return QDialog.DialogCode.Accepted

        self.assertEqual(self.prompt(drive, None), 0)
        self.assertEqual(found, [None])


class ChooserWiringTest(unittest.TestCase):
    def setUp(self) -> None:
        self.window = mock.Mock()
        self.message_box = mock.Mock()
        self.file_dialog = mock.Mock()

    def test_extract_passes_its_pages_to_the_real_chooser(self) -> None:
        pages = [BOND, TRIANGLE]

        with mock.patch.object(
            pages_actions, "prompt_cdxml_page", return_value=None
        ) as prompt:
            opened = pages_actions.extract_page_for_window(
                self.window,
                open_path=mock.Mock(),
                source_path="set.cdxml",
                preloaded_pages=pages,
                file_dialog=self.file_dialog,
                message_box=self.message_box,
            )

        self.assertFalse(opened)
        prompt.assert_called_once()
        self.assertIs(prompt.call_args.args[0], self.window)
        self.assertEqual(prompt.call_args.kwargs["pages"], pages)
        self.assertEqual(prompt.call_args.kwargs["accept_text"], "Extract and Open")
        self.assertEqual(len(prompt.call_args.kwargs["labels"]), 2)

    def test_replace_passes_the_pages_of_the_chosen_file(self) -> None:
        raw = document(BOND_BODY + TRIANGLE_BODY)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "set.cdxml"
            source.write_bytes(raw)
            self.file_dialog.getOpenFileName.return_value = (str(source), "")

            with mock.patch.object(
                pages_actions, "prompt_cdxml_page", return_value=None
            ) as prompt:
                replaced = pages_actions.replace_page_for_window(
                    self.window,
                    file_dialog=self.file_dialog,
                    message_box=self.message_box,
                )

        self.assertFalse(replaced)
        prompt.assert_called_once()
        self.assertEqual(prompt.call_args.kwargs["pages"], split_pages(raw))
        self.assertEqual(
            prompt.call_args.kwargs["accept_text"], "Choose Edited File..."
        )

    def test_an_injected_chooser_keeps_its_original_signature(self) -> None:
        chooser = mock.Mock(return_value=None)

        with mock.patch.object(pages_actions, "prompt_cdxml_page") as prompt:
            pages_actions.extract_page_for_window(
                self.window,
                open_path=mock.Mock(),
                source_path="set.cdxml",
                preloaded_pages=[BOND, TRIANGLE],
                file_dialog=self.file_dialog,
                message_box=self.message_box,
                choose_page=chooser,
            )

        prompt.assert_not_called()
        self.assertEqual(
            set(chooser.call_args.kwargs), {"title", "message", "labels", "accept_text"}
        )


if __name__ == "__main__":
    unittest.main()
