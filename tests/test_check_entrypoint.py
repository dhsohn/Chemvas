"""The local gate discovers each test path intact on the host shell."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.document_file_helpers import read_payload
from tests.subprocess_support import CHILD_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
_PROBE_TESTS = [
    "tests/test_root.py",
    "tests/test_cdxml_document.py",
    "tests/test_cdxml_native_atom_labels.py",
    "tests/nested folder/test_nested.py",
    "tests/test_note_formatting_workflows.py",
    "tests/test_note_appearance_workflows.py",
    "tests/test_gui_smoke.py",
    "tests/test_native_document_editability.py",
    "tests/test_session_recovery_integration.py",
]
# The files each host runs on its native backend, one at a time.
_NATIVE = {
    "darwin": (
        "cocoa",
        {
            "test_note_formatting_workflows.py",
            "test_note_appearance_workflows.py",
            "test_native_document_editability.py",
            "test_session_recovery_integration.py",
        },
    ),
    "win32": (
        "windows",
        {
            "test_gui_smoke.py",
            "test_cdxml_document.py",
            "test_cdxml_native_atom_labels.py",
            "test_note_formatting_workflows.py",
            "test_note_appearance_workflows.py",
            "test_native_document_editability.py",
            "test_session_recovery_integration.py",
        },
    ),
}


def _run_probe_gate(tmp_path, platform, failing=None, *, arguments=()):
    """Run the gate on the probe tree; return its result and pytest calls."""
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("the shell gate requires Bash")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ("check.sh", "run_test_files.sh"):
        shutil.copyfile(ROOT / "scripts" / name, scripts / name)
    workflow = tmp_path / ".github" / "workflows" / "ci.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text("jobs: {}\n", encoding="utf-8")
    for name in _PROBE_TESTS:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    output = tmp_path / "observed"
    output.mkdir()
    interpreter = tmp_path / "python-probe"
    probe = tmp_path / "python_probe.py"
    probe.write_text(
        "import json, os, pathlib, re, sys\n"
        "args = sys.argv[1:]\n"
        "coverage = []\n"
        "if args[:3] == ['-m', 'coverage', 'run']:\n"
        "    boundary = args.index('-m', 2)\n"
        "    coverage, args = args[:boundary], args[boundary:]\n"
        "if args[:5] == ['-m', 'pytest', '-q', '-ra', '--capture=tee-sys']:\n"
        "    assert len(args) == 8 and args[5] == '--basetemp', args\n"
        "    basetemp = args[6]\n"
        "    args = args[:5] + args[7:]\n"
        "    target = pathlib.Path(os.environ['GATE_PROBE_OUTPUT']) / "
        "(re.sub(r'[^A-Za-z0-9_.-]', '_', args[5]) + '.json')\n"
        "    target.write_text(json.dumps({'args': args, 'basetemp': basetemp, 'coverage': coverage, "
        "'qt': os.environ['QT_QPA_PLATFORM'], "
        "'jobs': os.environ['CHECK_JOBS']}), encoding='utf-8')\n"
        "    sys.exit(1 if pathlib.Path(args[5]).name == os.environ['GATE_PROBE_FAIL'] else 0)\n"
        "elif args == ['-c', 'import sys; print(sys.platform)']:\n"
        "    sys.stdout.buffer.write((os.environ['GATE_PROBE_PLATFORM'] + chr(13) + chr(10)).encode())\n"
        "elif args[:2] in (['-m', 'ruff'], ['-m', 'mypy']):\n"
        "    log = pathlib.Path(os.environ['GATE_PROBE_OUTPUT']).parent / 'quality-calls'\n"
        "    with log.open('a', encoding='utf-8') as handle:\n"
        "        handle.write(args[1] + chr(10))\n"
        "elif args[:1] == ['-c']:\n"
        "    pass\n"
        "elif pathlib.Path(args[0]).name == 'report_coverage.py':\n"
        "    target = pathlib.Path(os.environ['GATE_PROBE_OUTPUT']).parent / 'coverage-report.json'\n"
        "    target.write_text(json.dumps(args[1:]), encoding='utf-8')\n"
        "else:\n"
        "    raise AssertionError(args)\n",
        encoding="utf-8",
    )
    # -S: this stdlib-only fake needs no site, whose coverage startup hook would
    # slow each call and leave an empty data shard. Real gate runs are unaffected.
    interpreter.write_text(
        "#!/usr/bin/env bash\nexec "
        + shlex.quote(Path(sys.executable).as_posix())
        + " -S "
        + shlex.quote(probe.as_posix())
        + ' "$@"\n',
        encoding="utf-8",
    )
    interpreter.chmod(0o755)
    result = subprocess.run(
        [bash, "scripts/check.sh", *arguments],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHON_BIN": interpreter.as_posix(),
            "CHECK_JOBS": "2",
            "GATE_PROBE_OUTPUT": str(output),
            "GATE_PROBE_PLATFORM": platform,
            "GATE_PROBE_FAIL": failing or "",
        },
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
    )
    observed = [read_payload(path.read_text()) for path in output.glob("*.json")]
    assert len({entry["basetemp"] for entry in observed}) == len(observed)
    assert all(not Path(entry["basetemp"]).exists() for entry in observed)
    return result, observed


# Each host passes, fails in a common file that is not the last of its batch,
# so the rest of the batch must still run, and, where it has one, fails in a
# native file. Common-file failures must stay outside each native list.
@pytest.mark.parametrize(
    ("platform", "failing"),
    [
        ("linux", None),
        ("linux", "test_gui_smoke.py"),
        ("darwin", None),
        ("darwin", "test_gui_smoke.py"),
        ("darwin", "test_note_formatting_workflows.py"),
        ("win32", None),
        ("win32", "test_nested.py"),
        ("win32", "test_gui_smoke.py"),
    ],
)
def test_gate_routes_every_file_and_propagates_failures(tmp_path, platform, failing):
    result, observed = _run_probe_gate(tmp_path, platform, failing)
    assert result.returncode == (1 if failing else 0), result.stdout + result.stderr
    assert sorted(entry["args"] for entry in observed) == [
        ["-m", "pytest", "-q", "-ra", "--capture=tee-sys", path]
        for path in sorted(_PROBE_TESTS)
    ]
    data_files = {entry["coverage"][6] for entry in observed}
    assert len(data_files) == 1
    assert all(entry["coverage"][:3] == ["-m", "coverage", "run"] for entry in observed)
    report = read_payload((tmp_path / "coverage-report.json").read_text())
    assert Path(report[0]) == Path(data_files.pop()).parent
    assert report[1:] == [
        f"Full test suite ({platform})",
        "1" if failing else "0",
    ]
    backend, native_names = _NATIVE.get(platform, ("offscreen", set()))
    for entry in observed:
        native = Path(entry["args"][5]).name in native_names
        assert entry["qt"] == (backend if native else "offscreen")
        assert entry["jobs"] == ("1" if native else "2")


@pytest.mark.parametrize(
    "platform,backend", [("darwin", "cocoa"), ("win32", "windows")]
)
@pytest.mark.parametrize("failing", [None, "test_session_recovery_integration.py"])
def test_native_smoke_uses_host_backend_serially_and_propagates_failure(
    tmp_path, platform, backend, failing
):
    result, observed = _run_probe_gate(
        tmp_path, platform, failing, arguments=("--native-smoke",)
    )
    assert result.returncode == (1 if failing else 0), result.stdout + result.stderr
    assert {Path(entry["args"][5]).name for entry in observed} == {
        "test_native_document_editability.py",
        "test_note_formatting_workflows.py",
        "test_session_recovery_integration.py",
    }
    assert all(entry["qt"] == backend and entry["jobs"] == "1" for entry in observed)


@pytest.mark.parametrize(
    "platform,arguments",
    [
        ("linux", ("--native-smoke",)),
        ("darwin", ("--native-smoke", "tests/test_root.py")),
    ],
)
def test_native_smoke_refuses_unsupported_host_or_extra_files(
    tmp_path, platform, arguments
):
    result, observed = _run_probe_gate(tmp_path, platform, arguments=arguments)
    assert result.returncode == 1
    assert "requires macOS or native Windows" in result.stderr
    assert not observed


# Node selectors route by the file in front of "::", whatever the node id holds.
_SELECTORS = (
    "tests/test_root.py::test_a",
    "tests/nested folder/test_nested.py",
    "tests/test_note_formatting_workflows.py::test_b[a/b]",
    "tests/test_native_document_editability.py",
)


@pytest.mark.parametrize(
    ("platform", "failing"),
    [
        ("linux", None),
        ("darwin", "test_root.py::test_a"),
        ("darwin", None),
        ("win32", "test_native_document_editability.py"),
    ],
)
def test_test_only_runs_selectors_without_quality_or_reports(
    tmp_path, platform, failing
):
    result, observed = _run_probe_gate(
        tmp_path, platform, failing, arguments=("--test-only", *_SELECTORS)
    )
    assert result.returncode == (1 if failing else 0), result.stdout + result.stderr
    # One process per selector, and a failure does not stop the remaining ones.
    assert sorted(entry["args"] for entry in observed) == [
        ["-m", "pytest", "-q", "-ra", "--capture=tee-sys", selector]
        for selector in sorted(_SELECTORS)
    ]
    backend, native_names = _NATIVE.get(platform, ("offscreen", set()))
    for entry in observed:
        file = entry["args"][5].split("::")[0]
        native = Path(file).name in native_names
        assert entry["coverage"] == []
        assert entry["qt"] == (backend if native else "offscreen")
        assert entry["jobs"] == ("1" if native else "2")
    assert not (tmp_path / "quality-calls").exists()
    assert not (tmp_path / "coverage-report.json").exists()
    assert not (tmp_path / "htmlcov").exists()
    verdict = "FAILED" if failing else "passed"
    assert (
        f"[check] Tests only {verdict}. Skipped Ruff, formatting, mypy and coverage."
        in result.stdout
    )


@pytest.mark.parametrize(
    "selectors",
    [
        (),
        ("",),
        ("tests",),
        ("-k",),
        ("tests/test_missing.py",),
        ("tests/test_missing.py::test_a",),
        ("scripts/check.sh",),
        ("tests/test_root.py", "tests"),
        ("tests/test_root.py", "--maxfail=1"),
    ],
)
def test_test_only_refuses_anything_but_existing_test_files(tmp_path, selectors):
    result, observed = _run_probe_gate(
        tmp_path, "linux", arguments=("--test-only", *selectors)
    )
    assert result.returncode == 1
    assert "[check] ERROR: --test-only" in result.stderr
    assert not observed
    assert not (tmp_path / "quality-calls").exists()
    assert not (tmp_path / "htmlcov").exists()


def test_selected_gate_keeps_quality_and_coverage_for_a_node(tmp_path):
    selector = "tests/test_note_formatting_workflows.py::test_b"
    result, observed = _run_probe_gate(tmp_path, "darwin", arguments=(selector,))
    assert result.returncode == 0, result.stdout + result.stderr
    [entry] = observed
    assert entry["args"][5] == selector
    assert entry["coverage"][:3] == ["-m", "coverage", "run"]
    assert entry["qt"] == "cocoa"
    assert entry["jobs"] == "1"
    assert (tmp_path / "quality-calls").read_text().split() == ["ruff", "ruff", "mypy"]
    report = read_payload((tmp_path / "coverage-report.json").read_text())
    assert report[1:] == ["Selected test files (darwin)", "0"]


def test_win32_gate_routes_a_backslash_node_to_the_native_backend(tmp_path):
    # Explicit arguments skip the -f check of --test-only, so every host can
    # probe the routing that both paths share.
    selector = r"tests\test_gui_smoke.py::test_a"
    result, observed = _run_probe_gate(tmp_path, "win32", arguments=(selector,))
    assert result.returncode == 0, result.stdout + result.stderr
    [entry] = observed
    assert entry["args"][5] == selector
    assert entry["qt"] == "windows"
    assert entry["jobs"] == "1"


@pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX argument passing")
def test_make_test_passes_the_selector_as_one_unevaluated_argument(tmp_path):
    make = shutil.which("make")
    if make is None:
        pytest.skip("make is not installed")
    shutil.copyfile(ROOT / "Makefile", tmp_path / "Makefile")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "check.sh").write_text(
        "printf '%s\\0' \"$@\" > arguments\n", encoding="utf-8"
    )
    selector = (
        "tests/a b/test_x.py::test_a[' \" ; touch semicolon # $HOME "
        "$(shell touch from-make) $(touch from-shell) `touch backtick`]"
    )
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "TEST")
    }

    result = subprocess.run(
        [make, "test", f"TEST={selector}"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "arguments").read_text().split("\0") == [
        "--test-only",
        selector,
        "",
    ]
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "Makefile",
        "arguments",
        "scripts",
    ]


def test_native_file_lists_name_existing_tests():
    source = (ROOT / "scripts" / "check.sh").read_text(encoding="utf-8")
    names = re.findall(r"(?m)^      (test_\w+\.py)$", source)
    assert "test_note_appearance_workflows.py" in names
    assert "test_gui_smoke.py" in names
    assert [name for name in names if not list((ROOT / "tests").rglob(name))] == []


# A stand-in interpreter for the gate's own .venv bootstrap. It reports the
# version it was written with, creates a stub environment with pip for
# ``-m venv``, records ``-m pip`` and every test file it is asked to run, and
# passes Ruff and mypy. A stub pip that holds an error message fails its
# install with it. Nothing real is installed or executed.
_STUB = """\
import json, os, pathlib, sys
args = sys.argv[1:]
log = pathlib.Path(os.environ["STUB_LOG"])
with log.open("a", encoding="utf-8") as handle:
    handle.write(json.dumps({"exe": os.environ["STUB_EXE"], "args": args}) + "\\n")
if args[:1] == ["-c"]:
    if "version_info" in args[1]:
        print(os.environ["STUB_VERSION"])
    elif "sys.platform" in args[1]:
        print("linux")
    elif "samefile(sys.prefix" in args[1]:
        sys.exit(0 if os.environ.get("STUB_VENV") else 1)
    elif "sys.prefix" in args[1]:
        print("/stub/base/prefix")
    elif "import setuptools, mypy" in args[1]:
        installed = pathlib.Path.cwd() / ".venv" / "installed"
        sys.exit(0 if os.environ.get("STUB_VENV") and installed.exists() else 1)
elif args[:2] == ["-m", "venv"]:
    target = pathlib.Path(args[2]) / "bin" / "python"
    target.parent.mkdir(parents=True)
    target.write_text(
        pathlib.Path(os.environ["STUB_EXE"]).read_text(encoding="utf-8")
        .replace("STUB_VENV= ", "STUB_VENV=1 ")
        .replace(os.environ["STUB_EXE"], str(target)),
        encoding="utf-8",
    )
    target.chmod(0o755)
    (pathlib.Path(args[2]) / "pip").touch()
elif args[:2] == ["-m", "pip"]:
    assert os.environ.get("STUB_VENV"), "dependencies must go into the .venv"
    pip = pathlib.Path.cwd() / ".venv" / "pip"
    if not pip.exists():
        sys.exit(os.environ["STUB_EXE"] + ": No module named pip")
    if args[2] == "install":
        if error := pip.read_text(encoding="utf-8"):
            sys.exit(error)
        (pathlib.Path.cwd() / ".venv" / "installed").touch()
elif args[:2] in (["-m", "ruff"], ["-m", "mypy"], ["-m", "pytest"], ["-m", "coverage"]):
    pass
elif pathlib.Path(args[0]).name == 'report_coverage.py':
    pass
else:
    raise AssertionError(args)
"""

_NAMES = ("python3.13", "python3.12", "python3", "python")


def _write_stub(
    path: Path, probe: Path, log: Path, version: str, *, venv: bool = False
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # -S, as in _run_probe_gate: no site or coverage startup for this fake.
    path.write_text(
        "#!/usr/bin/env bash\n"
        f"STUB_VENV={'1' if venv else ''} STUB_EXE={shlex.quote(path.as_posix())} "
        f"STUB_VERSION={shlex.quote(version)} STUB_LOG={shlex.quote(log.as_posix())} "
        f"exec {shlex.quote(Path(sys.executable).as_posix())} -S "
        f'{shlex.quote(probe.as_posix())} "$@"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)


def _bootstrap_tree(tmp_path: Path, versions: dict[str, str]):
    if sys.platform == "win32":
        pytest.skip("the stub interpreters are POSIX shell scripts")
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("the shell gate requires Bash")
    root = Path(__file__).resolve().parents[1]
    tree = tmp_path / "tree"
    (tree / "scripts").mkdir(parents=True)
    for name in ("check.sh", "run_test_files.sh"):
        shutil.copyfile(root / "scripts" / name, tree / "scripts" / name)
    (tree / "pyproject.toml").write_text(
        '[project]\nname = "probe"\nrequires-python = ">=3.12"\n', encoding="utf-8"
    )
    workflow = tree / ".github" / "workflows" / "ci.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text("jobs: {}\n", encoding="utf-8")
    (tree / "tests").mkdir()
    (tree / "tests" / "test_probe.py").touch()
    probe = tmp_path / "python_probe.py"
    probe.write_text(_STUB, encoding="utf-8")
    log = tmp_path / "calls.jsonl"
    log.touch()
    bin_dir = tmp_path / "bin"
    for name, version in versions.items():
        _write_stub(bin_dir / name, probe, log, version)
    home = tmp_path / "home"
    home.mkdir()
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in ("PYTHON_BIN", "VIRTUAL_ENV")
    }
    environment.update(
        PATH=os.pathsep.join((bin_dir.as_posix(), os.environ.get("PATH", ""))),
        HOME=home.as_posix(),
        CHECK_JOBS="1",
    )

    def run(*, without: tuple[str, ...] = ()):
        result = subprocess.run(
            [bash, "scripts/check.sh"],
            cwd=tree,
            env={
                key: value for key, value in environment.items() if key not in without
            },
            capture_output=True,
            text=True,
            timeout=CHILD_TIMEOUT,
        )
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        log.write_text("")
        return result, calls

    return tree, bin_dir, run


def test_gate_bootstraps_a_local_venv_from_a_supported_interpreter(tmp_path):
    # The first names on PATH are too old; the gate must pass over them.
    tree, bin_dir, run = _bootstrap_tree(
        tmp_path,
        {
            "python3.13": "3.11",
            "python3.12": "3.10",
            "python3": "3.12",
            "python": "3.9",
        },
    )
    venv_python = (tree / ".venv" / "bin" / "python").as_posix()

    result, calls = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"Creating .venv with {bin_dir.as_posix()}/python3 (Python 3.12)" in (
        result.stdout
    )
    assert {
        "exe": (bin_dir / "python3").as_posix(),
        "args": ["-m", "venv", str(tree / ".venv")],
    } in calls
    assert [
        call["exe"] for call in calls if call["args"][:3] == ["-m", "pip", "install"]
    ] == [venv_python]
    assert {
        call["exe"]
        for call in calls
        if call["args"][:2] in (["-m", "pytest"], ["-m", "mypy"])
    } == {venv_python}

    # A valid .venv is reused, and its extras stay installed while
    # pyproject.toml is unchanged.
    result, calls = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Creating .venv" not in result.stdout
    assert not [
        call for call in calls if call["args"][:2] in (["-m", "venv"], ["-m", "pip"])
    ]

    # A dependency change reinstalls the extras into the same .venv.
    with (tree / "pyproject.toml").open("a", encoding="utf-8") as handle:
        handle.write("# changed\n")
    result, calls = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert [
        call["exe"] for call in calls if call["args"][:3] == ["-m", "pip", "install"]
    ] == [venv_python]


def test_gate_refuses_a_local_venv_from_an_unsupported_interpreter(tmp_path):
    tree, _, run = _bootstrap_tree(tmp_path, dict.fromkeys(_NAMES, "3.13"))
    stale = tree / ".venv" / "bin" / "python"
    _write_stub(stale, tmp_path / "python_probe.py", tmp_path / "calls.jsonl", "3.10")

    result, calls = run()
    assert result.returncode == 1
    assert "runs Python 3.10, but the project requires >=3.12" in result.stderr
    assert "Remove .venv so the gate can recreate it, or set PYTHON_BIN." in (
        result.stderr
    )
    # Only the version probe ran: nothing was created or installed.
    assert [call["args"][0] for call in calls] == ["-c"]
    assert stale.exists()


def test_gate_names_what_it_tried_when_no_interpreter_is_supported(tmp_path):
    tree, bin_dir, run = _bootstrap_tree(tmp_path, dict.fromkeys(_NAMES, "3.10"))
    for directory in ("/usr/local/bin", "/opt/homebrew/bin", "/opt/conda/bin"):
        for name in _NAMES:
            candidate = Path(directory) / name
            if not os.access(candidate, os.X_OK):
                continue
            probe = subprocess.run(
                [candidate, "-c", "import sys; print(sys.version_info >= (3, 12))"],
                timeout=CHILD_TIMEOUT,
                capture_output=True,
                text=True,
                check=False,
            )
            if probe.stdout.strip() == "True":
                pytest.skip(f"{candidate} is a supported interpreter on this host")

    result, calls = run()
    assert result.returncode == 1
    assert "no Python interpreter satisfies requires-python >=3.12." in result.stderr
    for name in _NAMES:
        assert f"[check]   {bin_dir.as_posix()}/{name} (3.10)" in result.stderr
    assert "Install Python 3.12 or newer, or set PYTHON_BIN." in result.stderr
    assert not (tree / ".venv").exists()
    assert not [call for call in calls if call["args"][:1] != ["-c"]]


def test_gate_bootstraps_without_home(tmp_path):
    tree, bin_dir, run = _bootstrap_tree(tmp_path, dict.fromkeys(_NAMES, "3.13"))

    result, _ = run(without=("HOME",))
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tree / ".venv" / "bin" / "python").exists()


def _assert_linked_venv_refused(result, calls, link: Path) -> None:
    assert result.returncode == 1
    assert f"{link} is a symbolic link to " in result.stderr
    assert "Remove the link so the gate can create .venv here" in result.stderr
    # Nothing ran through or into the linked environment.
    assert calls == []
    assert link.is_symlink()


def test_gate_refuses_a_linked_venv_and_leaves_its_target_alone(tmp_path):
    tree, _, run = _bootstrap_tree(tmp_path, dict.fromkeys(_NAMES, "3.13"))
    shared = tmp_path / "other-checkout" / ".venv"
    _write_stub(
        shared / "bin" / "python",
        tmp_path / "python_probe.py",
        tmp_path / "calls.jsonl",
        "3.13",
        venv=True,
    )
    link = tree / ".venv"
    link.symlink_to(shared, target_is_directory=True)

    result, calls = run()
    _assert_linked_venv_refused(result, calls, link)
    assert sorted(path.name for path in shared.iterdir()) == ["bin"]


def test_gate_refuses_a_broken_venv_link_without_removing_it(tmp_path):
    tree, _, run = _bootstrap_tree(tmp_path, dict.fromkeys(_NAMES, "3.13"))
    link = tree / ".venv"
    link.symlink_to(tmp_path / "missing", target_is_directory=True)

    result, calls = run()
    _assert_linked_venv_refused(result, calls, link)
    assert not (tmp_path / "missing").exists()


def test_gate_refuses_a_venv_whose_python_runs_from_elsewhere(tmp_path):
    tree, _, run = _bootstrap_tree(tmp_path, dict.fromkeys(_NAMES, "3.13"))
    # A supported interpreter placed in .venv that is not a virtual
    # environment rooted there, such as a copied or linked base Python.
    _write_stub(
        tree / ".venv" / "bin" / "python",
        tmp_path / "python_probe.py",
        tmp_path / "calls.jsonl",
        "3.13",
    )

    result, calls = run()
    assert result.returncode == 1
    assert "runs from /stub/base/prefix, not from " in result.stderr
    assert not [call for call in calls if call["args"][:1] == ["-m"]]


def test_gate_refuses_a_venv_without_pip_before_installing(tmp_path):
    tree, _, run = _bootstrap_tree(tmp_path, dict.fromkeys(_NAMES, "3.13"))
    # An environment rooted in .venv with no pip, as ``uv venv`` makes by
    # default or ``-m venv`` leaves when interrupted before ensurepip.
    venv_python = tree / ".venv" / "bin" / "python"
    _write_stub(
        venv_python,
        tmp_path / "python_probe.py",
        tmp_path / "calls.jsonl",
        "3.13",
        venv=True,
    )

    result, calls = run()
    assert result.returncode == 1
    assert f"{tree / '.venv'} has no pip" in result.stderr
    assert "Remove .venv so the gate can recreate it, or set PYTHON_BIN." in (
        result.stderr
    )
    assert "Installing development dependencies" not in result.stdout
    assert not [call for call in calls if call["args"][:3] == ["-m", "pip", "install"]]
    assert venv_python.exists()


def test_gate_gives_the_recovery_hint_when_installing_fails(tmp_path):
    tree, _, run = _bootstrap_tree(tmp_path, dict.fromkeys(_NAMES, "3.13"))
    _write_stub(
        tree / ".venv" / "bin" / "python",
        tmp_path / "python_probe.py",
        tmp_path / "calls.jsonl",
        "3.13",
        venv=True,
    )
    # pip starts but cannot install, as when it was left partly unpacked.
    (tree / ".venv" / "pip").write_text("ERROR: pip is incomplete", encoding="utf-8")

    result, _ = run()
    assert result.returncode == 1
    assert "installing the development dependencies into .venv failed." in (
        result.stderr
    )
    # A network or build failure is not fixed by recreating .venv.
    assert (
        "If .venv is damaged, remove it so the gate can recreate it, "
        "or set PYTHON_BIN." in result.stderr
    )
