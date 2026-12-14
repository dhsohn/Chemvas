"""The compose-document CLI shows an isolated carbon unless told otherwise."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from chemvas.bootstrap import document_composition as compose_cli
from chemvas.bootstrap import document_patch as inspect_cli
from chemvas.bootstrap import document_render as render_cli
from chemvas.features.document_composition import compose_document_state

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("qt_application")


def _composition(
    atoms: list[dict[str, Any]], bonds: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    return {
        "format": "chemvas-document-composition",
        "version": 1,
        "atoms": atoms,
        "bonds": bonds or [],
    }


def _compose(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    composition: dict[str, Any],
    *,
    name: str = "doc",
) -> Path:
    request = tmp_path / f"{name}.json"
    request.write_text(json.dumps(composition), encoding="utf-8")
    output = tmp_path / f"{name}.cdxml"
    assert (
        compose_cli.run(["compose-document", str(request), "--output", str(output)])
        == 0
    )
    capsys.readouterr()
    return output


def _inspect(path: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    assert inspect_cli.run(["inspect-document", str(path)]) == 0
    return json.loads(capsys.readouterr().out)


def _labels(report: dict[str, Any]) -> list[tuple[int, str, bool]]:
    return [
        (atom["id"], atom["element"], atom["explicit_label"])
        for atom in report["atoms"]
    ]


_ISOLATED = {"id": 0, "element": "C", "x": 230, "y": 180}


def test_isolated_carbon_renders_after_cli_composition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _compose(tmp_path, capsys, _composition([_ISOLATED]))
    svg = tmp_path / "isolated.svg"

    assert render_cli.run(["render-document", str(document), "--output", str(svg)]) == 0
    report = json.loads(capsys.readouterr().out)

    assert report["written"] is True
    assert report["graphics_records"] >= 1
    assert svg.stat().st_size > 0


def test_isolated_carbon_is_listed_as_a_visible_carbon_without_hydrogens(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _compose(tmp_path, capsys, _composition([_ISOLATED]))
    report = _inspect(document, capsys)

    assert _labels(report) == [(0, "C", True)]
    assert report["atom_count"] == 1
    assert report["bond_count"] == 0
    assert [component["atom_ids"] for component in report["components"]] == [[0]]


@pytest.mark.parametrize(
    "extra",
    [{"formal_charge": -1}, {"formal_charge": 1}, {"radical_electrons": 1}],
)
def test_charged_or_radical_isolated_carbon_shows_its_symbol(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: dict[str, object]
) -> None:
    document = _compose(tmp_path, capsys, _composition([{**_ISOLATED, **extra}]))
    report = _inspect(document, capsys)
    svg = tmp_path / "charged.svg"

    assert _labels(report) == [(0, "C", True)]
    assert render_cli.run(["render-document", str(document), "--output", str(svg)]) == 0
    assert json.loads(capsys.readouterr().out)["written"] is True


def test_explicit_false_is_an_intentional_hidden_carbon(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hidden = {**_ISOLATED, "explicit_label": False}
    document = _compose(tmp_path, capsys, _composition([hidden]))

    assert _labels(_inspect(document, capsys)) == [(0, "C", False)]


def test_explicit_true_is_kept(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shown = {**_ISOLATED, "explicit_label": True}
    document = _compose(tmp_path, capsys, _composition([shown]))

    assert _labels(_inspect(document, capsys)) == [(0, "C", True)]


def test_mixed_bonded_and_isolated_atoms_follow_their_own_defaults(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    atoms = [
        {"id": 0, "element": "C", "x": 0, "y": 0},
        {"id": 1, "element": "C", "x": 20, "y": 0},
        {"id": 2, "element": "C", "x": 100, "y": 0},
        {"id": 3, "element": "C", "x": 140, "y": 0, "explicit_label": False},
        {"id": 4, "element": "N", "x": 180, "y": 0},
        {"id": 5, "element": "C", "x": 220, "y": 0, "formal_charge": -1},
        {"id": 6, "element": "O", "x": 20, "y": 30},
    ]
    bonds = [{"a": 0, "b": 1, "order": 1}, {"a": 1, "b": 6, "order": 2}]
    document = _compose(tmp_path, capsys, _composition(atoms, bonds))
    report = _inspect(document, capsys)

    assert _labels(report) == [
        (0, "C", False),  # bonded carbons keep their implicit default
        (1, "C", False),
        (2, "C", True),  # isolated carbon is shown
        (3, "C", False),  # explicit false is respected
        (4, "N", False),
        (5, "C", True),
        (6, "O", False),
    ]
    assert report["atom_count"] == 7
    assert sorted(sorted(item["atom_ids"]) for item in report["components"]) == [
        [0, 1, 6],
        [2],
        [3],
        [4],
        [5],
    ]

    svg = tmp_path / "mixed.svg"
    assert render_cli.run(["render-document", str(document), "--output", str(svg)]) == 0
    assert json.loads(capsys.readouterr().out)["written"] is True


def test_bonded_carbons_keep_their_implicit_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    atoms = [
        {"id": 0, "element": "C", "x": 0, "y": 0},
        {"id": 1, "element": "C", "x": 20, "y": 0},
    ]
    bonded = _compose(
        tmp_path,
        capsys,
        _composition(atoms, [{"a": 0, "b": 1, "order": 1}]),
        name="bonded",
    )

    assert _labels(_inspect(bonded, capsys)) == [(0, "C", False), (1, "C", False)]


def test_composition_service_default_leaves_isolated_carbon_unchanged() -> None:
    composition = _composition([_ISOLATED])

    state = compose_document_state(composition)

    assert state["model"]["atoms"][0]["explicit_label"] is False


def test_composition_service_flag_only_touches_unspecified_isolated_carbon() -> None:
    composition = _composition(
        [
            _ISOLATED,
            {"id": 1, "element": "C", "x": 40, "y": 0, "explicit_label": False},
            {"id": 2, "element": "C", "x": 80, "y": 0},
            {"id": 3, "element": "C", "x": 100, "y": 0},
            {"id": 4, "element": "S", "x": 140, "y": 0},
        ],
        [{"a": 2, "b": 3, "order": 1}],
    )

    atoms = compose_document_state(composition, show_isolated_carbons=True)["model"][
        "atoms"
    ]

    assert [atoms[index]["explicit_label"] for index in range(5)] == [
        True,
        False,
        False,
        False,
        False,
    ]
    assert [atoms[index]["element"] for index in range(5)] == [
        "C",
        "C",
        "C",
        "C",
        "S",
    ]
    assert composition["atoms"][0] == _ISOLATED
