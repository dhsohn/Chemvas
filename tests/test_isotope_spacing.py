"""Fallback isotope typography must leave a visible bond at native spacing."""

import xml.etree.ElementTree as ET

import pytest
from PyQt6.QtGui import QRawFont

from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
from chemvas.domain.document import Atom
from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.ui.export.layout_qa_service import check_scene_layout
from chemvas.ui.molecule.native_atom_labels import NativeAtomLabelItem
from tests.test_cdxml_export import _export_cdxml, _simple_state, _top_nodes

pytestmark = pytest.mark.usefixtures("qt_application")

PAIR = b"""<CDXML BondLength="30"><page id="1" BoundingBox="0 0 400 300">
<fragment id="2"><n id="10" p="100 100" Element="6" Isotope="13"/>
<n id="11" p="130 100" Element="7" Isotope="15"/>
<b id="12" B="10" E="11" Order="1"/></fragment></page></CDXML>"""


@pytest.mark.parametrize("carbon", [b'Element="6"', b"", b'NodeType="Element"'])
def test_native_isotopes_leave_a_visible_bond(carbon):
    state = parse_cdxml_document(PAIR.replace(b'Element="6"', carbon)).state
    with offscreen_document_scene(state, command="test-spacing") as context:
        a, b = context.model.atoms[0], context.model.atoms[1]
        assert (a.element, b.element) == ("¹³C", "¹⁵N")
        assert (a.x, a.y, b.x, b.y) == (-100, -50, -70, -50)
        items = context.state.atom_graphics_state.atom_items
        left = items[0].export_scene_bounding_rect()
        right = items[1].export_scene_bounding_rect()
        assert left.right() < right.left()
        start, end = context.bonds.trim_line_for_labels(0, 1, a.x, a.y, b.x, b.y)
        assert start < end
        report = check_scene_layout(context)
        assert all(w["code"] != "text-text-overlap" for w in report["warnings"])


@pytest.mark.parametrize("label", ["Me", "13C", "C"])
def test_implicit_carbon_preserves_authored_text(label):
    raw = PAIR.replace(
        b'Element="6" Isotope="13"/>',
        f'Isotope="13"><t p="100 100"><s size="22">{label}</s></t></n>'.encode(),
    )
    state = parse_cdxml_document(raw).state
    with offscreen_document_scene(state, command="test-spacing") as context:
        assert context.model.atoms[0].element == label
        item = context.state.atom_graphics_state.atom_items[0]
        assert isinstance(item, NativeAtomLabelItem)
        assert item.scale() == 0.01  # Native text is shaped at 100x resolution.


def test_fit_is_reversible_and_exported_at_painted_size():
    state = _simple_state(atoms={0: Atom("O", 0, 0), 1: Atom("13C", 15, 0)})
    with offscreen_document_scene(state, command="test-spacing") as context:
        items = context.state.atom_graphics_state.atom_items
        assert items[0].scale() == 1
        item = items[1]
        scale = item.scale()
        assert 0 < scale < 1
        pixels = QRawFont.fromFont(item.font()).pixelSize() * scale
        context.atom_labels.relayout_atom_label(1)
        assert item.scale() == scale
        context.model.atoms[1].x = 200
        context.atom_labels.relayout_atom_label(1)
        assert item.scale() == 1

    raw, plan = _export_cdxml(state)
    _, carbon = _top_nodes(ET.fromstring(raw))
    mass, symbol = carbon.findall("t/s")
    expected = pixels * plan.out_w_pt / plan.source_w
    assert mass.get("size") == symbol.get("size")
    assert float(symbol.get("size")) == pytest.approx(expected, abs=0.026)
