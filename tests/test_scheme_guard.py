"""Tests for examples/scheme_guard.py scientific integrity checks."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = ROOT / "examples"
SOURCE = EXAMPLES_DIR / "first-scheme.cdxml"
if str(EXAMPLES_DIR) not in sys.path:
    sys.path.insert(0, str(EXAMPLES_DIR))

from scheme_guard import verify_scheme

_MARKER = re.compile(
    rb"\n<!-- ChemvasDocument:([0-9a-f]{64}):([A-Za-z0-9+/=]+) -->[ \t\r\n]*\Z"
)
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_COMP_0 = [0, 1, 2, 3, 4, 5, 6, 7]
_COMP_1 = [8, 9, 10, 11, 12, 13, 14, 15]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_layout(source: Path, output_dir: Path, gap: float) -> tuple[Path, dict]:
    output_dir.mkdir()
    layout_path = output_dir / "layout.json"
    output_path = output_dir / "arranged.cdxml"
    request = {
        "format": "chemvas-scheme-layout",
        "version": 1,
        "source_sha256": _sha256(source),
        "gap": gap,
        "rows": [{"blocks": [{"atoms": _COMP_0}, {"atoms": _COMP_1}], "arrows": [0]}],
    }
    layout_path.write_text(json.dumps(request), encoding="utf-8")

    env = os.environ.copy()
    app_dir = str(ROOT / "app")
    env["PYTHONPATH"] = (
        f"{app_dir}{os.pathsep}{env['PYTHONPATH']}"
        if env.get("PYTHONPATH")
        else app_dir
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "chemvas",
            "layout-document",
            str(source),
            "--layout",
            str(layout_path),
            "--output",
            str(output_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=60,
        check=True,
    )
    return output_path, json.loads(proc.stdout)


def _split_cdxml(path: Path) -> tuple[bytes, dict]:
    raw = path.read_bytes()
    match = _MARKER.search(raw)
    assert match is not None
    payload = json.loads(base64.b64decode(match[2]).decode("utf-8"))
    return raw[: match.start()], payload


def _write_cdxml(target: Path, xml_bytes: bytes, payload: dict) -> Path:
    encoded = base64.b64encode(json.dumps(payload, ensure_ascii=True).encode("ascii"))
    digest = hashlib.sha256(xml_bytes).hexdigest().encode("ascii")
    target.write_bytes(
        xml_bytes + b"\n<!-- ChemvasDocument:" + digest + b":" + encoded + b" -->\n"
    )
    return target


def _mutate_state(source: Path, target: Path, mutator) -> Path:
    xml_bytes, payload = _split_cdxml(source)
    mutator(payload["state"])
    return _write_cdxml(target, xml_bytes, payload)


def _rebind_xml(source: Path, target: Path, mutator) -> Path:
    xml_bytes, payload = _split_cdxml(source)
    root = ET.fromstring(xml_bytes.decode("utf-8-sig"))
    mutator(root)
    updated_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return _write_cdxml(target, updated_xml, payload)


@pytest.fixture(scope="module")
def layout_candidates(tmp_path_factory: pytest.TempPathFactory) -> dict:
    base = tmp_path_factory.mktemp("scheme_guard")
    cand_12, report_12 = _run_layout(SOURCE, base / "gap12", gap=12)
    cand_6, report_6 = _run_layout(SOURCE, base / "gap6", gap=6)
    return {
        "cand_12": cand_12,
        "placements_12": report_12["placements"],
        "cand_6": cand_6,
        "placements_6": report_6["placements"],
    }


def test_supported_cli_layout_passes_with_invariant_digest(
    layout_candidates: dict, tmp_path: Path
) -> None:
    digest_12 = verify_scheme(
        SOURCE, layout_candidates["cand_12"], layout_candidates["placements_12"]
    )
    digest_6 = verify_scheme(
        SOURCE, layout_candidates["cand_6"], layout_candidates["placements_6"]
    )
    assert _SHA256_RE.fullmatch(digest_12)
    assert digest_12 == digest_6

    # Chaining verified candidates yields the same invariant digest.
    rel_placements = [
        {
            "atoms": p6["atoms"],
            "dx": p6["dx"] - p12["dx"],
            "dy": p6["dy"] - p12["dy"],
        }
        for p12, p6 in zip(
            layout_candidates["placements_12"],
            layout_candidates["placements_6"],
            strict=True,
        )
    ]
    assert (
        verify_scheme(
            layout_candidates["cand_12"], layout_candidates["cand_6"], rel_placements
        )
        == digest_12
    )

    # Re-serializing XML with no semantic change still passes.
    noop = _rebind_xml(
        layout_candidates["cand_12"], tmp_path / "noop.cdxml", lambda _root: None
    )
    assert verify_scheme(SOURCE, noop, layout_candidates["placements_12"]) == digest_12


def test_arrow_control_point_translation_verified(tmp_path: Path) -> None:
    before = _mutate_state(
        SOURCE,
        tmp_path / "before_ctrl.cdxml",
        lambda state: state["arrows"][0].__setitem__("control", [0.0, -5.0]),
    )

    # Rigidly translate arrow (start, end, control) and its native embeddedobject.
    adx, ady = -10.0, 4.0
    xml_bytes, payload = _split_cdxml(before)
    arrow = payload["state"]["arrows"][0]
    for field in ("start", "end", "control"):
        arrow[field] = [arrow[field][0] + adx, arrow[field][1] + ady]
    root = ET.fromstring(xml_bytes.decode("utf-8-sig"))
    arrow_eo = root.findall("./page/embeddedobject")[-1]
    bx1, by1, bx2, by2 = map(float, arrow_eo.attrib["BoundingBox"].split())
    arrow_eo.attrib["BoundingBox"] = (
        f"{bx1 + adx:.9f} {by1 + ady:.9f} {bx2 + adx:.9f} {by2 + ady:.9f}"
    )
    after = _write_cdxml(
        tmp_path / "after_ctrl.cdxml",
        ET.tostring(root, encoding="utf-8", xml_declaration=True),
        payload,
    )
    placements = [
        {"atoms": _COMP_0, "dx": 0.0, "dy": 0.0},
        {"atoms": _COMP_1, "dx": 0.0, "dy": 0.0},
    ]
    assert _SHA256_RE.fullmatch(verify_scheme(before, after, placements))

    # Leaving control behind (or changing it) must fail.
    bad_ctrl = _mutate_state(
        after,
        tmp_path / "bad_ctrl.cdxml",
        lambda state: state["arrows"][0].__setitem__("control", [0.0, -5.0]),
    )
    with pytest.raises(ValueError, match="control"):
        verify_scheme(before, bad_ctrl, placements)


def test_rejects_invalid_or_split_placements(layout_candidates: dict) -> None:
    cand = layout_candidates["cand_12"]
    p0, p1 = layout_candidates["placements_12"]

    bad_cases = [
        [],
        [{"atoms": _COMP_0[:6], "dx": p0["dx"], "dy": p0["dy"]}, p1],
        [
            {"atoms": _COMP_0[:6], "dx": p0["dx"], "dy": p0["dy"]},
            {"atoms": _COMP_0[6:], "dx": p0["dx"], "dy": p0["dy"]},
            p1,
        ],
        [{"atoms": [*_COMP_0, 0], "dx": p0["dx"], "dy": p0["dy"]}, p1],
        [{"atoms": [*_COMP_0, 999], "dx": p0["dx"], "dy": p0["dy"]}, p1],
        [{"atoms": _COMP_0, "dx": True, "dy": 0.0}, p1],
        [{"atoms": _COMP_0, "dx": float("nan"), "dy": 0.0}, p1],
        [{"atoms": _COMP_0, "dx": p0["dx"] + 1.0, "dy": p0["dy"]}, p1],
    ]
    for bad in bad_cases:
        with pytest.raises(ValueError):
            verify_scheme(SOURCE, cand, bad)


@pytest.mark.parametrize(
    ("name", "mutator"),
    [
        (
            "non_rigid_atom",
            lambda s: s["model"]["atoms"]["8"].__setitem__(
                "x", s["model"]["atoms"]["8"]["x"] + 2.0
            ),
        ),
        (
            "element_edit",
            lambda s: s["model"]["atoms"]["15"].__setitem__("element", "N"),
        ),
        (
            "bond_order_edit",
            lambda s: s["model"]["bonds"][-1].__setitem__("order", 1),
        ),
        (
            "ring_fill_lag",
            lambda s: s["ring_fills"][1]["points"][0].__setitem__(
                0, s["ring_fills"][1]["points"][0][0] + 1.0
            ),
        ),
        (
            "arrow_vector_stretched",
            lambda s: s["arrows"][0]["end"].__setitem__(
                0, s["arrows"][0]["end"][0] + 5.0
            ),
        ),
        (
            "arrow_label_edit",
            lambda s: s["arrows"][0]["labels"].__setitem__("above", "CrO_{3}"),
        ),
        (
            "arrow_null_control_added",
            lambda s: s["arrows"][0].__setitem__("control", [0.0, 0.0]),
        ),
        (
            "settings_font_edit",
            lambda s: s["settings"].__setitem__("text_font_size", 8),
        ),
        (
            "added_note",
            lambda s: s["notes"].append({"text": "extra", "x": 0.0, "y": 0.0}),
        ),
        (
            "bogus_groups",
            lambda s: s.__setitem__("groups", [{"atoms": [0, 1], "items": []}]),
        ),
    ],
)
def test_rejects_state_tampering(
    layout_candidates: dict, tmp_path: Path, name: str, mutator
) -> None:
    tampered = _mutate_state(
        layout_candidates["cand_12"], tmp_path / f"{name}.cdxml", mutator
    )
    with pytest.raises(ValueError):
        verify_scheme(SOURCE, tampered, layout_candidates["placements_12"])


def test_rejects_missing_or_unbound_snapshot(
    layout_candidates: dict, tmp_path: Path
) -> None:
    cand = layout_candidates["cand_12"]
    placements = layout_candidates["placements_12"]

    xml_bytes, _payload = _split_cdxml(cand)
    stripped = tmp_path / "stripped.cdxml"
    stripped.write_bytes(xml_bytes)
    with pytest.raises(ValueError, match="snapshot"):
        verify_scheme(SOURCE, stripped, placements)

    # Mutate XML without updating the snapshot digest.
    raw = cand.read_bytes()
    unbound = tmp_path / "unbound.cdxml"
    unbound.write_bytes(raw.replace(b'Order="2"', b'Order="1"', 1))
    with pytest.raises(ValueError, match="snapshot"):
        verify_scheme(SOURCE, unbound, placements)


def _shift_native_atom(root: ET.Element) -> None:
    node = root.find("./page/fragment/n")
    assert node is not None
    x, y = map(float, node.attrib["p"].split())
    node.attrib["p"] = f"{x + 1.0:.9f} {y:.9f}"


def _shift_native_atom_label(root: ET.Element) -> None:
    label = root.find("./page/fragment/n/t")
    assert label is not None
    x, y = map(float, label.attrib["p"].split())
    label.attrib["p"] = f"{x + 1.5:.9f} {y:.9f}"


def _mutate_native_label(root: ET.Element) -> None:
    span = root.find("./page/fragment/n/t/s")
    assert span is not None
    span.text = "N"


def _mutate_native_color(root: ET.Element) -> None:
    colortable = root.find("./colortable")
    span = root.find("./page/fragment/n/t/s")
    assert colortable is not None and span is not None
    color_index = int(span.attrib["color"]) - 2
    colortable[color_index].attrib["r"] = "1"


def _mutate_native_bond_order(root: ET.Element) -> None:
    bond = root.find("./page/fragment/b[@Order='2']")
    assert bond is not None
    bond.attrib["Order"] = "1"


def _mutate_native_bond_double_pos(root: ET.Element) -> None:
    bond = root.find("./page/fragment/b[@DoublePosition]")
    assert bond is not None
    bond.attrib["DoublePosition"] = "Right"


def _mutate_native_png(root: ET.Element) -> None:
    eo = root.findall("./page/embeddedobject")[-1]
    data = bytearray(bytes.fromhex(eo.attrib["PNG"]))
    data[-1] ^= 0x01
    eo.attrib["PNG"] = data.hex()


def _shift_native_box_wrongly(root: ET.Element) -> None:
    eo = root.findall("./page/embeddedobject")[2]
    x1, y1, x2, y2 = map(float, eo.attrib["BoundingBox"].split())
    eo.attrib["BoundingBox"] = f"{x1 + 3.0:.9f} {y1:.9f} {x2 + 3.0:.9f} {y2:.9f}"


def _stretch_native_box(root: ET.Element) -> None:
    eo = root.findall("./page/embeddedobject")[-1]
    x1, y1, x2, y2 = map(float, eo.attrib["BoundingBox"].split())
    eo.attrib["BoundingBox"] = f"{x1:.9f} {y1:.9f} {x2 + 4.0:.9f} {y2:.9f}"


def _add_hidden_native_note(root: ET.Element) -> None:
    page = root.find("./page")
    assert page is not None
    note = ET.SubElement(page, "t", {"id": "999", "p": "100 100", "Z": "99"})
    span = ET.SubElement(note, "s", {"font": "3", "size": "12", "color": "3"})
    span.text = "hidden"


@pytest.mark.parametrize(
    ("name", "mutator"),
    [
        ("atom_coord", _shift_native_atom),
        ("atom_label_pos", _shift_native_atom_label),
        ("atom_label_text", _mutate_native_label),
        ("resolved_color", _mutate_native_color),
        ("bond_order", _mutate_native_bond_order),
        ("bond_double_position", _mutate_native_bond_double_pos),
        ("png_bytes", _mutate_native_png),
        ("box_wrong_shift", _shift_native_box_wrongly),
        ("box_stretched", _stretch_native_box),
        ("hidden_note", _add_hidden_native_note),
    ],
)
def test_rejects_rebound_snapshot_hidden_xml_edits(
    layout_candidates: dict, tmp_path: Path, name: str, mutator
) -> None:
    rebound = _rebind_xml(
        layout_candidates["cand_12"], tmp_path / f"rebound_{name}.cdxml", mutator
    )
    with pytest.raises(ValueError):
        verify_scheme(SOURCE, rebound, layout_candidates["placements_12"])


def _set_bond_z(root: ET.Element, bond_id: str, z_val: str | None) -> None:
    bond = root.find(f"./page/fragment/b[@id='{bond_id}']")
    assert bond is not None
    if z_val is None:
        bond.attrib.pop("Z", None)
    else:
        bond.attrib["Z"] = z_val


def _swap_bond_z(root: ET.Element, id_a: str, id_b: str) -> None:
    bond_a = root.find(f"./page/fragment/b[@id='{id_a}']")
    bond_b = root.find(f"./page/fragment/b[@id='{id_b}']")
    assert bond_a is not None and bond_b is not None
    z_a = bond_a.attrib.pop("Z", None)
    z_b = bond_b.attrib.pop("Z", None)
    if z_b is not None:
        bond_a.attrib["Z"] = z_b
    if z_a is not None:
        bond_b.attrib["Z"] = z_a


def _with_crossing_bonds(
    source: Path,
    target: Path,
    z_a: str | None = "22",
    z_b: str | None = "23",
    xml_mutator=None,
) -> Path:
    xml_bytes, payload = _split_cdxml(source)
    payload["state"]["model"]["bonds"].extend(
        [
            {"a": 9, "b": 12, "order": 1, "style": "single", "color": "#000000"},
            {"a": 10, "b": 13, "order": 1, "style": "single", "color": "#000000"},
        ]
    )
    root = ET.fromstring(xml_bytes.decode("utf-8-sig"))
    frag = root.find("./page/fragment")
    assert frag is not None
    for bid, b_id, e_id, z_val in (
        ("24", "7", "10", z_a),
        ("25", "8", "11", z_b),
    ):
        attrib = {"id": bid, "B": b_id, "E": e_id}
        if z_val is not None:
            attrib["Z"] = z_val
        ET.SubElement(frag, "b", attrib)
    if xml_mutator is not None:
        xml_mutator(root)
    updated_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return _write_cdxml(target, updated_xml, payload)


def test_rebound_crossing_bond_z_order_enforced(
    layout_candidates: dict, tmp_path: Path
) -> None:
    cand = layout_candidates["cand_12"]
    placements = layout_candidates["placements_12"]

    before = _with_crossing_bonds(SOURCE, tmp_path / "before_cross.cdxml")
    after_ok = _with_crossing_bonds(cand, tmp_path / "after_cross_ok.cdxml")
    digest = verify_scheme(before, after_ok, placements)
    assert _SHA256_RE.fullmatch(digest)

    # Positive control: harmless renumbering preserving crossing bond order passes.
    after_renumbered = _rebind_xml(
        after_ok,
        tmp_path / "after_cross_renumbered.cdxml",
        lambda r: _swap_bond_z(r, "21", "24"),
    )
    assert verify_scheme(before, after_renumbered, placements) == digest

    # Swapping Z between crossing bonds with an unchanged multiset must fail.
    after_swapped = _rebind_xml(
        after_ok,
        tmp_path / "after_cross_swapped.cdxml",
        lambda r: _swap_bond_z(r, "24", "25"),
    )
    with pytest.raises(ValueError, match="Z-order"):
        verify_scheme(before, after_swapped, placements)

    # Numeric comparison: flipping 2 < 9 to 10 > 9 must fail (lexicographically both <).
    before_num = _with_crossing_bonds(
        SOURCE,
        tmp_path / "before_num.cdxml",
        z_a="2",
        z_b="23",
        xml_mutator=lambda r: _swap_bond_z(r, "20", "25"),
    )
    after_num = _with_crossing_bonds(
        cand,
        tmp_path / "after_num.cdxml",
        z_a="2",
        z_b="23",
        xml_mutator=lambda r: (
            _swap_bond_z(r, "20", "25"),
            _swap_bond_z(r, "21", "24"),
        ),
    )
    with pytest.raises(ValueError, match="Z-order"):
        verify_scheme(before_num, after_num, placements)

    # Ties: preserving a tie under renumbering passes; breaking a tie fails.
    before_tie = _with_crossing_bonds(
        SOURCE,
        tmp_path / "before_tie.cdxml",
        z_a="22",
        z_b="22",
        xml_mutator=lambda r: _set_bond_z(r, "21", "9"),
    )
    after_tie_preserved = _with_crossing_bonds(
        cand,
        tmp_path / "after_tie_preserved.cdxml",
        z_a="22",
        z_b="22",
        xml_mutator=lambda r: (
            _set_bond_z(r, "21", "9"),
            _swap_bond_z(r, "20", "24"),
            _swap_bond_z(r, "21", "25"),
        ),
    )
    assert _SHA256_RE.fullmatch(
        verify_scheme(before_tie, after_tie_preserved, placements)
    )
    after_tie_broken = _with_crossing_bonds(
        cand,
        tmp_path / "after_tie_broken.cdxml",
        z_a="22",
        z_b="22",
        xml_mutator=lambda r: (_set_bond_z(r, "21", "9"), _swap_bond_z(r, "21", "25")),
    )
    with pytest.raises(ValueError, match="Z-order"):
        verify_scheme(before_tie, after_tie_broken, placements)

    # Missing Z on a crossing bond: unchanged passes; swapping or renumbering partner fails.
    before_missing = _with_crossing_bonds(
        SOURCE, tmp_path / "before_missing.cdxml", z_a=None, z_b="23"
    )
    after_missing_ok = _with_crossing_bonds(
        cand, tmp_path / "after_missing_ok.cdxml", z_a=None, z_b="23"
    )
    assert _SHA256_RE.fullmatch(
        verify_scheme(before_missing, after_missing_ok, placements)
    )
    after_missing_swapped = _rebind_xml(
        after_missing_ok,
        tmp_path / "after_missing_swapped.cdxml",
        lambda r: _swap_bond_z(r, "24", "25"),
    )
    with pytest.raises(ValueError, match="Z-order"):
        verify_scheme(before_missing, after_missing_swapped, placements)
    after_missing_renumbered = _rebind_xml(
        after_missing_ok,
        tmp_path / "after_missing_renumbered.cdxml",
        lambda r: _swap_bond_z(r, "21", "25"),
    )
    with pytest.raises(ValueError, match="Z-order"):
        verify_scheme(before_missing, after_missing_renumbered, placements)

    # Malformed bond endpoints or non-numeric Z fail closed when Z changes.
    def _drop_bond_begin(root: ET.Element) -> None:
        bond = root.find("./page/fragment/b[@id='24']")
        assert bond is not None
        bond.attrib.pop("B")

    before_malformed = _rebind_xml(
        before, tmp_path / "before_malformed.cdxml", _drop_bond_begin
    )
    after_malformed = _rebind_xml(
        after_swapped, tmp_path / "after_malformed.cdxml", _drop_bond_begin
    )
    with pytest.raises(ValueError):
        verify_scheme(before_malformed, after_malformed, placements)

    before_bad_z = _with_crossing_bonds(
        SOURCE, tmp_path / "before_bad_z.cdxml", z_a="bad", z_b="23"
    )
    after_bad_z = _with_crossing_bonds(
        cand, tmp_path / "after_bad_z.cdxml", z_a="23", z_b="bad"
    )
    with pytest.raises(ValueError):
        verify_scheme(before_bad_z, after_bad_z, placements)
