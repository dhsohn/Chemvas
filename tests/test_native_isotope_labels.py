"""Plain external CDXML isotope labels and native save semantics."""

import xml.etree.ElementTree as ET

import pytest

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document


def _document(number, mass, label="", extra=""):
    text = f'<t p="50 50"><s>{label}</s></t>' if label else ""
    return (
        '<CDXML><page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
        f'<n id="3" p="50 50" Element="{number}" Isotope="{mass}" {extra}>{text}</n>'
        '<n id="4" p="70 50"/><b id="5" B="3" E="4"/>'
        "</fragment></page></CDXML>"
    ).encode()


@pytest.mark.parametrize(
    ("number", "mass", "label", "expected"),
    [
        (6, 13, "", "¹³C"),
        (6, 13, "C", "¹³C"),
        (7, 15, "", "¹⁵N"),
        (1, 2, "H", "²H"),
        (1, 3, "", "³H"),
        (17, 37, "Cl", "³⁷Cl"),
        (6, 13, "Me", "Me"),
        (6, 13, "¹³C", "¹³C"),
        (6, 0, "", "C"),
        (6, "-1", "C", "C"),
    ],
)
def test_native_isotope_survives_move_and_reopen(number, mass, label, expected):
    state = parse_cdxml_document(_document(number, mass, label)).state
    atom = state["model"]["atoms"][0]
    assert atom["element"] == expected
    atom["x"] += 5
    saved = update_native_document(state)
    node = ET.fromstring(saved).find(".//n[@id='3']")
    assert node is not None
    assert node.get("Element") == str(number)
    assert node.get("Isotope") == str(mass)
    assert node.findtext("t/s", "") == label
    assert parse_cdxml_document(saved).state["model"]["atoms"][0]["element"] == expected


@pytest.mark.parametrize(("symbol", "number"), [("C", "6"), ("N", "7")])
def test_retyping_isotope_drops_mass_but_keeps_query(symbol, number):
    raw = _document(6, 13, "C", 'Substituents="2"')
    state = parse_cdxml_document(raw).state
    state["model"]["atoms"][0]["element"] = symbol
    saved = update_native_document(state)
    node = ET.fromstring(saved).find(".//n[@id='3']")
    assert node is not None
    assert node.get("Element") == number
    assert node.get("Isotope") is None
    assert node.get("Substituents") == "2"
    assert parse_cdxml_document(saved).state["model"]["atoms"][0]["element"] == symbol
