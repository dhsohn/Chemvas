"""Native secondary display and circular bond references across clipboard IDs."""

import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

import pytest
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest

from chemvas.domain.document import validate_clipboard_selection_payload
from chemvas.features.cdxml_document import parse_cdxml_document
from tests.test_cdxml_stereo_descriptors import (
    ATTACHMENTS,
    NATIVE,
    _add_bond_at,
    _atom,
    _delete_native,
    _save,
)
from tests.test_native_clipboard_attributes import (
    _bond_descriptors,
    _carbon_bond,
    _copy,
)
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import OMe, _open, _paste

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
    [
        RAW.replace(b"20 22 23", b"20 22 32"),
        RAW.replace(b"Dash", b"Unsupported"),
        RAW.replace(
            b'id="10"', b'id="10" EnhancedStereoType="Unknown" EnhancedStereoGroup="1"'
        ),
        RAW.replace(b'id="10"', b'id="10" EnhancedStereoType="And"'),
        RAW.replace(
            b'id="10"', b'id="10" EnhancedStereoType="And" EnhancedStereoGroup="0"'
        ),
        RAW.replace(b'id="20"', b'id="20" CrossingBonds="999"'),
        RAW.replace(b'id="20"', b'id="20" BondQuery="bad token"'),
    ],
)
def test_unrepresentable_bond_refuses_cut(views, raw):
    _assert_cut_refused(views, raw)


def _assert_cut_refused(views, raw):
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
    attrs = _bond_descriptors(_copy(source)["native_structure"])
    assert attrs["0:2"] == {"BondCircularOrdering": ["0:1", "0:3", "2:4"]}
    assert attrs["4:5"] == {"Display2": "Dash"}
    bonds[1].update(style="double", order=2)
    bonds[4].update(style="single", order=1)
    session.apply_state(state)
    attrs = _bond_descriptors(_copy(source)["native_structure"])
    assert "0:2" not in attrs and "4:5" not in attrs


@pytest.mark.parametrize("display", [b"Solid", b"WedgeEnd"])
def test_attachment_follows_label_on_paste(views, tmp_path, display):
    source, target = views
    _open(
        source,
        OMe.replace(b'id="12"', b'id="12" EndAttach="2" Display="' + display + b'"'),
    )
    assert _paste(target, _copy(source))
    path = tmp_path / "label.cdxml"
    target.services.canvas_document_session_service.save_to_file(str(path))
    root = ET.parse(path)
    label = root.find('.//n[@NodeType="Fragment"]')
    bond = root.find(".//b[@EndAttach]")
    if bond is None:
        bond = root.find(".//b[@BeginAttach]")
    side = "EndAttach" if bond.get("E") == label.get("id") else "BeginAttach"
    assert bond.get(side) == "2"


def test_retype_clears_enhanced_and_unchanged_bond_offset():
    raw = ATTACHMENTS.replace(
        b'id="5"', b'id="5" EnhancedStereoType="Or" EnhancedStereoGroup="2"'
    )
    state = parse_cdxml_document(raw).state
    _atom(state, "5")["element"] = "N"
    saved = _save(state)
    assert "EnhancedStereoGroup" not in saved["5"].attrib
    assert "EnhancedStereoType" not in saved["5"].attrib
    assert saved["30"].get("EndAttach") is None
    assert saved["130"].get("EndAttach") == "2"


def test_sprout_invalidates_order_but_deletion_still_refused(views):
    source, target = views
    session = _open(source, RAW)
    state = session.snapshot_state()
    _add_bond_at(state, "12")
    assert "BondCircularOrdering" not in _save(state)["21"].attrib
    session.apply_state(state)
    assert _paste(target, _copy(source))
    for view in (source, target):
        records = _copy(view)["native_structure"]["bond_attributes"]
        assert all("BondCircularOrdering" not in attrs for attrs in records.values())
    _delete_native(state, ("23",))
    with pytest.raises(ValueError, match="BondCircularOrdering"):
        _save(state)


@pytest.mark.parametrize("mixed", [False, True])
def test_query_and_crossing_remap(views, tmp_path, mixed):
    source, target = views
    raw = RAW.replace(
        b'id="20"',
        b'id="20" Topology="Ring" Rxn="Change" BondQuery="Any" CrossingBonds="24"',
    )
    _open(source, raw)
    payload = _copy(source)
    if mixed:
        working = parse_cdxml_document(_carbon_bond("Me", "6", "3")).state
        del working["cdxml_source"]
        target.services.canvas_document_session_service.apply_state(working)
    assert _paste(target, payload)
    path = tmp_path / "crossing.cdxml"
    target.services.canvas_document_session_service.save_to_file(str(path))
    root = ET.parse(path)
    owner = root.find('.//b[@Topology="Ring"]')
    assert owner.get("Rxn") == "Change" and owner.get("BondQuery") == "Any"
    assert owner.get("CrossingBonds") == root.find('.//b[@Display2="Dash"]').get("id")
    payload["native_structure"]["bond_attributes"]["0:1"]["CrossingBonds"] = ["0:1"]
    assert not validate_clipboard_selection_payload(payload)


ENHANCED = NATIVE.replace(
    b'id="10"', b'id="10" EnhancedStereoType="And" EnhancedStereoGroup="1"'
)
SHARED = ENHANCED.replace(
    b'id="30"', b'id="30" EnhancedStereoType="And" EnhancedStereoGroup="1"'
)


@pytest.mark.parametrize("kind", ["And", "Or"])
def test_enhanced_recopy_into_existing_document(views, tmp_path, kind):
    source, target = views
    _open(source, SHARED.replace(b"And", kind.encode()))
    session = _open(target, ENHANCED)
    payload = _copy(source)
    # Keep fragments apart so overlapping artwork cannot obscure ID collisions.
    with patch(
        "chemvas.ui.scene.scene_clipboard_controller.clipboard_paste_offset",
        side_effect=lambda step, length: (0, 90 * step),
    ):
        assert _paste(target, payload)
        assert _paste(target, payload)
    mixed = _copy(target)
    with patch(
        "chemvas.ui.scene.scene_clipboard_controller.clipboard_paste_offset",
        return_value=(180, 0),
    ):
        assert _paste(source, mixed)
    for service, counts in (
        (session, [1, 2, 2]),
        (source.services.canvas_document_session_service, [1, 2, 2, 2]),
    ):
        path = tmp_path / "enhanced.cdxml"
        service.save_to_file(str(path))
        groups = {}
        for node in ET.parse(path).iterfind(".//n[@EnhancedStereoType]"):
            groups.setdefault(node.get("EnhancedStereoGroup"), []).append(node)
        assert sorted(map(len, groups.values())) == counts
        for nodes in groups.values():
            if len(nodes) == 2:
                assert {n.get("AS") for n in nodes} == {"R", "S"}
                assert {n.get("EnhancedStereoType") for n in nodes} == {kind}
            else:
                assert nodes[0].get("EnhancedStereoType") == "And"


@pytest.mark.parametrize("selected", [set(range(7)), set(range(9)) - {2}])
def test_partial_enhanced_cut_refused(views, selected):
    with patch(
        "chemvas.ui.scene.scene_clipboard_controller.selected_ids_for",
        return_value=(selected, set()),
    ):
        _assert_cut_refused(views, SHARED)


@pytest.mark.parametrize("bad", [None, True, 1, [], "0", "-1", "01", "256", "1" * 1000])
def test_invalid_enhanced_group(views, bad):
    source, _ = views
    _open(source, ENHANCED)
    payload = _copy(source)
    attrs = payload["native_structure"]["atom_attributes"]["0"]
    attrs["EnhancedStereoGroup"] = bad
    assert not validate_clipboard_selection_payload(payload)
    del attrs["EnhancedStereoGroup"]
    assert not validate_clipboard_selection_payload(payload)
    attrs["EnhancedStereoGroup"] = "1"
    del attrs["EnhancedStereoType"]
    assert not validate_clipboard_selection_payload(payload)


@pytest.mark.parametrize("attribute", ["CrossingBonds", "BondCircularOrdering"])
def test_cut_endpoint_cannot_break_another_bond(views, tmp_path, attribute):
    source, _ = views
    raw = RAW
    if attribute == "CrossingBonds":
        raw = RAW.replace(b'BondCircularOrdering="20 22 23"', b'CrossingBonds="20"')
    session = _open(source, raw)
    source.services.selection.restore_ids({1}, set())
    before = session.snapshot_state()
    controller = source.services.scene_clipboard_controller
    assert controller.selection_payload_for_clipboard()
    board = Mock()
    with (
        patch.object(controller, "_clipboard", return_value=board),
        patch(
            "chemvas.ui.scene.scene_clipboard_controller.QMessageBox.warning"
        ) as warning,
    ):
        QTest.keySequence(source, QKeySequence(QKeySequence.StandardKey.Cut))
    assert attribute in warning.call_args.args[2]
    board.setMimeData.assert_not_called()
    assert session.snapshot_state() == before
    session.save_to_file(str(tmp_path / "intact.cdxml"))
