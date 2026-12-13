"""Working labels and native coordination survive the same clipboard trip."""

import xml.etree.ElementTree as ET

import pytest

from chemvas.features.cdxml_document import parse_cdxml_document
from tests.test_cdxml_stereo_descriptors import NATIVE
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import _open, _paste

CHARGED = (
    (NATIVE.split(b'<fragment id="3"')[0] + b"</page></CDXML>")
    .replace(b'<n id="10"', b'<n id="10" Element="7" Charge="1"')
    .replace(b'20 21 22 0"/>', b'20 21 22 0"><t><s>N</s></t></n>')
    .replace(b'<b id="21"', b'<b id="21" BondCircularOrdering="20 22 23"')
    .replace(b'<b id="24"', b'<b id="24" Display2="Dash"')
)


@pytest.mark.parametrize("native", [NATIVE, CHARGED], ids=["neutral", "charged"])
@pytest.mark.parametrize("label", ["C", "Me", "Et", "NH3"])
def test_mixed_coordination_recopy_and_reopen(views, tmp_path, label, native):
    source, target = views
    blank = source.services.canvas_document_session_service.snapshot_state()
    session = _open(source, native)
    destination = target.services.canvas_document_session_service
    working = parse_cdxml_document(_carbon_bond(label, "6", "3")).state
    del working["cdxml_source"]
    for atom in working["model"]["atoms"].values():
        atom["x"] += 130
    destination.apply_state(working)
    assert _paste(target, _copy(source))
    mixed = _copy(target)
    session.apply_state(blank)
    assert _paste(source, mixed)
    path = tmp_path / "mixed.cdxml"
    for current in (destination, session):
        current.save_to_file(str(path))
        reopened = parse_cdxml_document(path.read_bytes()).state
        assert len(reopened["cdxml_source"]["atoms"]) == (7 if native == CHARGED else 9)
        current.apply_state(reopened)
        current.save_to_file(str(path))
        xml = ET.parse(path)
        center = xml.find('.//n[@AS="R"]')
        assert center.get("Geometry") == "Tetrahedral"
        order = center.get("BondOrdering").split()
        assert len(order) == 4 and order[-1] == "0"
        neighbors = []
        for bond_id in order[:-1]:
            bond = xml.find(f'.//b[@id="{bond_id}"]')
            endpoints = {bond.get("B"), bond.get("E")}
            endpoints.remove(center.get("id"))
            other = xml.find(f'.//n[@id="{endpoints.pop()}"]')
            neighbors.append(other.get("Element", "6"))
        assert neighbors == ["8", "6", "7"]
        if native == CHARGED:
            assert (center.get("Element"), center.get("Charge")) == ("7", "1")
            axis = xml.find(f'.//b[@id="{order[1]}"]')
            circular = axis.get("BondCircularOrdering").split()
            assert len(circular) == 3
            assert circular[:2] == [order[0], order[2]]
            side = xml.find(f'.//b[@id="{circular[2]}"]')
            double = xml.find('.//b[@BS="E"]')
            assert double.get("Display2") == "Dash"
            assert side.get("B") == axis.get("E")
            assert side.get("E") == double.get("B")
