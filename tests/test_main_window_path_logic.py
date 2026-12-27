import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from chemvas.ui.window import main_window_path_logic
from chemvas.ui.window.main_window_path_logic import (
    is_desktop_document_path,
    is_recent_document_path,
    resolve_load_path,
    resolve_save_as_path,
    resolve_save_path,
    suggested_partial_import_copy_path,
)


class MainWindowPathLogicTest(unittest.TestCase):
    def test_windows_copy_name_budget_counts_utf16_units(self) -> None:
        # The names fit on Windows but exceed a Linux host's byte limit.
        windows = SimpleNamespace(name="nt", fsencode=os.fsencode)
        with (
            mock.patch.object(main_window_path_logic, "os", windows),
            mock.patch.object(Path, "exists", return_value=False),
            mock.patch.object(Path, "is_symlink", return_value=False),
        ):
            for stem, kept in (
                ("가" * 234, "가" * 234),
                ("🧪" * 117, "🧪" * 117),
                ("🧪" * 118, "🧪" * 117),
            ):
                with self.subTest(character=stem[0], count=len(stem)):
                    self.assertEqual(
                        suggested_partial_import_copy_path(stem + ".cdxml"),
                        kept + " (Chemvas copy).cdxml",
                    )

    def test_posix_copy_name_respects_the_destination_directory_limit(self) -> None:
        posix = SimpleNamespace(
            name="posix", fsencode=os.fsencode, pathconf=mock.Mock(return_value=64)
        )
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(main_window_path_logic, "os", posix),
        ):
            source = Path(folder) / ("가" * 19 + ".cdxml")
            first = Path(suggested_partial_import_copy_path(str(source)))
            self.assertEqual(first.name, "가" * 14 + " (Chemvas copy).cdxml")
            posix.pathconf.assert_called_once_with(source.parent, "PC_NAME_MAX")
            first.touch()
            second = Path(suggested_partial_import_copy_path(str(source)))
            self.assertEqual(second.name, "가" * 13 + " (Chemvas copy) 2.cdxml")

            posix.pathconf.return_value = 14
            short = Path(folder) / "시료.cdxml"
            self.assertEqual(
                suggested_partial_import_copy_path(str(short)),
                str(Path(folder) / "시료-1.cdxml"),
            )
            posix.pathconf.side_effect = OSError("limit unavailable")
            self.assertEqual(
                suggested_partial_import_copy_path(str(short)),
                str(Path(folder) / "시료 (Chemvas copy).cdxml"),
            )

    def test_resolve_save_path_reuses_current_path_without_normalizing_extension(
        self,
    ) -> None:
        self.assertEqual(resolve_save_path(current_path="/tmp/current"), "/tmp/current")

    def test_resolve_save_as_path_appends_default_extension_for_extensionless_dialog_path(
        self,
    ) -> None:
        self.assertEqual(
            resolve_save_as_path("/tmp/example"),
            str(Path("/tmp/example.cdxml")),
        )

    def test_resolve_save_as_path_replaces_noncanonical_extension(self) -> None:
        self.assertEqual(
            resolve_save_as_path("/tmp/example.custom"),
            str(Path("/tmp/example.cdxml")),
        )

    def test_resolve_save_as_path_returns_none_when_save_dialog_is_cancelled(
        self,
    ) -> None:
        self.assertIsNone(resolve_save_as_path(""))
        self.assertIsNone(resolve_save_as_path(None))

    def test_resolve_load_path_returns_selected_path(self) -> None:
        self.assertEqual(resolve_load_path("/tmp/drawing.cdxml"), "/tmp/drawing.cdxml")

    def test_resolve_load_path_returns_none_when_load_dialog_is_cancelled(self) -> None:
        self.assertIsNone(resolve_load_path(""))
        self.assertIsNone(resolve_load_path(None))

    def test_only_cdxml_and_mol_are_openable_and_only_cdxml_is_recent(self) -> None:
        for suffix, openable, recent in (
            (".cdxml", True, True),
            (".mol", True, False),
            (".svg", False, False),
        ):
            with self.subTest(suffix=suffix):
                self.assertEqual(is_desktop_document_path("figure" + suffix), openable)
                self.assertEqual(is_recent_document_path("figure" + suffix), recent)
