"""Charged labels and native glyph/mark pairs are not collapsed on copy."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest.mock import Mock, patch

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chemvas.ui.scene.scene_clipboard_controller import SceneClipboardController
from chemvas.ui.scene.scene_decoration_access import add_mark_for_atom_for
from tests.canvas_factory import build_canvas_view
from tests.test_cdxml_charge_annotations import charge_document, neutral_n_document
from tests.test_native_clipboard import _open

_SUFFIX = "Cut will not delete"


def _labeled(label: str, *, charge: int = 1) -> bytes:
    return neutral_n_document(charge=charge).replace(
        b">N</s>", f">{label}</s>".encode()
    )


def _refuse_before_cut(canvas, before, needle: str) -> None:
    controller = canvas.services.scene_clipboard_controller
    with pytest.raises(ValueError, match=needle):
        controller.selection_payload_for_clipboard()
    board = Mock()
    with (
        patch.object(controller, "_clipboard", return_value=board),
        patch(
            "chemvas.ui.scene.scene_clipboard_controller.QMessageBox.warning"
        ) as warning,
    ):
        QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Cut))
    board.setMimeData.assert_not_called()
    warning.assert_called_once()
    assert needle in warning.call_args.args[2]
    assert _SUFFIX in warning.call_args.args[2]
    assert (
        canvas.services.canvas_document_session_service.snapshot_state()["model"][
            "atoms"
        ]
        == before["model"]["atoms"]
    )


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


@pytest.fixture
def canvas(app):
    del app
    view = build_canvas_view()
    yield view
    view.close()
    view.deleteLater()


@pytest.mark.parametrize(
    ("label", "charge", "kind"),
    [("N+", 1, "plus"), ("N-", -1, "minus")],
)
def test_matching_signed_element_copies_one_bound_mark(canvas, label, charge, kind):
    _open(canvas, _labeled(label, charge=charge))
    payload = SceneClipboardController(canvas).selection_payload_for_clipboard()
    atom = payload["atoms"][0]
    mark = payload["marks"][0]
    assert atom["element"] == "N"
    assert atom["annotation"] == {"formal_charge": charge}
    assert [item["mark_kind"] for item in payload["marks"]] == [kind]
    assert mark["atom_id"] == 0 and mark["text"] is None
    assert mark["dx"] == 8 and mark["dy"] == -8
    assert canvas.model.atoms[0].element == label


@pytest.mark.parametrize("label", ["NH+", "N-", "Ca2+", "Ar+"])
def test_ambiguous_charge_label_refuses_before_cut(canvas, label):
    before = _open(canvas, _labeled(label))
    _refuse_before_cut(canvas, before, "ambiguous")
    assert canvas.model.atoms


def test_native_glyph_and_same_plus_mark_refuse_before_cut(canvas):
    before_open = _open(canvas, charge_document("Plus", 1))
    atom = canvas.model.atoms[0]
    point = QPointF(atom.x + 6, atom.y - 6)
    assert add_mark_for_atom_for(canvas, 0, point, kind="plus") is None
    assert not canvas.services.canvas_document_session_service.snapshot_state().get(
        "marks"
    )
    # Simulate an already conflicted document to exercise Cut independently.
    with patch(
        "chemvas.ui.canvas.canvas_mark_scene_service.require_savable_native_edit"
    ):
        assert add_mark_for_atom_for(canvas, 0, point, kind="plus") is not None
    canvas.services.selection.select_all()
    before = canvas.services.canvas_document_session_service.snapshot_state()
    assert before["model"]["atoms"] == before_open["model"]["atoms"]
    assert len(before.get("marks") or []) == 1
    assert before.get("images")
    _refuse_before_cut(canvas, before, "conflicts with a charge mark")
    after = canvas.services.canvas_document_session_service.snapshot_state()
    assert after.get("marks") == before.get("marks")
    assert after.get("images") == before.get("images")
    assert canvas.model.atoms
