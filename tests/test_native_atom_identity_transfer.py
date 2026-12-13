"""Native atom identities and local hydrogen edits across Cut and Paste."""

import xml.etree.ElementTree as ET
from unittest.mock import patch

import pytest

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_paste_preflight import _WARNING, _cut
from tests.test_native_structure_clipboard import _open, _paste


def _blocked_cut(view, session, reason):
    before = session.snapshot_state()
    with patch(_WARNING) as warning:
        board = _cut(view)
    warning.assert_called_once()
    assert reason in warning.call_args.args[2]
    board.setMimeData.assert_not_called()
    assert session.snapshot_state() == before


@pytest.mark.parametrize("label", ["O", "Cl", "C"])
@pytest.mark.parametrize("with_count", [False, True])
def test_plain_label_must_match_native_element_before_cut(views, label, with_count):
    source, _ = views
    raw = _carbon_bond(label, "7", "0")
    if not with_count:
        raw = raw.replace(b' NumHydrogens="0"', b"")
    session = _open(source, raw)
    _blocked_cut(source, session, "element label")


def _native_label(session):
    root = ET.fromstring(update_native_document(session.snapshot_state()))
    node = root.find(".//n[t]")
    assert node is not None
    return node.findtext("t/s"), node.get("Element"), node.get("NumHydrogens")


@pytest.mark.parametrize("label,number,count", [("OH", "8", "1"), ("NH2", "7", "2")])
def test_retyped_label_alone_preserves_native_paste(views, label, number, count):
    source, target = views
    session = _open(source, _carbon_bond("O", "8", "0"))
    source.services.atom_label_service.add_or_update_atom_label(
        1, label, allow_merge=False
    )
    direct = _native_label(session)
    assert direct == (label, number, count)
    assert _paste(target, _copy(source))
    assert _native_label(target.services.canvas_document_session_service) == direct


@pytest.mark.parametrize("label,number,count", [("OH", "8", "1"), ("NH2", "7", "2")])
@pytest.mark.parametrize("retype", [False, True])
@pytest.mark.parametrize("second_single", [False, True])
def test_hydrogen_label_after_extra_bond_order(
    views, label, number, count, retype, second_single
):
    view, _ = views
    raw = (
        _carbon_bond("O", "8", "0") if retype else _carbon_bond(label, number, count)
    ).replace(
        b"</fragment>",
        b'<n id="6" p="200 100"/><n id="7" p="240 100" NumHydrogens="4"/></fragment>',
    )
    state = parse_cdxml_document(raw).state
    model = state["model"]
    if retype:
        model["atoms"][1].update(element=label, explicit_label=True)
    if second_single:
        model["bonds"].append(dict(model["bonds"][0], a=1, b=2))
    else:
        model["bonds"][0].update(order=2, style="double")
    session = view.services.canvas_document_session_service
    session.apply_state(state)
    view.services.selection.select_all()
    direct = update_native_document(session.snapshot_state())
    assert ET.fromstring(direct).find(".//n[@id='7']").get("NumHydrogens") == "4"
    node = ET.fromstring(direct).find(".//n[@id='4']")
    assert node.get("Element") == number
    assert node.get("NumHydrogens") is None
    _blocked_cut(view, session, "hydrogen label")
    _blocked_cut(view, _open(view, direct), "hydrogen label")
