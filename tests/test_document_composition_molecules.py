"""SMILES ``molecules`` in composition version 3 (ADR 0094)."""

from __future__ import annotations

import itertools
import json
import math
import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from rdkit import Chem
from rdkit.Chem import rdCIPLabeler

from chemvas.bootstrap import document_composition
from chemvas.features.document_composition import (
    compose_document,
    compose_document_state,
    service,
    verify_composed_molecules,
)
from chemvas.features.smiles_depiction import (
    DrawnAtom,
    DrawnBond,
    depiction_candidates,
    parse_smiles,
    verify_depiction,
)
from tests.document_file_helpers import read_document
from tests.subprocess_support import CHILD_TIMEOUT

APP_ROOT = Path(__file__).resolve().parents[1] / "app"
PENICILLIN_G = "CC1(C)S[C@@H]2[C@H](NC(=O)Cc3ccccc3)C(=O)N2[C@H]1C(=O)O"
SITAGLIPTIN = "Fc1cc(c(F)cc1F)C[C@@H](N)CC(=O)N1CCn2c(C1)nnc2C(F)(F)F"
CHOLESTEROL = (
    "CC(C)CCC[C@@H](C)[C@H]1CC[C@H]2[C@@H]3CC=C4C[C@@H](O)CC[C@]4(C)[C@H]3CC[C@]12C"
)
CORPUS = {
    "penicillin G": PENICILLIN_G,
    "sitagliptin": SITAGLIPTIN,
    "cholesterol": CHOLESTEROL,
    "E alkene": "C/C=C/C(=O)O",
    "Z alkene": "C/C=C\\C(=O)O",
    "zwitterion": "[NH3+][C@@H](C)C(=O)[O-]",
    "nitro": "C[N+](=O)[O-]",
    "sulfone": "CS(=O)(=O)c1ccccc1",
    "salt": "CC(=O)[O-].[Na+]",
    "radical": "CC[CH2]",
    "13C label": "[13CH3]C(=O)O",
    "alkyne and nitrile": "CC#CCC#N",
    "spiro": "C1CCC2(CC1)CCCC2",
    "camphor": "CC1(C)[C@@H]2CC[C@@]1(C)C(=O)C2",
    "methane": "C",
    "deuterated methanol": "[2H]C([2H])([2H])O",
}


def _composition(*molecules: dict[str, object], **extra: object) -> dict[str, object]:
    return {
        "format": "chemvas-document-composition",
        "version": 3,
        "molecules": list(molecules),
        **extra,
    }


def _compose_cli(
    tmp_path: Path, composition: object, name: str = "out"
) -> tuple[Path, dict[str, object]]:
    request = tmp_path / f"{name}.json"
    request.write_text(json.dumps(composition), encoding="utf-8")
    output = tmp_path / f"{name}.cdxml"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from chemvas.bootstrap.application import main; main()",
            "compose-document",
            str(request),
            "--output",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
        env={**os.environ, "PYTHONPATH": str(APP_ROOT)},
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    return output, json.loads(result.stdout)


def _run_in_process(tmp_path: Path, composition: object, name: str = "out") -> Path:
    request = tmp_path / f"{name}.json"
    request.write_text(json.dumps(composition), encoding="utf-8")
    output = tmp_path / f"{name}.cdxml"
    document_composition.run(
        ["compose-document", str(request), "--output", str(output)]
    )
    return output


def _molblock(state: dict[str, object], first: int, count: int) -> str:
    """An MDL molfile of the drawn atoms, independent of the Chemvas gate.

    The molfile y axis points up, and a wedge's first atom is its narrow end.
    """
    model = state["model"]
    atoms = model["atoms"]
    members = range(first, first + count)
    bonds = [
        bond for bond in model["bonds"] if bond["a"] in members or bond["b"] in members
    ]
    charges = {
        int(key): value["formal_charge"]
        for key, value in model.get("atom_annotations", {}).items()
        if "formal_charge" in value
    }
    lines = [
        "",
        "  test",
        "",
        f"{count:3d}{len(bonds):3d}  0  0  0  0            999 V2000",
    ]
    for atom_id in members:
        atom = atoms[str(atom_id)] if str(atom_id) in atoms else atoms[atom_id]
        match = re.fullmatch(r"([A-Z][a-z]?)(?:H\d*)?", atom["element"])
        assert match, atom["element"]
        lines.append(
            f"{atom['x']:10.4f}{-atom['y']:10.4f}{0.0:10.4f} {match[1]:<3} 0  0  0  0"
            "  0  0  0  0  0  0  0  0"
        )
    stereo = {"wedge": 1, "hash": 6}
    for bond in bonds:
        lines.append(
            f"{bond['a'] - first + 1:3d}{bond['b'] - first + 1:3d}{bond['order']:3d}"
            f"{stereo.get(bond['style'], 0):3d}"
        )
    for atom_id, charge in sorted(charges.items()):
        if atom_id in members:
            lines.append(f"M  CHG  1 {atom_id - first + 1:3d} {charge:3d}")
    lines.append("M  END")
    return "\n".join(lines) + "\n"


def _drawn_molecule(state: dict[str, object], first: int, count: int) -> Chem.Mol:
    molecule = Chem.MolFromMolBlock(_molblock(state, first, count))
    assert molecule is not None
    return molecule


def _cip_labels(molecule: Chem.Mol) -> list[str]:
    rdCIPLabeler.AssignCIPLabels(molecule)
    return sorted(
        atom.GetProp("_CIPCode")
        for atom in molecule.GetAtoms()
        if atom.HasProp("_CIPCode")
    )


# Version gating ---------------------------------------------------------------


@pytest.mark.parametrize("version", [1, 2])
def test_molecules_require_composition_version_3(version) -> None:
    composition = _composition({"smiles": "CCO"})
    composition.update(version=version, atoms=[], bonds=[])

    with pytest.raises(ValueError, match="molecules requires composition version 3"):
        compose_document_state(composition)


@pytest.mark.parametrize("version", [1, 2])
def test_versions_1_and_2_still_require_atoms_and_bonds(version) -> None:
    with pytest.raises(ValueError, match=r"missing=\['atoms', 'bonds'\]"):
        compose_document_state(
            {"format": "chemvas-document-composition", "version": version}
        )


def test_version_3_accepts_version_2_compositions_unchanged() -> None:
    composition = {
        "format": "chemvas-document-composition",
        "version": 2,
        "atoms": [
            {"id": 0, "element": "C", "x": 0.0, "y": 0.0},
            {"id": 1, "element": "O", "x": 18.0, "y": 0.0, "formal_charge": -1},
        ],
        "bonds": [{"a": 0, "b": 1, "order": 1}],
        "notes": [{"text": "x", "x": 0.0, "y": 40.0, "rotation": 15.0}],
    }
    expected = compose_document_state(composition, show_isolated_carbons=True)

    assert (
        compose_document_state(
            {**composition, "version": 3}, show_isolated_carbons=True
        )
        == expected
    )
    assert (
        compose_document(
            {**composition, "version": 3, "molecules": []}, show_isolated_carbons=True
        ).state
        == expected
    )


def test_version_3_requires_atoms_without_molecules() -> None:
    with pytest.raises(ValueError, match=r"missing=\['atoms', 'bonds'\]"):
        compose_document_state(_composition())


def test_unsupported_version_names_all_versions() -> None:
    composition = _composition({"smiles": "C"}, atoms=[], bonds=[])
    composition["version"] = 4

    with pytest.raises(ValueError, match="supported versions are 1, 2 and 3"):
        compose_document_state(composition)


# Ids, order and placement -----------------------------------------------------


def test_molecule_atoms_and_bonds_follow_explicit_ones_in_smiles_order() -> None:
    composition = _composition(
        {"smiles": "OCC"},
        {"smiles": "N#C"},
        atoms=[
            {"id": 0, "element": "Br", "x": -300.0, "y": 0.0},
            {"id": 1, "element": "Br", "x": -280.0, "y": 0.0},
        ],
        bonds=[{"a": 0, "b": 1, "order": 1}],
    )

    result = compose_document(composition)

    atoms = result.state["model"]["atoms"]
    assert [atoms[atom_id]["element"] for atom_id in range(7)] == [
        "Br",
        "Br",
        "OH",
        "C",
        "C",
        "N",
        "C",
    ]
    assert [(bond["a"], bond["b"]) for bond in result.state["model"]["bonds"]] == [
        (0, 1),
        (2, 3),
        (3, 4),
        (5, 6),
    ]
    assert [molecule.report()["first_atom_id"] for molecule in result.molecules] == [
        2,
        5,
    ]
    assert [molecule.report()["atom_count"] for molecule in result.molecules] == [3, 2]
    # Hydride labels keep the renderer's orientation; isolated carbons are shown.
    assert atoms[2]["explicit_label"] is False
    assert atoms[3]["explicit_label"] is False


def test_marks_follow_atom_order_across_explicit_and_depicted_structures() -> None:
    composition = _composition(
        {"smiles": "[NH4+]"},
        {"smiles": "[Cl-]"},
        atoms=[
            {"id": 0, "element": "O", "x": -300, "y": 0, "formal_charge": -1},
            {"id": 1, "element": "C", "x": -280, "y": 0},
        ],
        bonds=[{"a": 0, "b": 1, "order": 1}],
    )

    state = compose_document_state(composition)

    assert [mark["atom_id"] for mark in state["marks"]] == [0, 2, 3]


def test_explicit_bonds_cannot_reach_molecule_atoms() -> None:
    composition = _composition(
        {"smiles": "CC"},
        atoms=[{"id": 0, "element": "O", "x": 0.0, "y": 0.0}],
        bonds=[{"a": 0, "b": 1, "order": 1}],
    )

    with pytest.raises(ValueError, match="bond 0 endpoints"):
        compose_document_state(composition)


def test_given_positions_centre_each_molecule_bounds() -> None:
    result = compose_document(
        _composition(
            {"smiles": PENICILLIN_G, "x": -120.0, "y": 40.0},
            {"smiles": "CCO", "x": 150, "y": -60},
        )
    )

    atoms = result.state["model"]["atoms"]
    for molecule, (x, y) in zip(
        result.molecules, ((-120.0, 40.0), (150.0, -60.0)), strict=True
    ):
        report = molecule.report()
        members = [
            atoms[atom_id]
            for atom_id in range(
                report["first_atom_id"], report["first_atom_id"] + report["atom_count"]
            )
        ]
        bounds = report["bounds"]
        assert bounds == {
            "left": min(atom["x"] for atom in members),
            "top": min(atom["y"] for atom in members),
            "right": max(atom["x"] for atom in members),
            "bottom": max(atom["y"] for atom in members),
        }
        assert (bounds["left"] + bounds["right"]) / 2 == pytest.approx(x)
        assert (bounds["top"] + bounds["bottom"]) / 2 == pytest.approx(y)


def test_row_layout_runs_left_to_right_centred_with_two_bond_gaps() -> None:
    result = compose_document(
        _composition({"smiles": "CCCC"}, {"smiles": "c1ccccc1"}, {"smiles": "CC=C"}),
    )

    bounds = [molecule.report()["bounds"] for molecule in result.molecules]
    for left, right in itertools.pairwise(bounds):
        assert right["left"] - left["right"] == pytest.approx(40.0)
    assert bounds[0]["left"] + bounds[-1]["right"] == pytest.approx(0.0)
    for box in bounds:
        assert box["top"] + box["bottom"] == pytest.approx(0.0)


@pytest.mark.parametrize("bond_length", [12.0, 20.0, 40.0])
def test_labels_of_neighbouring_molecules_and_ions_stay_apart(bond_length) -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_document_scene

    state = compose_document(
        _composition(
            {"smiles": "O.O.[CH3-].[Li+]"},
            {"smiles": "O"},
            {"smiles": "[NH4+]"},
            {"smiles": "OCCN"},
            settings={"bond_length_px": bond_length},
        ),
        show_isolated_carbons=True,
    ).state
    with offscreen_document_scene(state, command="test") as context:
        labels = context.state.atom_graphics_state.atom_items
        boxes = {
            atom_id: item.export_scene_bounding_rect()
            for atom_id, item in labels.items()
        }

    parts = [[0], [1], [2], [3], [4], [5], [6, 9]]
    for left, right in itertools.pairwise(parts):
        edge = max(boxes[atom_id].right() for atom_id in left)
        assert min(boxes[atom_id].left() for atom_id in right) - edge >= bond_length


@pytest.mark.parametrize("smiles", ["[Ac+3]", "Cl[Ac](Cl)Cl", "C[Ts]"])
def test_elements_spelled_like_group_abbreviations_are_rejected(smiles) -> None:
    with pytest.raises(ValueError, match="group abbreviation"):
        parse_smiles(smiles, name="molecule 0")


def test_an_actinium_isotope_is_unambiguous() -> None:
    state = compose_document(_composition({"smiles": "[225Ac+3]"})).state

    assert [atom["element"] for atom in state["model"]["atoms"].values()] == ["²²⁵Ac"]


MACROCYCLIC_ALKENE = (
    "CO[C@H]1C[C@@H](CC[C@H]1O)C[C@@H](C)[C@@H]1CC(=O)[C@H](C)/C=C(C)/[C@@H](O)"
    "[C@@H](OC)C(=O)[C@H](C)C[C@H](C)/C=C/C=C/C=C(C)/[C@H](C[C@@H]2CC[C@@H](C)"
    "[C@@](O)(O2)C(=O)C(=O)N2CCCC[C@H]2C(=O)O1)OC"
)


@pytest.mark.parametrize(
    "smiles", [MACROCYCLIC_ALKENE, PENICILLIN_G, r"F/C=C1\C2(C)CCCCCCCC1CCCCCCC2"]
)
def test_painted_positions_show_the_same_molecule(smiles) -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_document_scene

    result = compose_document(_composition({"smiles": smiles}))
    with offscreen_document_scene(result.state, command="test") as context:
        shown = dict(context.state.display_atom_positions)

    verify_composed_molecules(result.state, result.molecules, shown_positions=shown)


def test_conjugated_ring_shows_the_written_geometry() -> None:
    smiles = r"F\C=C/C1=C\C(\C=C/F)=C/CCCC1"
    result = compose_document(_composition({"smiles": smiles}))
    atoms = result.state["model"]["atoms"]

    def side(atom: int) -> float:
        a, b, c = atoms[3], atoms[4], atoms[atom]
        return (b["x"] - a["x"]) * (c["y"] - a["y"]) - (b["y"] - a["y"]) * (
            c["x"] - a["x"]
        )

    # C2 and C5 are cis on the ring bond C3=C4, and ring atom C13 is trans.
    assert side(2) * side(5) > 0 > side(13) * side(5)


def test_geometry_drawn_with_both_substituents_on_one_side_is_refused() -> None:
    smiles = "C/C(F)=C/C"
    parsed = parse_smiles(smiles, name="molecule 0")
    # Atoms: CH3, C, F, C, CH3. Both substituents of atom 1 point up.
    points = [(-15.0, -10.0), (0.0, 0.0), (-5.0, -18.0), (20.0, 0.0), (30.0, 17.0)]
    atoms = [
        DrawnAtom("F" if index == 2 else "C", x, y, explicit_label=index == 2)
        for index, (x, y) in enumerate(points)
    ]
    bonds = [
        DrawnBond(0, 1, 1, "single"),
        DrawnBond(1, 2, 1, "single"),
        DrawnBond(1, 3, 2, "double"),
        DrawnBond(3, 4, 1, "single"),
    ]
    with pytest.raises(ValueError, match="1-3 is drawn without clear geometry"):
        verify_depiction(parsed, atoms, bonds)


def test_the_gate_reads_painted_positions() -> None:
    result = compose_document(_composition({"smiles": "C/C=C/C"}))
    atoms = result.state["model"]["atoms"]
    a, b, end = atoms[1], atoms[2], atoms[3]
    # Reflect one end across the double-bond axis: E becomes Z.
    dx, dy = b["x"] - a["x"], b["y"] - a["y"]
    px, py = end["x"] - a["x"], end["y"] - a["y"]
    t = 2 * (px * dx + py * dy) / (dx * dx + dy * dy)
    shown = {3: (a["x"] + t * dx - px, a["y"] + t * dy - py)}

    with pytest.raises(ValueError, match="molecule 0 failed verification"):
        verify_composed_molecules(result.state, result.molecules, shown_positions=shown)


def test_repeated_smiles_share_parsing_and_layout_search(monkeypatch) -> None:
    parsed = []

    def counted_parse(smiles, *, name):
        parsed.append(smiles)
        return parse_smiles(smiles, name=name)

    monkeypatch.setattr(service, "parse_smiles", counted_parse)
    scored = []

    def scorer(state) -> int:
        scored.append(state)
        return 0

    result = compose_document(
        _composition(*[{"smiles": "CCO"}] * 5), depiction_scorer=scorer
    )

    assert len(scored) == 2
    assert parsed == ["CCO"]
    assert [item.first_atom_id for item in result.molecules] == [0, 3, 6, 9, 12]
    first, second = result.molecules[:2]
    first.parsed.molecule.GetAtomWithIdx(0).SetFormalCharge(1)
    assert second.parsed.molecule.GetAtomWithIdx(0).GetFormalCharge() == 0


@pytest.mark.parametrize("smiles", ["CC=[C@]=CC", "CC=[C@@]=CC", "[2H]C(C)=[C@]=CCl"])
def test_allene_stereo_is_rejected_instead_of_dropped(smiles) -> None:
    with pytest.raises(ValueError, match="uses allene stereo"):
        parse_smiles(smiles, name="molecule 0")


@pytest.mark.parametrize("smiles", ["F/C=C=C=C/F", "F/C=C=C=C\\F", "C/C(F)=C=C=C/C"])
def test_cumulene_stereo_is_rejected_instead_of_dropped(smiles) -> None:
    with pytest.raises(ValueError, match="uses cumulene stereo"):
        parse_smiles(smiles, name="molecule 0")


@pytest.mark.parametrize(
    "smiles",
    [
        "C/C=C/C=C=C",
        "CC=C=C=CC",
        "N[C@@]([H])(C)C(=O)O",
        "[C@H](F)(Cl)[H]",
        "OC(=O)/C=C/C(=O)O.NCC",
        "C/C=N/O.Cl",
        "[2H]/C=C/F",
        "[3H]/C=C\\C",
        "C/C=C/[C@H](O)/C=C\\C",
        "C[C@H]1CC[C@@H](C)CC1",
    ],
)
def test_ordinary_stereo_and_written_hydrogens_are_accepted(smiles) -> None:
    molecule = compose_document(_composition({"smiles": smiles})).molecules[0]

    assert molecule.parsed.canonical == Chem.CanonSmiles(smiles)


@pytest.mark.parametrize(
    "smiles", [r"C/C=C1\CC[C@H](C)CC1", "C/C=C1/C[C@H](C)C1", "C/C=C1/C[C@@]([H])(C)C1"]
)
def test_axial_stereo_is_rejected_instead_of_dropped(smiles) -> None:
    with pytest.raises(ValueError, match="uses axial stereo"):
        parse_smiles(smiles, name="molecule 0")


@pytest.mark.parametrize("smiles", ["[13CH4]", "[13CH3+]", "[14CH3-]"])
def test_isolated_isotopic_carbon_hydrogens_are_not_hidden(smiles) -> None:
    with pytest.raises(ValueError, match="cannot show its"):
        compose_document(_composition({"smiles": smiles}))


def test_decimal_bond_length_reaches_the_layout_scorer(tmp_path, capsys) -> None:
    request = tmp_path / "request.json"
    request.write_text(
        json.dumps(_composition({"smiles": "CCO"}, settings={"bond_length_px": 20.0}))
    )

    assert (
        document_composition.run(
            ["compose-document", str(request), "--output", str(tmp_path / "a.cdxml")]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["written"] is True


def test_bond_length_override_scales_the_depiction() -> None:
    result = compose_document(
        _composition({"smiles": "c1ccccc1CC"}, settings={"bond_length_px": 30.0})
    )

    atoms = result.state["model"]["atoms"]
    lengths = [
        math.dist(
            (atoms[bond["a"]]["x"], atoms[bond["a"]]["y"]),
            (atoms[bond["b"]]["x"], atoms[bond["b"]]["y"]),
        )
        for bond in result.state["model"]["bonds"]
    ]
    assert lengths == pytest.approx([30.0] * len(lengths), abs=0.2)


@pytest.mark.parametrize(
    ("molecules", "message"),
    [
        (
            [{"smiles": "C", "x": 0, "y": 0}, {"smiles": "O"}],
            "either all give x and y or all omit them",
        ),
        ([{"smiles": "C", "x": 0}], "molecule 0 must give both x and y"),
        ([{"smiles": "C", "y": 0}], "molecule 0 must give both x and y"),
        ([{"smiles": "C", "name": "methane"}], r"unknown=\['name'\]"),
        ([{"x": 0, "y": 0}], r"missing=\['smiles'\]"),
        ([{"smiles": "C", "x": "1", "y": 0}], "molecule 0 x must be a finite"),
        (["C"], "molecule 0 must be a JSON object"),
    ],
)
def test_molecule_entry_contract(molecules, message) -> None:
    with pytest.raises(ValueError, match=message):
        compose_document_state(_composition(*molecules))


def test_molecule_count_and_size_are_bounded_before_rdkit(monkeypatch) -> None:
    def fail(*args, **kwargs):
        raise AssertionError("RDKit was called")

    monkeypatch.setattr(service, "parse_smiles", fail)
    entries = [{"smiles": "C"}] * (service.MAX_MOLECULES + 1)
    with pytest.raises(ValueError, match="molecules may contain at most 64"):
        compose_document_state(_composition(*entries))

    with pytest.raises(ValueError, match="exceeds 1000 characters"):
        parse_smiles("C" * 1001, name="molecule 0")


def test_total_atoms_respect_the_composition_limit(monkeypatch) -> None:
    monkeypatch.setattr(service, "MAX_ATOMS", 4)
    composition = _composition(
        {"smiles": "CCC"},
        atoms=[{"id": 0, "element": "O", "x": 0.0, "y": 0.0}],
        bonds=[],
    )
    assert compose_document_state(composition)["model"]["atoms"].keys() == {0, 1, 2, 3}

    composition["molecules"] = [{"smiles": "CCCC"}]
    with pytest.raises(ValueError, match="atoms and molecules may contain at most 4"):
        compose_document_state(composition)


# Depiction -------------------------------------------------------------------


def test_labels_hydrogens_charges_and_isotopes_are_drawn() -> None:
    result = compose_document(
        _composition(
            {"smiles": "[NH3+]CC(=O)[O-]"},
            {"smiles": "C"},
            {"smiles": "[13CH3]O"},
            {"smiles": "CC[CH2]"},
        )
    )

    model = result.state["model"]
    elements = [
        model["atoms"][atom_id]["element"] for atom_id in range(len(model["atoms"]))
    ]
    assert elements == ["NH3", "C", "C", "O", "O", "CH4", "¹³C", "OH", "C", "C", "CH2"]
    assert model["atoms"][5]["explicit_label"] is False
    assert model["atoms"][6]["explicit_label"] is True
    assert {int(key): value for key, value in model["atom_annotations"].items()} == {
        0: {"formal_charge": 1},
        4: {"formal_charge": -1},
        10: {"radical_electrons": 1},
    }
    orders = sorted(bond["order"] for bond in model["bonds"])
    assert orders == [1, 1, 1, 1, 1, 1, 2]


@pytest.mark.parametrize(
    ("smiles", "labels"),
    [
        ("NC(=[NH2+])N", ["NH2", "C", "H2N", "NH2"]),
        ("[OH-].[Na+]", ["HO", "Na"]),
        ("CC=[OH+]", ["C", "C", "HO"]),
        ("[H][H]", ["H", "H"]),
        ("[H+]", ["H"]),
    ],
)
def test_reserved_group_labels_use_the_hydrogens_first_spelling(smiles, labels) -> None:
    result = compose_document(_composition({"smiles": smiles}))

    atoms = result.state["model"]["atoms"]
    assert [atoms[atom_id]["element"] for atom_id in range(len(labels))] == labels


def test_charged_reserved_label_between_two_bonds_is_rejected() -> None:
    with pytest.raises(ValueError, match="cannot be labelled without hiding a bond"):
        compose_document_state(_composition({"smiles": "C1CC[NH2+]CC1"}))


def test_kekule_bonds_and_wedges_start_at_the_stereocentre() -> None:
    result = compose_document(_composition({"smiles": "N[C@@H](C)c1ccccc1"}))

    bonds = result.state["model"]["bonds"]
    assert {bond["order"] for bond in bonds} == {1, 2}
    assert sum(bond["order"] == 2 for bond in bonds) == 3
    stereo = [bond for bond in bonds if bond["style"] in {"wedge", "hash"}]
    assert len(stereo) == 1
    assert stereo[0]["a"] == 1


def test_unspecified_stereo_is_listed_with_document_ids() -> None:
    result = compose_document(
        _composition(
            {"smiles": "CC=CC(N)O"},
            {"smiles": "C/C=C/[C@H](N)O"},
            atoms=[{"id": 0, "element": "Br", "x": -200.0, "y": 0.0}],
            bonds=[],
        )
    )

    first, second = (molecule.report() for molecule in result.molecules)
    assert first["unspecified_stereo"] == {"atoms": [4], "double_bonds": [[2, 3]]}
    assert second["unspecified_stereo"] == {"atoms": [], "double_bonds": []}
    styles = {bond["style"] for bond in result.state["model"]["bonds"]}
    assert styles <= {"single", "double", "wedge", "hash"}
    assert not any(
        bond["style"] in {"wedge", "hash"}
        for bond in result.state["model"]["bonds"]
        if bond["a"] < 7
    )


@pytest.mark.parametrize(("name", "smiles"), sorted(CORPUS.items()))
def test_corpus_round_trips_through_the_drawing(name, smiles) -> None:
    result = compose_document(_composition({"smiles": smiles}))

    (molecule,) = result.molecules
    assert molecule.atom_count == Chem.MolFromSmiles(smiles).GetNumAtoms()
    verify_composed_molecules(result.state, result.molecules)
    if name in {"radical", "13C label", "deuterated methanol", "methane"}:
        return
    drawn = _drawn_molecule(result.state, 0, molecule.atom_count)
    assert Chem.MolToSmiles(drawn) == Chem.MolToSmiles(Chem.MolFromSmiles(smiles))


@pytest.mark.parametrize(
    ("smiles", "labels"),
    [
        (SITAGLIPTIN, ["R"]),
        ("[NH3+][C@@H](C)C(=O)[O-]", ["S"]),
        (PENICILLIN_G, ["R", "R", "S"]),
        (CHOLESTEROL, ["R", "R", "R", "R", "S", "S", "S", "S"]),
    ],
)
def test_drawn_stereocentres_have_the_known_cip_labels(smiles, labels) -> None:
    result = compose_document(_composition({"smiles": smiles}))

    drawn = _drawn_molecule(result.state, 0, result.molecules[0].atom_count)
    assert _cip_labels(drawn) == labels


@pytest.mark.parametrize(
    ("smiles", "expected"),
    [("C/C=C/C", "C/C=C/C"), ("C/C=C\\C", "C/C=C\\C"), ("CC=CC", "CC=CC")],
)
def test_drawn_alkene_geometry_reads_back_as_written(smiles, expected) -> None:
    result = compose_document(_composition({"smiles": smiles}))

    drawn = _drawn_molecule(result.state, 0, 4)
    if expected == "CC=CC":
        # Unspecified, so the plain drawing shows one isomer and is reported.
        assert result.molecules[0].report()["unspecified_stereo"]["double_bonds"] == [
            [1, 2]
        ]
        assert Chem.MolToSmiles(drawn, isomericSmiles=False) == expected
    else:
        assert Chem.MolToSmiles(drawn) == expected


def test_candidates_are_deterministic_and_verified() -> None:
    parsed = parse_smiles(SITAGLIPTIN, name="molecule 0")

    first = depiction_candidates(parsed, bond_length=20.0, name="molecule 0")
    second = depiction_candidates(parsed, bond_length=20.0, name="molecule 0")

    assert first == second
    assert first[0].name == "coordgen"
    assert len({candidate.atoms for candidate in first}) == len(first)


def test_layout_scorer_keeps_the_sitagliptin_amine_off_the_fluorine(
    qt_application,
) -> None:
    result = compose_document(
        _composition({"smiles": SITAGLIPTIN}),
        show_isolated_carbons=True,
        depiction_scorer=document_composition._layout_warning_count,
    )

    atoms = result.state["model"]["atoms"]
    nitrogen = atoms[11]
    assert nitrogen["element"] == "NH2"
    assert nitrogen["explicit_label"] is False
    nearest = min(
        math.dist((nitrogen["x"], nitrogen["y"]), (atom["x"], atom["y"]))
        for atom in atoms.values()
        if atom["element"] == "F"
    )
    # CoordGen puts the ortho fluorine one bond length from the amine.
    assert nearest >= 1.5 * 20.0


METHYLENEDIPHOSPHONIC_ACID = "OP(O)(=O)CP(O)(O)=O"


def test_quarter_turn_separates_labels_that_face_each_other(qt_application) -> None:
    # Upright, the inner OH groups point at each other in every mirror image.
    parsed = parse_smiles(METHYLENEDIPHOSPHONIC_ACID, name="molecule 0")
    result = compose_document(
        _composition({"smiles": METHYLENEDIPHOSPHONIC_ACID}),
        show_isolated_carbons=True,
        depiction_scorer=document_composition._layout_warning_count,
    )

    assert document_composition._layout_warning_count(result.state) == 0
    assert result.molecules[0].depiction in {
        candidate.name
        for candidate in depiction_candidates(
            parsed, bond_length=20.0, name="molecule 0", quarter_turns=True
        )
    }


def test_quarter_turns_are_used_only_for_fewer_warnings() -> None:
    parsed = parse_smiles("C[C@H](O)Cl", name="molecule 0")
    plain = depiction_candidates(parsed, bond_length=20.0, name="molecule 0")
    turned = depiction_candidates(
        parsed, bond_length=20.0, name="molecule 0", quarter_turns=True
    )
    for candidate in turned:
        verify_depiction(parsed, candidate.atoms, candidate.bonds)
    assert not {item.atoms for item in plain} & {item.atoms for item in turned}

    def chosen(warnings: list[int]) -> tuple[str, int]:
        calls = iter(warnings)
        seen = []

        def scorer(state) -> int:
            seen.append(state)
            return next(calls, 1)

        result = compose_document(
            _composition({"smiles": "C[C@H](O)Cl"}), depiction_scorer=scorer
        )
        return result.molecules[0].depiction, len(seen)

    # Clean at once: nothing else is scored.
    assert chosen([0, 0]) == (plain[0].name, 2)
    # Clean apart from near misses: the turned drawings are not tried.
    assert chosen([0] + [1] * 50) == (plain[0].name, 1 + len(plain))
    # Every drawing has as many warnings: the first one stays.
    assert chosen([]) == (plain[0].name, 2 * (len(plain) + len(turned)))
    # Only a turned drawing is clean.
    assert chosen([1] * (2 * len(plain)) + [0, 0])[0] == turned[0].name


# Correctness gate -------------------------------------------------------------


def _mutated(state: dict[str, object], mutate) -> dict[str, object]:
    copy = json.loads(json.dumps(state))
    model = copy["model"]
    model["atoms"] = {int(key): value for key, value in model["atoms"].items()}
    mutate(model)
    return copy


def _flip_wedge(model) -> None:
    bond = next(bond for bond in model["bonds"] if bond["style"] in {"wedge", "hash"})
    bond["style"] = "hash" if bond["style"] == "wedge" else "wedge"


def _mirror(model) -> None:
    for atom in model["atoms"].values():
        atom["y"] = -atom["y"]


def _drop_hydrogen(model) -> None:
    atom = next(atom for atom in model["atoms"].values() if atom["element"] == "NH2")
    atom["element"] = "NH"


def _single_for_double(model) -> None:
    bond = next(bond for bond in model["bonds"] if bond["order"] == 2)
    bond["order"] = 1
    bond["style"] = "single"


@pytest.mark.parametrize(
    "mutate", [_flip_wedge, _mirror, _drop_hydrogen, _single_for_double]
)
def test_gate_rejects_mutated_drawings(mutate) -> None:
    result = compose_document(_composition({"smiles": SITAGLIPTIN}))
    verify_composed_molecules(result.state, result.molecules)

    with pytest.raises(ValueError, match="molecule 0 failed verification"):
        verify_composed_molecules(_mutated(result.state, mutate), result.molecules)


def test_gate_rejects_a_reversed_wedge_and_a_moved_charge() -> None:
    parsed = parse_smiles("[NH3+][C@@H](C)C(=O)[O-]", name="molecule 0")
    candidate = depiction_candidates(parsed, bond_length=20.0, name="molecule 0")[0]
    verify_depiction(parsed, candidate.atoms, candidate.bonds)

    reversed_wedge = [
        DrawnBond(bond.b, bond.a, bond.order, bond.style)
        if bond.style in {"wedge", "hash"}
        else bond
        for bond in candidate.bonds
    ]
    with pytest.raises(ValueError, match="does not match"):
        verify_depiction(parsed, candidate.atoms, reversed_wedge)

    moved = [
        replace(atom, formal_charge=0) if atom.formal_charge < 0 else atom
        for atom in candidate.atoms
    ]
    with pytest.raises(ValueError, match="does not match"):
        verify_depiction(parsed, moved, candidate.bonds)


@pytest.mark.parametrize(
    "corrupt",
    [
        pytest.param(
            lambda record: (
                {**record, "style": "hash"}
                if record.get("style") == "wedge"
                else (
                    {**record, "style": "wedge"}
                    if record.get("style") == "hash"
                    else record
                )
            ),
            id="flipped-wedge",
        ),
    ],
)
def test_cli_gate_failure_exits_2_and_writes_nothing(
    tmp_path, monkeypatch, capsys, corrupt, qt_application
) -> None:
    original = service._drawn_bond_record
    monkeypatch.setattr(
        service,
        "_drawn_bond_record",
        lambda bond, first: corrupt(original(bond, first)),
    )

    with pytest.raises(SystemExit) as raised:
        _run_in_process(tmp_path, _composition({"smiles": SITAGLIPTIN}))

    assert raised.value.code == 2
    assert "failed verification" in capsys.readouterr().err
    assert not (tmp_path / "out.cdxml").exists()


def test_cli_gate_rejects_a_mirrored_drawing_and_writes_nothing(
    tmp_path, monkeypatch, capsys, qt_application
) -> None:
    original = service._drawn_atom_record

    def mirrored_record(atom_id, atom, **kwargs):
        record = original(atom_id, atom, **kwargs)
        record["y"] = -record["y"]
        return record

    monkeypatch.setattr(service, "_drawn_atom_record", mirrored_record)

    with pytest.raises(SystemExit) as raised:
        _run_in_process(tmp_path, _composition({"smiles": SITAGLIPTIN}))

    assert raised.value.code == 2
    assert "failed verification" in capsys.readouterr().err
    assert not (tmp_path / "out.cdxml").exists()


# Rejections ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("smiles", "message"),
    [
        ("", "must be a non-empty string"),
        (12, "must be a non-empty string"),
        ("C1CC", "could not be parsed"),
        ("CCO |$R$|", "must not contain whitespace"),
        ("[CH3:1]C", "atom-map number"),
        ("*C", "dummy or query atom"),
        ("[*]CC", "dummy or query atom"),
        ("C->[Fe]", "DATIVE bond"),
        ("C$C", "QUADRUPLE bond"),
        ("F[Pt@SP1](Cl)(Br)I", "non-tetrahedral stereo"),
        ("C(C)(C)(C)(C)C", "is not a valid structure"),
        ("[15NH2]C", "cannot show its 2 hydrogen"),
    ],
)
def test_unsupported_smiles_are_rejected(smiles, message) -> None:
    with pytest.raises(ValueError, match=message):
        compose_document_state(_composition({"smiles": smiles}))


@pytest.mark.parametrize(
    "molecules",
    [
        [{"smiles": "C1CC"}],
        [{"smiles": "[CH3:1]C"}],
        [{"smiles": "C->[Fe]"}],
        [{"smiles": "[15NH2]C"}],
        [{"smiles": "C", "x": 0, "y": 0}, {"smiles": "O"}],
    ],
)
def test_cli_rejections_write_nothing_and_keep_stderr_clean(
    tmp_path, molecules
) -> None:
    request = tmp_path / "bad.json"
    request.write_text(json.dumps(_composition(*molecules)), encoding="utf-8")
    output = tmp_path / "bad.cdxml"

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from chemvas.bootstrap.application import main; main()",
            "compose-document",
            str(request),
            "--output",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
        env={**os.environ, "PYTHONPATH": str(APP_ROOT)},
    )

    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("chemvas: error: ")
    assert result.stderr.count("\n") == 1, result.stderr
    assert not output.exists()


def test_version_2_molecules_are_rejected_by_the_cli(tmp_path) -> None:
    composition = _composition({"smiles": "CCO"})
    composition.update(version=2, atoms=[], bonds=[])

    with pytest.raises(SystemExit) as raised:
        _run_in_process(tmp_path, composition)

    assert raised.value.code == 2
    assert not (tmp_path / "out.cdxml").exists()


# CLI report, determinism and lazy RDKit --------------------------------------


def test_cli_report_and_output_are_deterministic(tmp_path) -> None:
    composition = _composition(
        {"smiles": SITAGLIPTIN}, {"smiles": "CC=CC(N)O"}, {"smiles": "[Na+].[Cl-]"}
    )

    first, report = _compose_cli(tmp_path, composition, "first")
    second, again = _compose_cli(tmp_path, composition, "second")

    assert first.read_bytes() == second.read_bytes()
    assert report["molecules"] == again["molecules"]
    assert report["atom_count"] == 28 + 6 + 2
    sitagliptin, alkene, salt = report["molecules"]
    assert sitagliptin["smiles"] == SITAGLIPTIN
    assert sitagliptin["first_atom_id"] == 0
    assert sitagliptin["unspecified_stereo"] == {"atoms": [], "double_bonds": []}
    assert alkene["index"] == 1
    assert alkene["first_atom_id"] == 28
    assert alkene["unspecified_stereo"] == {"atoms": [31], "double_bonds": [[29, 30]]}
    assert salt["atom_count"] == 2
    assert set(sitagliptin["bounds"]) == {"left", "top", "right", "bottom"}
    document = read_document(first)
    assert document.state["model"]["atoms"]["11"]["element"] == "NH2"


def test_cli_report_omits_molecules_for_older_compositions(tmp_path) -> None:
    composition = {
        "format": "chemvas-document-composition",
        "version": 2,
        "atoms": [{"id": 0, "element": "O", "x": 0.0, "y": 0.0}],
        "bonds": [],
    }

    _, report = _compose_cli(tmp_path, composition)

    assert "molecules" not in report


def test_rdkit_loads_only_for_compositions_with_molecules(tmp_path) -> None:
    plain = tmp_path / "plain.json"
    plain.write_text(
        json.dumps(
            {
                "format": "chemvas-document-composition",
                "version": 3,
                "atoms": [{"id": 0, "element": "O", "x": 0.0, "y": 0.0}],
                "bonds": [],
            }
        ),
        encoding="utf-8",
    )
    script = (
        "import sys\n"
        "import chemvas.bootstrap.application, chemvas.bootstrap.main_window\n"
        "assert 'rdkit' not in sys.modules, 'startup imported RDKit'\n"
        "from chemvas.bootstrap import document_composition\n"
        "document_composition.run(['compose-document', sys.argv[1], "
        "'--output', sys.argv[2]])\n"
        "assert 'rdkit' not in sys.modules, 'plain composition imported RDKit'\n"
    )

    result = subprocess.run(
        [sys.executable, "-c", script, str(plain), str(tmp_path / "plain.cdxml")],
        check=False,
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
        env={**os.environ, "PYTHONPATH": str(APP_ROOT), "QT_QPA_PLATFORM": "offscreen"},
    )

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "plain.cdxml").exists()


def test_documented_version_3_example_composes(tmp_path) -> None:
    guide = (APP_ROOT.parent / "docs" / "AGENT_CLI.md").read_text(encoding="utf-8")
    examples = [
        json.loads(block)
        for block in re.findall(r"```json\n(.*?)\n```", guide, re.DOTALL)
    ]
    example = next(item for item in examples if item.get("version") == 3)

    output, report = _compose_cli(tmp_path, example)

    assert [entry["smiles"] for entry in report["molecules"]] == [
        "N[C@@H](Cc1ccccc1)C(=O)O",
        "C/C=C/C(=O)O",
    ]
    atoms = read_document(output).state["model"]["atoms"]
    assert atoms["0"]["element"] == "NH2"
    assert atoms["0"]["explicit_label"] is False


@pytest.mark.parametrize("a,b", [(1, 2), (2, 1)])
def test_verification_rejects_bonds_crossing_molecule_boundaries(a, b):
    result = compose_document(
        _composition({"smiles": "CC"}, {"smiles": "CO"}, {"smiles": "C"})
    )
    result.state["model"]["bonds"].append(
        {"a": a, "b": b, "order": 1, "style": "single", "color": "#000000"}
    )
    with pytest.raises(ValueError, match="molecule 0 failed verification.*outside"):
        verify_composed_molecules(result.state, result.molecules)
