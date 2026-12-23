"""Route validation using synthetic snapshot data and explicit layouts."""

import json
import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from route_plan import read_route

DIGEST = "ab" * 32


def route(cells, links):
    blocks = [
        {"atoms": [i], "column": col, "row": row} for i, (col, row) in enumerate(cells)
    ]
    edges = [{"arrow": i, "from": a, "to": b} for i, (a, b) in enumerate(links)]
    plan = {
        "format": "chemvas-route-layout",
        "version": 1,
        "source_sha256": DIGEST,
        "blocks": blocks,
        "edges": edges,
        "notes": [],
    }
    # Deliberately reverse molecular positions and put arrows far off axis.
    state = {
        "model": {
            "atoms": {str(i): {"x": -100 * i, "y": 0} for i in range(len(cells))},
            "bonds": [],
        },
        "arrows": [
            {
                "start": [900, 400],
                "end": [930, 400 + cells[b][1] - cells[a][1]],
            }
            for a, b in links
        ],
        "notes": [],
    }
    return plan, state, [{"atom_ids": [i]} for i in range(len(cells))]


def read(tmp_path, plan, state, components, snapshot=True):
    path = tmp_path / "route.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    return read_route(path, DIGEST, state, components, snapshot)


@pytest.fixture
def fork():
    return route(
        [(0, 5), (1, 0), (1, 9), (2, 5), (3, 5), (0, 128), (1, 128)],
        [(0, 1), (0, 2), (1, 3), (2, 3), (3, 4), (5, 6)],
    )


def test_branch_join_chain_independent_row_and_notes(tmp_path, fork):
    plan, state, _ = fork
    plan["edges"].reverse()
    plan["notes"] = [
        {"note": 2, "block": 0, "side": "below"},
        {"note": 1, "arrow": 0, "side": "above"},
        {"note": 0, "x": -30.5, "y": 50},
        {"note": 3, "block": 0, "side": "below"},
    ]
    state["notes"] = [{"x": i, "y": 1, "html": "<b>A</b>"} for i in range(4)]
    original = deepcopy(fork)
    assert read(tmp_path, *fork) == plan
    assert fork == original


@pytest.mark.parametrize(
    ("section", "index", "changes"),
    [
        ("blocks", 0, {"atoms": [0, 0]}),
        ("blocks", 0, {"atoms": [1]}),
        ("blocks", 0, {"atoms": [False]}),
        ("blocks", 0, {"row": 128}),
        ("blocks", 0, {"row": -1}),
        ("blocks", 0, {"row": 129}),
        ("blocks", 0, {"column": False}),
        ("blocks", 4, {"column": 4}),
        ("blocks", 0, {"x": 1}),
        ("edges", 0, {"arrow": 1}),
        ("edges", 0, {"arrow": -1}),
        ("edges", 0, {"from": 0.0}),
        ("edges", 0, {"to": 7}),
        ("edges", 0, {"to": 3}),
        ("edges", 0, {"from": 1, "to": 0}),
    ],
)
def test_invalid_assignment(tmp_path, fork, section, index, changes):
    fork[0][section][index].update(changes)
    with pytest.raises(ValueError):
        read(tmp_path, *fork)


@pytest.mark.parametrize(
    "links", [[(0, 3), (1, 2)], [(0, 2)], [(0, 2), (0, 2), (1, 3)]]
)
def test_crossing_isolated_or_duplicate(tmp_path, links):
    with pytest.raises(ValueError):
        read(tmp_path, *route([(0, 0), (0, 2), (1, 0), (1, 2)], links))


@pytest.mark.parametrize(
    "changes",
    [
        {"end": [899, 395]},
        {"end": [900, 395]},
        {"end": [930, 400]},
        {"end": [930, 401]},
        {"start": [False, 400]},
        {"end": [float("inf"), 395]},
        {"double": True},
        {"labels": {"above": "Step"}},
        {"control": [0, 1]},
        {"kind": "curve"},
    ],
)
def test_invalid_arrow(tmp_path, fork, changes):
    fork[1]["arrows"][0].update(changes)
    with pytest.raises(ValueError):
        read(tmp_path, *fork)


@pytest.mark.parametrize(
    "entry",
    [
        None,
        {"block": 0, "side": "left"},
        {"arrow": 6, "side": "above"},
        {"block": 1, "arrow": 0, "side": "below"},
        {"x": 0, "y": True},
        {"x": float("nan"), "y": 0},
        {"x": 0, "y": 1, "text": "changed"},
    ],
)
def test_missing_or_invalid_note(tmp_path, fork, entry):
    fork[1]["notes"] = [{"x": 1, "y": 2, "text": "A"}]
    if entry is not None:
        fork[0]["notes"] = [{"note": 0, **entry}]
    with pytest.raises(ValueError):
        read(tmp_path, *fork)


@pytest.mark.parametrize(
    "key",
    ["marks", "shapes", "orbitals", "ts_brackets", "perspective", "calculation_plan"],
)
def test_unsupported(tmp_path, fork, key):
    fork[1][key] = [{"atom_id": 0}]
    with pytest.raises(ValueError):
        read(tmp_path, *fork)


def test_snapshot_digest_and_schema(tmp_path, fork):
    plan, state, components = fork
    with pytest.raises(ValueError):
        read(tmp_path, *fork, snapshot=False)
    for change in ({"version": True}, {"source_sha256": "0" * 64}, {"extra": 0}):
        with pytest.raises(ValueError):
            read(tmp_path, plan | change, state, components)
    path = tmp_path / "duplicate.json"
    path.write_text('{"version": 1, ' + json.dumps(plan)[1:], encoding="utf-8")
    with pytest.raises(ValueError):
        read_route(path, DIGEST, state, components, True)


def test_bond_partition_and_atom_order(tmp_path):
    plan, state, components = route([(0, 0), (1, 0)], [(0, 1)])
    state["model"]["atoms"]["2"] = {"x": 4, "y": 7}
    state["model"]["bonds"] = [{"a": 0, "b": 2}]
    components[0]["atom_ids"].append(2)
    plan["blocks"][0]["atoms"] = [2, 0]
    assert read(tmp_path, plan, state, components) == plan
    state["model"]["bonds"].clear()
    with pytest.raises(ValueError):
        read(tmp_path, plan, state, components)


def test_block_limit(tmp_path):
    cells = [(i, 0) for i in range(129)]
    links = [(i, i + 1) for i in range(128)]
    with pytest.raises(ValueError):
        read(tmp_path, *route(cells, links))


def test_duplicate_note(tmp_path, fork):
    fork[1]["notes"] = [{"x": 0, "y": 0, "text": "A"}] * 2
    fork[0]["notes"] = [{"note": 0, "x": 1, "y": 2}] * 2
    with pytest.raises(ValueError):
        read(tmp_path, *fork)
