from __future__ import annotations

import math
from copy import deepcopy

import pytest

import chemvas.domain.document.inspection as document_inspection
from chemvas.domain.document import (
    CANVAS_FILE_VERSION,
    Atom,
    Bond,
    MoleculeModel,
    build_document_payload,
    serialize_model_state,
    serialize_settings,
)
from chemvas.features.document_patch import (
    MAX_PATCH_OPERATIONS,
    apply_document_patch,
    inspect_document_graph,
)

SOURCE_HASH = "a" * 64


def _state(model: MoleculeModel | None = None) -> dict[str, object]:
    return {
        "model": serialize_model_state(model or MoleculeModel()),
        "ring_fills": [],
        "notes": [],
        "marks": [],
        "arrows": [],
        "ts_brackets": [],
        "shapes": [],
        "orbitals": [],
        "settings": serialize_settings(
            bond_length_px=18.0,
            arrow_line_width=1.5,
            arrow_head_scale=0.4,
            orbital_phase_enabled=True,
            text_font_size=13,
            text_font_weight=600,
            text_italic=False,
            sheet_size="A4",
            sheet_orientation="portrait",
        ),
        "last_smiles_input": None,
    }


def _patch(*operations: dict[str, object]) -> dict[str, object]:
    return {
        "format": "chemvas-graph-patch",
        "version": 1,
        "source_sha256": SOURCE_HASH,
        "operations": list(operations),
    }


def test_inspection_is_sorted_and_exposes_agent_patch_contract() -> None:
    model = MoleculeModel(
        atoms={7: Atom("O", 2.0, 0.0), 2: Atom("C", 1.0, 0.0)},
        bonds=[Bond(7, 2, order=2, style="double")],
        atom_annotations={7: {"formal_charge": -1}},
    )
    state = _state(model)
    state["marks"] = [
        {
            "kind": "minus",
            "text": "-",
            "atom_id": 7,
            "dx": None,
            "dy": None,
            "x": 3.0,
            "y": -1.0,
        }
    ]

    report = inspect_document_graph(state)

    assert [atom["id"] for atom in report["atoms"]] == [2, 7]
    assert report["atoms"][1]["annotation"] == {"formal_charge": -1}
    assert report["atoms"][1]["attached_mark_kinds"] == ["minus"]
    assert report["bonds"] == [
        {"a": 7, "b": 2, "order": 2, "style": "double", "color": "#000000"}
    ]
    assert report["patch_contract"]["supported_operations"] == [
        "add_atom",
        "update_atom",
        "move_atom",
        "set_terminal_angle",
        "add_bond",
        "update_bond",
        "remove_bond",
        "add_note",
        "move_note",
        "update_note",
    ]


def _angle_state() -> dict[str, object]:
    return _state(
        MoleculeModel(
            atoms={
                0: Atom("C", -18.0, 0.0),
                1: Atom("O", 0.0, 0.0),
                2: Atom("C", 18.0, 0.0),
            },
            bonds=[Bond(0, 1), Bond(1, 2)],
        )
    )


def _angle_op(angle: object = 120) -> dict[str, object]:
    return {
        "op": "set_terminal_angle",
        "pivot_id": 1,
        "reference_id": 0,
        "terminal_id": 2,
        "angle_degrees": angle,
    }


@pytest.mark.parametrize("angle", [120, -120, 60, -60])
def test_terminal_angle_preserves_graph_lengths_other_atoms_and_attached_marks(
    angle: float,
) -> None:
    state = _angle_state()
    state["marks"] = [
        {
            "kind": "plus",
            "text": "+",
            "atom_id": 2,
            "dx": 2.0,
            "dy": 3.0,
            "x": 20.0,
            "y": 3.0,
        }
    ]
    state["model"]["atom_annotations"] = {2: {"formal_charge": 1}}
    before = deepcopy(state)
    result = apply_document_patch(
        state,
        _patch(_angle_op(angle)),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )
    assert state == before
    model = result.payload["state"]["model"]
    atom = model["atoms"][2]
    assert (atom["x"], atom["y"]) == pytest.approx(
        (
            18 * math.cos(math.pi + math.radians(angle)),
            18 * math.sin(math.pi + math.radians(angle)),
        )
    )
    assert math.hypot(atom["x"], atom["y"]) == pytest.approx(18)
    assert model["atoms"][0] == before["model"]["atoms"][0]
    assert model["atoms"][1] == before["model"]["atoms"][1]
    assert model["bonds"] == before["model"]["bonds"]
    assert result.payload["state"]["marks"][0]["x"] == pytest.approx(atom["x"] + 2)
    assert result.payload["state"]["marks"][0]["y"] == pytest.approx(atom["y"] + 3)
    assert result.operations[0]["op"] == "set_terminal_angle"


@pytest.mark.parametrize(
    "angle", [0, 180, -180, 181, True, "120", float("nan"), float("inf")]
)
def test_terminal_angle_rejects_invalid_angles_without_mutation(angle: object) -> None:
    state = _angle_state()
    before = deepcopy(state)
    with pytest.raises(ValueError, match="angle_degrees"):
        apply_document_patch(
            state,
            _patch(_angle_op(angle)),
            source_sha256=SOURCE_HASH,
            document_version=CANVAS_FILE_VERSION,
        )
    assert state == before


@pytest.mark.parametrize(
    "case",
    [
        "stereo",
        "reaction",
        "double",
        "branch",
        "not_terminal",
        "same_id",
        "missing_id",
        "perspective",
        "zero_length",
        "unknown_key",
    ],
)
def test_terminal_angle_rejects_unsupported_geometry(case: str) -> None:
    state = _angle_state()
    op = _angle_op()
    model = state["model"]
    if case in {"stereo", "reaction", "double"}:
        model["bonds"][1]["style"] = {
            "stereo": "wedge",
            "reaction": "dotted",
            "double": "double",
        }[case]
        if case == "double":
            model["bonds"][1]["order"] = 2
    elif case in {"branch", "not_terminal"}:
        model["atoms"][3] = {**model["atoms"][0], "y": 18.0}
        model["next_atom_id"] = 4
        model["bonds"].append(
            {
                "a": 1 if case == "branch" else 2,
                "b": 3,
                "order": 1,
                "style": "single",
                "color": "#000000",
            }
        )
    elif case == "same_id":
        op["reference_id"] = 2
    elif case == "missing_id":
        op["terminal_id"] = 100
    elif case == "perspective":
        state["perspective"] = {
            "atom_coords_3d": {2: [18, 0, 0]},
            "projection_center_3d": None,
            "projection_anchor_2d": None,
        }
    elif case == "zero_length":
        model["atoms"][2]["x"] = 0
    else:
        op["guess_stereo"] = True
    before = deepcopy(state)
    with pytest.raises(ValueError):
        apply_document_patch(
            state,
            _patch(op),
            source_sha256=SOURCE_HASH,
            document_version=CANVAS_FILE_VERSION,
        )
    assert state == before


def test_terminal_angle_rejects_unrepresentable_large_coordinate_rotation() -> None:
    state = _angle_state()
    for atom in state["model"]["atoms"].values():
        atom["x"] += 1e16
        atom["y"] += 1e16
    before = deepcopy(state)
    with pytest.raises(ValueError, match="cannot preserve the bond length"):
        apply_document_patch(
            state,
            _patch(_angle_op()),
            source_sha256=SOURCE_HASH,
            document_version=CANVAS_FILE_VERSION,
        )
    assert state == before


def test_patch_detaches_the_model_without_copying_serialized_atoms():
    class ReadOnlyAtoms(dict):
        def __deepcopy__(self, memo):
            raise AssertionError("patch copied the serialized atom table")

    state = _angle_state()
    model = state["model"]
    model["atoms"] = ReadOnlyAtoms(model["atoms"])
    result = apply_document_patch(
        state,
        _patch({"op": "move_atom", "atom_id": 2, "x": 25.0, "y": 0.0}),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )
    moved = result.payload["state"]["model"]["atoms"][2]
    assert moved["x"] == 25.0
    moved["x"] = 99.0
    assert model["atoms"][2]["x"] == 18.0


def test_patch_counts_the_components_remaining_after_splitting_a_bond():
    state = _state(
        MoleculeModel(
            atoms={0: Atom("O", 0.0, 0.0), 1: Atom("N", 10.0, 0.0)},
            bonds=[Bond(0, 1)],
        )
    )
    result = apply_document_patch(
        state,
        _patch({"op": "remove_bond", "a": 1, "b": 0}),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )
    assert result.before["components"] == 1
    assert result.after == {"atoms": 2, "bonds": 0, "components": 2, "notes": 0}


def test_inspection_deserializes_once_for_many_components(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(
        MoleculeModel(
            atoms={atom_id: Atom("C", float(atom_id), 0.0) for atom_id in range(64)}
        )
    )
    original = document_inspection.deserialize_model_state
    calls = 0

    def counted_deserialize(model_state: dict[str, object]) -> MoleculeModel:
        nonlocal calls
        calls += 1
        return original(model_state)

    monkeypatch.setattr(
        document_inspection,
        "deserialize_model_state",
        counted_deserialize,
    )

    report = inspect_document_graph(state)

    assert report["atom_count"] == 64
    assert len(report["components"]) == 64
    assert calls == 1


def test_patch_applies_ordered_graph_operations_without_mutating_source() -> None:
    state = _state(MoleculeModel(atoms={0: Atom("C", 0.0, 0.0)}))
    original = deepcopy(state)

    result = apply_document_patch(
        state,
        _patch(
            {
                "op": "add_atom",
                "atom_id": 1,
                "element": "O",
                "x": 18.0,
                "y": 0.0,
                "color": "#123456",
                "explicit_label": True,
            },
            {
                "op": "add_bond",
                "a": 0,
                "b": 1,
                "order": 1,
                "style": "single",
                "color": "#000000",
            },
            {"op": "update_atom", "atom_id": 0, "changes": {"element": "N"}},
            {"op": "move_atom", "atom_id": 1, "x": 20.0, "y": 3.0},
            {
                "op": "update_bond",
                "a": 1,
                "b": 0,
                "changes": {"order": 2, "style": "double"},
            },
        ),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )

    assert state == original
    assert result.before == {"atoms": 1, "bonds": 0, "components": 1, "notes": 0}
    assert result.after == {"atoms": 2, "bonds": 1, "components": 1, "notes": 0}
    assert result.payload["state"]["model"]["atoms"][0]["element"] == "N"
    assert result.payload["state"]["model"]["atoms"][1]["x"] == 20.0
    assert result.payload["state"]["model"]["bonds"][0] == {
        "a": 0,
        "b": 1,
        "order": 2,
        "style": "double",
        "color": "#000000",
    }
    build_document_payload(result.payload["state"], CANVAS_FILE_VERSION)


def test_update_bond_uses_unordered_locator_but_preserves_stereo_orientation() -> None:
    state = _state(
        MoleculeModel(
            atoms={0: Atom("C", 0, 0), 1: Atom("C", 1, 0)},
            bonds=[Bond(1, 0, order=1, style="wedge")],
        )
    )

    result = apply_document_patch(
        state,
        _patch(
            {
                "op": "update_bond",
                "a": 0,
                "b": 1,
                "changes": {"style": "hash"},
            }
        ),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )

    assert result.payload["state"]["model"]["bonds"][0]["a"] == 1
    assert result.payload["state"]["model"]["bonds"][0]["b"] == 0
    assert result.payload["state"]["model"]["bonds"][0]["style"] == "hash"


def test_move_atom_cascades_ring_mark_and_perspective_coordinates() -> None:
    model = MoleculeModel(
        atoms={
            0: Atom("C", 0.0, 0.0),
            1: Atom("C", 10.0, 0.0),
            2: Atom("C", 5.0, 8.0),
        },
        bonds=[Bond(0, 1), Bond(1, 2), Bond(2, 0)],
    )
    state = _state(model)
    state["ring_fills"] = [
        {
            "points": [[0.0, 0.0], [10.0, 0.0], [5.0, 8.0]],
            "atom_ids": [0, 1, 2],
            "color": "#ffffff",
            "alpha": 0.2,
        }
    ]
    state["marks"] = [
        {
            "kind": "plus",
            "text": "+",
            "atom_id": 0,
            "dx": 1.0,
            "dy": -1.0,
            "x": 1.0,
            "y": -1.0,
        }
    ]
    state["perspective"] = {
        "atom_coords_3d": {"0": [0.0, 0.0, 4.0]},
        "projection_center_3d": None,
        "projection_anchor_2d": None,
    }

    result = apply_document_patch(
        state,
        _patch({"op": "move_atom", "atom_id": 0, "x": 2.0, "y": 3.0}),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )

    assert result.payload["state"]["ring_fills"][0]["points"][0] == [2.0, 3.0]
    assert (
        result.payload["state"]["marks"][0]["x"],
        result.payload["state"]["marks"][0]["y"],
    ) == (
        3.0,
        2.0,
    )
    assert result.payload["state"]["perspective"]["atom_coords_3d"]["0"] == [
        2.0,
        3.0,
        4.0,
    ]
    build_document_payload(result.payload["state"], CANVAS_FILE_VERSION)


def test_remove_ring_bond_drops_dependent_fill_without_changing_source() -> None:
    model = MoleculeModel(
        atoms={0: Atom("C", 0, 0), 1: Atom("C", 1, 0), 2: Atom("C", 0, 1)},
        bonds=[Bond(0, 1), Bond(1, 2), Bond(2, 0)],
    )
    state = _state(model)
    state["ring_fills"] = [
        {
            "points": [[0, 0], [1, 0], [0, 1]],
            "atom_ids": [0, 1, 2],
            "color": None,
            "alpha": 0.2,
        }
    ]
    original = deepcopy(state)

    result = apply_document_patch(
        state,
        _patch({"op": "remove_bond", "a": 1, "b": 0}),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )
    assert result.payload["state"]["ring_fills"] == []
    assert len(result.payload["state"]["model"]["bonds"]) == 2
    assert state == original


@pytest.mark.parametrize("element", [" N", "N ", "\tN"])
@pytest.mark.parametrize("operation", ["add_atom", "update_atom"])
def test_patch_normalizes_padded_element_labels(element, operation) -> None:
    state = _state(MoleculeModel(atoms={0: Atom("C", 0, 0)}))
    change = (
        {"op": "update_atom", "atom_id": 0, "changes": {"element": element}}
        if operation == "update_atom"
        else {
            "op": "add_atom",
            "atom_id": 1,
            "element": element,
            "x": 20,
            "y": 0,
            "color": "#000000",
            "explicit_label": False,
        }
    )
    result = apply_document_patch(
        state,
        _patch(change),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )
    assert (
        result.payload["state"]["model"]["atoms"][change["atom_id"]]["element"] == "N"
    )


def _two_atom_state(second: Atom) -> dict[str, object]:
    model = MoleculeModel(
        atoms={0: Atom("C", 0, 0), 1: second, 2: Atom("C", 40, 0)},
        bonds=[Bond(0, 1), Bond(1, 2)],
    )
    return _state(model)


def _remove(state, a, b):
    return apply_document_patch(
        state,
        _patch({"op": "remove_bond", "a": a, "b": b}),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )


def test_remove_bond_cleans_both_endpoints_and_preserves_group_order():
    state = _state(
        MoleculeModel(
            atoms={i: Atom("C", i * 20, 0) for i in range(4)},
            bonds=[Bond(1, 0), Bond(2, 3)],
        )
    )
    state["perspective"] = {
        "atom_coords_3d": {0: [0, 0, 0], "1": [20, 0, 0]},
        "projection_center_3d": [10, 0, 0],
        "projection_anchor_2d": [10, 0],
    }
    state["notes"] = [{"text": "kept", "x": 0, "y": 40}]
    state["groups"] = [
        {"atoms": [3, "0", 2], "items": []},
        {"atoms": [1], "items": [["notes", 0]]},
    ]
    original = deepcopy(state)
    result = _remove(state, 0, 1)
    assert state == original
    assert result.operations[0]["removed_atom_ids"] == [1, 0]
    assert "perspective" not in result.payload["state"]
    assert result.payload["state"]["groups"] == [
        {"atoms": [3, 2], "items": []},
        {"atoms": [], "items": [["notes", 0]]},
    ]


def test_remove_bond_removes_a_bare_implicit_carbon_with_its_dependents() -> None:
    state = _two_atom_state(Atom("C", 20, 0))
    state["perspective"] = {
        "atom_coords_3d": {"0": [0, 0, 0], "1": [20, 0, 0], "2": [40, 0, 5]},
        "projection_center_3d": [20, 0, 0],
        "projection_anchor_2d": [20, 0],
    }
    state["notes"] = [{"text": "kept", "x": 0, "y": 40}]
    state["groups"] = [
        {"atoms": [2], "items": []},
        {"atoms": [0], "items": [["notes", 0]]},
    ]
    original = deepcopy(state)

    result = _remove(state, 1, 2)

    assert state == original
    assert result.operations == (
        {
            "index": 0,
            "op": "remove_bond",
            "a": 1,
            "b": 2,
            "removed_atom_ids": [2],
            "removed_ring_fill_count": 0,
        },
    )
    assert sorted(result.payload["state"]["model"]["atoms"]) == [0, 1]
    assert result.payload["state"]["model"]["next_atom_id"] == 3
    assert result.payload["state"]["perspective"]["atom_coords_3d"] == {
        "0": [0, 0, 0],
        "1": [20, 0, 0],
    }
    assert result.payload["state"]["groups"] == [
        {"atoms": [0], "items": [["notes", 0]]}
    ]
    assert result.after == {"atoms": 2, "bonds": 1, "components": 1, "notes": 1}


@pytest.mark.parametrize(
    "second",
    [Atom("O", 20, 0), Atom("C", 20, 0, explicit_label=True)],
    ids=["heteroatom", "explicit_carbon"],
)
def test_remove_bond_keeps_a_labelled_endpoint(second: Atom) -> None:
    state = _two_atom_state(second)
    result = _remove(state, 0, 1)
    assert result.operations[0]["removed_atom_ids"] == [0]
    assert sorted(result.payload["state"]["model"]["atoms"]) == [1, 2]


def test_remove_bond_keeps_a_marked_endpoint() -> None:
    state = _two_atom_state(Atom("C", 20, 0))
    state["marks"] = [
        {
            "kind": "radical",
            "text": "",
            "atom_id": 2,
            "dx": None,
            "dy": None,
            "x": 40,
            "y": -6,
        }
    ]
    result = _remove(state, 1, 2)
    assert result.operations[0]["removed_atom_ids"] == []
    assert sorted(result.payload["state"]["model"]["atoms"]) == [0, 1, 2]
    assert result.payload["state"]["marks"] == state["marks"]

    moved = apply_document_patch(
        state,
        _patch(
            {"op": "move_atom", "atom_id": 2, "x": 45, "y": 10},
            {"op": "remove_bond", "a": 1, "b": 2},
            {"op": "move_atom", "atom_id": 2, "x": 50, "y": 12},
        ),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )
    assert moved.operations[1]["removed_atom_ids"] == []
    mark = moved.payload["state"]["marks"][0]
    assert (mark["x"], mark["y"]) == (50, 6)
    assert state["marks"][0]["x"] == 40


def test_remove_bond_rejects_a_plan_that_still_references_the_removed_atom() -> None:
    from chemvas.domain.document import validate_calculation_plan

    state = _two_atom_state(Atom("C", 20, 0))
    state["model"]["atoms"][3] = {
        "element": "C",
        "x": 80.0,
        "y": 0.0,
        "color": "#000000",
        "explicit_label": True,
    }
    state["model"]["next_atom_id"] = 4
    state["calculation_plan"] = {
        "format": "chemvas-calculation-plan",
        "version": 2,
        "states": [
            {
                "id": "R",
                "charge": 0,
                "multiplicity": 1,
                "members": [{"component_atom_ids": [0, 1, 2], "inclusion": "included"}],
            },
            {
                "id": "P",
                "charge": 0,
                "multiplicity": 1,
                "members": [{"component_atom_ids": [3], "inclusion": "included"}],
            },
        ],
        "steps": [
            {
                "id": "S",
                "reactant": {
                    "state_id": "R",
                    "roles": [{"component_atom_ids": [0, 1, 2], "role": "reactant"}],
                    "precomplex": {"kind": "none"},
                },
                "product": {
                    "state_id": "P",
                    "roles": [{"component_atom_ids": [3], "role": "product"}],
                    "precomplex": {"kind": "none"},
                },
                "atom_correspondence": [{"reactant_atom_id": 0, "product_atom_id": 3}],
            }
        ],
    }
    # Valid as drawn; removing 1-2 deletes atom 2, so R no longer names a
    # complete component and the whole patch is refused.
    validate_calculation_plan(state, state["calculation_plan"])
    with pytest.raises(ValueError, match="complete connected component"):
        _remove(state, 1, 2)


def test_remove_bond_keeps_fill_when_the_bond_is_not_a_cycle_edge() -> None:
    model = MoleculeModel(
        atoms={
            index: Atom("C", x, y)
            for index, (x, y) in enumerate([(0, 0), (20, 0), (20, 20), (0, 20)])
        },
        bonds=[Bond(0, 1), Bond(1, 2), Bond(2, 3), Bond(3, 0), Bond(0, 2)],
    )
    state = _state(model)
    state["ring_fills"] = [
        {
            "points": [[0, 0], [20, 0], [20, 20], [0, 20]],
            "atom_ids": [0, 1, 2, 3],
            "color": "#ff0000",
            "alpha": 0.4,
        }
    ]
    result = apply_document_patch(
        state,
        _patch({"op": "remove_bond", "a": 0, "b": 2}),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )
    assert result.payload["state"]["ring_fills"] == state["ring_fills"]


def test_semantic_calculation_plan_drift_rejects_entire_patch() -> None:
    state = _state(MoleculeModel(atoms={0: Atom("C", 0, 0), 1: Atom("C", 5, 0)}))
    state["calculation_plan"] = {
        "format": "chemvas-calculation-plan",
        "version": 2,
        "states": [
            {
                "id": "R",
                "charge": 0,
                "multiplicity": 1,
                "members": [{"component_atom_ids": [0], "inclusion": "included"}],
            },
            {
                "id": "P",
                "charge": 0,
                "multiplicity": 1,
                "members": [{"component_atom_ids": [1], "inclusion": "included"}],
            },
        ],
        "steps": [
            {
                "id": "S",
                "reactant": {
                    "state_id": "R",
                    "roles": [{"component_atom_ids": [0], "role": "reactant"}],
                    "precomplex": {"kind": "none"},
                },
                "product": {
                    "state_id": "P",
                    "roles": [{"component_atom_ids": [1], "role": "product"}],
                    "precomplex": {"kind": "none"},
                },
                "atom_correspondence": [{"reactant_atom_id": 0, "product_atom_id": 1}],
            }
        ],
    }

    with pytest.raises(ValueError, match="Calculation Plan invariant"):
        apply_document_patch(
            state,
            _patch({"op": "update_atom", "atom_id": 0, "changes": {"element": "N"}}),
            source_sha256=SOURCE_HASH,
            document_version=CANVAS_FILE_VERSION,
        )

    moved = apply_document_patch(
        state,
        _patch({"op": "move_atom", "atom_id": 0, "x": 1.0, "y": 2.0}),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )
    assert moved.payload["state"]["calculation_plan"] == state["calculation_plan"]
    assert moved.calculation_plan_present is True

    with pytest.raises(ValueError, match="Calculation Plan invariant"):
        apply_document_patch(
            state,
            _patch(
                {
                    "op": "add_bond",
                    "a": 0,
                    "b": 1,
                    "order": 1,
                    "style": "single",
                    "color": "#000000",
                }
            ),
            source_sha256=SOURCE_HASH,
            document_version=CANVAS_FILE_VERSION,
        )


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        (
            {"format": "chemvas-graph-patch", "version": 1, "operations": []},
            "exactly",
        ),
        (_patch(), "non-empty"),
        (
            _patch({"op": "move_atom", "atom_id": True, "x": 1, "y": 2}),
            "nonnegative integer",
        ),
        (
            _patch({"op": "move_atom", "atom_id": 0, "x": 0, "y": 0}),
            "must change",
        ),
        (
            _patch({"op": "unknown"}),
            "unsupported",
        ),
    ],
)
def test_patch_schema_and_operations_fail_closed(
    patch: dict[str, object], message: str
) -> None:
    state = _state(MoleculeModel(atoms={0: Atom("C", 0, 0)}))
    with pytest.raises(ValueError, match=message):
        apply_document_patch(
            state,
            patch,
            source_sha256=SOURCE_HASH,
            document_version=CANVAS_FILE_VERSION,
        )


def test_patch_rejects_stale_hash_wrong_next_id_and_operation_budget() -> None:
    state = _state()
    stale = _patch(
        {
            "op": "add_atom",
            "atom_id": 0,
            "element": "C",
            "x": 0,
            "y": 0,
            "color": "#000",
            "explicit_label": False,
        }
    )
    stale["source_sha256"] = "b" * 64
    with pytest.raises(ValueError, match="exact input"):
        apply_document_patch(
            state,
            stale,
            source_sha256=SOURCE_HASH,
            document_version=CANVAS_FILE_VERSION,
        )

    too_many = _patch(
        *(
            {"op": "remove_bond", "a": 0, "b": 1}
            for _ in range(MAX_PATCH_OPERATIONS + 1)
        )
    )
    with pytest.raises(ValueError, match="at most"):
        apply_document_patch(
            state,
            too_many,
            source_sha256=SOURCE_HASH,
            document_version=CANVAS_FILE_VERSION,
        )


@pytest.mark.parametrize("start", [0.0, 20.0])
def test_patch_validates_final_geometry_and_allows_repairs(start):
    model = MoleculeModel(
        atoms={2: Atom("C", 0, 0), 5: Atom("C", start, 0)}, bonds=[Bond(5, 2)]
    )
    state = _state(model)
    moves = [
        {"op": "move_atom", "atom_id": 2, "x": 20, "y": 0},
        {"op": "move_atom", "atom_id": 5, "x": 40, "y": 0},
    ]
    result = apply_document_patch(
        state,
        _patch(*moves),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )
    assert len(result.operations) == 2


def test_patch_checks_retained_plan_against_the_same_inspection(monkeypatch):
    from unittest.mock import Mock

    from tests.calculation_plan_support import _document_state, _plan

    state = _document_state()
    state["calculation_plan"] = _plan()
    deserialize = Mock(wraps=document_inspection.deserialize_model_state)
    monkeypatch.setattr(document_inspection, "deserialize_model_state", deserialize)
    result = apply_document_patch(
        state,
        _patch({"op": "move_atom", "atom_id": 0, "x": 1.0, "y": 2.0}),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )
    assert result.calculation_plan_present
    deserialize.assert_called_once()


def test_moving_shared_vertex_after_breaking_one_ring_only_updates_survivor():
    coords = [(0, 0), (1, 0), (0, 1), (-1, 0)]
    state = _state(
        MoleculeModel(
            atoms={i: Atom("C", *point) for i, point in enumerate(coords)},
            bonds=[Bond(0, 1), Bond(1, 2), Bond(2, 0), Bond(2, 3), Bond(3, 0)],
        )
    )
    state["ring_fills"] = [
        {
            "points": [list(coords[i]) for i in ids],
            "atom_ids": ids,
            "color": None,
            "alpha": 0.2,
        }
        for ids in ([0, 1, 2], [2, 3, 0])
    ]
    before = deepcopy(state)
    result = apply_document_patch(
        state,
        _patch(
            {"op": "move_atom", "atom_id": 0, "x": 0, "y": -1},
            {"op": "remove_bond", "a": 0, "b": 1},
            {"op": "move_atom", "atom_id": 0, "x": 0, "y": -2},
        ),
        source_sha256=SOURCE_HASH,
        document_version=CANVAS_FILE_VERSION,
    )
    assert result.operations[1]["removed_ring_fill_count"] == 1
    [remaining] = result.payload["state"]["ring_fills"]
    assert remaining["points"] == [[0, 1], [-1, 0], [0, -2]]
    assert state == before
