import hashlib
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from chemvas.features.cdxml_document import embed_document, parse_cdxml_document
from tests.subprocess_support import CHILD_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def invoke(*args):
    return subprocess.run(
        [sys.executable, *map(str, args)],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "app")},
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
        check=False,
    )


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    directory = tmp_path_factory.mktemp("multistep") / "two rows"
    result = invoke(EXAMPLES / "multistep_example.py", "--output-dir", directory)
    assert result.returncode == 0, result.stderr or result.stdout
    return directory


def test_translated_arrow_retains_source_png(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(EXAMPLES))
    from scheme_guard import verify_scheme
    from scheme_rows import retain_source_pngs

    source = EXAMPLES / "first-scheme.cdxml"
    raw = source.read_bytes()
    state = parse_cdxml_document(raw).state
    root = ET.fromstring(raw)
    arrow = root.findall("./page/embeddedobject")[-1]
    for key in ("start", "end"):
        state["arrows"][0][key][0] += 12
    box = list(map(float, arrow.attrib["BoundingBox"].split()))
    box[0] += 12
    box[2] += 12
    arrow.set("BoundingBox", " ".join(map(str, box)))
    expected = ET.tostring(root)

    # Simulate a one-pixel increase in raster width on re-export.
    with Image.open(BytesIO(bytes.fromhex(arrow.attrib["PNG"]))) as image:
        buffer = BytesIO()
        image.resize((image.width + 1, image.height)).save(buffer, format="PNG")
    arrow.set("PNG", buffer.getvalue().hex())
    candidate = tmp_path / "candidate.cdxml"
    cli = embed_document(ET.tostring(root), state)
    candidate.write_bytes(cli)
    placements = [{"atoms": list(map(int, state["model"]["atoms"])), "dx": 0, "dy": 0}]
    with pytest.raises(ValueError, match="PNG bytes changed"):
        verify_scheme(source, candidate, placements)
    retained = retain_source_pngs(source, candidate)
    assert retained is not None and candidate.read_bytes() == cli
    assert ET.tostring(ET.fromstring(retained)) == expected
    document = parse_cdxml_document(retained)
    assert document.has_snapshot and document.state == state
    translated = tmp_path / "translated.cdxml"
    translated.write_bytes(retained)
    assert verify_scheme(source, translated, placements)
    assert retain_source_pngs(source, translated) is None


def test_multistep_repair(example, tmp_path):
    source = example / "source.cdxml"
    plan = json.loads((example / "layout.json").read_text())
    output = example / "repaired"
    report = json.loads((output / "report.json").read_text())
    revised = (output / "revised.cdxml").read_bytes()
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    assert digest == plan["source_sha256"] == report["initial"]["source_sha256"]
    assert report["status"] == "pass" and report["structure_verified"] is True
    final = report["final"]
    assert final["source_sha256"] == hashlib.sha256(revised).hexdigest()
    assert final["status"] == "pass" and not final["issues"]
    assert final["minimum_font_pt"] >= 6

    trials = sorted(output.glob("round-*/layout.json"))
    assert trials
    for trial in trials:
        assert json.loads(trial.read_text())["rows"] == plan["rows"]

    (svg_path,) = (trials[-1].parent / "preflight").rglob("*.svg")
    svg = ET.parse(svg_path).getroot()
    width_pt = float(svg.attrib["viewBox"].split()[2])
    assert width_pt == pytest.approx(160 * 72 / 25.4, abs=0.002)
    # Qt rounds the physical width to the nearest point.
    width = svg.attrib["width"]
    assert width.endswith("mm")
    for mm in (float(width[:-2]), final["width_mm"]):
        assert mm == pytest.approx(160, abs=25.4 / 144 + 0.001)

    # Rendered bounds include labels, so atom midpoints can differ from centers.
    result = invoke(
        "-m",
        "chemvas",
        "layout-document",
        source,
        "--layout",
        trials[-1],
        "--output",
        tmp_path / "reference.cdxml",
    )
    assert result.returncode == 0, result.stderr
    placements = json.loads(result.stdout)["placements"]
    before = parse_cdxml_document(source.read_bytes()).state
    after = parse_cdxml_document(revised).state
    assert len(after["arrows"]) == 4 and not after["notes"]
    assert before["model"]["bonds"] == after["model"]["bonds"]
    atoms = after["model"]["atoms"]
    assert len(placements) == 6 and len(atoms) == 12
    assert placements[0]["anchor_y"] < placements[3]["anchor_y"]
    for row in range(2):
        axis = placements[3 * row]["anchor_y"]
        for column in range(3):
            block = 3 * row + column
            placement = placements[block]
            assert placement["center_x"] == pytest.approx(
                placements[column]["center_x"]
            )
            assert placement["anchor_y"] == pytest.approx(axis)
            assert placement["atoms"] == [2 * block, 2 * block + 1]
            for i in placement["atoms"]:
                original = before["model"]["atoms"][str(i)]
                for key in ("x", "y"):
                    expected = original[key] + placement["d" + key]
                    assert atoms[str(i)][key] == pytest.approx(expected, abs=1e-6)
            if column == 2:
                continue
            index = 2 * row + column
            arrow = after["arrows"][index]
            assert arrow["labels"] == before["arrows"][index]["labels"]
            assert arrow["labels"]["above"] == f"Step {index + 1}"
            (x0, y0), (x1, y1) = arrow["start"], arrow["end"]
            assert (y0, y1) == pytest.approx((axis, axis), abs=1e-6)
            assert (
                atoms[str(2 * block + 1)]["x"]
                < x0
                < x1
                < atoms[str(2 * block + 2)]["x"]
            )


@pytest.mark.parametrize("proposer", [False, True], ids=["default", "proposer"])
def test_multirow_height_retry(example, tmp_path, proposer):
    source, layout = example / "source.cdxml", example / "layout.json"
    original = source.read_bytes(), layout.read_bytes()
    plan = json.loads(original[1])
    demo = json.loads((example / "repaired" / "report.json").read_text())
    limit = demo["history"][0]["height_mm"] - 1
    output = tmp_path / "retry"
    args = [
        EXAMPLES / "repair_scheme.py",
        source,
        "--layout",
        layout,
        "--width-mm",
        160,
        "--min-font-pt",
        6,
        "--max-height-mm",
        limit,
        "--output-dir",
        output,
    ]
    if proposer:
        if os.name != "posix":
            pytest.skip("Executable proposer requires POSIX")
        tool = tmp_path / "propose"
        tool.write_text(
            f"#!{sys.executable}\n"
            """
import json, sys
req = json.load(sys.stdin)
history, settings = req["history"], req["settings"]
proposal = dict(source_sha256=req["source_sha256"], gap=settings["gap"])
if not history:
    proposal["rows"] = req["scheme"]["rows"][::-1]
elif len(history) == 1:
    assert history[0]["status"] == "rejected" and history[0]["gap"] is None
else:
    assert any(i["code"] == "too-tall" for i in history[-1]["rejected_issues"])
    proposal["row_gap"] = settings["min_row_gap"]
print(json.dumps(proposal))
"""
        )
        tool.chmod(0o700)
        args.extend(["--proposer", tool])

    result = invoke(*args)
    assert result.returncode == 0, result.stderr or result.stdout
    report = json.loads((output / "report.json").read_text())
    assert report["structure_verified"] and report["status"] == "pass"
    assert report["scheme"]["rows"] == plan["rows"]
    history = report["history"]
    if proposer:
        invalid, *history = history
        assert invalid["status"] == "rejected" and invalid["gap"] is None
        assert "Expected {source_sha256, gap}" in invalid["reason"]
        assert not (output / "round-001").exists()
    first, last = history
    assert first["status"] == "rejected" and last["status"] == "accepted"
    assert any(i["code"] == "too-tall" for i in first["rejected_issues"])
    assert (
        first["height_mm"] > limit >= last["height_mm"] == report["final"]["height_mm"]
    )
    assert first["gap"] == last["gap"]
    for entry, gap in zip(history, (30, 6), strict=True):
        trial = output / f"round-{entry['round']:03d}" / "layout.json"
        spec = json.loads(trial.read_text())
        assert spec["rows"] == plan["rows"]
        assert spec["row_gap"] == entry["row_gap"] == gap
        assert spec["source_sha256"] == entry["source_sha256"] == plan["source_sha256"]

    saved = {p: p.read_bytes() for p in output.rglob("*") if p.is_file()}
    assert invoke(*args).returncode == 2
    assert all(p.read_bytes() == data for p, data in saved.items())
    assert (source.read_bytes(), layout.read_bytes()) == original


@pytest.mark.parametrize("fault", ["stale", "duplicate-arrow"])
def test_invalid_plan_fails_closed(example, tmp_path, fault):
    source = example / "source.cdxml"
    original = source.read_bytes()
    plan = json.loads((example / "layout.json").read_text())
    if fault == "stale":
        plan["source_sha256"] = "0" * 64
    else:
        plan["rows"][1]["arrows"][0] = plan["rows"][0]["arrows"][0]
    layout = tmp_path / "invalid.json"
    layout.write_text(json.dumps(plan))
    output = tmp_path / "repaired"
    result = invoke(
        EXAMPLES / "repair_scheme.py",
        source,
        "--layout",
        layout,
        "--width-mm",
        160,
        "--min-font-pt",
        6,
        "--output-dir",
        output,
    )
    assert result.returncode in (1, 2), result.stdout
    assert "Traceback" not in result.stderr
    assert source.read_bytes() == original
    assert not (output / "revised.cdxml").exists()
    if (output / "report.json").exists():
        report = json.loads((output / "report.json").read_text())
        assert report["status"] in ("review", "error")
        assert report["structure_verified"] is False
    else:
        assert result.returncode == 2 and result.stderr
