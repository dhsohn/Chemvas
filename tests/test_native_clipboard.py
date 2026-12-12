"""Native ± charges survive copy and paste; unsafe chemistry is refused first."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest.mock import Mock, patch

import pytest
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chemvas.domain.document.clipboard_validation import (
    validate_clipboard_selection_payload,
)
from chemvas.features.cdxml_document import read_cdxml_document
from chemvas.ui.scene.scene_clipboard_controller import SceneClipboardController
from tests.canvas_factory import build_canvas_view
from tests.test_cdxml_charge_annotations import (
    annotations_for,
    append_mark,
    charge_document,
    clear_model_charge,
    imported,
    neutral_n_document,
    remove_native_charge_graphic,
)

_SUFFIX = "Cut will not delete"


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


def _open(canvas, raw: bytes):
    canvas.services.canvas_document_session_service.apply_state(imported(raw))
    canvas.services.selection.select_all()
    return canvas.services.canvas_document_session_service.snapshot_state()


def _copy_mime(canvas):
    controller = canvas.services.scene_clipboard_controller
    board = Mock()
    with patch.object(controller, "_clipboard", return_value=board):
        assert controller.copy_selection_to_clipboard()
    board.setMimeData.assert_called_once()
    return board.setMimeData.call_args.args[0]


def _paste(target, mime) -> None:
    controller = target.services.scene_clipboard_controller
    board = Mock(mimeData=Mock(return_value=mime))
    with patch.object(controller, "_clipboard", return_value=board):
        assert controller.paste_selection_from_clipboard()


def _only(state):
    return next(iter(state["model"]["atoms"].values()))


def _glyph_offset(state) -> tuple[float, float]:
    bindings = state["cdxml_source"]["items"]["images"]
    image = state["images"][bindings.index("36")]
    atom = _only(state)
    return (
        image["x"] + image["width"] / 2 - atom["x"],
        image["y"] + image["height"] / 2 - atom["y"],
    )


def _charge_bytes(state) -> str:
    bindings = state["cdxml_source"]["items"]["images"]
    return state["images"][bindings.index("36")]["data_base64"]


@pytest.mark.parametrize(
    ("symbol", "charge", "kind"),
    [("CirclePlus", 1, "circled_plus"), ("Minus", -1, "minus")],
)
def test_native_charge_survives_copy_paste_undo_redo_and_resave(
    canvas, tmp_path, symbol, charge, kind
):
    state = _open(canvas, charge_document(symbol, charge))
    dx, dy = _glyph_offset(state)
    raster = _charge_bytes(state)
    payload = SceneClipboardController(canvas).selection_payload_for_clipboard()
    assert validate_clipboard_selection_payload(payload)
    mark = payload["marks"][0]
    atom = _only(state)
    assert mark["kind"] == "mark" and mark["mark_kind"] == kind
    assert mark["text"] is None and mark["atom_id"] == 0
    assert mark["dx"] == pytest.approx(dx) and mark["dy"] == pytest.approx(dy)
    assert mark["x"] == pytest.approx(atom["x"] + dx)
    assert mark["y"] == pytest.approx(atom["y"] + dy)
    assert len(payload["marks"]) == 1
    assert payload["atoms"][0]["annotation"] == {"formal_charge": charge}
    assert all(item.get("data_base64") != raster for item in payload["scene_items"])
    unchanged = canvas.services.canvas_document_session_service.snapshot_state()
    assert annotations_for(unchanged)[0]["formal_charge"] == charge
    assert not unchanged.get("marks")
    mime = _copy_mime(canvas)
    target = build_canvas_view()
    try:
        _paste(target, mime)
        session = target.services.canvas_document_session_service
        history = target.services.history_service
        pasted = annotations_for(session.snapshot_state())
        assert pasted[0]["formal_charge"] == charge
        history.undo()
        assert annotations_for(session.snapshot_state()) == {}
        history.redo()
        assert annotations_for(session.snapshot_state()) == pasted
        path = tmp_path / f"{symbol}.cdxml"
        session.save_to_file(str(path))
        reopened = read_cdxml_document(path).state
        assert annotations_for(reopened)[0]["formal_charge"] == charge
        mark = reopened["marks"][0]
        assert mark["kind"] == kind and mark["atom_id"] == 0
        assert mark["dx"] == pytest.approx(dx) and mark["dy"] == pytest.approx(dy)
        assert all(
            item.get("data_base64") != raster for item in reopened.get("images") or []
        )
    finally:
        target.close()
        target.deleteLater()


def test_attribute_only_charge_becomes_a_bound_mark(canvas):
    _open(canvas, neutral_n_document(charge=1))
    payload = SceneClipboardController(canvas).selection_payload_for_clipboard()
    mark = payload["marks"][0]
    assert mark["mark_kind"] == "plus" and mark["atom_id"] == 0
    assert mark["dx"] == 8 and mark["dy"] == -8
    assert payload["atoms"][0]["annotation"] == {"formal_charge": 1}


def test_cut_undo_redo_restores_native_charge(canvas):
    state = _open(canvas, charge_document())
    before = annotations_for(state)
    mime_board = Mock()
    controller = canvas.services.scene_clipboard_controller
    with patch.object(controller, "_clipboard", return_value=mime_board):
        QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Cut))
    mime_board.setMimeData.assert_called_once()
    assert not canvas.model.atoms
    history = canvas.services.history_service
    history.undo()
    restored = canvas.services.canvas_document_session_service.snapshot_state()
    assert annotations_for(restored) == before
    assert not restored.get("marks")
    history.redo()
    assert not canvas.model.atoms
    history.undo()
    assert (
        annotations_for(
            canvas.services.canvas_document_session_service.snapshot_state()
        )
        == before
    )


def test_deleted_glyph_pastes_neutral(canvas, tmp_path):
    state = imported(charge_document())
    remove_native_charge_graphic(state, "36")
    clear_model_charge(state, 0)
    canvas.services.canvas_document_session_service.apply_state(state)
    canvas.services.selection.select_all()
    assert (
        annotations_for(
            canvas.services.canvas_document_session_service.snapshot_state()
        )
        == {}
    )
    payload = SceneClipboardController(canvas).selection_payload_for_clipboard()
    assert payload["marks"] == [] and "annotation" not in payload["atoms"][0]
    target = build_canvas_view()
    try:
        _paste(target, _copy_mime(canvas))
        path = tmp_path / "neutral.cdxml"
        target.services.canvas_document_session_service.save_to_file(str(path))
        assert annotations_for(read_cdxml_document(path).state) == {}
    finally:
        target.close()
        target.deleteLater()


def test_sign_change_copies_the_replacement_mark(canvas):
    state = imported(charge_document("Minus", -1))
    remove_native_charge_graphic(state, "36")
    clear_model_charge(state, 0)
    atom = state["model"]["atoms"][0]
    append_mark(
        state,
        kind="circled_plus",
        atom_id=0,
        x=atom["x"] + 4,
        y=atom["y"] - 8,
        dx=4,
        dy=-8,
    )
    canvas.services.canvas_document_session_service.apply_state(state)
    canvas.services.selection.select_all()
    payload = SceneClipboardController(canvas).selection_payload_for_clipboard()
    assert [mark["mark_kind"] for mark in payload["marks"]] == ["circled_plus"]
    assert payload["marks"][0]["dx"] == pytest.approx(4)
    assert payload["marks"][0]["dy"] == pytest.approx(-8)
    assert payload["atoms"][0]["annotation"] == {"formal_charge": 1}


def test_group_maps_the_charge_glyph_onto_the_mark(canvas):
    raw = (
        charge_document()
        .replace(
            b'<page id="1" BoundingBox="0 0 400 300">',
            b'<page id="1" BoundingBox="0 0 400 300"><group id="9">',
            1,
        )
        .replace(
            b"</page>",
            b'<graphic id="40" GraphicType="Rectangle" RectangleType="Plain" '
            b'BoundingBox="10 10 50 60"/>'
            b"</group></page>",
            1,
        )
    )
    state = _open(canvas, raw)
    raster = _charge_bytes(state)
    assert state["groups"]
    payload = SceneClipboardController(canvas).selection_payload_for_clipboard()
    assert [mark["mark_kind"] for mark in payload["marks"]] == ["circled_plus"]
    assert all(item.get("data_base64") != raster for item in payload["scene_items"])
    assert len(payload["scene_items"]) == 1
    assert payload["groups"][0]["atoms"] == [0]
    assert {tuple(ref) for ref in payload["groups"][0]["items"]} == {
        ("marks", 0),
        ("scene_items", 0),
    }


@pytest.mark.parametrize(
    ("raw", "needle"),
    [
        (
            charge_document().replace(b'Element="7"', b'Element="7" Isotope="15"'),
            "isotope",
        ),
        (
            charge_document().replace(b'Element="7"', b'Element="7" Radical="Doublet"'),
            "radical",
        ),
        (charge_document().replace(b'Charge="1"', b'Charge="2"'), "charge 2"),
    ],
)
def test_unsupported_native_chemistry_refuses_before_copy_or_cut(canvas, raw, needle):
    before = _open(canvas, raw)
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
    assert canvas.model.atoms
