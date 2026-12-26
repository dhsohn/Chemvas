from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.subprocess_support import CHILD_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "examples/publication_preflight.py"
SAMPLE = ROOT / "examples" / "first-scheme.cdxml"


def _cli_env() -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": str(ROOT / "app")}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_finite_number(value: object) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _run_preflight(*args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, SCRIPT, *(str(arg) for arg in args)],
        cwd=ROOT,
        env=_cli_env(),
        capture_output=True,
        text=True,
        check=False,
        timeout=CHILD_TIMEOUT,
    )


def _assert_report_envelope(
    output_dir: Path,
    result: subprocess.CompletedProcess[str],
) -> dict:
    report_path = output_dir / "report.json"
    assert report_path.is_file(), "missing expected output: report.json"

    stdout_report = json.loads(result.stdout)
    file_report = json.loads(report_path.read_text(encoding="utf-8"))
    assert stdout_report == file_report
    assert isinstance(stdout_report["settings"], dict)
    assert isinstance(stdout_report["counts"], dict)
    assert isinstance(stdout_report["figures"], list)
    return stdout_report


def _assert_svg_artifact(output_dir: Path, relative_svg: object) -> Path:
    assert isinstance(relative_svg, str) and relative_svg
    svg_rel = Path(relative_svg)
    assert not svg_rel.is_absolute(), f"svg path must be relative: {relative_svg}"
    svg_path = (output_dir / svg_rel).resolve()
    assert svg_path.is_relative_to(output_dir.resolve())
    assert svg_path.is_file(), f"missing expected svg: {relative_svg}"
    assert "<svg" in svg_path.read_text(encoding="utf-8")
    return svg_path


def _parse_svg_mm_attr(root: ET.Element, attr: str) -> float:
    raw = root.attrib.get(attr)
    assert isinstance(raw, str), f"missing SVG root {attr!r} attribute"
    value_str = raw.strip()
    assert value_str.endswith("mm"), (
        f"expected SVG root {attr!r} attribute in mm, got {raw!r}"
    )
    value = float(value_str[:-2].strip())
    assert math.isfinite(value) and value > 0
    return value


def _svg_root_dimensions_mm(svg_path: Path) -> tuple[float, float]:
    root = ET.parse(svg_path).getroot()
    assert root.tag == "svg" or root.tag.endswith("}svg"), (
        f"unexpected SVG root tag: {root.tag!r}"
    )
    return _parse_svg_mm_attr(root, "width"), _parse_svg_mm_attr(root, "height")


def _issue_codes(figure: dict) -> set[str]:
    issues = figure["issues"]
    assert isinstance(issues, list)
    codes: set[str] = set()
    for issue in issues:
        assert isinstance(issue, dict)
        assert isinstance(issue["code"], str)
        codes.add(issue["code"])
    return codes


def _assert_valid_figure_common(
    output_dir: Path,
    figure: dict,
    *,
    expected_source: Path,
    expected_sha256: str,
) -> Path:
    assert (ROOT / figure["source"]).resolve() == expected_source.resolve()
    assert figure["source_sha256"] == expected_sha256
    assert _is_finite_number(figure["height_mm"])
    assert figure["height_mm"] > 0
    return _assert_svg_artifact(output_dir, figure["svg"])


def test_publication_preflight_valid_passes_and_preserves_source(
    tmp_path: Path,
) -> None:
    original_bytes = SAMPLE.read_bytes()
    original_sha256 = hashlib.sha256(original_bytes).hexdigest()
    output_dir = tmp_path / "valid-out"

    result = _run_preflight(SAMPLE, "--output-dir", output_dir, "--min-font-pt", "1")

    assert result.returncode == 0, result.stderr
    report = _assert_report_envelope(output_dir, result)
    assert report["settings"] == {
        "width_mm": 84.0,
        "min_font_pt": 1.0,
        "max_height_mm": None,
    }
    assert report["counts"] == {"pass": 1, "review": 0, "error": 0}
    assert len(report["figures"]) == 1

    figure = report["figures"][0]
    assert figure["status"] == "pass"
    svg_path = _assert_valid_figure_common(
        output_dir,
        figure,
        expected_source=SAMPLE,
        expected_sha256=original_sha256,
    )
    svg_width_mm, svg_height_mm = _svg_root_dimensions_mm(svg_path)
    assert _is_finite_number(figure["width_mm"])
    assert figure["width_mm"] == pytest.approx(svg_width_mm, rel=0, abs=1e-2)
    assert figure["height_mm"] == pytest.approx(svg_height_mm, rel=0, abs=1e-2)
    assert {"font-too-small", "too-tall"}.isdisjoint(_issue_codes(figure))
    min_font = figure["minimum_font_pt"]
    assert min_font is None or (_is_finite_number(min_font) and min_font >= 1.0)
    assert SAMPLE.read_bytes() == original_bytes


def test_publication_preflight_mixed_batch_continues_and_separates_svgs(
    tmp_path: Path,
) -> None:
    original_bytes = SAMPLE.read_bytes()
    original_sha256 = hashlib.sha256(original_bytes).hexdigest()

    corrupt = tmp_path / "corrupt.cdxml"
    corrupt_bytes = b"<not-valid-cdxml"
    corrupt.write_bytes(corrupt_bytes)

    dup_dir = tmp_path / "duplicate"
    dup_dir.mkdir()
    dup_copy = dup_dir / SAMPLE.name
    dup_copy.write_bytes(original_bytes)

    output_dir = tmp_path / "mixed-out"

    result = _run_preflight(
        corrupt,
        SAMPLE,
        dup_copy,
        "--output-dir",
        output_dir,
        "--min-font-pt",
        "1",
    )

    assert result.returncode == 2, result.stderr
    report = _assert_report_envelope(output_dir, result)
    assert report["settings"] == {
        "width_mm": 84.0,
        "min_font_pt": 1.0,
        "max_height_mm": None,
    }
    assert report["counts"] == {"pass": 2, "review": 0, "error": 1}
    assert len(report["figures"]) == 3

    error_figure, first_valid, second_valid = report["figures"]
    assert error_figure["status"] == "error"

    assert first_valid["status"] == "pass"
    first_svg = _assert_valid_figure_common(
        output_dir,
        first_valid,
        expected_source=SAMPLE,
        expected_sha256=original_sha256,
    )
    assert {"font-too-small", "too-tall"}.isdisjoint(_issue_codes(first_valid))

    assert second_valid["status"] == "pass"
    second_svg = _assert_valid_figure_common(
        output_dir,
        second_valid,
        expected_source=dup_copy,
        expected_sha256=original_sha256,
    )
    assert {"font-too-small", "too-tall"}.isdisjoint(_issue_codes(second_valid))

    assert first_valid["svg"] != second_valid["svg"]
    assert first_svg != second_svg
    assert corrupt.read_bytes() == corrupt_bytes
    assert SAMPLE.read_bytes() == original_bytes
    assert dup_copy.read_bytes() == original_bytes


def test_publication_preflight_forces_font_and_height_review(tmp_path: Path) -> None:
    original_bytes = SAMPLE.read_bytes()
    original_sha256 = _sha256(SAMPLE)
    output_dir = tmp_path / "review-out"

    result = _run_preflight(
        SAMPLE,
        "--output-dir",
        output_dir,
        "--min-font-pt",
        "100",
        "--max-height-mm",
        "1",
    )

    assert result.returncode == 1, result.stderr
    report = _assert_report_envelope(output_dir, result)
    assert report["settings"] == {
        "width_mm": 84.0,
        "min_font_pt": 100.0,
        "max_height_mm": 1.0,
    }
    assert report["counts"] == {"pass": 0, "review": 1, "error": 0}
    assert len(report["figures"]) == 1

    figure = report["figures"][0]
    assert figure["status"] == "review"
    assert figure["font_readability_status"] == "below-minimum"
    _assert_valid_figure_common(
        output_dir,
        figure,
        expected_source=SAMPLE,
        expected_sha256=original_sha256,
    )
    codes = _issue_codes(figure)
    assert "font-too-small" in codes
    assert "too-tall" in codes

    font_issue = next(
        issue for issue in figure["issues"] if issue["code"] == "font-too-small"
    )
    assert font_issue.get("minimum_witness") is not None

    min_font = figure["minimum_font_pt"]
    assert _is_finite_number(min_font)
    assert 0 < min_font < 100
    assert figure["height_mm"] > 1
    assert SAMPLE.read_bytes() == original_bytes


def test_publication_preflight_refuses_existing_output_dir(tmp_path: Path) -> None:
    original_bytes = SAMPLE.read_bytes()
    output_dir = tmp_path / "existing-out"
    output_dir.mkdir()
    sentinel = output_dir / "keep.txt"
    sentinel.write_text("do not overwrite\n", encoding="utf-8")
    before = {path.name: path.read_bytes() for path in output_dir.iterdir()}

    result = _run_preflight(SAMPLE, "--output-dir", output_dir)

    assert result.returncode == 2
    assert result.stderr.strip()
    assert {path.name: path.read_bytes() for path in output_dir.iterdir()} == before
    assert not (output_dir / "report.json").exists()
    assert SAMPLE.read_bytes() == original_bytes


@pytest.mark.parametrize("option", ["--width-mm", "--min-font-pt", "--max-height-mm"])
def test_publication_preflight_rejects_nan_settings(
    tmp_path: Path,
    option: str,
) -> None:
    output_dir = tmp_path / "nan-out"

    result = _run_preflight(SAMPLE, "--output-dir", output_dir, option, "NaN")

    assert result.returncode == 2
    assert result.stderr.strip()
    assert not (output_dir / "report.json").exists()
    assert not output_dir.exists() or list(output_dir.iterdir()) == []


def test_publication_preflight_extreme_min_font_pt_reviews_without_crash(
    tmp_path: Path,
) -> None:
    original_sha256 = _sha256(SAMPLE)
    output_dir = tmp_path / "extreme-font-out"

    result = _run_preflight(
        SAMPLE,
        "--output-dir",
        output_dir,
        "--min-font-pt",
        "1e308",
    )

    assert result.returncode == 1, result.stderr
    report = _assert_report_envelope(output_dir, result)
    assert report["counts"] == {"pass": 0, "review": 1, "error": 0}
    assert len(report["figures"]) == 1

    figure = report["figures"][0]
    assert figure["status"] == "review"
    assert figure["font_readability_status"] == "below-minimum"
    _assert_valid_figure_common(
        output_dir,
        figure,
        expected_source=SAMPLE,
        expected_sha256=original_sha256,
    )
    assert "font-too-small" in _issue_codes(figure)
    font_issue = next(
        issue for issue in figure["issues"] if issue["code"] == "font-too-small"
    )
    assert "estimated_width_mm" in font_issue
    assert font_issue["estimated_width_mm"] is None


def test_publication_preflight_reviews_drawing_warnings_with_guidance(
    tmp_path: Path,
) -> None:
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
                    {"a": 0, "b": 1, "order": 1, "style": "wedge"},
                    {"a": 0, "b": 2, "order": 1},
                ],
            }
        ),
        encoding="utf-8",
    )
    source = tmp_path / "obscured.cdxml"
    composed = subprocess.run(
        [sys.executable, "-m", "chemvas", "compose-document", str(request)]
        + ["--output", str(source)],
        cwd=ROOT,
        env=_cli_env(),
        capture_output=True,
        text=True,
        check=False,
        timeout=CHILD_TIMEOUT,
    )
    assert composed.returncode == 0, composed.stderr
    output_dir = tmp_path / "drawing-out"

    result = _run_preflight(source, "--output-dir", output_dir, "--min-font-pt", "1")

    assert result.returncode == 1, result.stderr
    report = _assert_report_envelope(output_dir, result)
    assert report["counts"] == {"pass": 0, "review": 1, "error": 0}
    (figure,) = report["figures"]
    assert figure["status"] == "review"
    (issue,) = figure["issues"]
    assert issue["code"] == "obscured-bond"
    assert issue["items"] == [
        {"kind": "atom", "id": 1},
        {"kind": "bond", "atom_ids": [0, 1]},
    ]
    assert "H2N or HO" in issue["guidance"]
    assert issue["guidance"].endswith("Re-run check-layout after editing.")
