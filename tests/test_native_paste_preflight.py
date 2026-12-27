"""Cut proves Paste can rebuild a native selection, and never draws a charge twice."""

from __future__ import annotations

import copy
import json
import os
import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.ui.scene.scene_clipboard_native import preflight_pasted_structure
from chemvas.ui.selection.selection_queries import selected_ids_for
from tests.canvas_factory import build_canvas_view
from tests.test_cdxml_charge_annotations import charge_document, neutral_n_document
from tests.test_native_structure_clipboard import OMe

_SUFFIX = "Cut will not delete"
_ANCHOR = b'AtomID="1"/>'
_WARNING = "chemvas.ui.scene.scene_clipboard_controller.QMessageBox.warning"


def _anchor_atom(attributes: str, label: str) -> bytes:
    """The OMe fixture with its first atom replaced by a native element atom."""
    node = (
        f'{attributes}><t><s font="3" size="10" face="96">{label}</s></t></n>'
    ).encode()
    return OMe.replace(_ANCHOR, node)


EMPTY = b'<CDXML><page id="1" BoundingBox="0 0 400 300"/></CDXML>'
NH3 = OMe.replace(
    _ANCHOR, b'Element="7" Charge="1" NumHydrogens="3"><t><s>NH3</s></t></n>'
)


@pytest.fixture
def views():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    source, target = build_canvas_view(), build_canvas_view()
    with patch(_WARNING) as unexpected:
        yield source, target
    unexpected.assert_not_called()
    for view in (source, target):
        view.close()
        view.deleteLater()
    app.processEvents()


def _open(view, raw):
    service = view.services.canvas_document_session_service
    service.apply_state(parse_cdxml_document(raw).state)
    view.services.selection.select_all()
    return service


def _depth(view) -> tuple[int, int]:
    state = view.services.history_service.state
    return len(state.history), len(state.redo_stack)


def _cut(view):
    board = Mock()
    controller = view.services.scene_clipboard_controller
    with patch.object(controller, "_clipboard", return_value=board):
        QTest.keySequence(view, QKeySequence(QKeySequence.StandardKey.Cut))
    return board


def _refused_cut(view, session, needle: str) -> None:
    before = session.snapshot_state()
    depth = _depth(view)
    controller = view.services.scene_clipboard_controller
    with pytest.raises(ValueError, match=needle):
        controller.selection_payload_for_clipboard()
    with patch(_WARNING) as warning:
        board = _cut(view)
    warning.assert_called_once()
    message = warning.call_args.args[2]
    assert needle in message and _SUFFIX in message
    board.setMimeData.assert_not_called()
    assert session.snapshot_state() == before
    assert _depth(view) == depth


def _saved(session, tmp_path, name: str) -> ET.Element:
    path = tmp_path / name
    assert not session.save_to_file(str(path))
    return ET.fromstring(path.read_bytes())


def test_unrestorable_selection_is_refused_before_cut_deletes_it(views):
    source, _ = views
    session = _open(source, NH3)
    assert len(source.model.atoms) == 2
    _refused_cut(source, session, "Paste could not restore it")
    assert len(source.model.atoms) == 2
    assert selected_ids_for(source)[0]


def test_unrestorable_selection_really_fails_to_paste(views):
    """Without the preflight the fixture is deleted by Cut and then fails to paste."""
    source, target = views
    _open(source, NH3)
    session = _open(target, EMPTY)
    before = session.snapshot_state()
    with patch("chemvas.ui.scene.scene_clipboard_access.preflight_pasted_structure"):
        payload = (
            source.services.scene_clipboard_controller.selection_payload_for_clipboard()
        )
    controller = target.services.scene_clipboard_controller
    with pytest.raises(ValueError, match="elemental label"):
        controller.paste_selection_from_clipboard(
            payload_provider=lambda: (payload, json.dumps(payload))
        )
    assert session.snapshot_state() == before


def test_preflight_leaves_canvas_history_and_payload_untouched(views):
    source, _ = views
    session = _open(source, OMe)
    controller = source.services.scene_clipboard_controller
    payload = controller.selection_payload_for_clipboard()
    frozen = copy.deepcopy(payload)
    before = session.snapshot_state()
    depth = _depth(source)
    preflight_pasted_structure(payload)
    assert payload == frozen
    assert session.snapshot_state() == before
    assert _depth(source) == depth


def test_preflight_ignores_payloads_without_native_structure(views):
    source, _ = views
    root = ET.fromstring(charge_document("Plus", 1))
    # A positioned label now carries its anchor even at a zero offset.
    root.find(".//n/t").attrib.pop("p")
    _open(source, ET.tostring(root))
    payload = (
        source.services.scene_clipboard_controller.selection_payload_for_clipboard()
    )
    assert "native_structure" not in payload
    preflight_pasted_structure(payload)


def test_supported_cut_records_one_undo_and_restores_exactly(views):
    source, target = views
    session = _open(source, OMe)
    original = session.snapshot_state()
    depth = _depth(source)
    board = _cut(source)
    assert not source.model.atoms
    assert _depth(source) == (depth[0] + 1, 0)
    board.mimeData.return_value = board.setMimeData.call_args.args[0]
    controller = target.services.scene_clipboard_controller
    with patch.object(controller, "_clipboard", return_value=board):
        assert controller.paste_selection_from_clipboard()
    assert len(target.model.atoms) == 2
    source.services.history_service.undo()
    assert session.snapshot_state() == original
    assert _depth(source) == (depth[0], 1)


def _cut_and_paste(source, target):
    board = _cut(source)
    board.mimeData.return_value = board.setMimeData.call_args.args[0]
    controller = target.services.scene_clipboard_controller
    with patch.object(controller, "_clipboard", return_value=board):
        assert controller.paste_selection_from_clipboard()


@pytest.mark.parametrize(
    ("label", "charge", "kind"),
    [("N⊕", 1, "circled_plus"), ("N⊖", -1, "circled_minus")],
)
def test_circled_label_becomes_one_circled_mark_and_pastes_once(
    views, label, charge, kind
):
    source, target = views
    raw = neutral_n_document(charge=charge).replace(b">N</s>", f">{label}</s>".encode())
    session = _open(source, raw)
    original = session.snapshot_state()
    payload = (
        source.services.scene_clipboard_controller.selection_payload_for_clipboard()
    )
    assert [a["element"] for a in payload["atoms"]] == ["N"]
    assert payload["atoms"][0]["annotation"] == {"formal_charge": charge}
    assert [m["mark_kind"] for m in payload["marks"]] == [kind]
    destination = _open(target, EMPTY)
    _cut_and_paste(source, target)
    assert [a.element for a in target.model.atoms.values()] == ["N"]
    marks = destination.snapshot_state()["marks"]
    assert [m["kind"] for m in marks] == [kind]
    assert [a["formal_charge"] for a in target.model.atom_annotations.values()] == [
        charge
    ]
    source.services.history_service.undo()
    assert session.snapshot_state() == original


@pytest.mark.parametrize(
    ("label", "charge", "kind", "symbol"),
    [
        ("N+", 1, "plus", "Plus"),
        ("N-", -1, "minus", "Minus"),
        ("N⁺", 1, "plus", "Plus"),
        ("N−", -1, "minus", "Minus"),
        ("N⊕", 1, "circled_plus", "CirclePlus"),
        ("N⊖", -1, "circled_minus", "CircleMinus"),
    ],
)
def test_signed_label_pastes_into_a_native_document_and_survives_resave(
    views, tmp_path, label, charge, kind, symbol
):
    source, target = views
    session = _open(source, _anchor_atom(f'Element="7" Charge="{charge}"', label))
    original = session.snapshot_state()
    destination = _open(target, EMPTY)
    _cut_and_paste(source, target)
    assert not source.model.atoms
    for i in range(3):
        path = tmp_path / f"pasted-{i}.cdxml"
        root = _saved(destination, tmp_path, path.name)
        nitrogen = root.find('.//n[@Element="7"]')
        assert nitrogen.get("Charge") == str(charge)
        assert "".join(nitrogen.itertext()) == "N"
        (glyph,) = root.findall(".//graphic[@SymbolType]")
        assert glyph.get("SymbolType") == symbol
        assert glyph.find("represent").get("object") == nitrogen.get("id")
        assert glyph.get("Z") != nitrogen.get("Z")
        destination.apply_state(parse_cdxml_document(path.read_bytes()).state)
        state = destination.snapshot_state()
        (mark,) = state["marks"]
        owner = mark["atom_id"]
        assert state["model"]["atoms"][owner]["element"] == "N"
        assert state["model"]["atom_annotations"] == {owner: {"formal_charge": charge}}
        assert mark["kind"] == kind
    source.services.history_service.undo()
    assert session.snapshot_state() == original


@pytest.mark.parametrize(("label", "charge"), [("N⊕", 1), ("N⊖", -1)])
def test_circled_mark_that_cannot_be_restored_in_native_paste_refuses_cut(
    views, label, charge
):
    """The circle overlaps the attached fragment; Paste cannot order its paint."""
    source, _ = views
    # Put the fragment on the circle's ink. The normal horizontal bond
    # touches only its click padding and can be saved without a conflict.
    raw = _anchor_atom(f'Element="7" Charge="{charge}"', label)
    raw = raw.replace(b'p="70 60"', b'p="60 52"').replace(b'p="90 60"', b'p="80 52"')
    session = _open(source, raw)
    _refused_cut(source, session, "Paste could not restore it")
    assert len(source.model.atoms) == 2


@pytest.mark.parametrize(
    "attributes,label",
    [
        ('Element="7" Charge="1"', "N⊖"),
        ('Element="7" Charge="-1"', "N⊕"),
        ('Element="7" Charge="1"', "⊕N"),
        ('Element="7" Charge="1"', "NH⊕"),
        ('Element="8" Charge="1"', "N⊕"),
        ('Element="7" Charge="1"', "N⊕⊕"),
    ],
)
def test_ambiguous_circled_label_is_refused_before_cut(views, attributes, label):
    source, _ = views
    session = _open(source, _anchor_atom(attributes, label))
    _refused_cut(source, session, "ambiguous")
    assert len(source.model.atoms) == 2


@pytest.mark.parametrize("label", ["N⊕", "N+"])
def test_label_sign_and_native_glyph_are_not_copied_as_two_signs(views, label):
    source, _ = views
    raw = charge_document("CirclePlus", 1).replace(b">N</s>", f">{label}</s>".encode())
    session = _open(source, raw)
    assert session.snapshot_state().get("images")
    _refused_cut(source, session, "drawn twice")
    assert source.model.atoms
