"""Exercise route verification with directly bound native CDXML fixtures."""

import hashlib
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path

import pytest

from chemvas.features.cdxml_document import embed_document, parse_cdxml_document

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _save(path, root, state):
    path.write_bytes(embed_document(ET.tostring(root, encoding="utf-8"), state))
    return path


@pytest.fixture
def fork(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(EXAMPLES))
    from route_guard import verify_route

    raw = (EXAMPLES / "first-scheme.cdxml").read_bytes()
    state = parse_cdxml_document(raw).state
    root = ET.fromstring(raw)
    page = root.find("page")
    page[:] = []
    points = [(-100, 0), (100, -80), (100, 80)]
    atom = state["model"]["atoms"]["0"]
    state["model"] = {
        "atoms": {str(i): dict(atom, x=x, y=y) for i, (x, y) in enumerate(points)},
        "bonds": [],
        "next_atom_id": 3,
    }
    state["ring_fills"] = []
    for i, (x, y) in enumerate(points):
        fragment = ET.SubElement(page, "fragment", id=str(2 + i))
        ET.SubElement(fragment, "n", id=str(5 + i), p=f"{421 + x} {297.5 + y}")
    arrow = state["arrows"][0]
    state["arrows"] = []
    for i, y in enumerate((-80, 80)):
        state["arrows"].append(dict(arrow, start=[-40, 0], end=[40, y]))
        ET.SubElement(
            page,
            "arrow",
            id=str(8 + i),
            Tail3D="381 297.5 0",
            Head3D=f"461 {297.5 + y} 0",
        )
    state["notes"] = [
        {"x": 0, "y": 10, "text": "cat.", "html": "<b>cat.</b>", "rotation": 15}
    ]
    caption = ET.SubElement(page, "t", id="10", p="421 319.5")
    ET.SubElement(caption, "s", font="3", size="12", face="1").text = "cat."
    before = _save(tmp_path / "source.cdxml", root, state)
    plan = {
        "format": "chemvas-route-layout",
        "version": 1,
        "source_sha256": hashlib.sha256(before.read_bytes()).hexdigest(),
        "blocks": [
            {"atoms": [0], "column": 0, "row": 1},
            {"atoms": [1], "column": 1, "row": 0},
            {"atoms": [2], "column": 1, "row": 2},
        ],
        "edges": [{"arrow": 0, "from": 0, "to": 1}, {"arrow": 1, "from": 0, "to": 2}],
        "notes": [{"note": 0, "arrow": 1, "side": "below"}],
    }
    placements = [{"atoms": [i], "dx": 0, "dy": 0} for i in range(3)]
    state["notes"][0].update(x=5, y=100)
    caption.set("p", "426 409.5")
    after = tmp_path / "candidate.cdxml"

    def verify(expected=None):
        _save(after, root, state)
        return verify_route(
            before, after, plan, state if expected is None else expected, placements
        )

    return verify, root, state, plan, before, after, placements


def test_route_digest_and_strict_scheme(fork):
    from scheme_guard import verify_scheme

    verify, root, state, _, before, after, placements = fork
    digest = verify()
    assert len(digest) == 64
    with pytest.raises(ValueError):
        verify_scheme(before, after, placements)
    state["notes"][0]["y"] += 20
    root.find("./page/t").set("p", "426 429.5")
    assert verify() == digest


@pytest.mark.parametrize("field", ["text", "face", "p"])
def test_rebound_native_note(fork, field):
    verify, root, *_ = fork
    caption = root.find("./page/t")
    if field == "text":
        caption.find("s").text = "hidden substitution"
    elif field == "face":
        caption.find("s").set("face", "2")
    else:
        caption.set("p", "426 410.5")
    with pytest.raises(ValueError):
        verify()


@pytest.mark.parametrize("field", ["html", "rotation", "labels", "vector"])
def test_tampered_expectation_cannot_authorize_changes(fork, field):
    verify, root, state, *_ = fork
    if field == "labels":
        state["arrows"][0]["labels"]["above"] = "other"
    elif field == "vector":
        state["arrows"][0]["end"][0] += 1
        root.find("./page/arrow").set("Head3D", "462 217.5 0")
    else:
        state["notes"][0][field] = 30 if field == "rotation" else "<i>cat.</i>"
    with pytest.raises(ValueError):
        verify()


def test_wrong_branch(fork):
    verify, _, _, plan, *_ = fork
    plan["edges"][0]["to"], plan["edges"][1]["to"] = 2, 1
    with pytest.raises(ValueError):
        verify()


@pytest.mark.parametrize("field", ["atom", "start", "end", "note"])
def test_planned_coordinate_mismatch(fork, field):
    verify, _, state, *_ = fork
    expected = deepcopy(state)
    if field == "atom":
        expected["model"]["atoms"]["2"]["x"] += 0.001
    elif field == "note":
        expected["notes"][0]["y"] -= 0.001
    else:
        expected["arrows"][1][field][1] += 0.001
    with pytest.raises(ValueError):
        verify(expected)


@pytest.mark.parametrize("shift", [150, 300])
def test_rigid_arrow_outside_corridor(fork, shift):
    verify, root, state, *_ = fork
    arrow = state["arrows"][0]
    for field in ("start", "end"):
        arrow[field][1] += shift
    native = root.find("./page/arrow")
    native.set("Tail3D", f"381 {297.5 + shift} 0")
    native.set("Head3D", f"461 {217.5 + shift} 0")
    with pytest.raises(ValueError, match="corridor"):
        verify()


def test_inverted_rows(fork):
    verify, root, state, _, _, _, placements = fork
    state["model"]["atoms"]["1"]["y"] = 100
    placements[1]["dy"] = 180
    root.findall("./page/fragment/n")[1].set("p", "521 397.5")
    with pytest.raises(ValueError, match="row axes"):
        verify()
