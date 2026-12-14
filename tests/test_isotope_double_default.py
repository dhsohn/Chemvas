from __future__ import annotations

import pytest

from chemvas.features.document_composition import compose_document_state


def _style(left, right, *, extra_edges=(), order=2, **fields):
    atoms = [
        {"id": 0, "x": 0, "y": 0, **left},
        {"id": 1, "x": 20, "y": 0, **right},
    ]
    bonds = [{"a": 0, "b": 1, "order": order, **fields}]
    for a, b in extra_edges:
        while len(atoms) <= max(a, b):
            i = len(atoms)
            atoms.append({"id": i, "element": "C", "x": (i - 2) * 20, "y": 20})
        bonds.append({"a": a, "b": b, "order": 1, "style": "single"})
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 2,
            "atoms": atoms,
            "bonds": bonds,
        }
    )
    return state["model"]["bonds"][0]["style"]


def test_nonterminal_isotope_carbon_and_terminal_oxygen() -> None:
    carbon = {"element": "C", "isotope": 13}
    oxygen = {"element": "O", "isotope": 18}
    assert _style(carbon, oxygen, extra_edges=[(0, 2), (0, 3)]) == "double_center"
    assert _style(oxygen, carbon, extra_edges=[(1, 2), (1, 3)]) == "double_center"


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ({"element": "13C"}, {"element": "O"}, "double_center"),
        ({"element": "N"}, {"element": "¹⁸O"}, "double_center"),
        ({"element": "C", "explicit_label": True}, {"element": "¹⁸O"}, "double_center"),
        ({"element": "C"}, {"element": "¹⁸O"}, "double"),
        ({"element": "¹³C"}, {"element": "C", "explicit_label": False}, "double"),
        ({"element": "N"}, {"element": "O"}, "double"),
        ({"element": "13CH3"}, {"element": "O"}, "double"),
    ],
)
def test_both_labels_and_one_pure_isotope_required(left, right, expected) -> None:
    assert _style(left, right) == expected


@pytest.mark.parametrize("edges", [[(0, 2), (1, 2)], [(0, 2), (1, 3)]])
def test_ring_and_chain_internal_doubles_keep_default(edges) -> None:
    assert _style({"element": "¹³C"}, {"element": "N"}, extra_edges=edges) == "double"


@pytest.mark.parametrize(
    "style", ["double", "double_left", "double_outer", "double_center", "dotted_double"]
)
def test_explicit_style_wins(style) -> None:
    assert _style({"element": "¹³C"}, {"element": "¹⁸O"}, style=style) == style


@pytest.mark.parametrize(("order", "expected"), [(1, "single"), (3, "triple")])
def test_other_orders_keep_defaults(order, expected) -> None:
    assert _style({"element": "¹³C"}, {"element": "N"}, order=order) == expected


def test_null_style_is_not_omitted() -> None:
    with pytest.raises(ValueError, match="bond 0 style is not supported"):
        _style({"element": "¹³C"}, {"element": "O"}, style=None)
