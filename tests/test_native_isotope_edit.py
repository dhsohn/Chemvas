"""Retype atoms in external CDXML through the native save path."""

import xml.etree.ElementTree as ET

import pytest

from chemvas.domain.document import CANVAS_FILE_VERSION
from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from chemvas.features.document_patch import apply_document_patch


def _state(extra=""):
    raw = (
        '<CDXML><page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
        f'<n id="3" p="50 50" Element="6" Isotope="13" {extra}/>'
        '<n id="4" p="70 50"/><b id="5" B="3" E="4"/>'
        "</fragment></page></CDXML>"
    )
    return parse_cdxml_document(raw.encode()).state


def _update_mass(state, mass):
    digest = "a" * 64
    operation = {"op": "update_atom", "atom_id": 0, "changes": {"isotope": mass}}
    result = apply_document_patch(
        state,
        {
            "format": "chemvas-graph-patch",
            "version": 1,
            "source_sha256": digest,
            "operations": [operation],
        },
        source_sha256=digest,
        document_version=CANVAS_FILE_VERSION,
    )
    return result.payload["state"]


def test_toggle_native_carbon_caption_keeps_isotope_on_reopen():
    state = parse_cdxml_document(
        b'<CDXML><page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
        b'<n id="3" p="50 50" Isotope="13" Charge="1" AS="R"/>'
        b'<n id="4" p="70 50"/><b id="5" B="3" E="4"/>'
        b"</fragment></page></CDXML>"
    ).state
    for visible in (True, False):
        atom = state["model"]["atoms"][0]
        assert atom["explicit_label"] is not visible
        atom["explicit_label"] = visible
        saved = update_native_document(state)
        node = ET.fromstring(saved).find(".//n[@id='3']")
        assert node is not None
        assert node.get("Isotope") == "13"
        assert node.get("Charge") == "1"
        assert node.get("AS") == "R"
        if visible:
            assert node.findtext("t/s") == "C"
        else:
            assert node.find("t") is None
        state = parse_cdxml_document(saved).state
        reopened = state["model"]["atoms"][0]
        assert reopened["element"] == "¹³C"
        assert reopened["explicit_label"] is visible


def test_change_then_clear_native_isotope():
    saved = update_native_document(_update_mass(_state(), 14))
    node = ET.fromstring(saved).find(".//n[@id='3']")
    assert node is not None
    assert node.get("Element") == "6"
    assert node.get("Isotope") == "14"
    assert node.findtext("t/s") == "¹⁴C"
    reopened = parse_cdxml_document(saved).state
    assert reopened["model"]["atoms"][0]["element"] == "¹⁴C"

    cleared = update_native_document(_update_mass(reopened, 0))
    node = ET.fromstring(cleared).find(".//n[@id='3']")
    assert node is not None
    assert node.get("Element") == "6"
    assert node.get("Isotope") is None
    assert node.findtext("t/s", "C") == "C"
    assert parse_cdxml_document(cleared).state["model"]["atoms"][0]["element"] == "C"


def test_add_isotope_label_to_implicit_carbon():
    state = _state()
    state["model"]["atoms"][1]["element"] = "¹⁵N"
    saved = update_native_document(state)
    node = ET.fromstring(saved).find(".//n[@id='4']")
    assert node is not None
    assert node.get("Element") == "7"
    assert node.get("Isotope") == "15"
    assert node.findtext("t/s") == "¹⁵N"
    assert parse_cdxml_document(saved).state["model"]["atoms"][1]["element"] == "¹⁵N"


@pytest.mark.parametrize("extra", ['Charge="1"', 'Radical="Doublet"'])
def test_isotope_retype_preserves_annotation_guard(extra):
    state = _state(extra)
    state["model"]["atoms"][0]["element"] = "¹⁴C"
    with pytest.raises(ValueError, match="charged or radical"):
        update_native_document(state)


def test_isotope_prefix_does_not_authorize_custom_label():
    state = _state()
    state["model"]["atoms"][0]["element"] = "¹⁴CH3"
    with pytest.raises(ValueError, match="requires an elemental label"):
        update_native_document(state)
