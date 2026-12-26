from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.subprocess_support import CHILD_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "examples/preview_patch.py"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CLEAN_OPERATIONS = [
    {"op": "update_atom", "atom_id": 1, "changes": {"element": "O"}},
    {
        "op": "update_bond",
        "a": 0,
        "b": 1,
        "changes": {"order": 2, "style": "double"},
    },
]
WARNING_OPERATIONS = [
    {
        "op": "add_note",
        "note_index": 0,
        "note": {
            "x": 0.0,
            "y": 60.0,
            "text": "Overlap A",
            "style": {"font_size": 12, "color": "#000000"},
        },
    },
    {
        "op": "add_note",
        "note_index": 1,
        "note": {
            "x": 0.0,
            "y": 60.0,
            "text": "Overlap B",
            "style": {"font_size": 12, "color": "#000000"},
        },
    },
]


def _cli_env() -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": str(ROOT / "app")}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, payload: object) -> Path:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def _run_cli(*args: object) -> dict:
    result = subprocess.run(
        [sys.executable, "-m", "chemvas", *(str(arg) for arg in args)],
        cwd=ROOT,
        env=_cli_env(),
        capture_output=True,
        text=True,
        check=False,
        timeout=CHILD_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    return json.loads(result.stdout)


def _run_preview(
    source: Path,
    patch: Path,
    output_dir: Path,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            SCRIPT,
            str(source),
            str(patch),
            "--output-dir",
            str(output_dir),
        ],
        cwd=ROOT,
        env=_cli_env(),
        capture_output=True,
        text=True,
        check=False,
        timeout=CHILD_TIMEOUT,
    )


def _patch_payload(source_sha256: str, operations: list[dict[str, object]]) -> dict:
    return {
        "format": "chemvas-graph-patch",
        "version": 1,
        "source_sha256": source_sha256,
        "operations": operations,
    }


def _assert_preview_outputs(
    output_dir: Path,
    result: subprocess.CompletedProcess[str],
    *,
    expected_status: str,
    source_sha256: str,
) -> dict:
    revised = output_dir / "revised.cdxml"
    before_png = output_dir / "before.png"
    after_png = output_dir / "after.png"
    report_path = output_dir / "report.json"

    for artifact in (revised, before_png, after_png, report_path):
        assert artifact.is_file(), f"missing expected output: {artifact.name}"

    before_bytes = before_png.read_bytes()
    after_bytes = after_png.read_bytes()
    assert before_bytes.startswith(PNG_SIGNATURE)
    assert after_bytes.startswith(PNG_SIGNATURE)
    assert before_bytes != after_bytes

    stdout_report = json.loads(result.stdout)
    file_report = json.loads(report_path.read_text(encoding="utf-8"))
    assert stdout_report == file_report

    revised_sha256 = _sha256(revised)
    assert revised_sha256 != source_sha256
    assert stdout_report["status"] == expected_status
    assert stdout_report["source_sha256"] == source_sha256
    assert stdout_report["revised_sha256"] == revised_sha256
    assert isinstance(stdout_report["layout"], dict)
    return stdout_report


@pytest.fixture(scope="module")
def source_document(tmp_path_factory):
    directory = tmp_path_factory.mktemp("preview_patch_source")
    manifest = _write_json(
        directory / "source.composition.json",
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "C", "x": 0.0, "y": 0.0},
                {"id": 1, "element": "C", "x": 40.0, "y": 0.0},
            ],
            "bonds": [{"a": 0, "b": 1, "order": 1, "style": "single"}],
        },
    )
    source = directory / "source.cdxml"
    _run_cli("compose-document", manifest, "--output", source)
    raw = source.read_bytes()
    return source, raw, hashlib.sha256(raw).hexdigest()


def test_preview_patch_clean_writes_preview_and_report(source_document, tmp_path):
    source, source_bytes, source_sha256 = source_document
    patch = _write_json(
        tmp_path / "clean.patch.json",
        _patch_payload(source_sha256, CLEAN_OPERATIONS),
    )
    output_dir = tmp_path / "clean-out"

    result = _run_preview(source, patch, output_dir)

    assert result.returncode == 0, result.stderr
    report = _assert_preview_outputs(
        output_dir,
        result,
        expected_status="clean",
        source_sha256=source_sha256,
    )
    layout = report["layout"]
    assert layout["ok"] is True
    assert layout["warning_count"] == 0
    if "source_sha256" in layout:
        assert layout["source_sha256"] == report["revised_sha256"]
    if "warnings" in layout:
        assert layout["warnings"] == []

    inspected = _run_cli("inspect-document", output_dir / "revised.cdxml")
    assert inspected["source_sha256"] == report["revised_sha256"]
    atoms_by_id = {atom["id"]: atom for atom in inspected["atoms"]}
    assert atoms_by_id[1]["element"] == "O"
    assert inspected["bonds"][0]["order"] == 2
    assert inspected["bonds"][0]["style"] == "double"
    assert source.read_bytes() == source_bytes


def test_preview_patch_warnings_exits_one_and_still_writes_preview(
    source_document, tmp_path
):
    source, source_bytes, source_sha256 = source_document
    patch = _write_json(
        tmp_path / "warning.patch.json",
        _patch_payload(source_sha256, WARNING_OPERATIONS),
    )
    output_dir = tmp_path / "warning-out"

    result = _run_preview(source, patch, output_dir)

    assert result.returncode == 1, result.stderr
    report = _assert_preview_outputs(
        output_dir,
        result,
        expected_status="warnings",
        source_sha256=source_sha256,
    )
    layout = report["layout"]
    assert layout["ok"] is False
    assert layout["warning_count"] >= 1
    if "source_sha256" in layout:
        assert layout["source_sha256"] == report["revised_sha256"]
    if "warnings" in layout:
        assert len(layout["warnings"]) == layout["warning_count"]

    inspected = _run_cli("inspect-document", output_dir / "revised.cdxml")
    assert inspected["source_sha256"] == report["revised_sha256"]
    assert inspected["note_count"] == 2
    assert source.read_bytes() == source_bytes


def test_preview_patch_refuses_stale_digest(source_document, tmp_path):
    source, source_bytes, source_sha256 = source_document
    stale_sha256 = hashlib.sha256(b"stale-source").hexdigest()
    assert stale_sha256 != source_sha256
    patch = _write_json(
        tmp_path / "stale.patch.json",
        _patch_payload(stale_sha256, CLEAN_OPERATIONS),
    )
    output_dir = tmp_path / "stale-out"

    result = _run_preview(source, patch, output_dir)

    assert result.returncode == 2
    assert result.stdout.strip() == ""
    assert result.stderr.strip()
    assert not (output_dir / "report.json").exists()
    assert not (output_dir / "revised.cdxml").exists()
    assert not (output_dir / "after.png").exists()
    assert source.read_bytes() == source_bytes


def test_preview_patch_refuses_existing_output_dir(source_document, tmp_path):
    source, source_bytes, source_sha256 = source_document
    patch = _write_json(
        tmp_path / "valid.patch.json",
        _patch_payload(source_sha256, CLEAN_OPERATIONS),
    )
    output_dir = tmp_path / "existing-out"
    output_dir.mkdir()
    sentinel = output_dir / "keep.txt"
    sentinel.write_text("do not overwrite\n", encoding="utf-8")
    before = {path.name: path.read_bytes() for path in output_dir.iterdir()}

    result = _run_preview(source, patch, output_dir)

    assert result.returncode == 2
    assert result.stdout.strip() == ""
    assert result.stderr.strip()
    assert {path.name: path.read_bytes() for path in output_dir.iterdir()} == before
    assert not (output_dir / "report.json").exists()
    assert source.read_bytes() == source_bytes
