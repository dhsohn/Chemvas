"""Charge-mark polarity is owned by domain.document.marks."""

from __future__ import annotations

from itertools import combinations_with_replacement
from types import MappingProxyType

import pytest

from chemvas.domain.document import (
    VALID_MARK_KINDS,
    MoleculeModel,
    serialize_model_state,
)
from chemvas.domain.document.inspection import document_annotations
from chemvas.domain.document.marks import annotation_totals
from chemvas.features.insertion import (
    build_atom_annotations,
    normalized_atom_annotation,
)


def _mark_multisets() -> list[tuple[str, ...]]:
    kinds = tuple(sorted(VALID_MARK_KINDS))
    return [
        combo
        for size in range(4)
        for combo in combinations_with_replacement(kinds, size)
    ]


def _mark(kind: str, atom_id: int) -> dict[str, object]:
    return {
        "kind": kind,
        "text": None,
        "atom_id": atom_id,
        "dx": None,
        "dy": None,
        "x": 0.0,
        "y": 0.0,
    }


@pytest.mark.parametrize(
    "kinds",
    _mark_multisets(),
    ids=lambda kinds: "+".join(kinds) if kinds else "empty",
)
def test_inspection_and_build_atom_annotations_agree(
    kinds: tuple[str, ...],
) -> None:
    model = MoleculeModel()
    atom_id = model.add_atom("C", 0.0, 0.0)
    state = {
        "model": serialize_model_state(model),
        "marks": [_mark(kind, atom_id) for kind in kinds],
    }

    expected = annotation_totals(kinds)
    inspected = document_annotations(state, model).get(atom_id, {})
    built = build_atom_annotations(
        {atom_id},
        {atom_id: atom_id},
        {atom_id: kinds},
    ).get(atom_id, {})

    assert (
        inspected.get("formal_charge", 0),
        inspected.get("radical_electrons", 0),
    ) == expected
    assert (
        built.get("formal_charge", 0),
        built.get("radical_electrons", 0),
    ) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            {"formal_charge": -2, "radical_electrons": 1},
            {"formal_charge": -2, "radical_electrons": 1},
        ),
        ({"formal_charge": True, "radical_electrons": False}, {}),
        ({"formal_charge": 0, "radical_electrons": -1}, {}),
        (
            {"formal_charge": 1.0, "radical_electrons": 2, "extra": 4},
            {"radical_electrons": 2},
        ),
    ],
)
def test_mark_insertion_and_document_save_keep_the_same_annotation_fields(
    raw, expected
):
    model = MoleculeModel()
    atom_id = model.add_atom("N", 0.0, 0.0)
    model.atom_annotations[atom_id] = raw
    before = raw.copy()

    assert normalized_atom_annotation(raw) == expected
    assert (
        serialize_model_state(model).get("atom_annotations", {}).get(atom_id, {})
        == expected
    )
    assert raw == before


def test_interleaved_marks_preserve_explicit_zero_and_ignore_unattached_marks():
    model = MoleculeModel()
    a = model.add_atom("C", 0, 0)
    b = model.add_atom("N", 20, 0)
    marks = [
        _mark("circled_plus", a),
        _mark("radical", b),
        _mark("minus", a),
        {**_mark("minus", b), "atom_id": None},
        _mark("radical", b),
    ]
    assert document_annotations({"marks": marks}, model) == {
        a: {"formal_charge": 0},
        b: {"radical_electrons": 2},
    }


def test_inspection_accepts_read_only_mark_mappings_alongside_dicts():
    model = MoleculeModel()
    atom_id = model.add_atom("N", 0, 0)
    marks = [MappingProxyType(_mark("plus", atom_id)), _mark("radical", atom_id)]
    assert document_annotations({"marks": marks}, model) == {
        atom_id: {"formal_charge": 1, "radical_electrons": 1}
    }


@pytest.mark.parametrize("field", ["formal_charge", "radical_electrons"])
def test_explicit_zero_requires_mark_evidence_even_when_normalized_away(field):
    model = MoleculeModel()
    atom_id = model.add_atom("C", 0, 0)
    model.atom_annotations[atom_id] = {field: 0}
    with pytest.raises(ValueError, match="Conflicting charge/radical"):
        document_annotations({"marks": []}, model)
    marks = [_mark("plus", atom_id), _mark("minus", atom_id)]
    assert document_annotations({"marks": marks}, model) == {
        atom_id: {"formal_charge": 0}
    }
