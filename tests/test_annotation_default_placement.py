from __future__ import annotations

import copy
import json
import math
import os
import subprocess
import sys

from tests.document_file_helpers import write_payload_text

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication

from chemvas.bootstrap.document_cli_shared import (
    offscreen_canvas,
    offscreen_document_scene,
)
from chemvas.bootstrap.document_composition import _clear_group_labels
from chemvas.domain.document import MoleculeModel
from chemvas.features.document_composition import compose_document_state
from chemvas.features.insertion import (
    annotation_mark_direction,
)
from chemvas.ui.export.layout_qa_service import check_canvas_layout, check_scene_layout
from tests.subprocess_support import source_subprocess_env


@pytest.fixture(scope="module", autouse=True)
def application():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def nitro_composition():
    return {
        "format": "chemvas-document-composition",
        "version": 1,
        "atoms": [
            {"id": 0, "element": "C", "x": -40.0, "y": 0.0},
            {
                "id": 1,
                "element": "N",
                "x": -20.0,
                "y": 0.0,
                "explicit_label": True,
                "formal_charge": 1,
            },
            {"id": 2, "element": "O", "x": -10.0, "y": -17.32, "explicit_label": True},
            {
                "id": 3,
                "element": "O",
                "x": -10.0,
                "y": 17.32,
                "explicit_label": True,
                "formal_charge": -1,
            },
        ],
        "bonds": [
            {"a": 0, "b": 1, "order": 1},
            {"a": 1, "b": 2, "order": 2},
            {"a": 1, "b": 3, "order": 1},
        ],
    }


def ammonium_composition():
    return {
        "format": "chemvas-document-composition",
        "version": 1,
        "atoms": [{"id": 0, "element": "N", "x": 0.0, "y": 0.0, "formal_charge": 1}]
        + [
            {"id": index, "element": "C", "x": x, "y": y}
            for index, (x, y) in enumerate(
                [
                    (14.14, -14.14),
                    (-14.14, -14.14),
                    (14.14, 14.14),
                    (-14.14, 14.14),
                ],
                1,
            )
        ],
        "bonds": [{"a": 0, "b": index, "order": 1} for index in range(1, 5)],
    }


@pytest.mark.parametrize("build", [nitro_composition, ammonium_composition])
def test_composition_charge_avoids_bonds_without_changing_chemistry(build):
    request = build()
    original = copy.deepcopy(request)
    state = compose_document_state(request)
    with offscreen_canvas(state, command="test-default-mark-placement") as (
        canvas,
        session,
    ):
        before = session.snapshot_state()
        report = check_canvas_layout(canvas)
        assert report["counts"]["charge-bond-overlap"] == 0, report
        assert session.snapshot_state() == before
        expected = {
            atom["id"]: {"formal_charge": atom["formal_charge"]}
            for atom in request["atoms"]
            if "formal_charge" in atom
        }
        assert before["model"]["atom_annotations"] == expected
    assert request == original


@pytest.mark.parametrize("build", [nitro_composition, ammonium_composition])
def test_compose_then_check_layout_public_cli_accepts_default_charges(tmp_path, build):
    source = tmp_path / "composition.json"
    output = tmp_path / "charged.cdxml"
    write_payload_text(source, json.dumps(build()), encoding="utf-8")
    original = source.read_bytes()
    prefix = [
        sys.executable,
        "-c",
        "from chemvas.bootstrap.application import main; main()",
    ]
    composed = subprocess.run(
        [*prefix, "compose-document", str(source), "--output", str(output)],
        env=source_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert composed.returncode == 0, composed.stderr
    document = output.read_bytes()
    checked = subprocess.run(
        [*prefix, "check-layout", str(output)],
        env=source_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert checked.returncode == 0, (checked.stdout, checked.stderr)
    assert json.loads(checked.stdout)["counts"]["charge-bond-overlap"] == 0
    assert output.read_bytes() == document
    assert source.read_bytes() == original


def test_default_directions_are_distinct_and_ignore_bond_storage_order():
    model = MoleculeModel()
    center = model.add_atom("N", 0.0, 0.0)
    for x, y in [(-20.0, 0.0), (10.0, -17.32), (10.0, 17.32)]:
        other = model.add_atom("C", x, y)
        model.add_bond(center, other, 1)
    model.atom_annotations = {center: {"formal_charge": 1, "radical_electrons": 7}}
    before = copy.deepcopy(model)
    directions = [
        annotation_mark_direction(index, model=model, atom_id=center)
        for index in range(8)
    ]
    assert len(set(directions)) == 8
    assert directions[0][0] > 0 and directions[0][1] == 0
    assert all(math.hypot(x, y) == pytest.approx(math.sqrt(2)) for x, y in directions)
    assert model == before
    model.bonds.reverse()
    assert [
        annotation_mark_direction(index, model=model, atom_id=center)
        for index in range(8)
    ] == directions


@pytest.mark.parametrize("neighbor", [(-20, 0), (0, 20), (-14.14, 14.14), (0, -20)])
def test_cli_terminal_oxygen_minus_hugs_ink_on_open_ray(neighbor):
    x, y = neighbor
    request = {
        "format": "chemvas-document-composition",
        "version": 1,
        "atoms": [
            {"id": 0, "element": "O", "formal_charge": -1, "x": 40, "y": 50},
            {"id": 1, "element": "P", "x": 40 + x, "y": 50 + y},
        ],
        "bonds": [{"a": 0, "b": 1, "order": 1}],
    }
    state = compose_document_state(request)
    original = copy.deepcopy(state["marks"][0])
    _clear_group_labels(state)
    mark = state["marks"][0]
    assert mark["kind"] == "minus"
    assert math.hypot(mark["dx"], mark["dy"]) < math.hypot(
        original["dx"], original["dy"]
    )
    assert mark["x"] == pytest.approx(40 + mark["dx"])
    assert mark["y"] == pytest.approx(50 + mark["dy"])
    with offscreen_document_scene(state, command="test-oxygen") as context:
        ink = context.state.atom_graphics_state.atom_items[
            0
        ].export_scene_bounding_rect()
        symbol = context.state.scene_items("mark_items")[0].export_scene_bounding_rect()
        if y < 0:
            assert symbol.center().y() == pytest.approx(ink.top())
        assert max(
            symbol.left() - ink.right(), ink.top() - symbol.bottom()
        ) == pytest.approx(1.0)
        assert check_scene_layout(context)["counts"]["charge-bond-overlap"] == 0


def test_cli_isotope_charge_sits_beside_mass_between_diagonal_bonds():
    request = ammonium_composition()
    request["atoms"][0]["isotope"] = 15
    for atom in request["atoms"][1:4]:
        atom["element"] = "H"
        atom["explicit_label"] = True
    state = compose_document_state(request)
    model = copy.deepcopy(state["model"])
    _clear_group_labels(state)
    assert state["model"] == model
    assert state["marks"][0]["kind"] == "plus"
    with offscreen_document_scene(state, command="test-isotope") as context:
        ink = context.state.atom_graphics_state.atom_items[
            0
        ].export_scene_bounding_rect()
        symbol = context.state.scene_items("mark_items")[0].export_scene_bounding_rect()
        assert symbol.center().y() == pytest.approx(0.0)
        assert symbol.left() - ink.right() == pytest.approx(1.5)
        counts = check_scene_layout(context)["counts"]
        assert counts["charge-bond-overlap"] == counts["charge-atom-overlap"] == 0


@pytest.mark.parametrize("block_below", [False, True])
def test_crowded_isotope_keeps_charge_off_its_own_mass(block_below):
    request = ammonium_composition()
    request["atoms"][0]["isotope"] = 15
    request["settings"] = {"bond_length_px": 12}
    sites = [(10, 0), (-10, 0), (0, -18)]
    if block_below:
        sites.append((0, 9))
    for x, y in sites:
        atoms = request["atoms"]
        atoms.append({"id": len(atoms), "element": "O", "x": x, "y": y})
    state = compose_document_state(request)
    _clear_group_labels(state)
    with offscreen_document_scene(state, command="test-crowded") as context:
        owner = context.state.atom_graphics_state.atom_items[0]
        sign = context.state.scene_items("mark_items")[0]
        assert not sign.export_scene_bounding_rect().intersects(
            owner.export_scene_bounding_rect()
        )
        if not block_below:
            assert check_scene_layout(context)["counts"]["charge-atom-overlap"] == 0
