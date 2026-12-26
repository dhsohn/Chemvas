from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.document_file_helpers import read_payload
from tests.subprocess_support import CHILD_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "run_test_files.sh"


def _runner_command(*files: Path, coverage_dir: Path | None = None) -> list[str]:
    bash = shutil.which("bash")
    assert bash is not None, "The shell gate requires Bash (Git Bash on Windows)"
    return [
        bash,
        RUNNER.as_posix(),
        "--python",
        Path(sys.executable).as_posix(),
        *(["--coverage-dir", coverage_dir.as_posix()] if coverage_dir else []),
        *(path.as_posix() for path in files),
    ]


def _run_runner(
    *files: Path, jobs: str, coverage_dir: Path | None = None
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["CHECK_JOBS"] = jobs

    return subprocess.run(
        _runner_command(*files, coverage_dir=coverage_dir),
        # A checkout and its temporary tests can be on different Windows drives.
        # Keep pytest's root discovery inside the synthetic suite.
        timeout=CHILD_TIMEOUT,
        cwd=files[0].parent,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )


def test_runner_rejects_zero_concurrency() -> None:
    result = _run_runner(Path(__file__), jobs="0")

    assert result.returncode == 2, result.stdout + result.stderr
    assert result.stdout == ""
    assert result.stderr == ("[tests] ERROR: CHECK_JOBS must be a positive integer.\n")


def test_runner_caps_large_concurrency_and_passes_a_skip_with_its_reason(
    tmp_path,
) -> None:
    passing = tmp_path / "test_pass.py"
    passing.write_text(
        "from pathlib import Path\n"
        "def test_pass(request):\n"
        "    assert request.config.rootpath == Path(__file__).parent\n",
        encoding="utf-8",
    )
    skipped = tmp_path / "test_skip.py"
    skipped.write_text(
        "import pytest\n"
        "@pytest.mark.skip(reason='native compiler unavailable')\n"
        "def test_native():\n    assert False\n",
        encoding="utf-8",
    )

    result = _run_runner(passing, skipped, jobs="18446744073709551616")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "[tests] 2 files, 8 at a time" in result.stdout
    assert "1 skipped" in result.stdout
    assert "native compiler unavailable" in result.stdout


@pytest.mark.parametrize(
    ("jobs", "expected"), [("2", ["c", "b", "a"]), ("1", ["a", "c", "b"])]
)
def test_runner_starts_larger_files_first_unless_serial(
    tmp_path, jobs, expected
) -> None:
    files = []
    for name, padding in (("a", 0), ("c", 500), ("b", 50)):
        file = tmp_path / f"test_with space_{name}.py"
        # The runner numbers temporary directories in the order of its queue.
        file.write_text(
            "from pathlib import Path\n"
            "def test_order(request):\n"
            "    base = Path(request.config.option.basetemp).name\n"
            f"    Path({str(tmp_path)!r}, base + '.txt').write_text({name!r})\n"
            + "#"
            * padding,
            encoding="utf-8",
        )
        files.append(file)
    missing = tmp_path / "test_missing.py"

    result = _run_runner(*files, missing, jobs=jobs)

    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stdout.count("1 passed") == 3
    assert f"FAILED {missing.as_posix()}" in result.stderr
    queue = [tmp_path / f"tmp-{index}.txt" for index in range(3)]
    assert [entry.read_text(encoding="utf-8") for entry in queue] == expected


def test_runner_keeps_recursive_path_failure_logs_distinct(tmp_path) -> None:
    nested = tmp_path / "tests" / "a" / "test_b.py"
    flat = tmp_path / "tests" / "a_test_b.py"
    nested.parent.mkdir(parents=True)
    nested.write_text(
        "def test_nested():\n    assert False, 'nested-marker'\n", encoding="utf-8"
    )
    flat.write_text(
        "def test_flat():\n    assert False, 'flat-marker'\n", encoding="utf-8"
    )

    # Both at once. The runner prints a log as soon as its file fails, so
    # nested and flat sharing one log name shows only while both run.
    result = _run_runner(nested, flat, jobs="2")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "nested-marker" in result.stderr
    assert "flat-marker" in result.stderr


def test_runner_isolates_and_cleans_parallel_temporary_directories(tmp_path) -> None:
    files = []
    for index in range(2):
        test = tmp_path / f"test_temp_{index}.py"
        report = tmp_path / f"root-{index}.txt"
        test.write_text(
            "from pathlib import Path\n"
            "def test_temp(tmp_path, request):\n"
            "    base = request.config.option.basetemp\n"
            "    assert base is not None, 'shared pytest cleanup must be disabled'\n"
            "    assert tmp_path.is_relative_to(Path(base).resolve())\n"
            f"    Path({str(report)!r}).write_text(str(Path(base).resolve()))\n",
            encoding="utf-8",
        )
        files.append(test)

    result = _run_runner(*files, jobs="2")

    assert result.returncode == 0, result.stdout + result.stderr
    roots = [Path((tmp_path / f"root-{i}.txt").read_text()) for i in range(2)]
    assert roots[0] != roots[1]
    assert all(not root.exists() for root in roots)


def test_runner_retains_native_stderr_and_exit_code_after_abrupt_exit(tmp_path) -> None:
    crash = tmp_path / "test_crash.py"
    passing = tmp_path / "test_pass.py"
    crash.write_text(
        "import os\n"
        "def test_crash():\n"
        "    os.write(2, b'native-crash-detail\\n')\n"
        "    os._exit(27)\n",
        encoding="utf-8",
    )
    passing.write_text("def test_pass():\n    assert True\n", encoding="utf-8")

    # The crash is the only failing file, so it alone must fail the run; the
    # passing file queued behind it shows that the run goes on after a failure.
    result = _run_runner(crash, passing, jobs="1")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "native-crash-detail" in result.stderr
    assert "pytest exit code: 27" in result.stderr
    assert f"[tests] {passing.as_posix()}: 1 passed" in result.stdout


def test_runner_reports_failure_while_another_file_is_still_running(tmp_path) -> None:
    failing = tmp_path / "test_failure.py"
    waiting = tmp_path / "test_waiting.py"
    started = tmp_path / "started"
    release = tmp_path / "release"
    failing.write_text(
        "def test_failure():\n    assert False, 'immediate-failure-detail'\n",
        encoding="utf-8",
    )
    waiting.write_text(
        "import time\nfrom pathlib import Path\n"
        "def test_waiting():\n"
        f"    Path({started.as_posix()!r}).touch()\n"
        f"    deadline = time.monotonic() + {2 * CHILD_TIMEOUT}\n"
        f"    while not Path({release.as_posix()!r}).exists():\n"
        "        assert time.monotonic() < deadline\n"
        "        time.sleep(0.01)\n",
        encoding="utf-8",
    )
    log = tmp_path / "stderr.log"
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            _runner_command(failing, waiting),
            cwd=tmp_path,
            env={**os.environ, "CHECK_JOBS": "2"},
            stdout=subprocess.DEVNULL,
            stderr=output,
        )
        visible_while_running = False
        try:
            deadline = time.monotonic() + CHILD_TIMEOUT
            while process.poll() is None and time.monotonic() < deadline:
                if started.exists() and "immediate-failure-detail" in log.read_text():
                    visible_while_running = True
                    break
                time.sleep(0.01)
        finally:
            release.touch()
            try:
                process.wait(timeout=CHILD_TIMEOUT)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
    assert visible_while_running, log.read_text()
    assert process.returncode == 1


@pytest.mark.parametrize("fail", [False, True])
def test_coverage_keeps_child_execution_and_reports_failed_runs(tmp_path, fail):
    test = tmp_path / "test_child.py"
    child = (
        f"import sys; sys.path.insert(0, {str(ROOT / 'app')!r}); "
        "from chemvas.bootstrap.application import main; "
        "sys.argv = ['chemvas', '--version']; main()"
    )
    test.write_text(
        "import subprocess, sys\n"
        "def test_child():\n"
        f"    result = subprocess.run([sys.executable, '-I', '-c', {child!r}], "
        f"capture_output=True, text=True, check=True, timeout={CHILD_TIMEOUT})\n"
        "    assert result.stdout.startswith('chemvas ')\n"
        + ("    assert False, 'measured-failure'\n" if fail else ""),
        encoding="utf-8",
    )
    output = tmp_path / "coverage"
    # One case builds the reports in parallel, the other serially.
    jobs = "1" if fail else "2"
    result = _run_runner(test, jobs=jobs, coverage_dir=output)
    assert result.returncode == (1 if fail else 0), result.stdout + result.stderr
    if fail:
        assert "measured-failure" in result.stderr
    step_summary = tmp_path / "job-summary.md"
    step_summary.write_text("Earlier step\n", encoding="utf-8")
    # The reporter imports no application code, so an outer gate's coverage
    # startup would only slow it and its worker down.
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in ("COVERAGE_PROCESS_CONFIG", "COVERAGE_PROCESS_START")
    }
    environment.update(CHECK_JOBS=jobs, GITHUB_STEP_SUMMARY=str(step_summary))
    report = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/report_coverage.py"),
            str(output),
            "Selected synthetic test",
            str(result.returncode),
        ],
        timeout=CHILD_TIMEOUT,
        capture_output=True,
        text=True,
        env=environment,
        check=True,
    )
    assert ("FAILED (partial execution)" if fail else "tests passed") in report.stdout
    summary = (output / "SUMMARY.md").read_text(encoding="utf-8")
    assert "RDKit" not in summary
    assert "Commit:" in summary
    assert "working tree" in summary
    assert re.search(r"(?m)^Python \S+; PyQt6 \S+; Qt \S+$", summary)
    data = read_payload((output / "coverage.json").read_text())
    files = {Path(name).as_posix(): info for name, info in data["files"].items()}
    assert set(files) == {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "app/chemvas").rglob("*.py")
    }
    assert (
        files["app/chemvas/bootstrap/application.py"]["functions"]["main"]["summary"][
            "covered_lines"
        ]
        > 0
    )
    assert (
        files["app/chemvas/ui/canvas/canvas_move_controller.py"]["summary"][
            "covered_lines"
        ]
        == 0
    )
    assert data["meta"]["branch_coverage"]
    html = (output / "html/index.html").read_text(encoding="utf-8")
    assert "Selected synthetic test" in html
    text = (output / "coverage.txt").read_text(encoding="utf-8").replace("\\", "/")
    assert "app/chemvas/bootstrap/application.py" in text
    assert re.search(r"(?m)^TOTAL\s", text)
    assert step_summary.read_text().startswith("Earlier step\nCoverage:")
    assert summary in step_summary.read_text()


def test_only_the_newest_finished_reports_are_kept(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "report_coverage", ROOT / "scripts" / "report_coverage.py"
    )
    reporter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reporter)
    for number in range(5):
        report = tmp_path / f"check.{number}"
        (report / "html").mkdir(parents=True)
        summary = report / "SUMMARY.md"
        summary.touch()
        os.utime(summary, (number, number))
    # A run without a summary may still be going, and other files are not ours.
    (tmp_path / "check.running").mkdir()
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "SUMMARY.md").touch()

    before = sorted(tmp_path.iterdir())
    reporter._drop_old_reports(tmp_path / "check.0", tmp_path / "elsewhere")
    assert sorted(tmp_path.iterdir()) == before

    reporter._drop_old_reports(tmp_path / "check.0", tmp_path)

    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "check.0",
        "check.2",
        "check.3",
        "check.4",
        "check.running",
        "notes",
    ]
