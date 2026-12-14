"""Isotope input through the compose, patch and inspect command services."""

from __future__ import annotations

from typing import Any

import pytest

from chemvas.domain.document import CANVAS_FILE_VERSION
from chemvas.domain.isotopes import parse_isotope_label
from chemvas.features.document_composition import compose_document_state
from chemvas.features.document_patch import apply_document_patch, inspect_document_graph


def _compose(element: str, **fields: object) -> dict[str, Any]:
    return compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [{"id": 0, "element": element, "x": 0, "y": 0, **fields}],
            "bonds": [],
        }
    )


def _patch(state: dict[str, Any], operation: dict[str, Any]) -> dict[str, Any]:
    digest = "a" * 64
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


def _add(mass: object) -> dict[str, Any]:
    return {
        "op": "add_atom",
        "atom_id": 1,
        "element": "Cl",
        "isotope": mass,
        "x": 20,
        "y": 0,
        "color": "#000000",
        "explicit_label": False,
    }


def _update(**changes: object) -> dict[str, Any]:
    return {"op": "update_atom", "atom_id": 0, "changes": changes}


@pytest.mark.parametrize(
    ("label", "symbol", "mass", "stored"),
    [
        ("13C", "C", 13, "¹³C"),
        ("¹³C", "C", 13, "¹³C"),
        ("[13C]", "C", 13, "¹³C"),
        ("D", "H", 2, "²H"),
        ("T", "H", 3, "³H"),
        ("2H", "H", 2, "²H"),
        ("3H", "H", 3, "³H"),
        ("[37Cl]", "Cl", 37, "³⁷Cl"),
    ],
)
def test_label_roundtrip(label: str, symbol: str, mass: int, stored: str) -> None:
    assert parse_isotope_label(label) == (symbol, mass)
    state = _compose(label, explicit_label=False)
    assert state["model"]["atoms"][0]["element"] == stored
    atom = inspect_document_graph(state)["atoms"][0]
    assert (atom["element"], atom["isotope"]) == (symbol, mass)
    assert atom["explicit_label"] is True


@pytest.mark.parametrize(
    "label",
    ["13CH3", "D2O", "Ts", "13Xx", "0C", "01C", "1³C", "[13C", "13C]", "13C+"],
)
def test_nonisotope_labels_remain_opaque(label: str) -> None:
    assert parse_isotope_label(label) is None
    atom = inspect_document_graph(_compose(label))["atoms"][0]
    assert atom["element"] == label
    assert "isotope" not in atom


def test_mass_field_survives_patch_and_can_be_removed() -> None:
    state = _compose("C", isotope=13)
    assert state["model"]["atoms"][0]["element"] == "¹³C"
    added = _patch(state, _add(35))
    assert added["model"]["atoms"][1]["element"] == "³⁵Cl"
    assert inspect_document_graph(added)["atoms"][1]["explicit_label"] is True

    changed = _patch(added, _update(isotope=14))
    assert changed["model"]["atoms"][0]["element"] == "¹⁴C"
    changed = _patch(changed, _update(isotope=15, element="N"))
    assert changed["model"]["atoms"][0]["element"] == "¹⁵N"
    cleared = _patch(changed, _update(isotope=0))
    atom = inspect_document_graph(cleared)["atoms"][0]
    assert atom["element"] == "N"
    assert "isotope" not in atom
    assert inspect_document_graph(changed)["atoms"][0]["isotope"] == 15


@pytest.mark.parametrize("mass", [None, True, False, -1, 13.0, "13", 0])
def test_strict_mass_input(mass: object) -> None:
    with pytest.raises(ValueError, match="isotope"):
        _compose("C", isotope=mass)
    with pytest.raises(ValueError, match="isotope"):
        _patch(_compose("C"), _add(mass))
    if type(mass) is not int or mass != 0:
        with pytest.raises(ValueError, match="isotope"):
            _patch(_compose("13C"), _update(isotope=mass))


def test_conflicting_or_ambiguous_isotope_input_is_rejected() -> None:
    with pytest.raises(ValueError, match="isotope"):
        _compose("13C", isotope=14)
    with pytest.raises(ValueError, match="isotope"):
        _patch(_compose("CH3"), _update(isotope=13))
