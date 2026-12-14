"""Native CDXML captions are not authoritative isotope identities."""

import xml.etree.ElementTree as ET
from copy import deepcopy

import pytest

from chemvas.domain.document import CANVAS_FILE_VERSION
from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from chemvas.features.document_patch import apply_document_patch, inspect_document_graph


def _state(number, mass, caption=""):
    text = f"<t><s>{caption}</s></t>" if caption else ""
    raw = (
        '<CDXML><page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
        f'<n id="3" p="50 50" Element="{number}" Isotope="{mass}">{text}</n>'
        '<n id="4" p="70 50"/><b id="5" B="3" E="4"/>'
        "</fragment></page></CDXML>"
    )
    return parse_cdxml_document(raw.encode()).state


def _patch(state, *updates):
    digest = "a" * 64
    result = apply_document_patch(
        state,
        {
            "format": "chemvas-graph-patch",
            "version": 1,
            "source_sha256": digest,
            "operations": [
                {"op": "update_atom", "atom_id": key, "changes": changes}
                for key, changes in updates
            ],
        },
        source_sha256=digest,
        document_version=CANVAS_FILE_VERSION,
    )
    return result.payload["state"]


@pytest.mark.parametrize(("number", "mass"), [(7, 15), (7, 13), (6, 14)])
def test_conflicting_caption_is_opaque_and_mass_edit_is_atomic(number, mass):
    state = _state(number, mass, "13C")
    original = deepcopy(state)
    atom = inspect_document_graph(state)["atoms"][0]
    assert atom["element"] == "13C"
    assert "isotope" not in atom
    with pytest.raises(ValueError, match="operation 1.*native CDXML.*element"):
        _patch(state, (1, {"isotope": 13}), (0, {"isotope": 14}))
    assert state == original


def test_editing_another_atom_preserves_conflicting_native_caption():
    state = _state(7, 15, "13C")
    saved = update_native_document(_patch(state, (1, {"isotope": 14})))
    node = ET.fromstring(saved).find(".//n[@id='3']")
    assert node is not None
    assert node.get("Element") == "7"
    assert node.get("Isotope") == "15"
    assert node.findtext("t/s") == "13C"


def test_explicit_retype_supersedes_conflicting_caption_in_same_patch():
    state = _state(7, 15, "13C")
    changed = _patch(state, (0, {"element": "N"}), (0, {"isotope": 14}))
    atom = inspect_document_graph(changed)["atoms"][0]
    assert (atom["element"], atom["isotope"]) == ("N", 14)
    node = ET.fromstring(update_native_document(changed)).find(".//n[@id='3']")
    assert node is not None
    assert (node.get("Element"), node.get("Isotope")) == ("7", "14")


@pytest.mark.parametrize("caption", ["", "Ar", "⁴⁰Ar"])
def test_clear_argon_isotope_keeps_explicit_atomic_number(caption):
    state = _state(18, 40, caption)
    saved = update_native_document(_patch(state, (0, {"isotope": 0})))
    node = ET.fromstring(saved).find(".//n[@id='3']")
    assert node is not None
    assert node.get("Element") == "18"
    assert node.get("Isotope") is None
    assert node.findtext("t/s") == "Ar"
    atom = inspect_document_graph(parse_cdxml_document(saved).state)["atoms"][0]
    assert atom["element"] == "Ar"
    assert "isotope" not in atom


@pytest.mark.parametrize("caption", ["", "40Ar"])
def test_unrelated_element_cannot_authorize_ambiguous_argon(caption):
    state = _state(7, 15, caption)
    state["model"]["atoms"][0]["element"] = "Ar"
    with pytest.raises(ValueError, match="requires an elemental label"):
        update_native_document(state)
