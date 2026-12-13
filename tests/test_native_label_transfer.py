"""Native label identity across clipboard transfer and subsequent edits."""

import xml.etree.ElementTree as ET
from unittest.mock import patch

import pytest

from chemvas.domain.document import validate_clipboard_selection_payload
from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_paste_preflight import _WARNING, _cut
from tests.test_native_structure_clipboard import OMe, _open, _paste


@pytest.mark.parametrize("label,number,count", [("OH", "8", "1"), ("NH2", "7", "2")])
def test_edit_pasted_oxygen_and_undo(views, label, number, count):
    source, target = views
    raw = _carbon_bond("O", "8", "0").replace(
        b'Element="8"', b'Element="8" AS="R" CIP="R"'
    )
    _open(source, raw)
    assert _paste(target, _copy(source))
    session = target.services.canvas_document_session_service
    before = session.snapshot_state()
    oxygen = next(i for i, atom in target.model.atoms.items() if atom.element == "O")
    target.services.atom_label_service.add_or_update_atom_label(
        oxygen, label, allow_merge=False
    )
    saved = update_native_document(session.snapshot_state())
    node = ET.fromstring(saved).find(".//n[t]")
    assert node is not None
    assert (node.get("Element"), node.get("NumHydrogens")) == (number, count)
    assert "".join(node.itertext()) == label
    assert not {"AS", "CIP", "GenericNickname", "NodeType"} & node.attrib.keys()
    assert parse_cdxml_document(saved).state["model"]["atoms"][1]["element"] == label
    target.services.history_service.undo()
    assert session.snapshot_state() == before
    target.services.history_service.redo()
    assert update_native_document(session.snapshot_state()) == saved


@pytest.mark.parametrize("neighbor", [b"", b' AS="R"'])
@pytest.mark.parametrize(
    "identity",
    [
        b'Element="7"',
        b'NodeType="GenericNickname" GenericNickname="OH"',
        b'NodeType="Unspecified" Element="8"',
        b'Element="8" NumHydrogens="2"',
    ],
)
def test_conflicting_hydrogen_label_refused_before_cut(views, neighbor, identity):
    source, _ = views
    raw = (
        _carbon_bond("OH", "8", "1")
        .replace(b'Element="8" NumHydrogens="1"', identity)
        .replace(b'p="100 100"', b'p="100 100"' + neighbor)
    )
    session = _open(source, raw)
    before = session.snapshot_state()
    with patch(_WARNING) as warning:
        board = _cut(source)
    warning.assert_called_once()
    assert "hydrogen label" in warning.call_args.args[2]
    board.setMimeData.assert_not_called()
    assert session.snapshot_state() == before


def test_contracted_hydrogen_text_keeps_definition(views):
    source, target = views
    _open(source, OMe.replace(b">OMe<", b">OH<"))
    assert _paste(target, _copy(source))
    state = target.services.canvas_document_session_service.snapshot_state()
    node = ET.fromstring(update_native_document(state)).find(".//n[fragment]")
    assert node is not None and node.get("NodeType") == "Fragment"
    assert node.findtext("t/s") == "OH"
    assert len(node.findall("fragment/n")) == 3


@pytest.mark.parametrize(
    "label,identity",
    [
        ("OH", 'Element="8"'),
        ("NH2", 'Element="7"'),
        ("R1", 'NodeType="GenericNickname" GenericNickname="R"'),
    ],
)
@pytest.mark.parametrize("mixed", [False, True])
def test_native_label_without_count_survives_recopy(
    views, tmp_path, label, identity, mixed
):
    source, target = views
    raw = _carbon_bond(label, "8", "1").replace(
        b'Element="8" NumHydrogens="1"', identity.encode()
    )
    if mixed:
        raw = raw.replace(
            b"</fragment>",
            b'<n id="6" p="200 100" NumHydrogens="4"/>'
            b'<n id="7" p="240 100"/><n id="8" p="260 100"/>'
            b'<b id="9" B="7" E="8"/></fragment>',
        )
    _open(source, raw)
    payload = _copy(source)
    if mixed:
        assert "3:4" in payload["native_structure"]["bond_attributes"]
    for index in range(2):
        assert _paste(target, payload)
        session = target.services.canvas_document_session_service
        state = session.snapshot_state()
        assert len(state["cdxml_source"]["atoms"]) == (5 if mixed else 2)
        path = tmp_path / f"label-{index}.cdxml"
        session.save_to_file(str(path))
        root = ET.parse(path)
        node = next(n for n in root.iter("n") if n.findtext("t/s") == label)
        assert node.get("NumHydrogens") is None
        if label == "R1":
            assert node.get("NodeType") == "GenericNickname"
            assert node.get("GenericNickname") == "R"
            assert node.get("Element") is None
        else:
            assert node.get("Element") == ("8" if label == "OH" else "7")
        if mixed:
            assert root.find('.//n[@NumHydrogens="4"]') is not None
        if index == 0:
            _open(source, path.read_bytes())
            payload = _copy(source)
            target.services.history_service.undo()
            assert not target.model.atoms


def test_plain_native_element_transfers_only_bond_dimensions(views):
    source, _ = views
    _open(source, _carbon_bond("O", "8", "0").replace(b' NumHydrogens="0"', b""))
    assert _copy(source)["native_structure"] == {
        "orders": {},
        "definitions": {},
        "bond_attributes": {"0:1": {"LineWidth": 0.6}},
    }


@pytest.mark.parametrize("ids", [[], [0], [True], [1, 1], [2], ["1"]])
def test_native_label_ids_must_identify_unique_supported_atoms(views, ids):
    source, _ = views
    _open(source, _carbon_bond("OH", "8", "1").replace(b' NumHydrogens="1"', b""))
    payload = _copy(source)
    payload["native_structure"]["native_labels"] = ids
    assert not validate_clipboard_selection_payload(payload)


def test_implicit_label_cannot_override_explicit_count(views):
    source, _ = views
    _open(source, _carbon_bond("OH", "8", "1"))
    payload = _copy(source)
    payload["native_structure"]["native_labels"] = [1]
    assert not validate_clipboard_selection_payload(payload)
