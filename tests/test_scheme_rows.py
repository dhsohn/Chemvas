import json
import sys
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
if str(EXAMPLES) not in sys.path:
    sys.path.insert(0, str(EXAMPLES))

from scheme_rows import placement_axes, read_rows, verify_rows

DIGEST = "a" * 64


@pytest.fixture
def scheme(tmp_path):
    atoms, bonds, arrows, components, rows, placements = {}, [], [], [], [], []
    for r, y in enumerate((0, 40)):
        blocks = []
        for c, x in enumerate((0, 50, 100)):
            i = 2 * len(components)
            atoms[str(i)] = {"x": x - 5, "y": y}
            atoms[str(i + 1)] = {"x": x + 5, "y": y}
            bonds.append({"a": i, "b": i + 1})
            components.append({"atom_ids": [i, i + 1]})
            blocks.append({"atoms": [i + 1, i]})
            placements.append(
                dict(
                    row=r,
                    column=c,
                    atoms=[i + 1, i],
                    dx=0,
                    dy=0,
                    center_x=x,
                    anchor_y=y,
                )
            )
            if c:
                arrows.append(
                    {
                        "start": [x - 40, y],
                        "end": [x - 10, y],
                        "labels": {"above": "heat"},
                    }
                )
        rows.append({"blocks": blocks, "arrows": [2 * r, 2 * r + 1]})
    state = {"model": {"atoms": atoms, "bonds": bonds}, "arrows": arrows}
    plan = {
        "format": "chemvas-scheme-layout",
        "version": 1,
        "source_sha256": DIGEST,
        "rows": rows,
    }

    def read(snapshot=True):
        path = tmp_path / "plan.json"
        path.write_text(json.dumps(plan), encoding="utf-8")
        return read_rows(path, DIGEST, state, components, snapshot)

    return read, plan, state, placements


def test_explicit_rows_preserve_order(scheme):
    read, plan, state, placements = scheme
    state["arrows"].reverse()
    for row in plan["rows"]:
        row["arrows"] = [3 - i for i in row["arrows"]]
    rows = read()
    assert rows == plan["rows"]
    axes = placement_axes(placements, rows)
    assert axes == [0, 40]
    verify_rows(state, axes, rows)


def test_different_row_lengths_have_independent_columns(scheme):
    _, plan, _, placements = scheme
    rows = plan["rows"]
    rows[1]["blocks"].pop()
    rows[1]["arrows"].pop()
    placements.pop()
    placements[3]["center_x"] = 5
    placements[4]["center_x"] = 55
    assert placement_axes(placements, rows) == [0, 40]


def test_omitted_arrow(scheme):
    read, _, state, _ = scheme
    state["arrows"].append(state["arrows"][0].copy())
    with pytest.raises(ValueError):
        read()


def test_crowded_source_uses_plan(scheme):
    read, plan, state, _ = scheme
    for atom in state["model"]["atoms"].values():
        atom["y"] = 0
    state["arrows"][0]["start"][0] = -2
    assert read() == plan["rows"]


@pytest.mark.parametrize("indices", [[False, 1], [0], [0, 0], [0, 4], [1, 0], [2, 1]])
def test_bad_arrow_sequence(scheme, indices):
    read, plan, _, _ = scheme
    plan["rows"][0]["arrows"] = indices
    with pytest.raises(ValueError):
        read()


@pytest.mark.parametrize(
    "ids", [[False, 1], [1], [0, 1, 1], [0, 2], [2, 3], [0, 1, 2, 3]]
)
def test_bad_block(scheme, ids):
    read, plan, _, _ = scheme
    plan["rows"][0]["blocks"][0]["atoms"] = ids
    with pytest.raises(ValueError):
        read()


def test_reversed_components(scheme):
    read, plan, _, _ = scheme
    plan["rows"][0]["blocks"].reverse()
    with pytest.raises(ValueError):
        read()


def test_missing_row_and_cross_row_arrow_swap(scheme):
    read, plan, _, _ = scheme
    rows = plan["rows"]
    rows[0]["arrows"][0], rows[1]["arrows"][0] = 2, 0
    with pytest.raises(ValueError):
        read()
    rows.pop()
    rows[0]["arrows"][0] = 0
    with pytest.raises(ValueError):
        read()


def test_exact_plan_and_snapshot(scheme):
    read, plan, _, _ = scheme
    with pytest.raises(ValueError):
        read(False)
    row = plan["rows"][0]
    for obj, key in [
        (plan, "gap"),
        (row, "column_group"),
        (row["blocks"][0], "captions"),
    ]:
        obj[key] = 1
        with pytest.raises(ValueError):
            read()
        del obj[key]
    plan["version"] = True
    with pytest.raises(ValueError):
        read()
    plan["version"] = 1
    plan["source_sha256"] = "b" * 64
    with pytest.raises(ValueError):
        read()


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "equilibrium"},
        {"control": [2, 3]},
        {"double": True},
        {"end": [9, 0]},
        {"end": [40, 1]},
        {"start": [True, 0]},
    ],
)
def test_unsupported_arrow(scheme, change):
    read, _, state, _ = scheme
    state["arrows"][0].update(change)
    with pytest.raises(ValueError):
        read()


@pytest.mark.parametrize(
    "change",
    [
        {"notes": [{"text": "free"}]},
        {"perspective": True},
        {"groups": [{"atoms": [0, 1], "items": []}]},
        {"marks": [{"atom_id": False}]},
        {"ring_fills": [{"atom_ids": [0, 2]}]},
    ],
)
def test_unsupported_elements(scheme, change):
    read, _, state, _ = scheme
    state.update(change)
    with pytest.raises(ValueError):
        read()


@pytest.mark.parametrize(
    "change",
    [
        {"row": False},
        {"column": False},
        {"atoms": [True, 0]},
        {"atoms": [0, 1]},
        {"dx": float("inf")},
        {"dy": None},
        {"anchor_y": 1},
        {"center_x": 51},
        {"center_x": 1},
    ],
)
def test_bad_placements(scheme, change):
    read, _, _, placements = scheme
    placements[0].update(change)
    with pytest.raises(ValueError):
        placement_axes(placements, read())


def test_axes_must_increase(scheme):
    read, _, _, placements = scheme
    for p in placements[3:]:
        p["anchor_y"] = 0
    with pytest.raises(ValueError):
        placement_axes(placements, read())


@pytest.mark.parametrize(
    "start,end",
    [
        ([10, 40], [40, 40]),
        ([60, 0], [90, 0]),
        ([5, 0], [40, 0]),
        ([10, 0], [45, 0]),
        ([40, 0], [10, 0]),
        ([10, 0], [40, 1]),
    ],
)
def test_saved_arrow_must_fit_its_transition(scheme, start, end):
    read, _, state, placements = scheme
    rows = read()
    state["arrows"][0].update(start=start, end=end)
    with pytest.raises(ValueError):
        verify_rows(state, placement_axes(placements, rows), rows)
