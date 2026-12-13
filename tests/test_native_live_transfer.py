"""Clipboard membership follows the live drawing, not stale native XML."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from tests.test_native_bond_clipboard import RAW, SHARED
from tests.test_native_clipboard_attributes import _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import _open

_GROUP = "enhanced stereo"
_ORDER = "BondCircularOrdering"


def _payload(view, atoms: set[int] | None = None, bonds: set[int] | None = None):
    if atoms is None and bonds is None:
        view.services.selection.select_all()
    else:
        view.services.selection.restore_ids(set(atoms or ()), set(bonds or ()))
    return view.services.scene_clipboard_controller.selection_payload_for_clipboard()


def _bond_id(view, a: int, b: int) -> int:
    for index, bond in enumerate(view.model.bonds):
        if bond is not None and {bond.a, bond.b} == {a, b}:
            return index
    raise AssertionError((a, b))


def _refuse(view, atoms: set[int], match: str) -> None:
    view.services.selection.restore_ids(set(atoms), set())
    with pytest.raises(ValueError, match=match):
        view.services.scene_clipboard_controller.selection_payload_for_clipboard()


def _group_attrs(payload: dict) -> dict:
    return payload["native_structure"]["atom_attributes"]["0"]


@pytest.mark.parametrize("edit", ["remove", "retype"])
def test_live_enhanced_group_ignores_stale_members(views, tmp_path, edit):
    source, target = views
    session = _open(source, SHARED)
    history = source.services.history_service
    before = session.snapshot_state()
    _refuse(source, set(range(7)), _GROUP)

    if edit == "remove":
        source.services.selection.restore_ids({7, 8}, set())
        assert source.services.scene_delete_controller.delete_selected_items()
    else:
        source.services.atom_label_service.add_or_update_atom_label(
            7, "O", allow_merge=False
        )

    def assert_remaining():
        payload = _copy(source)
        attrs = _group_attrs(payload)
        assert attrs["EnhancedStereoType"] == "And"
        assert attrs["EnhancedStereoGroup"] == "1"
        if edit == "retype":
            copied = payload["native_structure"]["atom_attributes"]
            assert "EnhancedStereoType" not in copied.get("7", {})
        _refuse(source, set(source.model.atoms) - {2}, _GROUP)
        return payload

    assert_remaining()
    path = tmp_path / "group.cdxml"
    session.save_to_file(str(path))
    saved = list(ET.parse(path).iterfind(".//n[@EnhancedStereoType]"))
    assert [node.get("EnhancedStereoGroup") for node in saved] == ["1"]
    if edit == "retype":
        retyped = ET.parse(path).find('.//n[@id="30"]')
        assert retyped is not None
        assert retyped.get("Element") == "8"
        assert retyped.get("EnhancedStereoType") is None
    target.services.canvas_document_session_service.apply_state(
        parse_cdxml_document(path.read_bytes()).state
    )
    assert _group_attrs(_copy(target))["EnhancedStereoGroup"] == "1"
    _refuse(target, set(target.model.atoms) - {2}, _GROUP)

    history.undo()
    assert session.snapshot_state() == before
    _refuse(source, set(range(7)), _GROUP)
    history.redo()
    assert_remaining()


def test_stale_crossing_owner_does_not_block_remaining_copy(views, tmp_path):
    source, target = views
    raw = RAW.replace(b'id="20"', b'id="20" CrossingBonds="32"')
    session = _open(source, raw)
    history = source.services.history_service
    before = session.snapshot_state()
    source.services.selection.restore_ids(set(range(7)), set())
    assert source.services.scene_delete_controller.delete_selected_items()
    assert set(source.model.atoms) == {7, 8}

    def assert_remaining():
        payload = _copy(source)
        assert {atom["id"] for atom in payload["atoms"]} == {7, 8}
        assert len(payload["bonds"]) == 1
        records = payload["native_structure"]["bond_attributes"]
        assert all("CrossingBonds" not in attrs for attrs in records.values())
        return payload

    assert_remaining()
    path = tmp_path / "remaining.cdxml"
    session.save_to_file(str(path))
    xml = ET.parse(path)
    assert xml.find(".//b[@CrossingBonds]") is None
    assert len(xml.findall(".//b")) == 1
    target.services.canvas_document_session_service.apply_state(
        parse_cdxml_document(path.read_bytes()).state
    )
    reopened = _copy(target)
    assert len(reopened["atoms"]) == 2
    assert len(reopened["bonds"]) == 1

    history.undo()
    assert session.snapshot_state() == before
    restored = _copy(source)
    assert any(
        "CrossingBonds" in attrs
        for attrs in restored["native_structure"]["bond_attributes"].values()
    )
    history.redo()
    assert_remaining()
    # The original crossing owner no longer participates in deletion either.
    source.services.selection.select_all()
    assert source.services.scene_delete_controller.delete_selected_items()
    assert not source.model.atoms
    history.undo()
    assert_remaining()


def test_sprout_drops_invalid_circular_order_before_missing_refs(views, tmp_path):
    source, _target = views
    session = _open(source, RAW)
    history = source.services.history_service
    before = session.snapshot_state()
    created = source.services.structure_build_service.sprout_bond_from_atom(
        2, style="single", order=1
    )
    assert created is not None
    anchor, sprouted = created
    assert anchor == 2

    def assert_dropped():
        payload = _payload(source, {0, 2, sprouted})
        records = (payload.get("native_structure") or {}).get("bond_attributes", {})
        assert all(_ORDER not in attrs for attrs in records.values())
        return payload

    assert_dropped()
    path = tmp_path / "sprout.cdxml"
    session.save_to_file(str(path))
    assert ET.parse(path).find(f".//b[@{_ORDER}]") is None
    reopened = parse_cdxml_document(path.read_bytes()).state
    assert _ORDER not in update_native_document(reopened).decode()

    source.services.selection.restore_ids(set(), {_bond_id(source, 2, 4)})
    assert not source.services.scene_delete_controller.delete_selected_items()
    session.save_to_file(str(tmp_path / "protected.cdxml"))
    assert_dropped()
    history.undo()
    assert session.snapshot_state() == before
    session.save_to_file(str(path))
    assert ET.parse(path).find(f".//b[@{_ORDER}]") is not None
    history.redo()
    assert_dropped()
