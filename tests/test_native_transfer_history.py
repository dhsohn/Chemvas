"""Round trips across the native writer, edit history and clipboard."""

import xml.etree.ElementTree as ET

import pytest

from tests.test_native_bond_clipboard import RAW
from tests.test_native_clipboard_attributes import _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import _open, _paste


@pytest.mark.parametrize("pasted", [False, True])
def test_branch_survives_history_save_and_recopy(views, tmp_path, pasted):
    source, target = views
    _open(source, RAW)
    if pasted:
        assert _paste(target, _copy(source))
        source, target = target, source
    session = source.services.canvas_document_session_service
    history = source.services.history_service
    before = session.snapshot_state()
    source.services.structure_build_service.sprout_bond_from_atom(
        2, style="single", order=1
    )
    edited = session.snapshot_state()
    assert len(source.model.atoms) == 10
    path = tmp_path / "branch.cdxml"

    def check_branch():
        assert session.snapshot_state() == edited
        session.save_to_file(str(path))
        xml = ET.parse(path)
        assert len(xml.findall(".//b")) == 8
        assert xml.find('.//b[@Display2="Dash"]') is not None
        # An added neighbor makes the original three-entry order incomplete.
        assert xml.find(".//b[@BondCircularOrdering]") is None

    check_branch()
    history.undo()
    assert session.snapshot_state() == before
    session.save_to_file(str(path))
    assert ET.parse(path).find(".//b[@BondCircularOrdering]") is not None
    history.redo()
    check_branch()
    payload = _copy(source)
    assert len(payload["atoms"]) == 10
    assert len(payload["bonds"]) == 8


def test_element_and_label_attachment_keep_separate_identities(views, tmp_path):
    from tests.test_native_structure_clipboard import OMe

    source, target = views
    blank = source.services.canvas_document_session_service.snapshot_state()
    argon = (
        b'<fragment id="80"><n id="81" p="230 140" Element="18">'
        b"<t><s>Ar</s></t></n></fragment>"
    )
    raw = OMe.replace(b'<b id="12"', b'<b id="12" EndAttach="2"').replace(
        b"</page>", argon + b"</page>"
    )
    _open(source, raw)
    assert _paste(target, _copy(source))
    source.services.canvas_document_session_service.apply_state(blank)
    assert _paste(source, _copy(target))
    for view in (source, target):
        path = tmp_path / "labels.cdxml"
        view.services.canvas_document_session_service.save_to_file(str(path))
        xml = ET.parse(path)
        assert xml.find('.//n[@Element="18"]').findtext("t/s") == "Ar"
        group = xml.find(".//n[fragment]")
        assert group.findtext("t/s") == "OMe"
        attachment = xml.find(f'.//b[@E="{group.get("id")}"]')
        assert attachment.get("EndAttach") == "2"


def test_crossing_reference_keeps_otherwise_plain_component(views, tmp_path):
    source, target = views
    raw = (
        RAW.replace(b'id="20"', b'id="20" CrossingBonds="32"')
        .replace(b' AS="S" CIP="S"', b"")
        .replace(b'id="32" B="30" E="31" BS="N"', b'id="32" B="30" E="31"')
    )
    _open(source, raw)
    assert _paste(target, _copy(source))
    path = tmp_path / "crossing.cdxml"
    target.services.canvas_document_session_service.save_to_file(str(path))
    xml = ET.parse(path)
    owner = xml.find(".//b[@CrossingBonds]")
    crossing = xml.find(f'.//b[@id="{owner.get("CrossingBonds")}"]')
    assert crossing is not None
    assert {owner.get("B"), owner.get("E")}.isdisjoint(
        {crossing.get("B"), crossing.get("E")}
    )
