import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.subprocess_support import CHILD_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples/first-scheme.cdxml"
SCRIPT = ROOT / "examples/repair_figure.py"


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


@pytest.fixture(scope="module")
def collision(tmp_path_factory):
    directory = tmp_path_factory.mktemp("collision")
    source = directory / "collision.cdxml"
    patch = directory / "notes.json"
    style = {"font_size": 12, "color": "#000000"}
    operations = [
        dict(
            op="add_note", note_index=i, note=dict(x=-152, y=31, text=text, style=style)
        )
        for i, text in enumerate(("1a", "2a"))
    ]
    patch.write_text(
        json.dumps(
            {
                "format": "chemvas-graph-patch",
                "version": 1,
                "source_sha256": digest(SAMPLE),
                "operations": operations,
            }
        )
    )
    cli("apply-patch", SAMPLE, patch, "--output", source)
    return source


def repair(source, output, status, *args, minimum=1):
    before = digest(source)
    result = invoke(
        SCRIPT, source, "--output-dir", output, "--min-font-pt", minimum, *args
    )
    assert result.returncode == {"pass": 0, "review": 1, "error": 2}[status], (
        result.stderr or result.stdout
    )
    report = json.loads(result.stdout)
    assert report == json.loads((output / "report.json").read_text())
    assert report["status"] == status
    assert report["initial"]["source_sha256"] == before
    assert report["structure_verified"] is (status != "error")
    if status != "error":
        assert digest(source) == before
    return report


def proposer(directory, body):
    if os.name != "posix":
        pytest.skip("Executable Python scripts require POSIX")
    path = directory / "proposal tool"
    path.write_text(f"""#!{sys.executable}
import json, sys
from pathlib import Path

request = json.load(sys.stdin)
inspection = request["inspection"]
assert inspection["source_sha256"] == request["figure"]["source_sha256"]
assert request["allowed_note_indices"] == [0, 1]
assert request["settings"]["min_font_pt"] == 1
move = dict(op="move_note", note_index=1, x=-130, y=31)
{body}
print(json.dumps(dict(format="chemvas-graph-patch", version=1,
                      source_sha256=inspection["source_sha256"], operations=[move])))
""")
    path.chmod(0o700)
    return path


def test_default_move(collision, tmp_path):
    output = tmp_path / "default"
    report = repair(collision, output, "pass")
    assert report["initial"]["issues"][0]["code"] == "text-text-overlap"
    assert report["final"]["issues"] == []
    revised = output / "revised.cdxml"
    assert report["final"]["source_sha256"] == digest(revised)
    before = cli("inspect-document", collision)
    after = cli("inspect-document", revised)
    assert before["atoms"] == after["atoms"]
    assert before["bonds"] == after["bonds"]
    positions = [
        (n["x"], n["y"]) if "x" in n else tuple(n["position"]) for n in after["notes"]
    ]
    assert positions == [(-152, 31), (-130, 31)]
    assert repair(revised, tmp_path / "clean", "pass")["history"] == []
    assert not (tmp_path / "clean/revised.cdxml").exists()


def test_retry_uses_feedback(collision, tmp_path):
    tool = proposer(
        tmp_path,
        """
if request["round"] == 1:
    assert not request["history"]
    move["x"] = -151
else:
    rejected, = request["history"]
    assert rejected["reason"]
    assert rejected["rejected_issues"][0]["code"] == "text-text-overlap"
""",
    )
    output = tmp_path / "retry"
    report = repair(collision, output, "pass", "--proposer", tool, "--max-rounds", 2)
    first, second = report["history"]
    assert (first["status"], second["status"]) == ("rejected", "accepted")
    assert first["source_sha256"] == second["source_sha256"] == digest(collision)
    assert digest(output / "revised.cdxml") == report["revised_sha256"]


def test_disallowed_patch(collision, tmp_path):
    tool = proposer(
        tmp_path, 'move = dict(op="update_atom", atom_id=7, changes={"element":"N"})'
    )
    output = tmp_path / "bad"
    report = repair(collision, output, "review", "--proposer", tool, "--max-rounds", 1)
    assert "move_note" in report["history"][0]["reason"]
    assert report["initial"] == report["final"]
    assert not (output / "revised.cdxml").exists()


def test_source_change_fails_closed(collision, tmp_path):
    source = tmp_path / "copy.cdxml"
    source.write_bytes(collision.read_bytes())
    tool = proposer(tmp_path, f"Path({str(source)!r}).write_bytes(b'changed')")
    output = tmp_path / "changed"
    report = repair(source, output, "error", "--proposer", tool)
    assert "Changed" in report["error"]
    assert not (output / "revised.cdxml").exists()


def test_unsupported(tmp_path):
    output = tmp_path / "font"
    report = repair(SAMPLE, output, "review", minimum=100)
    assert report["history"] == []
    assert "font-too-small" in {i["code"] for i in report["final"]["issues"]}
    assert not (output / "revised.cdxml").exists()


def test_existing_directory(tmp_path):
    sentinel = tmp_path / "revised.cdxml"
    sentinel.write_bytes(b"keep")
    result = invoke(SCRIPT, SAMPLE, "--output-dir", tmp_path)
    assert result.returncode == 2 and result.stderr
    assert sentinel.read_bytes() == b"keep"
    assert not (tmp_path / "report.json").exists()


@pytest.fixture(scope="module")
def obscured(tmp_path_factory):
    # An explicit left-hand NH2 hides nearly all of its own wedge.
    directory = tmp_path_factory.mktemp("obscured")
    request = directory / "request.json"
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
                    {"a": 0, "b": 1, "order": 1, "style": "wedge"},
                    {"a": 0, "b": 2, "order": 1},
                ],
            }
        )
    )
    source = directory / "obscured.cdxml"
    cli("compose-document", request, "--output", source)
    return source


def test_structure_issue_is_reviewed_without_rounds(obscured, tmp_path):
    output = tmp_path / "obscured"
    report = repair(obscured, output, "review")
    assert report["stop_reason"] == "unsupported"
    assert report["history"] == []
    (issue,) = report["final"]["issues"]
    assert issue["code"] == "obscured-bond"
    assert "H2N or HO" in issue["guidance"]
    assert not (output / "revised.cdxml").exists()
