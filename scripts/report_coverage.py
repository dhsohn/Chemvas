"""Combine one isolated test run and report line and branch coverage separately."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from coverage import Coverage
from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR

KEPT_REPORTS = 3


def _commit_receipt(root: Path) -> str:
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return "Commit: git unavailable"
    dirty = "dirty" if status.strip() else "clean"
    return f"Commit: {sha}; working tree {dirty}"


def _drop_old_reports(output: Path, reports: Path) -> None:
    """Keep the newest finished reports; each one takes about 70 MB.

    Only ``reports``, the gate's own folder, is cleaned.
    """
    if output.parent != reports:
        return
    finished = []
    for report in reports.glob("check.*"):
        # Another run may be removing the same report.
        with contextlib.suppress(OSError):
            if not report.is_symlink():
                finished.append(((report / "SUMMARY.md").stat().st_mtime_ns, report))
    for _, report in sorted(finished, reverse=True)[KEPT_REPORTS:]:
        if report != output:
            shutil.rmtree(report, ignore_errors=True)


def _write_html(
    data_file: Path, config_file: Path, directory: Path, title: str
) -> None:
    """Build the HTML report from the saved data, which is only read here."""
    coverage = Coverage(config_file=str(config_file), data_file=str(data_file))
    coverage.load()
    coverage.html_report(directory=str(directory), title=title)


def _write_json_and_text(coverage: Coverage, output: Path) -> None:
    coverage.json_report(outfile=str(output / "coverage.json"))
    with (output / "coverage.txt").open("w", encoding="utf-8") as report:
        coverage.report(file=report)


def _write_reports(
    coverage: Coverage, output: Path, config_file: Path, title: str
) -> None:
    """Write all reports, building HTML in one other process unless serial."""
    html = (output / ".coverage", config_file, output / "html", title)
    if os.environ.get("CHECK_JOBS") == "1":
        _write_json_and_text(coverage, output)
        _write_html(*html)
        return
    # Spawn on every platform: this process has loaded Qt, so it must not fork.
    with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
        pending = pool.submit(_write_html, *html)
        try:
            _write_json_and_text(coverage, output)
        finally:
            # Also raises after a failure above, so that neither error is lost.
            pending.result()


def main() -> None:
    output = Path(sys.argv[1]).resolve()
    scope = sys.argv[2]
    outcome = "passed" if sys.argv[3] == "0" else "FAILED (partial execution)"
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    config_file = root / "pyproject.toml"
    coverage = Coverage(
        config_file=str(config_file), data_file=str(output / ".coverage")
    )
    coverage.combine(strict=True)
    coverage.save()
    _write_reports(coverage, output, config_file, scope)
    totals = json.loads((output / "coverage.json").read_text(encoding="utf-8"))[
        "totals"
    ]
    python_version = sys.version.split()[0]
    summary = (
        f"Coverage: {scope}; tests {outcome}\n"
        f"{_commit_receipt(root)}\n"
        f"Python {python_version}; PyQt6 {PYQT_VERSION_STR}; Qt {QT_VERSION_STR}\n\n"
        "| Metric | Covered / total | Percent |\n"
        "| --- | ---: | ---: |\n"
    )
    for label, covered, total in (
        ("Lines", totals["covered_lines"], totals["num_statements"]),
        ("Branches", totals["covered_branches"], totals["num_branches"]),
    ):
        percent = f"{100 * covered / total:.2f}%" if total else "n/a"
        summary += f"| {label} | {covered} / {total} | {percent} |\n"
    summary += (
        "\nHTML Coverage columns combine lines and branches. "
        "Selected test files are not a full-suite baseline.\n"
    )
    (output / "SUMMARY.md").write_text(summary, encoding="utf-8")
    print(summary)
    print(f"[coverage] Reports: {output}")
    _drop_old_reports(output, root / "htmlcov")
    if step_summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(step_summary).open("a", encoding="utf-8") as report:
            report.write(summary + "\n")


if __name__ == "__main__":
    main()
