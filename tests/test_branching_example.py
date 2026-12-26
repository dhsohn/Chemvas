import hashlib
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from chemvas.features.cdxml_document import parse_cdxml_document
from tests.subprocess_support import CHILD_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def invoke(script, output, *args):
    return subprocess.run(
        [sys.executable, EXAMPLES / script, *args, "--output-dir", output],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "app")},
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
        check=False,
    )


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    directory = tmp_path_factory.mktemp("branching") / "fork and join"
    result = invoke("branching_example.py", directory)
    assert result.returncode == 0, result.stderr or result.stdout
    return directory


def native_runs(raw):
    captions = ET.fromstring(raw).findall("./page/t")
    return [[(s.text, s.attrib) for s in t.findall("s")] for t in captions]


def test_diamond(example):
    source = (example / "source.cdxml").read_bytes()
    plan = json.loads((example / "route.json").read_text())
    output = example / "repaired"
    revised = (output / "revised.cdxml").read_bytes()
    report = json.loads((output / "report.json").read_text())
    digest = hashlib.sha256(source).hexdigest()
    assert digest == plan["source_sha256"] == report["initial"]["source_sha256"]
    assert report["initial"]["issues"]
    assert report["status"] == "pass" and report["structure_verified"] is True
    final = report["final"]
    assert final["source_sha256"] == hashlib.sha256(revised).hexdigest()
    assert final["status"] == "pass" and not final["issues"]
    assert final["minimum_font_pt"] >= 6
    assert final["width_mm"] == pytest.approx(160, abs=0.18)

    native = (output / "publication.cdxml").read_bytes()
    svg = (output / "publication.svg").read_bytes()
    assert report["vector"]["svg_sha256"] == hashlib.sha256(svg).hexdigest()
    assert report["vector"]["minimum_font_pt"] >= 6
    assert not ET.fromstring(svg).findall(".//{*}image")
    proof = report["publication"]
    assert proof["source_sha256"] == hashlib.sha256(native).hexdigest()
    assert proof["status"] == "pass" and not proof["issues"]
    assert native_runs(native) == native_runs(revised)
    page = ET.fromstring(native).find("page")
    segments = page.findall("arrow")
    assert sum(a.get("ArrowheadHead") == "Full" for a in segments) == 3
    assert sum("AngularSize" in a.attrib for a in segments) == 8
    assert not page.findall("group")
    for tag in ("fragment", "embeddedobject", "t"):
        assert [ET.tostring(e) for e in page.findall(tag)] == [
            ET.tostring(e) for e in ET.fromstring(revised).findall("page/" + tag)
        ]

    before = parse_cdxml_document(source).state
    after = parse_cdxml_document(revised).state
    assert len(after["model"]["bonds"]) == 4
    assert before["model"]["bonds"] == after["model"]["bonds"]
    atoms = after["model"]["atoms"]
    assert len(atoms) == 8
    cells = [(0, 1), (1, 0), (1, 2), (2, 1)]
    assert plan["blocks"] == [
        {"atoms": [2 * i, 2 * i + 1], "column": col, "row": row}
        for i, (col, row) in enumerate(cells)
    ]
    for i in range(8):
        atom = atoms[str(i)]
        original = before["model"]["atoms"][str(i)]
        assert atom == {**original, "x": atom["x"], "y": atom["y"]}
        assert atom["element"] == f"R{i + 1}"
        if i % 2:
            left = atoms[str(i - 1)]
            assert atom["x"] - left["x"] == pytest.approx(30)
            assert atom["y"] == pytest.approx(left["y"])
    a, b, c, d = [atoms[str(i)] for i in (0, 2, 4, 6)]
    # Optical centres account for different subscript glyph bounds.
    assert a["y"] == pytest.approx(d["y"], abs=1)
    assert b["y"] < a["y"] < c["y"]
    assert b["x"] == pytest.approx(c["x"], abs=1)

    assert len(after["arrows"]) == len(before["arrows"]) == 4

    paths = [(0, 1), (0, 2), (1, 3), (2, 3)]
    for i, (start, end) in enumerate(paths):
        assert plan["edges"][i] == {"arrow": i, "from": start, "to": end}
        arrow = after["arrows"][i]
        old = before["arrows"][i]
        assert arrow == {**old, "start": arrow["start"], "end": arrow["end"]}
        (x, y), (u, v) = arrow["start"], arrow["end"]
        assert atoms[str(2 * start + 1)]["x"] < x < u < atoms[str(2 * end)]["x"]
        vector = (u - x, v - y)
        assert vector == pytest.approx((80, (-50, 50, 50, -50)[i]))
        original_vector = [old["end"][k] - old["start"][k] for k in (0, 1)]
        assert vector == pytest.approx(original_vector)

    assert plan["notes"] == [
        {"note": 0, "block": 0, "side": "below"},
        {"note": 1, "arrow": 0, "side": "above"},
        {"note": 2, "arrow": 1, "side": "below"},
    ]
    notes = after["notes"]
    assert len(notes) == 3
    runs = native_runs(source)
    assert len(runs) == 3 and len(runs[0]) >= 2
    assert native_runs(revised) == runs
    for old, note in zip(before["notes"], notes, strict=True):
        assert note != old
        assert note == {**old, "x": note["x"], "y": note["y"]}
    assert notes[0]["y"] > a["y"]
    assert notes[1]["y"] < after["arrows"][0]["end"][1]
    assert notes[2]["y"] > after["arrows"][1]["end"][1]


@pytest.mark.skipif(os.name != "posix", reason="Executable proposer requires POSIX")
def test_proposal_feedback(example, tmp_path):
    tool = tmp_path / "propose"
    tool.write_text(
        f"#!{sys.executable}\n"
        """
import json, sys
request = json.load(sys.stdin)
history = request["history"]
proposal = dict(source_sha256=request["source_sha256"], gap=20, row_gap=28)
if not history:
    proposal["edges"] = []
else:
    assert len(history) == 1 and history[0]["status"] == "rejected"
    assert history[0]["reason"]
print(json.dumps(proposal))
"""
    )
    tool.chmod(0o700)
    source, layout = example / "source.cdxml", example / "route.json"
    original = source.read_bytes(), layout.read_bytes()
    output = tmp_path / "retry"
    result = invoke(
        "repair_route.py", output, source, "--layout", layout, "--proposer", tool
    )
    assert result.returncode == 0, result.stderr or result.stdout
    report = json.loads((output / "report.json").read_text())
    assert report["structure_verified"] and report["status"] == "pass"
    invalid, valid = report["history"]
    assert invalid["status"] == "rejected" and invalid["gap"] is None
    assert valid["status"] == "accepted"
    assert (valid["gap"], valid["row_gap"]) == (20, 28)
    assert (source.read_bytes(), layout.read_bytes()) == original


def test_stale_plan(example, tmp_path):
    source = example / "source.cdxml"
    original = source.read_bytes()
    plan = json.loads((example / "route.json").read_text())
    plan["source_sha256"] = "0" * 64
    layout = tmp_path / "stale.json"
    layout.write_text(json.dumps(plan))
    output = tmp_path / "rejected"
    result = invoke("repair_route.py", output, source, "--layout", layout)
    assert result.returncode in (1, 2)
    assert "Traceback" not in result.stderr
    assert source.read_bytes() == original
    assert not (output / "revised.cdxml").exists()
    if (output / "report.json").exists():
        report = json.loads((output / "report.json").read_text())
        assert report["status"] in ("review", "error")
        assert not report["structure_verified"]


def test_structure_issue_stops_route_for_review(example, tmp_path):
    # Turn block A into an explicit left-hand NH2 on an implicit carbon at
    # this document's 30-unit bond length; its label hides most of the bond.
    source = example / "source.cdxml"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    patch = tmp_path / "patch.json"
    patch.write_text(
        json.dumps(
            {
                "format": "chemvas-graph-patch",
                "version": 1,
                "source_sha256": digest,
                "operations": [
                    {"op": "update_atom", "atom_id": 0, "changes": {"element": "NH2"}},
                    {
                        "op": "update_atom",
                        "atom_id": 1,
                        "changes": {"element": "C", "explicit_label": False},
                    },
                    {"op": "move_atom", "atom_id": 1, "x": 45.98, "y": 119},
                ],
            }
        )
    )
    patched = tmp_path / "patched.cdxml"
    result = subprocess.run(
        [sys.executable, "-m", "chemvas", "apply-patch", source, patch]
        + ["--output", patched],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "app")},
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    plan = json.loads((example / "route.json").read_text())
    plan["source_sha256"] = hashlib.sha256(patched.read_bytes()).hexdigest()
    layout = tmp_path / "route.json"
    layout.write_text(json.dumps(plan))
    output = tmp_path / "review"
    result = invoke("repair_route.py", output, patched, "--layout", layout)
    assert result.returncode == 1, result.stderr or result.stdout
    report = json.loads((output / "report.json").read_text())
    assert report["status"] == "review"
    assert report["stop_reason"] == "unsupported"
    assert report["unsupported_reason"] == "Spacing cannot change: obscured-bond"
    assert report["history"] == [] and not report["structure_verified"]
    assert not (output / "revised.cdxml").exists()
