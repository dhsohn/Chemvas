import argparse
import copy
import functools
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from chemvas.features.cdxml_document import parse_cdxml_document
from tests.subprocess_support import CHILD_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
SAMPLE = EXAMPLES / "first-scheme.cdxml"
SCRIPT = EXAMPLES / "repair_scheme.py"

if str(EXAMPLES) not in sys.path:
    sys.path.insert(0, str(EXAMPLES))

import repair_scheme

_SNAPSHOT_RE = re.compile(
    rb"\n<!-- ChemvasDocument:[0-9a-f]{64}:[A-Za-z0-9+/=]+ -->[ \t\r\n]*\Z"
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def cli(*args):
    result = invoke("-m", "chemvas", *args)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def state_of(path):
    return parse_cdxml_document(path.read_bytes()).state


def bounds(state, ids):
    xs = [state["model"]["atoms"][str(i)]["x"] for i in ids]
    ys = [state["model"]["atoms"][str(i)]["y"] for i in ids]
    return min(xs), max(xs), (min(ys) + max(ys)) / 2


def assert_rigid_shift(before, after, ids):
    b0, a0 = before[str(ids[0])], after[str(ids[0])]
    dx, dy = a0["x"] - b0["x"], a0["y"] - b0["y"]
    for i in ids:
        bi, ai = before[str(i)], after[str(i)]
        assert math.isclose(ai["x"] - bi["x"], dx, abs_tol=1e-6)
        assert math.isclose(ai["y"] - bi["y"], dy, abs_tol=1e-6)


def assert_aligned(source, revised, work_dir, gap, *, expect_compact=True):
    work_dir.mkdir()
    before, after = state_of(source), state_of(revised)
    atoms = before["model"]["atoms"]
    groups = [c["atom_ids"] for c in cli("inspect-document", source)["components"]]
    assert len(groups) == 2
    left, right = sorted(groups, key=lambda ids: min(atoms[str(i)]["x"] for i in ids))
    layout, reference = work_dir / "layout.json", work_dir / "ref.cdxml"
    row = {"blocks": [{"atoms": left}, {"atoms": right}], "arrows": [0]}
    spec = {
        "format": "chemvas-scheme-layout",
        "version": 1,
        "source_sha256": digest(source),
        "gap": gap,
        "rows": [row],
    }
    layout.write_text(json.dumps(spec))
    cli("layout-document", source, "--layout", layout, "--output", reference)
    ref = state_of(reference)
    assert after["notes"] == [] and after["model"]["bonds"] == before["model"]["bonds"]
    for ids in (left, right):
        assert_rigid_shift(atoms, after["model"]["atoms"], ids)
    (b_arr,), (a_arr,), (r_arr,) = before["arrows"], after["arrows"], ref["arrows"]
    for key in ("kind", "double", "control", "labels"):
        assert a_arr[key] == b_arr[key]
    (ax0, ay0), (ax1, ay1) = a_arr["start"], a_arr["end"]
    assert math.isclose(ay0, ay1, abs_tol=1e-6) and ax0 < ax1
    length = b_arr["end"][0] - b_arr["start"][0]
    assert math.isclose(ax1 - ax0, length, abs_tol=1e-6)
    bl, br = bounds(before, left), bounds(before, right)
    al, ar = bounds(after, left), bounds(after, right)
    rl, rr = bounds(ref, left), bounds(ref, right)
    assert al[1] < ax0 < ax1 < ar[0]
    if expect_compact:
        assert ar[1] - al[0] < br[1] - bl[0]
    assert math.isclose(al[2], ay0, abs_tol=1e-6)
    # Layout centers the painted bounds. The centered carbonyl label can
    # extend above the product's atoms, so compare its offset with the CLI.
    assert math.isclose(ar[2] - ay0, rr[2] - r_arr["start"][1], abs_tol=1e-6)
    assert math.isclose(ax0 - al[1], r_arr["start"][0] - rl[1], abs_tol=1e-6)
    assert math.isclose(ar[0] - ax1, rr[0] - r_arr["end"][0], abs_tol=1e-6)


def repair(source, output, status, *args, structure_verified=None):
    before = digest(source)
    result = invoke(SCRIPT, source, "--output-dir", output, *args)
    code = {"pass": 0, "review": 1, "error": 2}[status]
    assert result.returncode == code, result.stderr or result.stdout
    report = json.loads(result.stdout)
    assert report == json.loads((output / "report.json").read_text())
    assert report["status"] == status
    assert report["initial"]["source_sha256"] == before
    expected_verified = (
        (status != "error") if structure_verified is None else structure_verified
    )
    assert report["structure_verified"] is expected_verified
    if status != "error":
        assert digest(source) == before
    return report


def write_proposer(path, body):
    if os.name != "posix":
        pytest.skip("Executable Python scripts require POSIX")
    path.write_text(f"#!{sys.executable}\n{body}\n")
    path.chmod(0o700)
    return path


@pytest.fixture(scope="module")
def measure_gap(tmp_path_factory):
    """The font size and height of the sample at a gap, measured once per gap."""
    directory = tmp_path_factory.mktemp("probes")
    return functools.cache(functools.partial(_measure_gap, directory))


def _measure_gap(directory, gap):
    report = repair(
        SAMPLE,
        directory / f"probe-{gap:g}",
        "pass",
        "--width-mm",
        60,
        "--min-font-pt",
        0.1,
        "--gap",
        gap,
        "--min-gap",
        min(gap, 4),
        "--max-gap",
        max(gap, 24),
        "--max-rounds",
        1,
    )
    entry = report["history"][0]
    assert entry["gap"] == gap
    return entry["minimum_font_pt"], entry["height_mm"]


def _history_entry(gap, *codes):
    return {
        "gap": gap,
        "rejected_issues": [{"code": code} for code in codes],
    }


def _gap_args(gap=12.0, min_gap=4.0, max_gap=24.0):
    return argparse.Namespace(gap=gap, min_gap=min_gap, max_gap=max_gap)


def _sample_fixture():
    state = state_of(SAMPLE)
    components = cli("inspect-document", SAMPLE)["components"]
    scheme, reason = repair_scheme._check_scheme(state, components, has_snapshot=True)
    assert reason is None
    return state, components, scheme


def _sample_placements(scheme):
    return [
        {
            "row": 0,
            "column": 0,
            "atoms": list(scheme["left_atoms"]),
            "center_x": -100.0,
            "anchor_y": 0.0,
            "dx": 0.0,
            "dy": 0.0,
        },
        {
            "row": 0,
            "column": 1,
            "atoms": list(scheme["right_atoms"]),
            "center_x": 100.0,
            "anchor_y": 0.0,
            "dx": -10.0,
            "dy": 0.0,
        },
    ]


def test_default_repair(tmp_path):
    output = tmp_path / "default"
    report = repair(SAMPLE, output, "pass", "--width-mm", 60, "--min-font-pt", 6)
    assert report["settings"]["max_gap"] == 24
    assert report["initial"]["status"] == "review"
    assert report["initial"]["minimum_font_pt"] < 6
    assert report["final"]["status"] == "pass" and not report["final"]["issues"]
    assert report["final"]["minimum_font_pt"] >= 6
    assert math.isclose(report["final"]["width_mm"], 60, abs_tol=0.1)
    assert report["history"]
    accepted = report["history"][-1]
    assert accepted["status"] == "accepted" and accepted["gap"] == 12
    assert math.isclose(
        accepted["minimum_font_pt"], report["final"]["minimum_font_pt"], abs_tol=1e-9
    )
    assert math.isclose(
        accepted["height_mm"], report["final"]["height_mm"], abs_tol=1e-9
    )
    revised = output / "revised.cdxml"
    assert report["final"]["source_sha256"] == digest(revised)
    assert_aligned(SAMPLE, revised, tmp_path / "ref", 12)


def test_adaptive_font_too_small_chooses_smaller_gap(tmp_path, measure_gap):
    font4, _ = measure_gap(4)
    font12, _ = measure_gap(12)
    assert font4 > font12
    target_font = (font4 + font12) / 2
    output = tmp_path / "smaller"
    report = repair(
        SAMPLE,
        output,
        "pass",
        "--width-mm",
        60,
        "--min-font-pt",
        target_font,
        "--gap",
        12,
        "--min-gap",
        4,
        "--max-gap",
        24,
        "--max-rounds",
        4,
    )
    gaps = [entry["gap"] for entry in report["history"]]
    assert gaps[0] == 12 and gaps[-1] < 12
    assert len(gaps) == len(set(gaps))
    assert all(4 <= gap <= 24 for gap in gaps)
    assert all(
        entry["minimum_font_pt"] is not None and entry["height_mm"] is not None
        for entry in report["history"]
    )
    assert report["history"][0]["status"] == "rejected"
    assert "font-too-small" in {
        issue["code"] for issue in report["history"][0]["rejected_issues"]
    }
    assert report["settings"]["min_font_pt"] == target_font
    assert report["final"]["minimum_font_pt"] >= target_font
    assert_aligned(SAMPLE, output / "revised.cdxml", tmp_path / "ref", gaps[-1])


def test_adaptive_too_tall_chooses_larger_gap(tmp_path, measure_gap):
    _, height12 = measure_gap(12)
    _, height20 = measure_gap(20)
    assert height20 < height12
    target_height = (height12 + height20) / 2
    output = tmp_path / "larger"
    report = repair(
        SAMPLE,
        output,
        "pass",
        "--width-mm",
        60,
        "--min-font-pt",
        0.1,
        "--max-height-mm",
        target_height,
        "--gap",
        12,
        "--min-gap",
        4,
        "--max-gap",
        20,
        "--max-rounds",
        4,
    )
    gaps = [entry["gap"] for entry in report["history"]]
    assert gaps[0] == 12 and gaps[-1] > 12
    assert len(gaps) == len(set(gaps))
    assert all(4 <= gap <= 20 for gap in gaps)
    assert all(
        entry["minimum_font_pt"] is not None and entry["height_mm"] is not None
        for entry in report["history"]
    )
    assert report["history"][0]["status"] == "rejected"
    assert "too-tall" in {
        issue["code"] for issue in report["history"][0]["rejected_issues"]
    }
    assert report["settings"]["max_height_mm"] == target_height
    assert report["final"]["height_mm"] <= target_height
    assert_aligned(SAMPLE, output / "revised.cdxml", tmp_path / "ref", gaps[-1])


def test_adaptive_bisects_after_overshoot(tmp_path, measure_gap):
    font4, height4 = measure_gap(4)
    font8, height8 = measure_gap(8)
    font12, height12 = measure_gap(12)
    assert font12 < font8 < font4 and height12 < height8 < height4
    target_font = (font12 + font8) / 2
    target_height = (height8 + height4) / 2
    output = tmp_path / "bisect"
    report = repair(
        SAMPLE,
        output,
        "pass",
        "--width-mm",
        60,
        "--min-font-pt",
        target_font,
        "--max-height-mm",
        target_height,
        "--gap",
        12,
        "--min-gap",
        4,
        "--max-gap",
        24,
        "--max-rounds",
        4,
    )
    gaps = [entry["gap"] for entry in report["history"]]
    assert gaps == [12.0, 4.0, 8.0]
    assert report["history"][-1]["status"] == "accepted"
    assert report["final"]["minimum_font_pt"] >= target_font
    assert report["final"]["height_mm"] <= target_height
    assert_aligned(SAMPLE, output / "revised.cdxml", tmp_path / "ref", 8.0)


def test_impossible_min_font(tmp_path):
    output = tmp_path / "font"
    report = repair(SAMPLE, output, "review", "--width-mm", 60, "--min-font-pt", 20)
    gaps = [entry["gap"] for entry in report["history"]]
    assert gaps == [12.0, 4.0]
    assert "font-too-small" in {i["code"] for i in report["final"]["issues"]}
    assert not (output / "revised.cdxml").exists()


def test_default_gap_logic():
    args = _gap_args(gap=12.0, min_gap=4.0, max_gap=24.0)
    assert repair_scheme.default_gap([], args) == 12.0
    assert (
        repair_scheme.default_gap([_history_entry(12.0, "font-too-small")], args) == 4.0
    )
    assert repair_scheme.default_gap([_history_entry(12.0, "too-tall")], args) == 24.0
    overshoot_low = [
        _history_entry(12.0, "font-too-small"),
        _history_entry(4.0, "too-tall"),
    ]
    assert repair_scheme.default_gap(overshoot_low, args) == 8.0
    overshoot_low.append(_history_entry(8.0, "too-tall"))
    assert repair_scheme.default_gap(overshoot_low, args) == 10.0
    overshoot_high = [
        _history_entry(12.0, "too-tall"),
        _history_entry(24.0, "font-too-small"),
    ]
    assert repair_scheme.default_gap(overshoot_high, args) == 18.0
    assert (
        repair_scheme.default_gap(
            [_history_entry(12.0, "font-too-small", "too-tall")], args
        )
        is None
    )
    assert (
        repair_scheme.default_gap(
            [
                _history_entry(12.0, "font-too-small"),
                _history_entry(4.0, "font-too-small"),
            ],
            args,
        )
        is None
    )
    assert (
        repair_scheme.default_gap(
            [_history_entry(12.0, "too-tall"), _history_entry(24.0, "too-tall")],
            args,
        )
        is None
    )
    assert (
        repair_scheme.default_gap([_history_entry(12.0, "outside-sheet")], args) is None
    )


def test_max_gap_default_and_proposer_range(tmp_path):
    tool = write_proposer(
        tmp_path / "proposer_high.py",
        """import json, sys
req = json.load(sys.stdin)
assert req["settings"]["min_gap"] == 4 and req["settings"]["max_gap"] == 24
gap = 25 if req["round"] == 1 else 18
if req["round"] == 2:
    assert req["history"][0]["status"] == "rejected"
print(json.dumps({"source_sha256": req["source_sha256"], "gap": gap}))""",
    )
    output = tmp_path / "range"
    report = repair(
        SAMPLE,
        output,
        "pass",
        "--width-mm",
        60,
        "--min-font-pt",
        0.1,
        "--gap",
        12,
        "--min-gap",
        4,
        "--proposer",
        tool,
        "--max-rounds",
        2,
    )
    assert [h["status"] for h in report["history"]] == ["rejected", "accepted"]
    assert report["history"][1]["gap"] == 18
    assert_aligned(SAMPLE, output / "revised.cdxml", tmp_path / "ref", 18)

    omitted = repair(
        SAMPLE,
        tmp_path / "omitted",
        "pass",
        "--width-mm",
        60,
        "--min-font-pt",
        0.1,
        "--gap",
        30,
        "--max-rounds",
        1,
    )
    assert omitted["settings"]["max_gap"] == 30

    bad = invoke(
        SCRIPT, SAMPLE, "--output-dir", tmp_path / "bad", "--gap", 20, "--max-gap", 16
    )
    assert bad.returncode == 2 and bad.stderr


def test_validate_proposal_bounds_and_duplicates():
    sha = "a" * 64
    args = _gap_args(gap=12.0, min_gap=4.0, max_gap=24.0)
    assert (
        repair_scheme.validate_proposal(
            {"source_sha256": sha, "gap": 24}, sha, args, [12.0]
        )
        == 24.0
    )
    for bad_gap in (3.9, 24.1, 12.0, 12.0 + 1e-12, True, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            repair_scheme.validate_proposal(
                {"source_sha256": sha, "gap": bad_gap}, sha, args, [12.0]
            )


def test_stale_then_valid_gap(tmp_path):
    tool = write_proposer(
        tmp_path / "gap tool",
        """import json, sys
req = json.load(sys.stdin)
sha = req["source_sha256"]
assert sha == req["inspection"]["source_sha256"] == req["figure"]["source_sha256"]
assert req["settings"]["width_mm"] == 60 and req["settings"]["min_font_pt"] == 6
if req["round"] == 1:
    assert not req["history"]; sha = "0" * 64
else:
    assert [h["status"] for h in req["history"]] == ["rejected"]
print(json.dumps({"source_sha256": sha, "gap": 10}))""",
    )
    output = tmp_path / "retry"
    args = ("--width-mm", 60, "--min-font-pt", 6, "--proposer", tool, "--max-rounds", 2)
    report = repair(SAMPLE, output, "pass", *args)
    first, second = report["history"]
    assert (first["status"], second["status"]) == ("rejected", "accepted")
    assert first["source_sha256"] == second["source_sha256"] == digest(SAMPLE)
    assert report["final"]["minimum_font_pt"] >= 6
    revised = output / "revised.cdxml"
    assert report["final"]["source_sha256"] == digest(revised)
    assert_aligned(SAMPLE, revised, tmp_path / "ref", 10)


def test_unsupported_and_no_candidate_are_unverified(tmp_path):
    raw = SAMPLE.read_bytes()
    stripped = _SNAPSHOT_RE.sub(b"", raw)
    assert stripped != raw
    no_snapshot = tmp_path / "no-snapshot.cdxml"
    no_snapshot.write_bytes(stripped)
    unsupported = repair(
        no_snapshot,
        tmp_path / "unsupported",
        "review",
        "--width-mm",
        60,
        "--min-font-pt",
        6,
        structure_verified=False,
    )
    assert unsupported["stop_reason"] == "unsupported"
    assert unsupported["unsupported_reason"]
    assert not (tmp_path / "unsupported" / "revised.cdxml").exists()

    invalid_tool = write_proposer(
        tmp_path / "invalid.py",
        """import json, sys
req = json.load(sys.stdin)
print(json.dumps({"source_sha256": req["source_sha256"], "gap": 999}))""",
    )
    no_candidate = repair(
        SAMPLE,
        tmp_path / "no-candidate",
        "review",
        "--width-mm",
        60,
        "--min-font-pt",
        6,
        "--proposer",
        invalid_tool,
        "--max-rounds",
        1,
        structure_verified=False,
    )
    assert no_candidate["stop_reason"] == "exhausted"
    assert no_candidate["history"][0]["status"] == "rejected"
    assert not (tmp_path / "no-candidate" / "revised.cdxml").exists()


def test_check_scheme_rejects_ambiguous_groups_and_features():
    state, components, scheme = _sample_fixture()
    left, right = scheme["left_atoms"], scheme["right_atoms"]

    for valid_groups in (
        None,
        [],
        [{"atoms": left, "items": []}, {"atoms": right, "items": []}],
    ):
        candidate = copy.deepcopy(state)
        if valid_groups is not None:
            candidate["groups"] = valid_groups
        assert repair_scheme._check_scheme(candidate, components, True)[1] is None

    bad_groups = [
        {"name": "oops"},
        [{"atoms": left, "items": []}],
        [{"atoms": left[:2], "items": []}, {"atoms": right, "items": []}],
        [{"atoms": [left[0], right[0]], "items": []}, {"atoms": right, "items": []}],
        [{"atoms": left, "items": [["notes", 0]]}, {"atoms": right, "items": []}],
        [{"atoms": left, "items": []}, {"atoms": left, "items": []}],
        [{"atoms": left, "items": [], "extra": 1}, {"atoms": right, "items": []}],
    ]
    for groups in bad_groups:
        candidate = copy.deepcopy(state)
        candidate["groups"] = groups
        _, reason = repair_scheme._check_scheme(candidate, components, True)
        assert reason and "group" in reason.lower()

    for key, value in (
        ("calculation_plan", {"method": "b3lyp"}),
        ("perspective", {"angle": 15}),
        ("perspective", True),
    ):
        candidate = copy.deepcopy(state)
        candidate[key] = value
        _, reason = repair_scheme._check_scheme(candidate, components, True)
        assert reason and key in reason

    assert repair_scheme._check_scheme(state, components, False)[1] is not None


def test_placement_and_arrow_alignment_checks():
    state, _, scheme = _sample_fixture()
    placements = _sample_placements(scheme)
    assert repair_scheme._check_placements(placements, scheme) == 0.0
    assert (
        repair_scheme._check_arrow_alignment(state, 0.0, scheme) is state["arrows"][0]
    )

    swapped = copy.deepcopy(placements)
    swapped[0]["atoms"], swapped[1]["atoms"] = swapped[1]["atoms"], swapped[0]["atoms"]
    with pytest.raises(ValueError):
        repair_scheme._check_placements(swapped, scheme)

    bad_row = copy.deepcopy(placements)
    bad_row[1]["row"] = 1
    with pytest.raises(ValueError):
        repair_scheme._check_placements(bad_row, scheme)

    bad_axis = copy.deepcopy(placements)
    bad_axis[1]["anchor_y"] = 1.0
    with pytest.raises(ValueError):
        repair_scheme._check_placements(bad_axis, scheme)

    inverted_centers = copy.deepcopy(placements)
    inverted_centers[0]["center_x"], inverted_centers[1]["center_x"] = 100.0, -100.0
    with pytest.raises(ValueError):
        repair_scheme._check_placements(inverted_centers, scheme)

    misaligned_arrow = copy.deepcopy(state)
    misaligned_arrow["arrows"][0]["start"][1] = 1.0
    misaligned_arrow["arrows"][0]["end"][1] = 1.0
    with pytest.raises(ValueError):
        repair_scheme._check_arrow_alignment(misaligned_arrow, 0.0, scheme)

    inverted_arrow = copy.deepcopy(state)
    inverted_arrow["arrows"][0]["start"][0] = -200.0
    inverted_arrow["arrows"][0]["end"][0] = -180.0
    with pytest.raises(ValueError):
        repair_scheme._check_arrow_alignment(inverted_arrow, 0.0, scheme)


def test_existing_output_refused(tmp_path):
    sentinel = tmp_path / "revised.cdxml"
    sentinel.write_bytes(b"keep")
    result = invoke(SCRIPT, SAMPLE, "--output-dir", tmp_path)
    assert result.returncode == 2 and result.stderr
    assert sentinel.read_bytes() == b"keep"
    assert not (tmp_path / "report.json").exists()


def test_long_condition_collision_and_shifted_product(tmp_path):
    from chemvas.bootstrap.document_cli_shared import (
        MAX_DOCUMENT_BYTES,
        encode_cli_document,
    )
    from chemvas.domain.document import build_normalized_document_payload
    from chemvas.features.document_files import read_exact_document

    doc = read_exact_document(SAMPLE, max_bytes=MAX_DOCUMENT_BYTES).document
    state = copy.deepcopy(doc.state)
    right_ids = set(range(8, 16))
    for atom_id in right_ids:
        atom = state["model"]["atoms"][str(atom_id)]
        atom["x"] -= 46
        atom["y"] += 23
    for ring in state["ring_fills"]:
        if set(ring["atom_ids"]) <= right_ids:
            ring["points"] = [[x - 46, y + 23] for x, y in ring["points"]]
    arrow = state["arrows"][0]
    arrow["start"][0] += 18
    arrow["end"][0] += 18
    labels = {"above": "MnO_{2}, CH_{2}Cl_{2}", "below": "room temperature"}
    arrow["labels"] = dict(labels)

    source = tmp_path / "colliding-scheme.cdxml"
    source.write_bytes(
        encode_cli_document(
            build_normalized_document_payload(state, doc.payload["version"]),
            max_bytes=MAX_DOCUMENT_BYTES,
        )
    )

    output = tmp_path / "repaired"
    report = repair(source, output, "pass", "--width-mm", 84, "--min-font-pt", 6)
    assert report["initial"]["status"] == "review"
    initial_codes = {issue["code"] for issue in report["initial"]["issues"]}
    assert initial_codes & {"text-bond-overlap", "arrow-structure-overlap"}
    assert report["final"]["status"] == "pass" and not report["final"]["issues"]
    assert report["final"]["minimum_font_pt"] >= 6
    assert math.isclose(report["final"]["width_mm"], 84, abs_tol=0.1)
    assert report["history"]
    accepted = report["history"][-1]
    assert accepted["status"] == "accepted"
    gap = accepted["gap"]
    revised = output / "revised.cdxml"
    assert report["final"]["source_sha256"] == digest(revised)

    assert state_of(revised)["arrows"][0]["labels"] == labels
    assert_aligned(source, revised, tmp_path / "ref", gap, expect_compact=False)


def test_structure_issue_stops_before_spacing(tmp_path):
    request = tmp_path / "request.json"
    request.write_text(
        json.dumps(
            {
                "format": "chemvas-document-composition",
                "version": 1,
                "atoms": [
                    {"id": 0, "element": "C", "x": 0, "y": 0},
                    {
                        "id": 1,
                        "element": "NH2",
                        "x": -17.32,
                        "y": -10,
                        "explicit_label": True,
                    },
                    {"id": 2, "element": "C", "x": 0, "y": 20},
                ],
                "bonds": [
                    {"a": 0, "b": 1, "order": 1, "style": "hash"},
                    {"a": 0, "b": 2, "order": 1},
                ],
            }
        )
    )
    source = tmp_path / "obscured.cdxml"
    cli("compose-document", request, "--output", source)
    output = tmp_path / "out"
    report = repair(
        source, output, "review", "--min-font-pt", 1, structure_verified=False
    )
    assert report["stop_reason"] == "unsupported"
    assert report["unsupported_reason"] == "Spacing cannot change: obscured-bond"
    assert report["history"] == []
    assert not (output / "revised.cdxml").exists()
