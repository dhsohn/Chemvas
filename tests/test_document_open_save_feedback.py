"""Suggested names, file errors, confirmations and progress for open/save/export."""

from __future__ import annotations

import errno
import os
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPointF
from PyQt6.QtWidgets import QApplication, QComboBox, QDialog, QLabel, QMessageBox

from chemvas.bootstrap.main_window import build_main_window
from chemvas.ui.dialogs import action_prompt
from chemvas.ui.molecule.structure_mutation_access import add_bond_between_points_for
from chemvas.ui.scene import image_actions
from chemvas.ui.session import session_recovery_service
from chemvas.ui.session.session_recovery_service import SessionRecoveryService
from chemvas.ui.window import main_window_cdxml_pages_actions as pages_actions
from chemvas.ui.window import main_window_document_action_service as action_module
from chemvas.ui.window.main_window_document_dialogs import (
    FigureExportOptions,
    prompt_export_options,
)
from chemvas.ui.window.main_window_ports import active_canvas_for_window
from chemvas.ui.window.recent_documents_store import record_recent


@pytest.fixture
def window(tmp_path, monkeypatch, qt_application):
    documents = tmp_path / "Documents"
    documents.mkdir()
    monkeypatch.setattr(
        action_module.QStandardPaths,
        "writableLocation",
        lambda *_: str(documents),
    )
    window = build_main_window()
    yield window
    for canvas in window.tab_references.all_canvases():
        window.services.canvas_document_service.mark_clean(canvas)
    assert window.close()
    # Drain WA_DeleteOnClose while this window still owns its menu callbacks.
    qt_application.sendPostedEvents(window, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(window)
    qt_application.processEvents()


def _draw(window) -> None:
    add_bond_between_points_for(
        active_canvas_for_window(window), QPointF(-20, 0), QPointF(20, 0)
    )


def _name(window) -> str:
    return window.services.canvas_document_service.display_name(
        active_canvas_for_window(window)
    )


def _figure_options(fmt: str = "svg") -> FigureExportOptions:
    return FigureExportOptions(
        fmt=fmt, sizing="bond", scope="sheet", dpi=300, background="transparent"
    )


def _suggestions(window, monkeypatch) -> list[str]:
    actions = window.services.document_action_service
    dialog = mock.Mock()
    dialog.getSaveFileName.return_value = ("", "")
    monkeypatch.setattr(
        action_module, "prompt_export_options", lambda _: _figure_options()
    )
    actions.save_canvas_as(window, file_dialog=dialog)
    actions.export_figure(window, file_dialog=dialog)
    actions.export_mol(window, file_dialog=dialog)
    return [call.args[2] for call in dialog.getSaveFileName.call_args_list]


def _open_folder(window) -> str:
    dialog = mock.Mock()
    dialog.getOpenFileName.return_value = ("", "")
    window.services.document_action_service.load_canvas(window, file_dialog=dialog)
    assert dialog.getOpenFileName.call_args.args[1] == "Open Drawing"
    return dialog.getOpenFileName.call_args.args[2]


def test_untitled_drawing_suggests_its_name_in_documents_then_recent_folder(
    window, tmp_path, monkeypatch
):
    _draw(window)
    name = _name(window)
    documents = str(tmp_path / "Documents")

    def expected(folder):
        return [
            os.path.join(folder, name + suffix) for suffix in (".cdxml", ".svg", ".mol")
        ]

    assert _suggestions(window, monkeypatch) == expected(documents)
    assert _open_folder(window) == documents

    recent = tmp_path / "work"
    recent.mkdir()
    (recent / "last.cdxml").write_text("x")
    record_recent(str(recent / "last.cdxml"))

    assert _suggestions(window, monkeypatch) == expected(str(recent))
    assert _open_folder(window) == str(recent)


def test_untitled_save_skips_existing_names_without_binding_a_path(
    window, tmp_path, monkeypatch
):
    _draw(window)
    name = _name(window)
    directory = tmp_path / "Documents"
    original = directory / f"{name}.cdxml"
    original.write_text("original")
    copy = directory / f"{name} (copy).cdxml"
    copy.write_text("copy")

    save, svg, mol = _suggestions(window, monkeypatch)
    assert Path(save) == directory / f"{name} (copy) 2.cdxml"
    assert Path(svg).name == f"{name}.svg"
    assert Path(mol).name == f"{name}.mol"
    assert not Path(save).exists()
    assert original.read_text() == "original"
    assert copy.read_text() == "copy"
    assert window.services.document_action_service.current_file_path(window) is None
    assert _name(window) == name


@pytest.mark.parametrize(
    ("name", "stem"),
    [
        ("실험 2.0.mol (교정).MOL", "실험 2.0.mol (교정)"),
        ("sample.cdxml v2.mol", "sample.cdxml v2"),
        ("draft.mol v2.CDXML (recovered copy)", "draft.mol v2 (recovered copy)"),
    ],
)
def test_save_and_export_keep_extensions_inside_the_name(
    window, monkeypatch, name, stem
):
    _draw(window)
    window.services.canvas_document_service.set_display_name(
        active_canvas_for_window(window), name
    )
    assert [Path(path).name for path in _suggestions(window, monkeypatch)] == [
        stem + suffix for suffix in (".cdxml", ".svg", ".mol")
    ]


def test_recovered_copy_keeps_its_label_when_the_stem_fills_the_byte_limit(
    window, tmp_path, monkeypatch
):
    stem = "R&D (1) " + "대조" * 32  # 200 UTF-8 bytes
    original = tmp_path / f"{stem}.cdxml"
    original.touch()
    record_recent(str(original))
    _draw(window)
    window.services.canvas_document_service.set_display_name(
        active_canvas_for_window(window), f"{original.name} (recovered copy)"
    )

    paths = [Path(path) for path in _suggestions(window, monkeypatch)]

    assert paths[0] != original
    assert [path.name for path in paths] == [
        f"{stem} (recovered copy){suffix}" for suffix in (".cdxml", ".svg", ".mol")
    ]
    paths[0].touch()
    next_save = window.services.document_action_service.default_save_dialog_path(window)
    assert Path(next_save).name == f"{stem} (recovered copy) 2.cdxml"


@pytest.mark.parametrize("protected", [False, True])
def test_cdxml_export_does_not_suggest_the_open_file(
    window, tmp_path, monkeypatch, protected
):
    _draw(window)
    original = tmp_path / "scheme.cdxml"
    original.write_text("x")
    metadata = active_canvas_for_window(window).runtime_state.document_metadata_state
    if protected:
        metadata.protected_import_source_path = str(original)
    else:
        metadata.file_path = str(original)
    monkeypatch.setattr(
        action_module, "prompt_export_options", lambda _: _figure_options("cdxml")
    )
    dialog = mock.Mock()
    dialog.getSaveFileName.return_value = ("", "")
    window.services.document_action_service.export_figure(window, file_dialog=dialog)
    assert dialog.getSaveFileName.call_args.args[2] == str(
        tmp_path / "scheme (Chemvas copy).cdxml"
    )


def test_suggestion_falls_back_to_home(window, tmp_path):
    (tmp_path / "Documents").rmdir()

    assert _open_folder(window) == str(Path.home())


@pytest.mark.parametrize(
    ("display_name", "suggested"),
    [
        ("a.cdxml (recovered copy)", "a (recovered copy).cdxml"),
        ("ring.mol", "ring.cdxml"),
        ("Scheme v1.2", "Scheme v1.2.cdxml"),
        ('a/b:c?"d', "a_b_c__d.cdxml"),
        ("...", "Untitled.cdxml"),
    ],
)
def test_suggested_name_is_a_valid_file_name(window, display_name, suggested):
    window.services.canvas_document_service.set_display_name(
        active_canvas_for_window(window), display_name
    )

    path = window.services.document_action_service.default_save_dialog_path(window)

    assert os.path.basename(path) == suggested


def test_denied_save_names_the_file_and_offers_save_as(window, tmp_path):
    _draw(window)
    session = active_canvas_for_window(window).services.canvas_document_session_service
    message_box = mock.Mock()
    denied = PermissionError(errno.EACCES, "Permission denied", "/private/staging")

    with mock.patch.object(session, "save_to_file", side_effect=denied):
        assert not window.services.document_action_service.save_canvas_to_path(
            window, str(tmp_path / "name.cdxml"), message_box=message_box
        )

    assert message_box.warning.call_args.args[2] == (
        'Chemvas could not save "name.cdxml". You do not have permission to write '
        "to this folder. Your drawing is still open; choose File > Save As to save "
        "it somewhere else."
    )
    assert QApplication.overrideCursor() is None


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (
            FileNotFoundError(errno.ENOENT, "No such file or directory"),
            "The file was moved, renamed or deleted.",
        ),
        (
            PermissionError(errno.EACCES, "Permission denied"),
            "You do not have permission to read it.",
        ),
        (
            OSError(errno.EIO, "Input/output error"),
            "Chemvas could not read its contents (Input/output error).",
        ),
    ],
)
def test_open_errors_are_explained(window, tmp_path, error, reason):
    message_box = mock.Mock()

    def read(_path):
        assert QApplication.overrideCursor() is not None
        raise error

    assert not window.services.document_action_service.load_canvas_from_path(
        window,
        str(tmp_path / "name.cdxml"),
        message_box=message_box,
        read_document=read,
    )

    message_box.warning.assert_called_once_with(
        window, "Open Error", f'Chemvas could not open "name.cdxml". {reason}'
    )
    assert QApplication.overrideCursor() is None


def test_missing_image_uses_the_same_wording(window, tmp_path, monkeypatch):
    path = tmp_path / "photo.png"
    monkeypatch.setattr(
        image_actions.QFileDialog, "getOpenFileName", lambda *_: (str(path), "")
    )
    with mock.patch.object(image_actions.QMessageBox, "warning") as warning:
        image_actions.insert_image_for_window(window)

    warning.assert_called_once_with(
        window,
        "Insert Image",
        'Chemvas could not open "photo.png". The file was moved, renamed or deleted.',
    )
    assert QApplication.overrideCursor() is None


def test_empty_drawing_is_reported_before_asking_for_a_mol_name(window):
    dialog, message_box = mock.Mock(), mock.Mock()

    window.services.document_action_service.export_mol(
        window, file_dialog=dialog, message_box=message_box
    )

    dialog.getSaveFileName.assert_not_called()
    message_box.warning.assert_called_once_with(
        window,
        "Export Error",
        "There is no structure to export. Draw a molecule first.",
    )


def test_empty_drawing_preview_asks_for_a_drawing_in_either_scope(window):
    def drive(dialog):
        scope = dialog.findChild(QComboBox, "exportScopeCombo")
        for data in ("sheet", "selection"):
            scope.setCurrentIndex(scope.findData(data))
            assert dialog.findChild(QLabel, "exportPreview").text() == (
                "Draw something first, then export it."
            )
            assert not any(
                "Adjust the options" in label.text()
                for label in dialog.findChildren(QLabel)
            )
        return QDialog.DialogCode.Rejected

    with mock.patch.object(QDialog, "exec", drive):
        prompt_export_options(window)


def test_wait_cursor_covers_only_the_export_call(window, tmp_path, monkeypatch):
    seen = []

    def export_figure(*_args, **_kwargs):
        seen.append(QApplication.overrideCursor() is not None)
        raise OSError(errno.ENOSPC, "No space left on device")

    def warning(*_args):
        seen.append(QApplication.overrideCursor() is not None)

    session = mock.Mock()
    session.export_figure.side_effect = export_figure
    monkeypatch.setattr(
        action_module, "document_session_service_for_window", lambda _: session
    )
    monkeypatch.setattr(
        action_module, "prompt_export_options", lambda _: _figure_options()
    )
    dialog, message_box = mock.Mock(), mock.Mock()
    dialog.getSaveFileName.return_value = (str(tmp_path / "figure.svg"), "")
    message_box.warning.side_effect = warning

    window.services.document_action_service.export_figure(
        window, file_dialog=dialog, message_box=message_box
    )

    assert seen == [True, False]


@pytest.mark.parametrize("default_action", [False, True])
@pytest.mark.parametrize("answer", ["Replace", "Cancel"])
def test_confirmation_names_the_action(window, monkeypatch, default_action, answer):
    def run(box):
        buttons = {button.text().replace("&", ""): button for button in box.buttons()}
        assert set(buttons) == {"Replace", "Cancel"}
        default = "Replace" if default_action else "Cancel"
        assert box.defaultButton() is buttons[default]
        assert box.escapeButton() is buttons["Cancel"]
        buttons[answer].click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", run)

    confirmed = action_prompt.confirm_action(
        QMessageBox,
        window,
        "Title",
        "Text",
        "Replace",
        default_action=default_action,
    )

    assert confirmed is (answer == "Replace")


def test_changed_file_question_offers_replace_and_explains_cancel(window, tmp_path):
    actions = window.services.document_action_service
    path = tmp_path / "shared.cdxml"
    assert actions.save_canvas_to_path(window, str(path))
    path.write_bytes(path.read_bytes() + b"\n")

    with mock.patch.object(action_module, "confirm_action", return_value=False) as ask:
        assert not actions.save_canvas_to_path(window, str(path))

    assert ask.call_args.args[4] == "Replace"
    assert "choose Cancel, then File > Save As" in ask.call_args.args[3]
    assert not ask.call_args.kwargs.get("default_action", False)


def test_close_question_brings_its_window_forward_only_when_asking(window):
    actions = window.services.document_action_service
    canvas = active_canvas_for_window(window)
    events = []
    message_box = mock.Mock()

    def question(*_args):
        events.append("question")
        return QMessageBox.StandardButton.Cancel

    message_box.question.side_effect = question
    with (
        mock.patch.object(window, "raise_", lambda: events.append("raise")),
        mock.patch.object(window, "activateWindow", lambda: events.append("activate")),
    ):
        assert actions.confirm_close_canvas(window, canvas, message_box=message_box)
        assert events == []
        _draw(window)
        assert not actions.confirm_close_canvas(window, canvas, message_box=message_box)

    assert events == ["raise", "activate", "question"]


def test_multipage_offer_names_extract_page(window, tmp_path, monkeypatch):
    path = tmp_path / "set.cdxml"
    path.write_bytes(b"pages")
    monkeypatch.setattr(pages_actions, "split_multipage", lambda _: [b"1", b"2"])

    with mock.patch.object(pages_actions, "confirm_action", return_value=False) as ask:
        assert (
            pages_actions.offer_multipage_open(window, str(path), open_path=mock.Mock())
            is False
        )

    assert ask.call_args.args[4] == "Extract Page..."
    assert ask.call_args.kwargs["default_action"]


def test_recovery_question_names_recover(window):
    service = SessionRecoveryService(mock.Mock(), open_new_window=mock.Mock())

    with mock.patch.object(
        session_recovery_service, "confirm_action", return_value=False
    ) as ask:
        service.recover_with_dialog(window)

    assert ask.call_args.args[4] == "Recover"
    assert ask.call_args.kwargs["default_action"]
