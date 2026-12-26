#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# --test-only is the quick iteration path: the named files or nodes, without
# Ruff, format, mypy or coverage. Selectors are validated before any setup so a
# mistyped one can never widen the run to test discovery.
test_only=false
if [[ "${1:-}" == "--test-only" ]]; then
  shift
  test_only=true
  usage="Usage: check.sh --test-only tests/test_x.py [tests/test_y.py::test_name ...]"
  if [[ $# -eq 0 ]]; then
    echo "[check] ERROR: --test-only requires at least one test file. $usage" >&2
    exit 1
  fi
  for selector in "$@"; do
    file="${selector%%::*}"
    # pytest reads "-..." as an option and "@..." as an argument file.
    if [[ "$selector" == [-@]* || "$file" != *.py || ! -f "$file" ]]; then
      echo "[check] ERROR: --test-only accepts existing .py files or pytest node selectors, not '$selector'. $usage" >&2
      exit 1
    fi
  done
fi

# Prints "MAJOR.MINOR" for an interpreter, or nothing when it does not run.
python_version() {
  local version
  version="$("$1" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)" || return 0
  printf '%s' "${version%$'\r'}"
}

# Succeeds when "MAJOR.MINOR" meets the floor read from requires-python.
python_version_ok() {
  [[ "$1" =~ ^([0-9]+)\.([0-9]+)$ ]] || return 1
  local major="${BASH_REMATCH[1]}" minor="${BASH_REMATCH[2]}"
  ((major > required_major || (major == required_major && minor >= required_minor)))
}

venv_python() {
  if [[ -x "$ROOT/.venv/bin/python" ]]; then
    printf '%s' "$ROOT/.venv/bin/python"
  elif [[ -x "$ROOT/.venv/Scripts/python.exe" ]]; then
    printf '%s' "$ROOT/.venv/Scripts/python.exe"
  fi
}

# Without an explicit interpreter the gate owns a checkout-local .venv: it is
# created from the first interpreter that meets requires-python and kept in
# step with the development extras, so a fresh clone or worktree needs no
# setup and never runs on an interpreter the project does not support.
prepare_local_venv() {
  local required
  required="$(sed -n 's/^requires-python *= *">= *\([0-9][0-9]*\.[0-9][0-9]*\)" *$/\1/p' pyproject.toml)"
  if [[ ! "$required" =~ ^([0-9]+)\.([0-9]+)$ ]]; then
    echo "[check] ERROR: cannot read a '>=MAJOR.MINOR' requires-python from pyproject.toml." >&2
    exit 1
  fi
  required_major="${BASH_REMATCH[1]}"
  required_minor="${BASH_REMATCH[2]}"

  # A linked .venv belongs to another checkout; installing this one's extras
  # into it would repoint that checkout's editable install here.
  if [[ -L "$ROOT/.venv" ]]; then
    echo "[check] ERROR: $ROOT/.venv is a symbolic link to $(readlink "$ROOT/.venv")." >&2
    echo "[check] The gate installs only into this checkout's own environment and leaves the link alone." >&2
    echo "[check] Remove the link so the gate can create .venv here, or set PYTHON_BIN." >&2
    exit 1
  fi

  local python version prefix
  python="$(venv_python)"
  if [[ -n "$python" ]]; then
    version="$(python_version "$python")"
    if ! python_version_ok "$version"; then
      echo "[check] ERROR: $ROOT/.venv runs Python ${version:-that does not start}, but the project requires >=$required." >&2
      echo "[check] Remove .venv so the gate can recreate it, or set PYTHON_BIN." >&2
      exit 1
    fi
  elif [[ -e "$ROOT/.venv" ]]; then
    echo "[check] ERROR: $ROOT/.venv exists but has no usable Python interpreter." >&2
    echo "[check] Remove .venv so the gate can recreate it, or set PYTHON_BIN." >&2
    exit 1
  else
    local candidates=() tried=() seen=" " name dir candidate
    local names=(python3.13 python3.12 python3 python)
    local dirs=(/usr/local/bin /opt/homebrew/bin)
    if [[ -n "${HOME:-}" ]]; then
      dirs+=("$HOME/.local/bin" "$HOME/miniconda3/bin" "$HOME/anaconda3/bin")
    fi
    dirs+=(/opt/conda/bin)
    for name in "${names[@]}"; do
      if candidate="$(command -v "$name" 2>/dev/null)"; then
        candidates+=("$candidate")
      fi
    done
    for dir in "${dirs[@]}"; do
      for name in "${names[@]}"; do
        if [[ -x "$dir/$name" ]]; then
          candidates+=("$dir/$name")
        fi
      done
    done
    for candidate in ${candidates[@]+"${candidates[@]}"}; do
      if [[ "$seen" == *" $candidate "* ]]; then
        continue
      fi
      seen+="$candidate "
      version="$(python_version "$candidate")"
      if ! python_version_ok "$version"; then
        tried+=("$candidate (${version:-does not run})")
        continue
      fi
      echo "[check] Creating .venv with $candidate (Python $version)"
      if "$candidate" -m venv "$ROOT/.venv" && [[ -n "$(venv_python)" ]]; then
        python="$(venv_python)"
        break
      fi
      # Only reached when no .venv existed, so what is left here is this
      # attempt's own partial environment.
      if [[ ! -L "$ROOT/.venv" ]]; then
        rm -rf "$ROOT/.venv"
      fi
      tried+=("$candidate ($version, could not create a virtual environment)")
    done
    if [[ -z "$python" ]]; then
      echo "[check] ERROR: no Python interpreter satisfies requires-python >=$required." >&2
      echo "[check] Searched PATH and ${dirs[*]} for ${names[*]}." >&2
      if [[ ${#tried[@]} -gt 0 ]]; then
        echo "[check] Unsuitable:" >&2
        printf '[check]   %s\n' "${tried[@]}" >&2
      fi
      echo "[check] Install Python $required or newer, or set PYTHON_BIN." >&2
      exit 1
    fi
  fi

  if ! "$python" -c 'import os, sys; sys.exit(0 if os.path.samefile(sys.prefix, sys.argv[1]) else 1)' "$ROOT/.venv" >/dev/null 2>&1; then
    prefix="$("$python" -c 'import sys; print(sys.prefix)' 2>/dev/null)" || true
    prefix="${prefix%$'\r'}"
    echo "[check] ERROR: $python runs from ${prefix:-an unknown prefix}, not from $ROOT/.venv." >&2
    echo "[check] Remove .venv so the gate can recreate it, or set PYTHON_BIN." >&2
    exit 1
  fi

  # The stamp records the pyproject.toml the extras were installed from, so a
  # dependency change reinstalls them and an unchanged one costs nothing.
  local stamp="$ROOT/.venv/.check-dev-install" expected
  expected="$(cksum < pyproject.toml)"
  if [[ "$(cat "$stamp" 2>/dev/null)" != "$expected" ]] ||
    ! "$python" -c 'import setuptools, mypy, pytest, ruff, PIL, PyQt6, coverage' >/dev/null 2>&1; then
    # `uv venv` omits pip by default, and an interrupted `-m venv` stops
    # before ensurepip; neither environment can take the extras.
    if ! "$python" -m pip --version >/dev/null 2>&1; then
      echo "[check] ERROR: $ROOT/.venv has no pip to install the development dependencies with." >&2
      echo "[check] Remove .venv so the gate can recreate it, or set PYTHON_BIN." >&2
      exit 1
    fi
    echo "[check] Installing development dependencies into .venv"
    rm -f "$stamp"
    if ! "$python" -m pip install --disable-pip-version-check -q -e '.[dev]'; then
      echo "[check] ERROR: installing the development dependencies into .venv failed." >&2
      echo "[check] If .venv is damaged, remove it so the gate can recreate it, or set PYTHON_BIN." >&2
      exit 1
    fi
    printf '%s\n' "$expected" >"$stamp"
  fi
  PYTHON="$python"
}

if [[ -n "${PYTHON_BIN:-}" ]]; then
  PYTHON="$PYTHON_BIN"
elif [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/bin/python" ]]; then
  PYTHON="$VIRTUAL_ENV/bin/python"
elif [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/Scripts/python.exe" ]]; then
  PYTHON="$VIRTUAL_ENV/Scripts/python.exe"
else
  prepare_local_venv
fi
if ! "$PYTHON" -c 'import sys' >/dev/null 2>&1; then
  echo "[check] ERROR: $PYTHON is not an executable Python interpreter." >&2
  exit 1
fi

if ! "$PYTHON" -c 'import setuptools, coverage' >/dev/null 2>&1; then
  echo "[check] ERROR: required test dependencies (setuptools, coverage) are missing." >&2
  echo "[check] Install the development dependencies with: $PYTHON -m pip install -e '.[dev]'" >&2
  exit 1
fi

echo "[check] Using Python: $("$PYTHON" -c 'import sys; print(sys.executable)')"
platform="$("$PYTHON" -c 'import sys; print(sys.platform)')"
platform="${platform%$'\r'}"
native_smoke=false
if [[ "${1:-}" == "--native-smoke" ]]; then
  shift
  if [[ $# -ne 0 || ( "$platform" != darwin && "$platform" != win32 ) ]]; then
    echo "[check] ERROR: --native-smoke takes no file arguments and requires macOS or native Windows." >&2
    exit 1
  fi
  native_smoke=true
  set -- tests/test_native_document_editability.py tests/test_note_formatting_workflows.py tests/test_session_recovery_integration.py
fi
if [[ "$test_only" == true ]]; then
  echo "[check] Running selected tests only ($platform)."
else
  case "$platform" in
    linux) echo "[check] Scope: Linux/WSL common suite and Linux filesystem cases (Qt offscreen)." ;;
    darwin) echo "[check] Scope: macOS common suite (Qt offscreen) and serial Cocoa editing, menu/focus and recovery workflows." ;;
    win32) echo "[check] Scope: Windows common suite (Qt offscreen) and serial native Windows editing, recovery and text-measuring files." ;;
    *) echo "[check] Scope: $platform common suite (Qt offscreen); platform support is not established." ;;
  esac
  echo "[check] Platform/dependency skips are reported by pytest; GitHub CI runs quick checks only."

  echo "[check] Ruff"
  "$PYTHON" -m ruff check .

  echo "[check] Ruff format"
  "$PYTHON" -m ruff format --check .

  echo "[check] mypy"
  "$PYTHON" -m mypy
fi

# scripts/run_test_files.sh owns how the files are run — one pytest process
# each, several at a time — so this script and the CI test job
# cannot drift apart on it. Arguments narrow the run to the given files.
echo "[check] Tests"
# Subprocess CLI tests must exercise this checkout, even when its interpreter
# comes from an editable installation in a different registered worktree.
export PYTHONPATH="$ROOT/app${PYTHONPATH:+:$PYTHONPATH}"
if [[ $# -gt 0 ]]; then
  coverage_scope="Selected test files ($platform)"
  files=("$@")
else
  coverage_scope="Full test suite ($platform)"
  # Keep recursive discovery aligned with CI so a test remains part of the
  # gate if its feature package places it below tests/.
  files=()
  while IFS= read -r file; do
    files+=("$file")
  done < <(find tests -name 'test_*.py' | sort)
fi

# Every host runs its files offscreen, several at a time, except those that
# need the host's native backend. macOS offscreen cannot restore popup focus
# like Cocoa, so its shown-window workflows run on Cocoa. Windows offscreen lays
# out text with another font engine than the product, so files that measure
# painted glyphs run on the native Windows backend. Native windows share the
# desktop's focus, so those files run one at a time.
native_backend=""
native_names=()
case "$platform" in
  darwin)
    native_backend=cocoa
    native_names=(
      test_note_appearance_workflows.py
      test_note_formatting_workflows.py
      test_native_document_editability.py
      test_document_patch_note_workflow.py
      test_session_recovery_integration.py
    )
    ;;
  win32)
    native_backend=windows
    native_names=(
      test_abbreviation_attachment.py
      test_annotation_default_placement.py
      test_arrow_export_workflows.py
      test_arrow_label_export_bounds.py
      test_arrow_labels.py
      test_atom_charge_interaction.py
      test_atom_glyph_bond_clearance.py
      test_atom_label_service.py
      test_bond_length_workflow.py
      test_canvas_document_session_service.py
      test_canvas_usability_workflows.py
      test_cdxml_document.py
      test_cdxml_native_atom_labels.py
      test_cdxml_native_layout.py
      test_document_edit_roundtrip.py
      test_document_patch_note_workflow.py
      test_editing_followup_workflows.py
      test_export_readability_service.py
      test_group_membership_additions.py
      test_group_membership_delete.py
      test_group_membership_workflows.py
      test_gui_document_template.py
      test_gui_smoke.py
      test_journal_composition.py
      test_journal_layout_checks.py
      test_layout_qa_service.py
      test_main_window_text_edit_actions.py
      test_native_document_editability.py
      test_note_appearance_workflows.py
      test_note_dirty_chrome.py
      test_note_editing_workflows.py
      test_note_export_typography.py
      test_note_formatting_workflows.py
      test_scaled_bond_label_clearance.py
      test_scheme_layout_canvas.py
      test_session_recovery_integration.py
      test_startup_fresh_workspace.py
      test_ui_audit_regressions.py
    )
    ;;
esac
common_files=()
native_files=()
for file in "${files[@]}"; do
  # A pytest node selector routes with its file.
  name="${file%%::*}"
  # Git Bash also accepts backslash paths; normalize only the name to route by.
  if [[ "$platform" == win32 ]]; then
    name="${name//\\//}"
  fi
  if [[ "$native_smoke" == true || " ${native_names[*]:-} " == *" ${name##*/} "* ]]; then
    native_files+=("$file")
  else
    common_files+=("$file")
  fi
done
runner=(bash "$ROOT/scripts/run_test_files.sh" --python "$PYTHON")
if [[ "$test_only" == false ]]; then
  mkdir -p "$ROOT/htmlcov"
  coverage_dir="$(mktemp -d "$ROOT/htmlcov/check.XXXXXX")"
  runner+=(--coverage-dir "$coverage_dir")
fi
status=0
if [[ ${#common_files[@]} -gt 0 ]]; then
  QT_QPA_PLATFORM=offscreen "${runner[@]}" "${common_files[@]}" || status=1
fi
if [[ ${#native_files[@]} -gt 0 ]]; then
  echo "[check] Native $native_backend files: ${#native_files[@]}, one at a time."
  QT_QPA_PLATFORM="$native_backend" CHECK_JOBS=1 "${runner[@]}" "${native_files[@]}" || status=1
fi
if [[ "$test_only" == true ]]; then
  result=passed
  [[ "$status" -eq 0 ]] || result=FAILED
  echo "[check] Tests only $result. Skipped Ruff, formatting, mypy and coverage."
else
  "$PYTHON" "$ROOT/scripts/report_coverage.py" "$coverage_dir" "$coverage_scope" "$status" || status=1
fi
exit "$status"
