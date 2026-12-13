"""Native clipboard identity and exact bond orders behind single-bond displays."""

import xml.etree.ElementTree as ET
from unittest.mock import patch

import pytest

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_paste_preflight import _WARNING, _cut
from tests.test_native_structure_clipboard import _open, _paste


def _refuse_cut(view, session, reason):
    before = session.snapshot_state()
    with patch(_WARNING) as warning:
        board = _cut(view)
    warning.assert_called_once()
    assert reason in warning.call_args.args[2]
    board.setMimeData.assert_not_called()
    assert session.snapshot_state() == before


@pytest.mark.parametrize("label", ["R", "R1", "X", "A", "Q"])
def test_element_cannot_be_cut_as_generic(views, label):
    source, _ = views
    session = _open(source, _carbon_bond(label, "7", "1"))
    _refuse_cut(source, session, "generic label")


@pytest.mark.parametrize("nickname", ["R", "X"])
def test_numbered_generic_must_match_native_family(views, nickname):
    source, target = views
    raw = _carbon_bond("R1", "7", "1").replace(
        b'Element="7" NumHydrogens="1"',
        f'NodeType="GenericNickname" GenericNickname="{nickname}" AS="N"'.encode(),
    )
    session = _open(source, raw)
    if nickname == "X":
        _refuse_cut(source, session, "generic label")
        return
    assert _paste(target, _copy(source))
    state = target.services.canvas_document_session_service.snapshot_state()
    node = ET.fromstring(update_native_document(state)).find(".//n[t]")
    assert node.get("GenericNickname") == "R"
    assert "".join(node.itertext()) == "R1"


@pytest.mark.parametrize(
    "symbol,label,number,count,order,display",
    [
        ("O", "OH", "8", "1", "1.5", "WedgeBegin"),
        ("N", "NH2", "7", "2", "2.5", "WedgedHashBegin"),
    ],
)
def test_fractional_order_controls_label_hydrogens(
    views, symbol, label, number, count, order, display
):
    source, target = views
    raw = (
        _carbon_bond(symbol, number, count)
        .replace(b' NumHydrogens="' + count.encode() + b'"', b"")
        .replace(
            b'<b id="5"', f'<b id="5" Order="{order}" Display="{display}"'.encode()
        )
    )
    session = _open(source, raw.replace(f">{symbol}<".encode(), f">{label}<".encode()))
    _refuse_cut(source, session, "hydrogen label")

    _open(source, raw)
    payload = _copy(source)
    assert payload["bonds"][0]["order"] == 1
    next(a for a in payload["atoms"] if a["element"] == symbol)["element"] = label
    destination = target.services.canvas_document_session_service
    before = destination.snapshot_state()
    with pytest.raises(ValueError, match="hydrogen label"):
        _paste(target, payload)
    assert destination.snapshot_state() == before

    state = parse_cdxml_document(raw).state
    state["model"]["atoms"][1]["element"] = label
    bond = state["model"]["bonds"][0]
    bond["color"] = "#00ff00"
    session.apply_state(state)
    source.services.selection.select_all()
    _refuse_cut(source, session, "hydrogen label")
    saved = ET.fromstring(update_native_document(state))
    assert saved.find(".//b").get("Order") == order
    assert saved.find(".//n[t]").get("NumHydrogens") is None

    bond["style"] = "single"
    session.apply_state(state)
    assert _copy(source)["native_structure"]["atom_attributes"]["1"] == {
        "NumHydrogens": int(count)
    }
    saved = ET.fromstring(update_native_document(state))
    assert saved.find(".//b").get("Order") == "1"
    assert saved.find(".//n[t]").get("NumHydrogens") == count


def test_pasted_generic_keeps_attachment_protection_after_deletion(views, tmp_path):
    source, target = views
    raw = (
        _carbon_bond("R1", "7", "1")
        .replace(
            b'Element="7" NumHydrogens="1"',
            b'NodeType="GenericNickname" GenericNickname="R" BondOrdering="5 6"',
        )
        .replace(
            b"</fragment>", b'<n id="7" p="140 100"/><b id="6" B="4" E="7"/></fragment>'
        )
    )
    _open(source, raw)
    assert _paste(target, _copy(source))
    session = target.services.canvas_document_session_service
    state = session.snapshot_state()
    model = state["model"]
    model["bonds"].pop()
    del model["atoms"][2]
    session.apply_state(state)
    path = tmp_path / "deleted.cdxml"
    path.write_bytes(b"original")
    with pytest.raises(ValueError, match=r"native n\.BondOrdering references"):
        session.save_to_file(str(path))
    assert path.read_bytes() == b"original"
    target.services.selection.select_all()
    _refuse_cut(target, session, "generic attachment")
