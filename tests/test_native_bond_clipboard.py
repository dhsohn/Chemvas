"""Native secondary display and circular bond references across clipboard IDs."""

import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

import pytest
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest

from chemvas.domain.document import validate_clipboard_selection_payload
from chemvas.features.cdxml_document import parse_cdxml_document
from tests.test_cdxml_stereo_descriptors import NATIVE
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import _open, _paste

RAW = NATIVE.replace(b'id="21"', b'id="21" BondCircularOrdering="20 22 23"').replace(
    b'id="24"', b'id="24" Display2="Dash"'
)


def _check_saved(path):
    root = ET.parse(path)
    assert root.find('.//b[@Order="2"]').get("Display2") == "Dash"
    owner = root.find(".//b[@BondCircularOrdering]")
    refs = owner.get("BondCircularOrdering").split()
    assert refs != ["20", "22", "23"]
    neighbors = []
    for ref in refs:
        bond = root.find(f'.//b[@id="{ref}"]')
        ends = {bond.get("B"), bond.get("E")}
        ends.difference_update((owner.get("B"), owner.get("E")))
        assert len(ends) == 1
        neighbors.append(root.find(f'.//n[@id="{ends.pop()}"]').get("Element", "6"))
    assert neighbors == ["8", "7", "6"]


def test_cut_mixed_page_recopy_and_save(views, tmp_path):
    source, target = views
    session = source.services.canvas_document_session_service
    blank = session.snapshot_state()
    _open(source, RAW)
    board = Mock()
    controller = source.services.scene_clipboard_controller
    with patch.object(controller, "_clipboard", return_value=board):
        QTest.keySequence(source, QKeySequence(QKeySequence.StandardKey.Cut))
    assert not source.model.atoms
    board.mimeData.return_value = board.setMimeData.call_args.args[0]
    working = parse_cdxml_document(_carbon_bond("C", "6", "3")).state
    del working["cdxml_source"]
    destination = target.services.canvas_document_session_service
    destination.apply_state(working)
    with patch.object(
        target.services.scene_clipboard_controller, "_clipboard", return_value=board
    ):
        assert (
            target.services.scene_clipboard_controller.paste_selection_from_clipboard()
        )
    session.apply_state(blank)
    assert _paste(source, _copy(target))
    for session in (destination, source.services.canvas_document_session_service):
        path = tmp_path / "bonds.cdxml"
        session.save_to_file(str(path))
        _check_saved(path)


@pytest.mark.parametrize(
    "bad",
    [
        "20 22 23",
        [],
        [False, "0:3", "2:4"],
        ["0:1"] * 17,
        ["0:1", "0:3"],
        ["0:1", "0:3", "0:1"],
        ["0:1", "0:3", "0:2"],
        ["0:1", "0:3", "7:8"],
        ["0:1", "0:3", "2:99"],
    ],
)
def test_malformed_circular_order(views, bad):
    source, _ = views
    _open(source, RAW)
    payload = _copy(source)
    records = payload["native_structure"]["bond_attributes"]
    records["0:2"]["BondCircularOrdering"] = bad
    assert not validate_clipboard_selection_payload(payload)


@pytest.mark.parametrize("bad", [None, [], "Dash ", "Dash" * 1000])
def test_malformed_secondary_display(views, bad):
    source, _ = views
    _open(source, RAW)
    payload = _copy(source)
    payload["native_structure"]["bond_attributes"]["4:5"]["Display2"] = bad
    assert not validate_clipboard_selection_payload(payload)


@pytest.mark.parametrize(
    "raw",
    [RAW.replace(b"20 22 23", b"20 22 32"), RAW.replace(b"Dash", b"Unsupported")],
)
def test_unrepresentable_bond_refuses_cut(views, raw):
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


def test_only_rewritten_bonds_lose_drawing_attributes(views):
    source, _ = views
    session = _open(source, RAW)
    state = session.snapshot_state()
    bonds = state["model"]["bonds"]
    bonds[0].update(style="single", order=1)
    bonds[4]["style"] = "double_center"
    session.apply_state(state)
    attrs = _copy(source)["native_structure"]["bond_attributes"]
    assert attrs["0:2"] == {"BondCircularOrdering": ["0:1", "0:3", "2:4"]}
    assert attrs["4:5"] == {"Display2": "Dash"}
    bonds[1].update(style="double", order=2)
    bonds[4].update(style="single", order=1)
    session.apply_state(state)
    attrs = _copy(source)["native_structure"]["bond_attributes"]
    assert "0:2" not in attrs and "4:5" not in attrs
