import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from chemvas.features import cdxml_page_files, cdxml_pages
from chemvas.features.cdxml_page_files import (
    page_choice_labels,
    read_bounded_document,
    read_document_pages,
    replace_page_checked,
    same_file,
    split_multipage,
    suggested_extracted_page_path,
    suggested_replaced_document_path,
    write_new_document,
)

MULTIPAGE = b"<CDXML><page>1</page><page>2</page><page>3</page></CDXML>"
SINGLE = b"<CDXML><page>1</page></CDXML>"
# Real native documents for tests that use the actual page split and replace.
TWO_PAGES = (
    b'<CDXML BondLength="20">'
    b'<page id="1"><fragment id="2"><n id="3" p="10 10"/></fragment></page>'
    b'<page id="4"><fragment id="5"><n id="6" p="20 20"/></fragment></page>'
    b"</CDXML>"
)
TEN_EMPTY_PAGES = (
    b"<CDXML>" + b"".join(b'<page id="%d"/>' % i for i in range(1, 11)) + b"</CDXML>"
)


def with_fonts(page: bytes, count: int) -> bytes:
    """Give an extracted page a new font table of ``count`` Times fonts."""
    fonts = b"".join(
        b'<font id="%d" name="Times"/>' % identity for identity in range(10, 10 + count)
    )
    return page.replace(b"<page ", b"<fonttable>" + fonts + b"</fonttable><page ", 1)


def fake_split_pages(raw: bytes) -> list[bytes]:
    if b"BAD" in raw:
        raise ValueError("not a CDXML document")
    return [
        b"<CDXML><page>" + number + b"</page></CDXML>"
        for number in re.findall(rb"<page>(\d)</page>", raw)
    ]


def fake_replace_page(raw: bytes, index: int, edited: bytes) -> bytes:
    pages = fake_split_pages(raw)
    if len(fake_split_pages(edited)) != 1:
        raise ValueError("edited document must have exactly one page")
    pages[index] = edited
    return b"|".join(pages)


class CdxmlPageFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        for name, fake in (
            ("split_pages", fake_split_pages),
            ("replace_page", fake_replace_page),
        ):
            patcher = mock.patch.object(cdxml_page_files, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_bounded_read_refuses_oversized_input(self) -> None:
        path = self.directory / "big.cdxml"
        path.write_bytes(b"x" * 9)

        self.assertEqual(read_bounded_document(path, max_bytes=9), b"x" * 9)
        with self.assertRaisesRegex(ValueError, "exceeds the 8-byte limit"):
            read_bounded_document(path, max_bytes=8)

    def test_bounded_read_never_reads_past_the_limit(self) -> None:
        stream = mock.MagicMock()
        stream.__enter__.return_value = stream
        stream.read.return_value = b"x" * 5
        with (
            mock.patch.object(Path, "open", return_value=stream),
            self.assertRaises(ValueError),
        ):
            read_bounded_document(self.directory / "x.cdxml", max_bytes=4)

        stream.read.assert_called_once_with(5)

    def test_read_document_pages_returns_source_bytes_and_pages(self) -> None:
        path = self.directory / "multi.cdxml"
        path.write_bytes(MULTIPAGE)

        raw, pages = read_document_pages(path)

        self.assertEqual(raw, MULTIPAGE)
        self.assertEqual(len(pages), 3)

    def test_split_multipage_only_reports_readable_multipage_input(self) -> None:
        self.assertEqual(len(split_multipage(MULTIPAGE) or []), 3)
        self.assertIsNone(split_multipage(SINGLE))
        self.assertIsNone(split_multipage(b"not xml at all"))
        self.assertIsNone(split_multipage(MULTIPAGE + b"BAD"))

    def test_single_page_input_is_not_split(self) -> None:
        with mock.patch.object(cdxml_page_files, "split_pages") as split:
            self.assertIsNone(split_multipage(SINGLE))

        split.assert_not_called()

    def test_write_new_document_creates_the_file(self) -> None:
        target = self.directory / "page.cdxml"

        saved = write_new_document(target, SINGLE)

        self.assertEqual(saved, str(target))
        self.assertEqual(target.read_bytes(), SINGLE)

    def test_write_new_document_never_replaces_an_existing_file(self) -> None:
        target = self.directory / "page.cdxml"
        target.write_bytes(b"original")

        with self.assertRaisesRegex(FileExistsError, "page.cdxml already exists"):
            write_new_document(target, SINGLE)

        self.assertEqual(target.read_bytes(), b"original")

    def test_write_new_document_never_follows_a_symlink(self) -> None:
        victim = self.directory / "victim.cdxml"
        victim.write_bytes(b"original")
        link = self.directory / "link.cdxml"
        try:
            link.symlink_to(victim)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available")

        with self.assertRaises(FileExistsError):
            write_new_document(link, SINGLE)

        self.assertEqual(victim.read_bytes(), b"original")

    def test_write_new_document_requires_the_cdxml_extension(self) -> None:
        target = self.directory / "page.txt"

        with self.assertRaisesRegex(ValueError, r"\.cdxml"):
            write_new_document(target, SINGLE)

        self.assertFalse(target.exists())

    def test_write_new_document_refuses_oversized_data(self) -> None:
        target = self.directory / "page.cdxml"

        with (
            mock.patch.object(cdxml_page_files, "MAX_DOCUMENT_BYTES", 4),
            self.assertRaisesRegex(ValueError, "4-byte limit"),
        ):
            write_new_document(target, b"12345")

        self.assertFalse(target.exists())

    def test_failed_write_removes_the_partial_file(self) -> None:
        target = self.directory / "page.cdxml"

        with (
            mock.patch.object(os, "fsync", side_effect=OSError("disk full")),
            self.assertRaisesRegex(OSError, "disk full"),
        ):
            write_new_document(target, SINGLE)

        self.assertFalse(target.exists())

    def test_replace_page_checked_refuses_a_result_that_cannot_be_reopened(
        self,
    ) -> None:
        with mock.patch.object(cdxml_page_files, "MAX_DOCUMENT_BYTES", 10):
            with self.assertRaisesRegex(ValueError, "10-byte limit"):
                replace_page_checked(MULTIPAGE, 1, SINGLE)

    def test_replace_page_checked_passes_errors_from_the_page_api(self) -> None:
        with self.assertRaisesRegex(ValueError, "exactly one page"):
            replace_page_checked(MULTIPAGE, 1, MULTIPAGE)

    def test_replace_page_checked_uses_zero_based_indexes(self) -> None:
        edited = b"<CDXML><page>9</page></CDXML>"

        result = replace_page_checked(MULTIPAGE, 2, edited)

        self.assertTrue(result.endswith(b"|" + edited))

    def test_suggested_names_skip_existing_files(self) -> None:
        source = str(self.directory / "set.cdxml")

        first = suggested_extracted_page_path(source, 1)
        self.assertEqual(Path(first).name, "set - page 2.cdxml")
        Path(first).write_bytes(b"x")
        self.assertEqual(
            Path(suggested_extracted_page_path(source, 1)).name,
            "set - page 2 2.cdxml",
        )

        replaced = suggested_replaced_document_path(source)
        self.assertEqual(Path(replaced).name, "set (edited).cdxml")
        self.assertNotEqual(replaced, source)

    @unittest.skipUnless(os.name == "posix", "POSIX byte filename limits")
    def test_long_multipage_name_keeps_page_and_copy_numbers(self) -> None:
        source = self.directory / ("가" * 81 + ".cdxml")
        source.write_bytes(MULTIPAGE)
        for suggest, label in (
            (lambda path: suggested_extracted_page_path(path, 1), " - page 2"),
            (suggested_replaced_document_path, " (edited)"),
        ):
            with self.subTest(label=label):
                first = Path(suggest(str(source)))
                self.assertTrue(first.name.endswith(f"{label}.cdxml"))
                write_new_document(first, b"keep")
                second = Path(suggest(str(source)))
                self.assertTrue(second.name.endswith(f"{label} 2.cdxml"))
                write_new_document(second, b"new")
                self.assertEqual(first.read_bytes(), b"keep")
                self.assertEqual(source.read_bytes(), MULTIPAGE)

    def test_page_choice_labels_name_every_page(self) -> None:
        labels = page_choice_labels([b"a" * 10, b"b" * 2048])

        self.assertEqual(
            labels,
            ["Page 1 of 2  (10 bytes)", "Page 2 of 2  (2.0 KB)"],
        )

    def test_same_file_compares_identity_and_tolerates_missing_files(self) -> None:
        path = self.directory / "a.cdxml"
        path.write_bytes(b"x")

        self.assertTrue(same_file(path, self.directory / "." / "a.cdxml"))
        self.assertFalse(same_file(path, self.directory / "missing.cdxml"))


class ReplacePageCheckedTest(unittest.TestCase):
    """The desktop wrapper over the real page functions."""

    def test_page_extracted_before_a_newer_source_edit_is_refused(self) -> None:
        extracted = split_multipage(TWO_PAGES)
        assert extracted is not None
        newer = TWO_PAGES.replace(b'p="10 10"', b'p="15 10"')

        with self.assertRaisesRegex(ValueError, "different version"):
            replace_page_checked(newer, 0, extracted[0])

    def test_page_from_another_page_is_refused(self) -> None:
        extracted = split_multipage(TWO_PAGES)
        assert extracted is not None

        with self.assertRaisesRegex(ValueError, "page 2, not page 1"):
            replace_page_checked(TWO_PAGES, 0, extracted[1])

    def test_result_that_cannot_be_split_again_is_refused(self) -> None:
        with mock.patch.object(cdxml_pages, "MAX_DOCUMENT_BYTES", 2000):
            first = split_multipage(TEN_EMPTY_PAGES)
            assert first is not None
            edited = with_fonts(first[0], 20)

            with self.assertRaisesRegex(ValueError, "split into pages again"):
                replace_page_checked(TEN_EMPTY_PAGES, 0, edited)

            result = replace_page_checked(TEN_EMPTY_PAGES, 0, with_fonts(first[0], 2))
            self.assertEqual(len(split_multipage(result) or []), 10)


if __name__ == "__main__":
    unittest.main()
