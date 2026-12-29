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
    AnnotationMarkPlacement,
    annotation_mark_direction,
    annotation_marks,
)
from chemvas.ui.export.layout_qa_service import check_canvas_layout, check_scene_layout
from tests.subprocess_support import CHILD_TIMEOUT, source_subprocess_env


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
        timeout=CHILD_TIMEOUT,
    )
    assert composed.returncode == 0, composed.stderr
    document = output.read_bytes()
    checked = subprocess.run(
        [*prefix, "check-layout", str(output)],
        env=source_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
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


def _around(*degrees):
    """A charged atom at the origin with neighbors at these compass angles."""
    model = MoleculeModel()
    center = model.add_atom("N", 0.0, 0.0)
    for angle in degrees:
        x, y = math.cos(math.radians(angle)), -math.sin(math.radians(angle))
        model.add_bond(center, model.add_atom("C", 20.0 * x, 20.0 * y), 1)
    return annotation_mark_direction(0, model=model, atom_id=center)


def _hexagons(center_angles, turn=0.0):
    """Regular rings around a nitrogen at the origin, sharing atoms and bonds."""
    model = MoleculeModel()
    seen: dict[tuple[float, float], int] = {}

    def atom_at(x, y):
        key = (round(x, 3) + 0.0, round(y, 3) + 0.0)
        if key not in seen:
            seen[key] = model.add_atom("C" if seen else "N", x, y)
        return seen[key]

    atom_at(0.0, 0.0)
    bonds = set()
    for degrees in center_angles:
        angle = math.radians(degrees + turn)
        cx, cy = 20 * math.cos(angle), -20 * math.sin(angle)
        ring = [
            atom_at(
                cx + 20 * math.cos(angle + math.radians(60 * i)),
                cy - 20 * math.sin(angle + math.radians(60 * i)),
            )
            for i in range(6)
        ]
        bonds |= {frozenset(p) for p in zip(ring, ring[1:] + ring[:1], strict=True)}
    for a, b in sorted(map(sorted, bonds)):
        model.add_bond(a, b, 1)
    return model


def test_terminal_mark_does_not_search_for_rings(monkeypatch):
    model = _hexagons((30,))
    terminal = model.add_atom("O", 100, 0)
    model.add_bond(0, terminal)

    def unexpected_search(bonds):
        pytest.fail("terminal atoms cannot belong to rings")

    monkeypatch.setattr(annotation_marks, "find_rings", unexpected_search)
    placement = AnnotationMarkPlacement(model)
    assert list(placement.marks_for_atom(terminal, {"formal_charge": -1})) == [
        ("minus", (1.0, -1.0))
    ]


def test_batch_placement_reuses_rings_and_restarts_directions_per_atom(monkeypatch):
    model = _hexagons((30, 150))
    kinds = ["minus"] * 7 + ["radical"] * 3
    expected = {
        atom_id: [
            (kind, annotation_mark_direction(index, model=model, atom_id=atom_id))
            for index, kind in enumerate(kinds)
        ]
        for atom_id in model.atoms
    }
    searches = 0
    scans = 0
    adjacency = annotation_marks.adjacency_for_bonds
    find_rings = annotation_marks.find_rings

    def count_scans(bonds):
        nonlocal scans
        scans += 1
        return adjacency(bonds)

    def count_searches(bonds):
        nonlocal searches
        searches += 1
        return find_rings(bonds)

    monkeypatch.setattr(annotation_marks, "adjacency_for_bonds", count_scans)
    monkeypatch.setattr(annotation_marks, "find_rings", count_searches)
    placement = AnnotationMarkPlacement(model)
    assert list(placement.marks_for_atom(0, {})) == []
    assert searches == scans == 0
    annotation = {"formal_charge": -7, "radical_electrons": 3}
    for atom_id, marks in expected.items():
        assert list(placement.marks_for_atom(atom_id, annotation)) == marks
        assert marks[8][1] == marks[0][1]
    assert searches == scans == 1


@pytest.mark.parametrize(
    ("degrees", "expected"),
    [
        ((), (1.0, -1.0)),
        ((180,), (1.0, -1.0)),
        ((270,), (1.0, -1.0)),
        # A nitro nitrogen: the upper right is free between two bonds.
        ((90, 210, 330), (1.0, -1.0)),
        # A bond in the upper right sends the sign to the upper left.
        ((30,), (-1.0, -1.0)),
        ((60,), (-1.0, -1.0)),
        ((30, 150), (1.0, 1.0)),
    ],
)
def test_a_charge_takes_the_superscript_side_that_is_free(degrees, expected):
    assert _around(*degrees) == pytest.approx(expected)


@pytest.mark.parametrize("turn", range(-180, 180, 15))
@pytest.mark.parametrize("centers", [(30,), (30, 150)])
def test_a_charge_on_a_ring_atom_stays_outside_every_ring(centers, turn):
    model = _hexagons(centers, turn)
    x, y = annotation_mark_direction(0, model=model, atom_id=0)
    pointing = math.degrees(math.atan2(-y, x))
    for degrees in centers:
        # A hexagon seen from its corner fills 60 degrees either side of its center.
        away = (pointing - degrees - turn + 180) % 360 - 180
        assert abs(away) >= 60 - 1e-6


def test_a_minus_kept_out_of_a_ring_is_not_moved_back_into_it():
    ring = [(0, 0), (0, -20), (17.32, -30), (34.64, -20), (34.64, 0), (17.32, 10)]
    atoms = [
        {"id": i, "element": "C", "x": 100 + x, "y": 100 + y}
        for i, (x, y) in enumerate([*ring, (-17.32, 10)])
    ]
    atoms[0].update(element="S", formal_charge=-1, explicit_label=True)
    pairs = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 0), (0, 6)]
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": atoms,
            "bonds": [{"a": a, "b": b, "order": 1} for a, b in pairs],
        }
    )
    _clear_group_labels(state)
    (mark,) = state["marks"]
    assert mark["dx"] == pytest.approx(0.0)
    assert mark["dy"] > 0


def test_a_corner_lying_on_the_atom_does_not_hide_its_ring():
    model = MoleculeModel()
    square = [(0, 0), (20, 0), (20, -20), (0, -20), (0, 0)]
    ids = [model.add_atom("N", float(x), float(y)) for x, y in square]
    for a, b in zip(ids, ids[1:] + ids[:1], strict=True):
        model.add_bond(a, b, 1)
    x, y = annotation_mark_direction(0, model=model, atom_id=ids[0])
    assert not (x > 0 and y < 0)


def test_two_minus_signs_never_share_a_place():
    """Oxygens of two anions close together, each with a free upper right."""
    atoms = [("O", 60, 60), ("C", 40, 60), ("O", 82, 60), ("C", 99.32, 50)]
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": i, "element": element, "x": x, "y": y}
                | (
                    {"explicit_label": True, "formal_charge": -1}
                    if element == "O"
                    else {}
                )
                for i, (element, x, y) in enumerate(atoms)
            ],
            "bonds": [{"a": 0, "b": 1, "order": 1}, {"a": 2, "b": 3, "order": 1}],
        }
    )
    _clear_group_labels(state)
    with offscreen_document_scene(state, command="test-anions") as context:
        first, second = [
            mark.export_scene_bounding_rect()
            for mark in context.state.scene_items("mark_items")
        ]
        assert not first.intersects(second)
        counts = check_scene_layout(context)["counts"]
        assert counts["charge-bond-overlap"] == counts["charge-atom-overlap"] == 0


@pytest.mark.parametrize("element", ["O", "S", "N"])
@pytest.mark.parametrize(("neighbor", "side"), [((-20, 0), 1), ((17.3, -10), -1)])
def test_cli_minus_sits_beside_the_top_of_a_single_letter(element, neighbor, side):
    x, y = neighbor
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {
                    "id": 0,
                    "element": element,
                    "formal_charge": -1,
                    "explicit_label": True,
                    "x": 40,
                    "y": 50,
                },
                {"id": 1, "element": "C", "x": 40 + x, "y": 50 + y},
            ],
            "bonds": [{"a": 0, "b": 1, "order": 1}],
        }
    )
    _clear_group_labels(state)
    with offscreen_document_scene(state, command="test-minus") as context:
        label = context.state.atom_graphics_state.atom_items[0]
        ink = label.export_scene_bounding_rect()
        symbol = context.state.scene_items("mark_items")[0].export_scene_bounding_rect()
        gap = symbol.left() - ink.right() if side > 0 else ink.left() - symbol.right()
        assert gap == pytest.approx(1.0)
        assert symbol.center().y() == pytest.approx(ink.top())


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
