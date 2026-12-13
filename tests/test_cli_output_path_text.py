"""Every CLI output option judges the raw text before ``Path`` normalizes it.

``Path("out.cdxml/")`` and ``Path("out.cdxml/.")`` both become the file
``out.cdxml``; a command that accepted them would create a file the user named
as a directory. The check precedes any input read, so these inputs need not
exist.
"""

from __future__ import annotations

import pytest

from chemvas.bootstrap import (
    cdxml_roundtrip,
    document_composition,
    document_layout,
    document_patch,
    document_render,
    document_template,
    reaction_assembly,
)

_COMMANDS = {
    "compose-document": (
        document_composition.run,
        lambda raw: ["compose-document", "request.json", "--output", raw],
    ),
    "layout-document": (
        document_layout.run,
        lambda raw: [
            "layout-document",
            "in.cdxml",
            "--layout",
            "layout.json",
            "--output",
            raw,
        ],
    ),
    "apply-patch": (
        document_patch.run,
        lambda raw: ["apply-patch", "in.cdxml", "patch.json", "--output", raw],
    ),
    "render-document": (
        document_render.run,
        lambda raw: ["render-document", "in.cdxml", "--output", raw],
    ),
    "insert-template": (
        document_template.run,
        lambda raw: [
            "insert-template",
            "in.cdxml",
            "--request",
            "request.json",
            "--output",
            raw,
        ],
    ),
    "assemble-reaction": (
        reaction_assembly.run,
        lambda raw: ["assemble-reaction", "in.cdxml", "--output", raw],
    ),
    "review-cdxml": (
        cdxml_roundtrip.run,
        lambda raw: [
            "review-cdxml",
            "producer.cdxml",
            "--native",
            "native.cdxml",
            "--recover-palette",
            raw,
        ],
    ),
}


@pytest.mark.parametrize("command", sorted(_COMMANDS))
@pytest.mark.parametrize("suffix", ["/", "/.", "/./", "/..", "//"])
def test_cli_output_with_directory_style_text_is_rejected_without_writing(
    tmp_path, monkeypatch, capsys, command, suffix
):
    monkeypatch.chdir(tmp_path)
    # review-cdxml reads both inputs before it reaches the output option.
    (tmp_path / "producer.cdxml").write_bytes(b"<CDXML/>")
    (tmp_path / "native.cdxml").write_bytes(b"<CDXML/>")
    before = {p.name for p in tmp_path.iterdir()}
    run, build = _COMMANDS[command]
    with pytest.raises(SystemExit) as exit_info:
        run(build("out.cdxml" + suffix))
    assert exit_info.value.code == 2
    assert "not a directory" in capsys.readouterr().err
    assert {p.name for p in tmp_path.iterdir()} == before


@pytest.mark.parametrize("command", sorted(_COMMANDS))
def test_cli_output_that_is_only_a_directory_name_is_rejected(
    tmp_path, monkeypatch, capsys, command
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "producer.cdxml").write_bytes(b"<CDXML/>")
    (tmp_path / "native.cdxml").write_bytes(b"<CDXML/>")
    run, build = _COMMANDS[command]
    with pytest.raises(SystemExit) as exit_info:
        run(build("."))
    assert exit_info.value.code == 2
    assert "not a directory" in capsys.readouterr().err
