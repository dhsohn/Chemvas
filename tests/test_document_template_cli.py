from __future__ import annotations

import functools
import hashlib
import json
import os
import subprocess
import sys

import pytest

from chemvas.bootstrap import document_template as cli
from chemvas.bootstrap.document_cli_shared import json_text
from chemvas.domain.document import CANVAS_FILE_VERSION
from chemvas.features.document_composition import compose_document_state
from tests.document_file_helpers import (
    read_document,
    read_payload,
    write_document,
    write_payload_text,
)
from tests.subprocess_support import CHILD_TIMEOUT

# The in-process commands must share one application: creating and
# destroying a QApplication per call crashes Qt on Linux.
pytestmark = pytest.mark.usefixtures("qt_application")


def _files(tmp_path):
    source, request, output = (
        tmp_path / name for name in ("source.cdxml", "template.json", "inserted.cdxml")
    )
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [],
            "bonds": [],
            "notes": [{"text": "preserve 12.30", "x": 400, "y": 200}],
        }
    )
    write_document(source, state, CANVAS_FILE_VERSION)
    request.write_text(
        json_text(
            {
                "format": "chemvas-template-insertion",
                "version": 1,
                "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "ring_size": 6,
                "style": "benzene",
                "position": [100.5, 100],
                "anchor": {"kind": "free"},
            }
        )
    )
    return source, request, output


def _run(source, request, *destination):
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "chemvas",
            "insert-template",
            str(source),
            "--request",
            str(request),
            *map(str, destination),
        ],
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
        env={**os.environ, "PYTHONPATH": "app", "PYTHONDONTWRITEBYTECODE": "1"},
    )


def _run_in_process(capsys, source, request, *destination):
    argv = [
        "insert-template",
        str(source),
        "--request",
        str(request),
        *map(str, destination),
    ]
    try:
        code = cli.run(argv)
    except SystemExit as exit_:
        code = exit_.code
    captured = capsys.readouterr()
    return subprocess.CompletedProcess(argv, code, captured.out, captured.err)


def test_cli_native_dry_run_and_write_have_identical_hash_and_preserve_source(tmp_path):
    source, request, output = _files(tmp_path)
    before = source.read_bytes()
    dry = _run(source, request, "--dry-run")
    assert dry.returncode == 0, dry.stderr
    assert set(tmp_path.iterdir()) == {source, request}
    written = _run(source, request, "--output", output)
    assert written.returncode == 0, written.stderr
    first, second = json.loads(dry.stdout), json.loads(written.stdout)
    assert (
        first["candidate_sha256"]
        == second["candidate_sha256"]
        == hashlib.sha256(output.read_bytes()).hexdigest()
    )
    assert first["written"] is False and second["written"] is True
    assert second["added_atom_ids"] == list(range(6))
    assert source.read_bytes() == before
    candidate = read_document(output)
    assert len(candidate.state["ring_fills"]) == 1
    assert sum(b["order"] == 2 for b in candidate.state["model"]["bonds"]) == 3
    assert candidate.state["notes"] == read_document(source).state["notes"]


# One accepted and one refused anchor go through the public entry point; the
# rest of the grid runs the same command in process.
SUBPROCESS_ANCHOR_CASES = {("regular", "single"), ("regular", "wedge")}


@pytest.mark.parametrize("ring_style", ["regular", "benzene"])
@pytest.mark.parametrize(
    "order,bond_style",
    [
        (1, "single"),
        (2, "double"),
        (2, "double_center"),
        (2, "double_outer"),
        (2, "double_left"),
        (3, "triple"),
        (1, "wedge"),
        (1, "hash"),
        (1, "dotted"),
        (2, "dotted_double"),
        (2, "dotted_double_outer"),
        (1, "bold_in"),
        (1, "bold_center"),
        (1, "bold_out"),
    ],
)
def test_public_cli_bond_anchor_style_boundary_is_explicit_and_preserves_source(
    tmp_path, capsys, ring_style, order, bond_style
):
    run = (
        _run
        if (ring_style, bond_style) in SUBPROCESS_ANCHOR_CASES
        else functools.partial(_run_in_process, capsys)
    )
    source, request, output = _files(tmp_path)
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "C", "x": 0, "y": 0},
                {"id": 1, "element": "C", "x": 40, "y": 0},
            ],
            "bonds": [{"a": 0, "b": 1, "order": order, "style": bond_style}],
        }
    )
    write_document(source, state, CANVAS_FILE_VERSION)
    original = source.read_bytes()
    raw = read_payload(request.read_text())
    raw.update(
        source_sha256=hashlib.sha256(original).hexdigest(),
        style=ring_style,
        position=[20, 20],
        anchor={"kind": "bond", "a": 0, "b": 1},
    )
    write_payload_text(request, json.dumps(raw))
    dry = run(source, request, "--dry-run")
    written = run(source, request, "--output", output)
    assert source.read_bytes() == original
    if bond_style in {
        "single",
        "double",
        "double_center",
        "double_left",
        "double_outer",
    }:
        assert dry.returncode == written.returncode == 0, (dry.stderr, written.stderr)
        assert (
            json.loads(dry.stdout)["candidate_sha256"]
            == hashlib.sha256(output.read_bytes()).hexdigest()
        )
        candidate = read_document(output).state
        assert candidate["model"]["bonds"][0] == state["model"]["bonds"][0]
        original_atoms = read_document(source).state["model"]["atoms"]
        for atom_id, atom_state in original_atoms.items():
            assert candidate["model"]["atoms"][atom_id] == atom_state
    else:
        assert dry.returncode == written.returncode == 2
        expected = (
            "template anchors must not touch wedge/hash stereochemistry"
            if bond_style in {"wedge", "hash"}
            else "template bond anchor must be plain single, or plain double"
        )
        assert expected in dry.stderr
        assert expected in written.stderr
        assert not output.exists()


@pytest.mark.parametrize(
    "case",
    [
        "hash",
        "duplicate",
        "nan",
        "oversized_request",
        "oversized_source",
        "records",
        "existing_output",
        "symlink",
        "source_output",
        "output_extension",
        "missing_parent",
    ],
)
def test_cli_refuses_invalid_input_or_destination_before_native_work(
    tmp_path, monkeypatch, capsys, case
):
    source, request, output = _files(tmp_path)
    if case == "hash":
        raw = read_payload(request.read_text())
        raw["source_sha256"] = "b" * 64
        write_payload_text(request, json.dumps(raw))
    elif case == "duplicate":
        request.write_text('{"version":1,"version":1}')
    elif case == "nan":
        request.write_text('{"position":[NaN,0]}')
    elif case == "oversized_request":
        monkeypatch.setattr(cli, "MAX_REQUEST_BYTES", 20)
    elif case == "oversized_source":
        monkeypatch.setattr(cli, "MAX_DOCUMENT_BYTES", 20)
    elif case == "records":
        monkeypatch.setattr(cli, "MAX_GRAPHICS_RECORDS", 10)
    elif case == "existing_output":
        output.write_bytes(b"do not overwrite")
    elif case == "symlink":
        output.symlink_to(tmp_path / "missing.cdxml")
    elif case == "source_output":
        output = source
    elif case == "output_extension":
        output = output.with_suffix(".json")
    else:
        output = tmp_path / "missing" / "new.cdxml"
    original = source.read_bytes()
    prior_output = output.read_bytes() if output.is_file() else None
    monkeypatch.setattr(
        cli,
        "offscreen_canvas",
        lambda *a, **k: pytest.fail("must reject before Qt construction"),
    )
    with pytest.raises(SystemExit) as error:
        cli.run(
            [
                "insert-template",
                str(source),
                "--request",
                str(request),
                "--output",
                str(output),
            ]
        )
    assert error.value.code == 2
    assert "chemvas: error:" in capsys.readouterr().err
    assert source.read_bytes() == original
    if prior_output is not None:
        assert output.read_bytes() == prior_output
    elif case != "symlink":
        assert not output.exists()


def test_native_failure_leaves_source_and_destination_untouched(tmp_path, monkeypatch):
    source, request, output = _files(tmp_path)
    original = source.read_bytes()
    monkeypatch.setattr(
        cli,
        "insert_template",
        lambda *a: (_ for _ in ()).throw(RuntimeError("injected native failure")),
    )
    with pytest.raises(SystemExit):
        cli.run(
            [
                "insert-template",
                str(source),
                "--request",
                str(request),
                "--output",
                str(output),
            ]
        )
    assert source.read_bytes() == original
    assert not output.exists()


def test_publish_race_does_not_replace_existing_destination(tmp_path, monkeypatch):
    source, request, output = _files(tmp_path)
    original = source.read_bytes()

    def concurrent_output(*args):
        output.write_bytes(b"concurrent document")
        return read_document(source).state, []

    monkeypatch.setattr(cli, "insert_template", concurrent_output)
    with pytest.raises(SystemExit):
        cli.run(
            [
                "insert-template",
                str(source),
                "--request",
                str(request),
                "--output",
                str(output),
            ]
        )
    assert source.read_bytes() == original
    assert output.read_bytes() == b"concurrent document"
    assert not list(tmp_path.glob(".chemvas-create-*"))


def test_candidate_bound_is_checked_before_publish(tmp_path, monkeypatch):
    source, request, output = _files(tmp_path)
    state = read_document(source).state
    state["notes"][0]["text"] = "x" * (len(source.read_bytes()) + 500)
    monkeypatch.setattr(cli, "MAX_DOCUMENT_BYTES", len(source.read_bytes()) + 1)
    monkeypatch.setattr(cli, "insert_template", lambda *a: (state, []))
    with pytest.raises(SystemExit):
        cli.run(
            [
                "insert-template",
                str(source),
                "--request",
                str(request),
                "--output",
                str(output),
            ]
        )
    assert not output.exists()
