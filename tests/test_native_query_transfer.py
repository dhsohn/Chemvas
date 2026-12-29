"""Atom-query properties survive an intact copy; unsupported chemistry refuses Cut."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

import pytest
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest

from chemvas.domain.document import validate_clipboard_selection_payload
from tests.test_native_clipboard_attributes import _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import _open, _paste

_NAMES = ("Substituents", "RingBondCount", "Unsaturated")
_SUFFIX = "Cut will not delete"

QUERY = (
    b'<CDXML BondLength="20"><page id="1" BoundingBox="0 0 400 300"><fragment id="2">'
    b'<n id="10" p="100 100" Element="6" NumHydrogens="1" Substituents="3" '
    b'RingBondCount="As Drawn" Unsaturated="yes"/>'
    b'<n id="11" p="130 100" Element="8" Substituents="Unspecified" '
    b'RingBondCount="0" Unsaturated="no"><t><s>O</s></t></n>'
    b'<b id="12" B="10" E="11"/></fragment></page></CDXML>'
)
O18 = (
    b'<CDXML BondLength="20"><page id="1" BoundingBox="0 0 400 300"><fragment id="2">'
    b'<n id="10" p="100 100" Element="8" Isotope="18" AS="R" CIP="R" '
    b'Substituents="2" RingBondCount="2" Unsaturated="no"><t><s>O</s></t></n>'
    b'<n id="11" p="130 100"/><b id="12" B="10" E="11"/></fragment></page></CDXML>'
)
_RETYPED_QUERY = {
    "Substituents": "2",
    "RingBondCount": "2",
    "Unsaturated": "no",
}


def _query_rows(records) -> list[tuple[str | None, ...]]:
    return sorted(
        tuple(record.get(name) for name in _NAMES)
        for record in records
        if any(name in record for name in _NAMES)
    )


def _xml_rows(root: ET.Element) -> list[tuple[str | None, ...]]:
    return _query_rows(
        [
            {name: node.get(name) for name in _NAMES if node.get(name) is not None}
            for node in root.iter("n")
        ]
    )


def _cut_refused(view, match: str) -> None:
    session = view.services.canvas_document_session_service
    before = session.snapshot_state()
    board = Mock()
    controller = view.services.scene_clipboard_controller
    with (
        patch.object(controller, "_clipboard", return_value=board),
        patch(
            "chemvas.ui.scene.scene_clipboard_controller.QMessageBox.warning"
        ) as warning,
    ):
        QTest.keySequence(view, QKeySequence(QKeySequence.StandardKey.Cut))
    warning.assert_called_once()
    assert match in warning.call_args.args[2]
    assert _SUFFIX in warning.call_args.args[2]
    board.setMimeData.assert_not_called()
    assert session.snapshot_state() == before
    assert view.model.atoms


def test_query_properties_survive_copy_paste_save_and_recopy(views, tmp_path):
    source, target = views
    session = _open(source, QUERY)
    before = session.snapshot_state()
    payload = _copy(source)
    assert session.snapshot_state() == before
    assert validate_clipboard_selection_payload(payload)
    attrs = payload["native_structure"]["atom_attributes"]
    assert attrs["0"] == {
        "NumHydrogens": 1,
        "Substituents": "3",
        "RingBondCount": "As Drawn",
        "Unsaturated": "yes",
    }
    assert attrs["1"] == {
        "Substituents": "Unspecified",
        "RingBondCount": "0",
        "Unsaturated": "no",
    }
    expected = _query_rows(attrs.values())
    assert _paste(target, payload)
    destination = target.services.canvas_document_session_service
    path = tmp_path / "query.cdxml"
    destination.save_to_file(str(path))
    root = ET.parse(path).getroot()
    assert _xml_rows(root) == expected
    assert any(
        node.get("NumHydrogens") == "1" and node.get("RingBondCount") == "As Drawn"
        for node in root.iter("n")
    )
    _open(source, path.read_bytes())
    again = _copy(source)
    copied = again["native_structure"]["atom_attributes"]
    assert _query_rows(copied.values()) == expected
    assert copied["0"]["NumHydrogens"] == 1


def test_whitelist_edges_and_absent_isotope_copy(views):
    source, _ = views
    raw = (
        QUERY.replace(b'Substituents="3"', b'Substituents="6"')
        .replace(b'RingBondCount="As Drawn"', b'RingBondCount="4"')
        .replace(b'Unsaturated="yes"', b'Unsaturated="no"')
        .replace(b'Element="6"', b'Element="6" Isotope="0"')
    )
    _open(source, raw)
    attrs = _copy(source)["native_structure"]["atom_attributes"]
    assert attrs["0"]["Substituents"] == "6"
    assert attrs["0"]["RingBondCount"] == "4"
    assert attrs["0"]["Unsaturated"] == "no"
    assert all("Isotope" not in record for record in attrs.values())


@pytest.mark.parametrize(
    ("old", "new", "needle"),
    [
        (b'Substituents="3"', b'Substituents="7"', "Substituents"),
        (b'Substituents="3"', b'Substituents="s3"', "Substituents"),
        (b'RingBondCount="As Drawn"', b'RingBondCount="AsDrawn"', "RingBondCount"),
        (b'RingBondCount="As Drawn"', b'RingBondCount="5"', "RingBondCount"),
        (b'Unsaturated="yes"', b'Unsaturated="YES"', "Unsaturated"),
        (b'Unsaturated="yes"', b'Unsaturated="1"', "Unsaturated"),
    ],
)
def test_invalid_query_values_refuse_before_cut(views, old, new, needle):
    source, _ = views
    _open(source, QUERY.replace(old, new))
    _cut_refused(source, needle)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ImplicitHydrogens", "yes"),
        ("AbnormalValence", "no"),
        ("ElementList", "6 7"),
        ("Formula", "CH4"),
        ("SubstituentsExactly", "3"),
        ("SubstituentsUpTo", "4"),
        ("UnsaturatedBonds", "yes"),
        ("FreeSites", "2"),
        ("RxnChange", "yes"),
    ],
)
def test_unsupported_sensitive_fields_refuse_before_cut(views, field, value):
    source, _ = views
    raw = QUERY.replace(b'Element="6"', f'Element="6" {field}="{value}"'.encode())
    _open(source, raw)
    _cut_refused(source, field)


def test_tampered_query_records_are_rejected(views):
    source, _ = views
    _open(source, QUERY)
    payload = _copy(source)
    record = payload["native_structure"]["atom_attributes"]["0"]
    record["Substituents"] = "7"
    assert not validate_clipboard_selection_payload(payload)
    record["Substituents"] = "3"
    record["RingBondCount"] = "AsDrawn"
    assert not validate_clipboard_selection_payload(payload)
    record["RingBondCount"] = "As Drawn"
    record["Unsaturated"] = "YES"
    assert not validate_clipboard_selection_payload(payload)
    record["Unsaturated"] = "yes"
    record["Substituents"] = 3
    assert not validate_clipboard_selection_payload(payload)
    record["Substituents"] = "3"
    record["Formula"] = "C"
    assert not validate_clipboard_selection_payload(payload)


@pytest.mark.parametrize("atom_id", [0, 1])
def test_partial_query_atom_refuses_before_cut(views, atom_id):
    source, _ = views
    _open(source, QUERY)
    source.services.selection.restore_ids({atom_id}, set())
    _cut_refused(source, "atom query")


def test_retype_drops_stale_isotope_until_undo(views, tmp_path):
    source, target = views
    session = _open(source, O18)
    history = source.services.history_service
    before = session.snapshot_state()
    with pytest.raises(ValueError, match="isotope"):
        _copy(source)

    source.services.atom_label_service.add_or_update_atom_label(
        0, "N", allow_merge=False
    )
    assert source.model.atoms[0].element == "N"

    def assert_live_query(view):
        payload = _copy(view)
        assert payload["native_structure"]["atom_attributes"] == {
            "0": dict(_RETYPED_QUERY)
        }
        copied = {atom["id"]: atom["element"] for atom in payload["atoms"]}
        assert copied[0] == "N"
        assert "Isotope" not in str(payload["native_structure"])
        return payload

    payload = assert_live_query(source)
    assert _paste(target, payload)
    pasted = tmp_path / "pasted.cdxml"
    target.services.canvas_document_session_service.save_to_file(str(pasted))
    pasted_root = ET.parse(pasted)
    nitrogen = pasted_root.find(".//n[@Element='7']")
    assert nitrogen is not None
    assert nitrogen.get("Isotope") is None
    assert nitrogen.get("AS") is None
    assert nitrogen.get("CIP") is None
    assert {name: nitrogen.get(name) for name in _NAMES} == _RETYPED_QUERY

    path = tmp_path / "retyped.cdxml"
    session.save_to_file(str(path))
    saved = ET.parse(path)
    retyped = saved.find(".//n[@Element='7']")
    assert retyped is not None
    assert retyped.get("Isotope") is None
    assert retyped.get("AS") is None
    assert {name: retyped.get(name) for name in _NAMES} == _RETYPED_QUERY
    _open(target, path.read_bytes())
    assert_live_query(target)

    history.undo()
    assert session.snapshot_state() == before
    with pytest.raises(ValueError, match="isotope"):
        _copy(source)
    history.redo()
    assert_live_query(source)


@pytest.mark.parametrize("order", [b"dative", b"1 2", b"5"])
def test_native_order_refuses_lossy_cut(views, order):
    source, _ = views
    _open(source, QUERY.replace(b"<b id=", b'<b Order="' + order + b'" id='))
    _cut_refused(source, "bond order")


def test_link_node_refuses_lossy_cut(views):
    source, _ = views
    _open(source, QUERY.replace(b'Element="8"', b'NodeType="LinkNode"'))
    _cut_refused(source, "LinkNode")
