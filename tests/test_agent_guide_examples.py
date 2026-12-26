from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.document_file_helpers import write_payload_text
from tests.subprocess_support import CHILD_TIMEOUT

ROOT = Path(__file__).resolve().parents[1]


def _examples() -> list[dict]:
    # test_docs_sync keeps the Korean twin's fenced blocks byte-identical.
    guide = (ROOT / "docs" / "AGENT_CLI.md").read_text(encoding="utf-8")
    return [
        json.loads(block)
        for block in re.findall(r"```json\n(.*?)\n```", guide, re.DOTALL)
    ]


def _example(format_name: str) -> dict:
    return next(item for item in _examples() if item.get("format") == format_name)


def _run(*arguments: str) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "app")
    env["QT_QPA_PLATFORM"] = "offscreen"
    result = subprocess.run(
        [sys.executable, "-m", "chemvas", *arguments],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=CHILD_TIMEOUT,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


def _write(path: Path, value: dict) -> str:
    write_payload_text(path, json.dumps(value), encoding="utf-8")
    return str(path)


def test_documented_composition_template_patch_chain(tmp_path: Path) -> None:
    source = tmp_path / "scheme.cdxml"
    _run(
        "compose-document",
        _write(tmp_path / "scheme.json", _example("chemvas-document-composition")),
        "--output",
        str(source),
    )
    original = source.read_bytes()
    template = _example("chemvas-template-insertion")
    template["source_sha256"] = hashlib.sha256(original).hexdigest()
    ring = tmp_path / "ring-added.cdxml"
    _run(
        "insert-template",
        str(source),
        "--request",
        _write(tmp_path / "ring.json", template),
        "--output",
        str(ring),
    )
    ring_bytes = ring.read_bytes()
    inspection = _run("inspect-document", str(ring))
    assert inspection["next_atom_id"] == 8
    patch = _example("chemvas-graph-patch")
    patch["source_sha256"] = inspection["source_sha256"]
    patch_path = _write(tmp_path / "patch.json", patch)
    _run("apply-patch", str(ring), patch_path, "--dry-run")
    revised = tmp_path / "revised.cdxml"
    _run("apply-patch", str(ring), patch_path, "--output", str(revised))
    result = _run("inspect-document", str(revised))
    assert result["atom_count"] == 9
    for atom in result["atoms"]:
        if atom["element"] == "C":
            assert (
                sum(
                    bond["order"]
                    for bond in result["bonds"]
                    if atom["id"] in (bond["a"], bond["b"])
                )
                <= 4
            )
    _run(
        "render-document",
        str(source),
        "--output",
        str(tmp_path / "journal.svg"),
        "--width-mm",
        "70",
        "--max-height-mm",
        "120",
    )
    assert source.read_bytes() == original
    assert ring.read_bytes() == ring_bytes


def test_composition_diagnostics_name_keys_and_supported_arrow_kinds():
    from chemvas.features.document_composition import compose_document_state

    manifest = {
        "format": "chemvas-document-composition",
        "version": 1,
        "atoms": [],
        "bonds": [],
    }
    with pytest.raises(ValueError, match="missing=.*stroke_style.*unknown=.*outline"):
        compose_document_state(
            {
                **manifest,
                "shapes": [
                    {
                        "shape_kind": "rect",
                        "left": 0,
                        "top": 0,
                        "right": 20,
                        "bottom": 20,
                        "outline": "solid",
                    }
                ],
            }
        )
    with pytest.raises(ValueError, match="settings has unknown keys.*font_typo"):
        compose_document_state({**manifest, "settings": {"font_typo": 12}})
    with pytest.raises(ValueError, match="kind is not supported.*dotted"):
        compose_document_state(
            {
                **manifest,
                "arrows": [{"kind": "dashed", "start": [0, 0], "end": [30, 0]}],
            }
        )


@pytest.mark.skipif(os.name == "nt", reason="runs the documented POSIX shell block")
def test_documented_id_inspection_block_runs_on_cdxml(tmp_path: Path) -> None:
    # The guide once parsed .cdxml bytes as JSON; agents that copied it failed.
    guide = (ROOT / "docs" / "AGENT_CLI.md").read_text(encoding="utf-8")
    section = guide.split("### Inspecting IDs for Patching", 1)[1]
    block = re.search(r"```bash\n(.*?)\n```", section, re.DOTALL)
    assert block is not None
    script = block.group(1)
    assert "json.loads(data)" not in script
    source = (ROOT / "examples" / "first-scheme.cdxml").read_bytes()
    (tmp_path / "drawing.cdxml").write_bytes(source)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, command in (
        ("chemvas", f'exec "{sys.executable}" -m chemvas "$@"'),
        ("python", f'exec "{sys.executable}" "$@"'),
    ):
        shim = bin_dir / name
        shim.write_text(f"#!/bin/sh\n{command}\n", encoding="utf-8")
        shim.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["PYTHONPATH"] = str(ROOT / "app")
    env["QT_QPA_PLATFORM"] = "offscreen"
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=CHILD_TIMEOUT,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert lines[0] == f"source_sha256 {hashlib.sha256(source).hexdigest()}"
    assert any(line.startswith("atom 0 ") for line in lines)
    assert any(line.startswith("bond ") for line in lines)
