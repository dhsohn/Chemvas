"""Isotope labels must survive native CDXML preflight and serialization."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from chemvas.domain.document import Atom, Bond
from chemvas.ui.export.export_cdxml import (
    CdxmlLabelBinding,
    CdxmlUnsupportedObjectError,
)
from tests.test_cdxml_export import (
    _chemical_atom,
    _export_bound,
    _export_cdxml,
    _label_state,
    _top_bonds,
    _top_nodes,
)

pytestmark = pytest.mark.usefixtures("qt_application")


@pytest.mark.parametrize(
    "label,number,mass,symbol",
    [
        ("13C", "6", "13", "C"),
        ("¹³C", "6", "13", "C"),
        ("[13C]", "6", "13", "C"),
        ("2H", "1", "2", "H"),
        ("D", "1", "2", "H"),
        ("T", "1", "3", "H"),
    ],
)
def test_native_isotope_node_and_mass_runs(label, number, mass, symbol):
    raw, _ = _export_cdxml(_label_state(label))
    root = ET.fromstring(raw)
    oxygen, atom = _top_nodes(root)
    assert oxygen.get("Element") == "8" and "Isotope" not in oxygen.attrib
    assert atom.get("Element") == number
    assert atom.get("Isotope") == mass
    assert atom.get("NodeType") is None
    prefix, base = atom.findall("t/s")
    assert prefix.text == mass and int(prefix.get("face")) & 64
    assert base.text == symbol and not int(base.get("face", "0")) & 64
    (bond,) = _top_bonds(root)
    assert (bond.get("B"), bond.get("E")) == (oxygen.get("id"), atom.get("id"))


def test_charged_isotope_keeps_mass_and_both_connections():
    state = _label_state(
        "13C",
        annotations={1: {"formal_charge": -1}},
        extra_atoms={2: Atom("H", 50.0, 0.0)},
        bonds=[Bond(0, 1, order=2, style="double"), Bond(1, 2)],
    )
    raw, _ = _export_cdxml(state)
    root = ET.fromstring(raw)
    _, outer, _ = _top_nodes(root)
    atom = _chemical_atom(outer)
    assert "Isotope" not in outer.attrib
    assert atom.get("Element") == "6" and atom.get("Isotope") == "13"
    assert atom.get("Charge") == "-1"
    assert [s.text for s in outer.findall("t/s")] == ["13", "C"]
    mass, symbol, sign = atom.findall("t/s")
    assert (mass.text, symbol.text, sign.text) == ("13", "C", "-")
    assert int(mass.get("face")) & 64 and int(sign.get("face")) & 64
    assert not int(symbol.get("face", "0")) & 64
    bonds = _top_bonds(root)
    assert outer.get("BondOrdering").split() == [b.get("id") for b in bonds]
    inner = outer.find("fragment")
    links = inner.findall("b")
    assert [b.get("Order", "1") for b in links] == ["2", "1"]
    assert all(b.get("B") == atom.get("id") for b in links)
    assert inner.get("ConnectionOrder").split() == [b.get("E") for b in links]


@pytest.mark.parametrize("label", ["13CH3", "H²", "13C+"])
def test_partial_isotope_spellings_still_refuse(label):
    with pytest.raises(CdxmlUnsupportedObjectError, match="not a pure element"):
        _export_cdxml(_label_state(label))


def test_element_binding_cannot_strip_isotope():
    with pytest.raises(CdxmlUnsupportedObjectError, match="does not match bound"):
        _export_bound(_label_state("13C"), {1: CdxmlLabelBinding.element_identity("C")})
