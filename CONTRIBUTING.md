# Contributing to Chemvas

[한국어](CONTRIBUTING.ko.md)

Contributions can improve drawing tools, file compatibility, examples or documentation. Start with the setup below, then run the checks for your change.

For module changes, read the architecture guidelines below; tests check package boundaries.

Follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Development Setup

Requires **Python 3.12+**.

Chemvas can be developed and verified on macOS, Linux, and Windows (native or WSL).

```bash
git clone https://github.com/dhsohn/Chemvas.git
cd Chemvas
python -m venv .venv && source .venv/bin/activate   # optional but recommended
python -m pip install -e ".[dev]"                    # dev tooling
```

Launch the app from source:

```bash
python app/main.py
```

## Running Checks

Run the complete local validation gate (lint, formatting, mypy, and the test suite) before submitting a PR:

```bash
make check
```

Each gate run reports line and branch coverage separately and writes `SUMMARY.md`,
`coverage.json`, `coverage.txt`, and an HTML report to a new `htmlcov/check.*/`
directory. Data from earlier runs is never appended, and only the three
newest finished reports are kept. CLI subprocesses are included;
the dependency-isolation probe using `python -I -S` deliberately disables coverage
startup. The report identifies full or selected test scope, the candidate git
commit and whether the tree was dirty, and the Python, PyQt6 and Qt versions of
the gate interpreter. Coverage uses the existing exclusions and includes
unexecuted production modules in the denominator. Selected-file results are not
a full-suite baseline.

GitHub CI runs `quality` (Ruff, format, mypy), `package-smoke`, and secret scanning.
OS suites run locally through `make check`, not on GitHub. Report both line and branch percentages, platform, scope, candidate commit and dependency versions
with a change's verification results. A failed test remains a gate
failure even if a coverage report was generated. `scripts/run_test_files.sh`
runs each `test_*.py` file in its own pytest process, larger files first and as
many at a time as the machine has cores, up to four. Set `CHECK_JOBS` to another
number, up to eight, to change that.
`scripts/check.sh` runs the host-native files from its own list one at a time
on the native Qt backend.

On macOS, pytest disables AppKit window restoration before collecting tests via
the process's volatile defaults. A crashed Python test cannot leave the next test
waiting for a window-restore dialog. User preferences and saved recovery files
are unchanged.

The gate needs no prior setup, so it also runs in a fresh clone or `git worktree`. Unless `PYTHON_BIN` or an activated virtual environment (`VIRTUAL_ENV`) names the interpreter, it uses the checkout's own `.venv`: it creates one from the first Python 3.12+ it finds (on `PATH`, then in common install locations such as `/usr/local/bin`, `/opt/homebrew/bin`, `~/.local/bin` and conda's `bin`), installs the `dev` extras into it, and reinstalls them after `pyproject.toml` changes. It never falls back to an older Python: when none qualifies, or an existing `.venv` was built with one, it stops and says what it tried. It also refuses a `.venv` that is a symbolic link, so it never installs into another checkout's environment. A `.venv` without pip, such as one `uv venv` creates, is refused as well; remove it so the gate can recreate it, or set `PYTHON_BIN`.

Individual checks can be run manually:

```bash
python -m ruff check .     # lint + import sorting
python -m ruff format --check .  # deterministic formatting
python -m mypy             # all production code; migrated owner packages are strict
```

### Running selected tests

During development, use `make test` for one file or pytest node ID.
Pass multiple files or node IDs to `--test-only`.

```bash
make test TEST=tests/test_selection_center_logic.py
bash scripts/check.sh --test-only tests/test_selection_center_logic.py tests/test_atom_label_service.py
```

Both commands skip Ruff, formatting, mypy and coverage collection. To include these
checks and collect coverage for selected tests, run the following command.

```bash
bash scripts/check.sh tests/test_selection_center_logic.py
```

All three commands run each file in its own process and choose the Qt backend
for the host. Qt retains global state across test modules, so use these commands
to keep tests isolated. Run the full `make check` before submitting a PR.

## Focused native workflow checks

For input, focus, save or recovery changes on macOS or native Windows:

```bash
make check-native
# Equivalent in Git Bash:
bash scripts/check.sh --native-smoke
```

This runs lint, formatting and type checks, then collects coverage while running
three workflow files serially on Cocoa or the Windows Qt backend. They cover group dragging and note
editing through real Qt events, Undo/Redo, save/reopen, formatting focus, cancelled
window close, and reconstruction from an unclean session. Recovery uses temporary
session files and a simulated dead process, not a killed application.

This focused check runs on macOS and native Windows. Use the full platform suite
and try the affected feature in the app before release. Before a release, run local `make check` and record its platform and coverage.
GitHub does not run Linux, macOS or Windows test suites.

## Architecture Conventions

The current rules are recorded in [ADR 0005](docs/adr/0005-responsibility-based-editor-boundaries.md). [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) describes the implementation and its boundaries.

### Organize around responsibilities

- Maintain cohesion within feature workflows. Split a module only when justified by a distinct responsibility, dependency boundary, or reusable implementation. Do not mechanically introduce `state`, `access`, `ports`, `service`, or `bundle` layers.
- Pass canvas-scoped collaborators directly and call their methods. Controllers and tools may use their owned public state and Qt APIs directly. Use accessors or protocols only for concrete boundaries—such as resolving the active document, converting representations, or restricting operations. Do not create wrapper layers solely for forwarding.
- Maintain a single owner for each state and mutation rule. Other modules interact via the owner's public operations; do not duplicate state, access private members, or bypass transactions, invalidation, or lifecycle management.
- Resolve dynamic dependencies (e.g., active documents, replaceable models) at invocation time; do not retain references beyond their lifecycle.
- Keep document data models, validation, and chemistry rules Qt-free in `domain` and `core`. Desktop interaction and rendering implementations (`ui`, `shell`, `adapters`, desktop feature modules) may use Qt and concrete adapters directly. Preserve headless feature API contracts. There is no optional chemistry backend.
- Use public APIs across package boundaries and keep eager imports acyclic.

### Review and test boundaries

When proposing structural changes, identify the migrating responsibility, the resulting owner, and eliminated indirection paths. Aim to minimize the indirection and cognitive load required to understand a feature.

Architectural tests verify dependency direction, single state ownership, and recovery guarantees. They do not enforce static inventories of forwarding helpers or accessors for every field. When refactoring responsibilities, update structural tests alongside implementation while preserving behavioral tests. New boundary tests must verify both compliant cases and violation rejections.

Editing changes must preserve the affected user workflows, including cancellation, Undo/Redo, recovery from failed edits, and document persistence. Preserve behavioral workflow tests even when removing wiring-only assertions. The checks live in [`tests/test_architecture_boundaries.py`](tests/test_architecture_boundaries.py), [`tests/test_package_dependencies.py`](tests/test_package_dependencies.py), and the relevant workflow tests.

## Pull Requests

- Keep PRs focused on a single logical change.
- Verify that `make check` passes cleanly.
- Add regression tests for any new behavior or bug fix.
- Follow the PR template and clearly explain the motivation, changes, and verification steps.
- Update `CHANGELOG.md` under `## [Unreleased]` for user-visible changes.

## Bug Reports & Feature Requests

Use the GitHub Issue templates. When reporting bugs, specify the OS, Python version, and reproducible steps.
