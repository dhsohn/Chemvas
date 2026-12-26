"""Small native CDXML pages open on a centered editable sheet of at least 10 mm."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from chemvas.domain.document import CANVAS_FILE_VERSION, Atom
from chemvas.domain.document.sheet import MIN_SHEET_MM, validate_custom_sheet_size
from chemvas.features.cdxml_document import embed_document, parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from tests.document_file_helpers import write_document
from tests.subprocess_support import CHILD_TIMEOUT
from tests.test_cdxml_export import _simple_state

pytestmark = pytest.mark.usefixtures("qt_application")

MM_PER_POINT = 25.4 / 72


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _cli(*args: object) -> subprocess.CompletedProcess[str]:
    app = str(Path(__file__).resolve().parents[1] / "app")
    path = os.pathsep.join(filter(None, (app, os.environ.get("PYTHONPATH"))))
    env = os.environ | {"PYTHONPATH": path, "QT_QPA_PLATFORM": "offscreen"}
    command = [sys.executable, "-m", "chemvas", *map(str, args)]
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        env=env,
        text=True,
        timeout=CHILD_TIMEOUT,
    )


def _cli_json(*args: object) -> dict:
    result = _cli(*args)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _native(width, height, box=None, body="") -> bytes:
    box = box or f"0 0 {width} {height}"
    page = f'<page id="9" Width="{width}" Height="{height}" BoundingBox="{box}">'
    return f'<CDXML BondLength="20">{page}{body}</page></CDXML>'.encode()


def _bond(x: int, y: int) -> str:
    nodes = f'<n id="1" p="{x} {y}"/><n id="2" p="{x + 20} {y}"/>'
    return f'{nodes}<b id="3" B="1" E="2"/>'


def _page(raw: bytes | str) -> dict[str, str | None]:
    page = ET.fromstring(raw).find("page")
    assert page is not None
    return {key: page.get(key) for key in ("Width", "Height", "BoundingBox")}


def _bond_length(raw: bytes | str) -> float:
    return float(ET.fromstring(raw).attrib["BondLength"])


def _native_span(raw: bytes) -> float:
    (x1, y1), (x2, y2) = sorted(
        tuple(map(float, node.attrib["p"].split()))
        for node in ET.fromstring(raw).iter("n")
        if node.get("NodeType", "Element") == "Element" and node.get("p")
    )
    assert y1 == pytest.approx(y2)
    return x2 - x1


def _points(atoms) -> list[tuple[float, float]]:
    return sorted((atom["x"], atom["y"]) for atom in atoms)


def _assert_points(actual, expected) -> None:
    # pytest.approx does not accept nested tuples, so compare one point at a time.
    for point, target in zip(actual, expected, strict=True):
        assert point == pytest.approx(target, rel=1e-6, abs=1e-9)


def test_cli_horizontal_bond_keeps_short_page(tmp_path: Path) -> None:
    source, short = tmp_path / "bond.cdxml", tmp_path / "short.cdxml"
    png, rerendered = tmp_path / "bond.png", tmp_path / "rerendered.cdxml"
    carbons = {0: Atom("C", 0.0, 0.0), 1: Atom("C", 20.0, 0.0)}
    write_document(source, _simple_state(atoms=carbons), CANVAS_FILE_VERSION)
    _cli_json("render-document", source, "--output", short, "--background", "white")
    exported = short.read_bytes()
    digest = _sha256(exported)
    assert b"ChemvasDocument" not in exported

    state = parse_cdxml_document(exported).state
    settings, owned = state["settings"], state["cdxml_source"]["xml"]
    width, height = (float(_page(exported)[key]) for key in ("Width", "Height"))
    assert min(width, height) * MM_PER_POINT < MIN_SHEET_MM
    assert settings["sheet_size"] == "Custom"
    assert settings["sheet_custom_size_mm"] == pytest.approx(
        [max(MIN_SHEET_MM, side * MM_PER_POINT) for side in (width, height)]
    )
    assert settings["bond_length_px"] == pytest.approx(_bond_length(exported))
    assert state["cdxml_source"]["offset"] == pytest.approx([width / 2, height / 2])
    assert _page(owned) == _page(exported)
    assert _bond_length(owned) == _bond_length(exported)
    span = _native_span(exported)
    points = _points(state["model"]["atoms"].values())
    _assert_points(points, [(-span / 2, 0), (span / 2, 0)])

    inspection = _cli_json("inspect-document", short)
    assert inspection["source_sha256"] == digest
    assert (inspection["atom_count"], inspection["bond_count"]) == (2, 1)
    assert [(b["order"], b["style"]) for b in inspection["bonds"]] == [(1, "single")]
    _assert_points(_points(inspection["atoms"]), points)

    png_flags = ("--background", "white", "--dpi", "300")
    for output, flags in ((png, png_flags), (rerendered, ())):
        report = _cli_json("render-document", short, "--output", output, *flags)
        assert report["source_sha256"] == digest
        assert report["output_sha256"] == _sha256(output.read_bytes())
    assert short.read_bytes() == exported
    again = rerendered.read_bytes()
    assert _bond_length(again) == pytest.approx(_bond_length(exported))
    assert _native_span(again) == pytest.approx(span)

    saved = update_native_document(state)
    assert _page(saved) == _page(exported)
    assert _bond_length(saved) == _bond_length(exported)
    for raw in (embed_document(saved, state), saved):
        reopened = parse_cdxml_document(raw).state
        for key in ("sheet_custom_size_mm", "bond_length_px"):
            assert reopened["settings"][key] == pytest.approx(settings[key])
        _assert_points(_points(reopened["model"]["atoms"].values()), points)
        assert _page(reopened["cdxml_source"]["xml"]) == _page(exported)


def test_short_axis_expands_around_nonzero_page_origin() -> None:
    raw = _native(200, 8, box="4 1 204 9", body=_bond(94, 5))
    state = parse_cdxml_document(raw).state
    assert state["cdxml_source"]["offset"] == pytest.approx([104, 5])
    assert state["settings"]["sheet_custom_size_mm"] == pytest.approx(
        [200 * MM_PER_POINT, MIN_SHEET_MM]
    )
    _assert_points(_points(state["model"]["atoms"].values()), [(-10, 0), (10, 0)])
    assert _page(state["cdxml_source"]["xml"]) == _page(raw)


def test_page_above_minimum_keeps_its_size() -> None:
    state = parse_cdxml_document(_native(100, 80, body=_bond(40, 40))).state
    assert state["settings"]["sheet_custom_size_mm"] == pytest.approx(
        [100 * MM_PER_POINT, 80 * MM_PER_POINT]
    )


@pytest.mark.parametrize(("width", "height"), [(0, 40), (40, 0), (-3, 40), (40, -3)])
def test_non_positive_page_size_is_rejected(width: int, height: int) -> None:
    with pytest.raises(ValueError, match="Invalid CDXML page size"):
        parse_cdxml_document(_native(width, height))


@pytest.mark.parametrize(
    ("command", "width", "height"),
    [("inspect-document", 0, 40), ("render-document", 40, -3)],
)
def test_cli_rejects_invalid_page_size(tmp_path, command, width, height) -> None:
    source, output = tmp_path / "invalid.cdxml", tmp_path / "unused.png"
    raw = _native(width, height)
    source.write_bytes(raw)
    flags = ("--output", output) if command == "render-document" else ()
    result = _cli(command, source, *flags)
    assert result.returncode == 2
    assert "Invalid CDXML page size" in result.stderr
    assert not output.exists()
    assert source.read_bytes() == raw


def test_user_sheet_limits_stay_enforced() -> None:
    with pytest.raises(ValueError, match="10 to 3000"):
        parse_cdxml_document(_native(9000, 9000, body=_bond(100, 100)))
    for size in ([9.0, 20.0], [20.0, 3000.1]):
        with pytest.raises(ValueError, match="10 to 3000"):
            validate_custom_sheet_size(size)
