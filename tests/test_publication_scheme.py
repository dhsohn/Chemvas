from __future__ import annotations

import hashlib
import io
import json
import math
import os
import runpy
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from chemvas.bootstrap import (
    document_composition,
    document_layout,
    document_layout_check,
    document_patch,
    document_render,
    document_template,
)
from tests.document_file_helpers import read_payload, write_payload_text
from tests.subprocess_support import CHILD_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "examples" / "publication_scheme.py"
COMMAND_MODULES = {
    "compose-document": document_composition,
    "insert-template": document_template,
    "inspect-document": document_patch,
    "apply-patch": document_patch,
    "layout-document": document_layout,
    "check-layout": document_layout_check,
    "render-document": document_render,
}

# The failure-injection cases replace CLI subprocesses with in-process calls.
# Keep one application alive across those calls instead of recreating Qt.
pytestmark = pytest.mark.usefixtures("qt_application")


def _command_in_process(*args: object) -> dict:
    """The recipe's command(), with each command run in this process."""
    from PyQt6.QtWidgets import QApplication

    assert QApplication.instance() is not None, "Recipe tests must own a QApplication"
    argv = [str(arg) for arg in args]
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            code = COMMAND_MODULES[argv[0]].run(argv)
        except SystemExit as exit_:
            code = exit_.code
    if code:
        raise RuntimeError(
            f"Chemvas command failed ({argv[0]}): "
            f"{stderr.getvalue() or stdout.getvalue()}"
        )
    return json.loads(stdout.getvalue())


@pytest.fixture(autouse=True)
def _pin_recipe_child_source(monkeypatch):
    # runpy uses pytest's import path, but recipe subprocesses do not inherit it.
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "app"))


@pytest.fixture(scope="module")
def publication(tmp_path_factory):
    output = tmp_path_factory.mktemp("publication") / "new"
    result = subprocess.run(
        [sys.executable, str(RECIPE), "--output-dir", str(output)],
        capture_output=True,
        text=True,
        check=False,
        timeout=CHILD_TIMEOUT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "app")},
    )
    assert result.returncode == 0, result.stderr
    return output, json.loads(result.stdout)


def test_publication_recipe_preserves_common_physical_scale_and_real_scripts(
    publication,
):
    directory, manifest = publication
    assert manifest["synthetic_example_only"] is True
    widths = []
    for figure in manifest["figures"]:
        widths.append(figure["embed_width_mm"])
        path = directory / figure["document"]
        assert figure["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        receipt = figure["layout_check"]
        report_path = directory / receipt["report"]
        assert receipt["sha256"] == hashlib.sha256(report_path.read_bytes()).hexdigest()
        qa = read_payload(report_path.read_text())
        assert qa["ok"] and qa["warning_count"] == 0
        assert qa["source_sha256"] == figure["source_sha256"]
        state = read_payload(path.read_text())["state"]
        assert len(state["notes"]) == 2  # captions only, no duplicate heading
        for note in state["notes"]:
            assert "vertical-align:sub" in note["html"].replace(" ", "")
            assert "vertical-align:super" in note["html"].replace(" ", "")
            assert "_" not in note["text"]
        for report in figure["exports"].values():
            assert report["source_sha256"] == figure["source_sha256"]
            font = report["font_readability"]
            assert font["status"] == "passed"
            assert font["minimum_font_pt"] >= 6
            assert font["coverage"]["atom"]["minimum_pt"] == pytest.approx(
                8.15, abs=0.08
            )
            assert font["coverage"]["note"]["minimum_pt"] == pytest.approx(
                8.15, abs=0.08
            )
            assert font["coverage"]["note_script"]["minimum_pt"] < 7
            bond_mm = font["scene_to_output_pt"] * manifest["bond_units"] * 25.4 / 72
            assert bond_mm == pytest.approx(5, abs=0.04)
            assert report["height_points"] * 25.4 / 72 < 105
            assert Path(report["output"]).is_file()
    assert widths[1] > widths[0]  # longer figure, never per-figure fit-to-width


def test_publication_template_and_terminal_angle_are_native_and_regular(publication):
    directory, _ = publication
    state = read_payload((directory / "methoxy.cdxml").read_text())["state"]
    atoms = state["model"]["atoms"]
    assert len(state["ring_fills"]) == 1
    ring = state["ring_fills"][0]
    assert len(set(ring["atom_ids"])) == 6
    assert ring["alpha"] == 0
    for bond in state["model"]["bonds"]:
        a, b = atoms[str(bond["a"])], atoms[str(bond["b"])]
        assert math.hypot(a["x"] - b["x"], a["y"] - b["y"]) == pytest.approx(40)
    pivot, terminal = atoms["6"], atoms["7"]
    ring_neighbor = next(b for b in state["model"]["bonds"] if b["b"] == 6)
    reference = atoms[str(ring_neighbor["a"])]

    def direction(atom):
        return math.atan2(atom["y"] - pivot["y"], atom["x"] - pivot["x"])

    angle = math.degrees(direction(terminal) - direction(reference))
    assert (angle + 180) % 360 - 180 == pytest.approx(120)


def test_publication_alignment_does_not_move_captions_or_x(publication):
    directory, manifest = publication
    for figure in manifest["figures"]:
        name = Path(figure["document"]).stem
        before = read_payload((directory / f"{name}-arranged.cdxml").read_text())[
            "state"
        ]
        after = read_payload((directory / figure["document"]).read_text())["state"]
        assert before["notes"] == after["notes"]
        assert before["groups"] == after["groups"]
        assert before["model"]["bonds"] == after["model"]["bonds"]
        for atom_id, atom in before["model"]["atoms"].items():
            assert atom["x"] == after["model"]["atoms"][atom_id]["x"]
        report = read_payload((directory / f"{name}-alignment-report.json").read_text())
        assert report["mode"] == "align-y"
        assert report["part_count"] == (3 if name == "independent-parts" else 2)


def test_publication_recipe_refuses_existing_directory_without_changes(publication):
    directory, _ = publication
    before = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir()
    }
    result = subprocess.run(
        [sys.executable, str(RECIPE), "--output-dir", str(directory)],
        capture_output=True,
        text=True,
        check=False,
        timeout=CHILD_TIMEOUT,
    )
    assert result.returncode == 2
    with pytest.raises(FileExistsError) as error:
        directory.mkdir()
    assert str(error.value) in result.stderr
    assert before == {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir()
    }


def test_publication_recipe_stops_on_layout_warning(monkeypatch):
    namespace = runpy.run_path(str(RECIPE))

    def warned(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 1, '{"ok": false}', "")

    monkeypatch.setattr(subprocess, "run", warned)
    with pytest.raises(RuntimeError, match="check-layout"):
        namespace["command"]("check-layout", "synthetic.cdxml")


@pytest.mark.parametrize("stage", ["check-layout", "render-document"])
def test_publication_stops_on_stale_native_source_report(tmp_path, monkeypatch, stage):
    namespace = runpy.run_path(str(RECIPE))
    called = []

    def stale(*args):
        called.append(args[0])
        report = _command_in_process(*args)
        if args[0] == stage:
            return {**report, "source_sha256": "0" * 64}
        return report

    monkeypatch.setitem(namespace["figure"].__globals__, "command", stale)
    directory = tmp_path / "new"
    with pytest.raises(ValueError, match="source SHA-256"):
        namespace["build"](directory)
    assert not (directory / "manifest.json").exists()
    assert not (directory / "pair.svg").exists()
    assert not (directory / "pair.png").exists()
    if stage == "check-layout":
        assert "render-document" not in called


def test_publication_rejects_outside_molecules_before_export(tmp_path, monkeypatch):
    namespace = runpy.run_path(str(RECIPE))
    called = []

    def displaced(*args):
        called.append(args[0])
        report = _command_in_process(*args)
        if args[0] == "layout-document" and Path(args[-1]).name == "pair.cdxml":
            path = Path(args[-1])
            native = read_payload(path.read_text())
            # Notes stay inside. The failure must be the molecular footprint,
            # not the pre-existing note-only boundary check.
            for atom in native["state"]["model"]["atoms"].values():
                atom["x"] += 1000
            for ring in native["state"]["ring_fills"]:
                for point in ring["points"]:
                    point[0] += 1000
            write_payload_text(path, json.dumps(native))
        return report

    monkeypatch.setitem(namespace["figure"].__globals__, "command", displaced)
    directory = tmp_path / "new"
    with pytest.raises(RuntimeError, match="outside-sheet"):
        namespace["build"](directory)
    assert "render-document" not in called
    assert not (directory / "manifest.json").exists()


@pytest.mark.parametrize("when", ["before", "during"])
def test_publication_refuses_changed_native_bytes(
    publication, tmp_path, monkeypatch, when
):
    directory, manifest = publication
    source = tmp_path / "native.cdxml"
    source.write_bytes((directory / manifest["figures"][0]["document"]).read_bytes())
    expected = hashlib.sha256(source.read_bytes()).hexdigest()
    namespace = runpy.run_path(str(RECIPE))
    called = []

    def changed(*args):
        called.append(args[0])
        source.write_bytes(source.read_bytes() + b"\n")
        return {"source_sha256": expected}

    if when == "before":
        source.write_bytes(source.read_bytes() + b"\n")
    monkeypatch.setitem(namespace["document_command"].__globals__, "command", changed)
    with pytest.raises(ValueError, match="source SHA-256"):
        namespace["document_command"]("check-layout", source, expected)
    assert called == ([] if when == "before" else ["check-layout"])


def test_publication_examples_fit_native_sheet_without_scaling(publication):
    from PyQt6.QtWidgets import QApplication

    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for
    from chemvas.ui.export.export_scope import collect_export_items, content_bounds
    from tests.document_file_helpers import read_document

    application = QApplication.instance() or QApplication([])
    directory, manifest = publication
    for figure in manifest["figures"]:
        state = read_document(directory / figure["document"]).state
        with offscreen_canvas(state, command="publication-sheet-test") as (canvas, _):
            application.processEvents()
            bounds = content_bounds(collect_export_items(canvas.scene()))
            assert bounds is not None
            assert sheet_rect_for(canvas).contains(bounds)
