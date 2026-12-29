"""Clipboard transfer of fractional orders and one-port condensed structures."""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chemvas.domain.document import validate_clipboard_selection_payload
from chemvas.features.cdxml_document import parse_cdxml_document
from tests.canvas_factory import build_canvas_view
from tests.test_cdxml_preservation import NATIVE
from tests.test_native_bond_policy import _native_bond

OMe = NATIVE.split(b'</fragment><t id="13"')[0] + b"</fragment></group></page></CDXML>"


@pytest.fixture
def views():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    source, target = build_canvas_view(), build_canvas_view()
    yield source, target
    for view in (source, target):
        view.close()
        view.deleteLater()
    app.processEvents()


def _open(view, raw):
    service = view.services.canvas_document_session_service
    service.apply_state(parse_cdxml_document(raw).state)
    view.services.selection.select_all()
    return service


def _paste(view, payload):
    return view.services.scene_clipboard_controller.paste_selection_from_clipboard(
        payload_provider=lambda: (payload, json.dumps(payload))
    )


@pytest.mark.parametrize(
    "raw,order",
    [
        (_native_bond('Order="1.5"'), "1.5"),
        (_native_bond('Order="2.5"'), "2.5"),
        (_native_bond('Order="1.5" Display="WedgeBegin"'), "1.5"),
        (OMe, None),
    ],
)
@pytest.mark.parametrize("same", [True, False])
def test_cut_paste_native_graph(views, tmp_path, raw, order, same):
    source, target = views
    session = _open(source, raw)
    original = session.snapshot_state()
    if same:
        target = source
    board = Mock()
    with patch.object(
        source.services.scene_clipboard_controller, "_clipboard", return_value=board
    ):
        QTest.keySequence(source, QKeySequence(QKeySequence.StandardKey.Cut))
    assert not source.model.atoms
    board.mimeData.return_value = board.setMimeData.call_args.args[0]
    destination = target.services.canvas_document_session_service
    before = destination.snapshot_state()
    controller = target.services.scene_clipboard_controller
    with patch.object(controller, "_clipboard", return_value=board):
        assert controller.paste_selection_from_clipboard()
    after = destination.snapshot_state()
    history = target.services.history_service
    history.undo()
    assert destination.snapshot_state() == before
    history.redo()
    assert destination.snapshot_state() == after
    path = tmp_path / "native.cdxml"
    assert not destination.save_to_file(str(path))
    root = ET.fromstring(path.read_bytes())
    assert len(parse_cdxml_document(ET.tostring(root)).state["model"]["atoms"]) == 2
    if order:
        bond = root.find(".//b")
        assert bond.get("Order") == order
        if b"WedgeBegin" in raw:
            assert bond.get("Display") == "WedgeBegin"
    else:
        nodes = root.findall(".//n/fragment/n")
        assert len(nodes) == 3
        assert nodes[0].get("Element") == "8"
        assert nodes[1].get("NumHydrogens") == "3"
        assert nodes[2].get("NodeType") == "ExternalConnectionPoint"
        assert len(root.findall(".//n/fragment/b")) == 2
    if same:
        history.undo()
    source.services.history_service.undo()
    assert session.snapshot_state() == original


def test_paste_twice_to_native_rebinds_all_ids(views, tmp_path):
    source, target = views
    _open(source, OMe)
    destination = _open(target, _native_bond('Order="2.5"'))
    payload = (
        source.services.scene_clipboard_controller.selection_payload_for_clipboard()
    )
    for _ in range(2):
        assert _paste(target, payload)
    path = tmp_path / "twice.cdxml"
    destination.save_to_file(str(path))
    root = ET.fromstring(path.read_bytes())
    assert len(root.findall(".//n/fragment")) == 2
    assert root.find('.//b[@Order="2.5"]') is not None
    for fragment in root.findall(".//n/fragment"):
        ids = {n.get("id") for n in fragment.findall("n")}
        assert all(
            b.get("B") in ids and b.get("E") in ids for b in fragment.findall("b")
        )
    _open(target, path.read_bytes())
    assert _paste(target, payload)
    destination.save_to_file(str(path))
    assert len(ET.fromstring(path.read_bytes()).findall(".//n/fragment")) == 3


def test_failed_history_publication_restores_source(views):
    source, target = views
    _open(source, OMe)
    destination = _open(target, _native_bond('Order="2.5"'))
    before = destination.snapshot_state()
    payload = (
        source.services.scene_clipboard_controller.selection_payload_for_clipboard()
    )
    with (
        patch.object(
            target.services.history_service,
            "push",
            side_effect=RuntimeError("publish failed"),
        ),
        pytest.raises(RuntimeError, match="publish failed"),
    ):
        _paste(target, payload)
    assert destination.snapshot_state() == before


@pytest.mark.parametrize(
    "raw", [NATIVE, OMe.replace(b'Element="8"', b'Element="8" Isotope="18"')]
)
def test_incomplete_transfer_refused_before_cut(views, raw):
    source, _ = views
    session = _open(source, raw)
    before = session.snapshot_state()
    board = Mock()
    with (
        patch.object(
            source.services.scene_clipboard_controller, "_clipboard", return_value=board
        ),
        patch(
            "chemvas.ui.scene.scene_clipboard_controller.QMessageBox.warning"
        ) as warning,
    ):
        QTest.keySequence(source, QKeySequence(QKeySequence.StandardKey.Cut))
    warning.assert_called_once()
    board.setMimeData.assert_not_called()
    assert session.snapshot_state() == before


def test_native_payload_is_closed_and_reference_checked(views):
    source, _ = views
    _open(source, OMe)
    payload = (
        source.services.scene_clipboard_controller.selection_payload_for_clipboard()
    )
    assert validate_clipboard_selection_payload(payload)
    data = payload["native_structure"]
    data["orders"]["5:8"] = "1.5"
    assert not validate_clipboard_selection_payload(payload)
    data["orders"].clear()
    definition = data["definitions"]["1"]
    definition["nodes"].append([0, 0, 6, None])
    assert not validate_clipboard_selection_payload(payload)
    definition["nodes"].pop()
    a, b, order = definition["edges"][0]
    definition["edges"].append([b, a, order])
    assert not validate_clipboard_selection_payload(payload)
    definition["edges"].pop()
    assert validate_clipboard_selection_payload(payload)
    definition["edges"][0][0] = 99
    assert not validate_clipboard_selection_payload(payload)
