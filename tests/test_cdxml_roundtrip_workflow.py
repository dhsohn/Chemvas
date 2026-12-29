from __future__ import annotations

import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from chemvas.features.export import (
    inspect_cdxml_roundtrip,
    recover_native_cdxml_palette,
)
from tests.document_file_helpers import read_payload
from tests.subprocess_support import CHILD_TIMEOUT

FIXTURE = read_payload(
    (Path(__file__).parent / "fixtures/native_cdxml_roundtrip.json").read_text()
)
APP = Path(__file__).parents[1] / "app"


def document(*, native=False, gray=(37, 41, 48)):
    table = '<color r="1" g="1" b="1"/><color r="0" g="0" b="0"/>'
    fmt = ".4f" if native else ".17g"
    table += (
        "<color "
        + " ".join(
            f'{key}="{format(n / 255, fmt)}"'
            for key, n in zip("rgb", gray, strict=True)
        )
        + "/>"
    )
    return (
        '<?xml version="1.0"?><CDXML CreationProgram="ChemDraw 25.0.2.14">'
        '<fonttable><font id="0" name="Arial"/></fonttable>'
        f"<colortable>{table}</colortable>"
        '<page id="1"><graphic id="2" color="4" GraphicType="Rectangle"/>'
        '<t id="3" p="0 0"><s font="0" size="12" color="4">Caption</s></t>'
        "</page><!-- preserve this byte-for-byte --></CDXML>"
    ).encode()


@pytest.mark.parametrize("case", FIXTURE["grayscale"])
def test_profile_predicts_actual_native_reopened_grayscale(case):
    n = case["channel"]
    report = inspect_cdxml_roundtrip(document(gray=(n, n, n)))
    row = report["palette"][2]
    assert row["modeled_native_reopen_rgb8"] == case["actual_reopened_rgb"]
    assert report["nearest_stable_colors_applied"] is False
    assert report["full_fidelity_accepted"] is False


@pytest.mark.parametrize("case", FIXTURE["font_encodings"])
def test_native_encoding_fixture_keeps_font_changes_visible(case):
    report = inspect_cdxml_roundtrip(
        case["producer_xml"].encode(), case["native_xml"].encode()
    )
    fonts = report["fonts"]
    assert fonts["physical_face_identity_verified"] is False
    assert not fonts["missing_text_paths"] and not fonts["extra_text_paths"]
    if case["family"] == "Arial":
        assert fonts["changed_text_objects"] == []
    else:
        [change] = fonts["changed_text_objects"]
        assert change["font_pairs"] == [[case["family"], "Arial"]]
        assert change["changed_font_characters"] == len("FPh / OMe")
        assert change["changed_face_characters"] == 0


def test_recovery_preserves_non_palette_bytes_and_exact_authored_rgb():
    source, native = document(), document(native=True)
    output, report = recover_native_cdxml_palette(source, native)
    before_start, before_end = native.split(b"<colortable>")
    after_start, after_end = output.split(b"<colortable>")
    assert before_start == after_start
    assert before_end.split(b"</colortable>")[1] == after_end.split(b"</colortable>")[1]
    color = ET.fromstring(output).findall("colortable/color")[2]
    assert [round(float(color.get(k)) * 255) for k in "rgb"] == [37, 41, 48]
    assert color.get("b") == format(48 / 255, ".17g")
    assert report["recovery"]["paired_logical_paint_colors_match_producer"] is True
    assert report["recovery"]["required_after_each_native_save"] is True
    assert report["full_fidelity_accepted"] is False


def test_palette_reindexing_is_allowed_only_with_matching_object_colors():
    source = document().replace(
        b"</colortable>", b'<color r="1" g="0" b="0"/></colortable>'
    )
    source = source.replace(b"<page ", b'<page bgcolor="4" color="4" ')
    native = document(native=True)
    gray = b'<color r="0.1451" g="0.1608" b="0.1882"/>'
    native = native.replace(b"<page ", b'<page bgcolor="4" color="4" ')
    native = native.replace(gray, b'<color r="1" g="0" b="0"/>' + gray)
    with pytest.raises(ValueError, match="changed object color"):
        recover_native_cdxml_palette(source, native)
    native = native.replace(b'color="4"', b'color="5"')
    output, _ = recover_native_cdxml_palette(source, native)
    assert ET.fromstring(output).find(".//graphic").get("color") == "5"
    assert ET.fromstring(output).findall("colortable/color")[2].get("r") == "1"


@pytest.mark.parametrize(
    "before,after,error",
    [
        (b'color="4" GraphicType', b'color="0" GraphicType', "changed object color"),
        (b'color="4">Caption', b'color="1">Caption', "changed text color"),
        (b">Caption<", b">Changed<", "changed text content"),
        (b'id="2"', b'id="8"', "changed object inventory"),
        (b'r="0.1451"', b'r="0.1452"', "exact measured native serialization"),
        (b"25.0.2.14", b"26.0.0.0", "measured ChemDraw"),
    ],
)
def test_recovery_refuses_real_changes_or_unmeasured_writer(before, after, error):
    native = document(native=True).replace(before, after)
    with pytest.raises(ValueError, match=error):
        recover_native_cdxml_palette(document(), native)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-0.1", "1.1", "no"])
def test_non_numeric_or_out_of_range_palette_is_rejected(value):
    source = document().replace(b'r="1"', f'r="{value}"'.encode(), 1)
    with pytest.raises(ValueError, match="palette"):
        inspect_cdxml_roundtrip(source)


def test_repeated_native_color_loss_is_not_hidden_by_palette_membership():
    source = document().replace(
        b"</colortable>",
        (
            '<color r="0.14509803921568629" g="0.16078431372549021" '
            f'b="{47 / 255:.17g}"/></colortable>'
        ).encode(),
    )
    degraded = document(native=True).replace(b'b="0.1882"', b'b="0.1843"')
    with pytest.raises(ValueError, match="changed object color"):
        recover_native_cdxml_palette(source, degraded)


def test_noncanonical_producer_requires_actual_original_values():
    with pytest.raises(ValueError, match="canonical eight-bit"):
        inspect_cdxml_roundtrip(document(native=True))


def _cli(tmp_path, *args):
    poison = tmp_path / "PyQt6"
    poison.mkdir(exist_ok=True)
    (poison / "__init__.py").write_text("raise AssertionError('loaded Qt')\n")
    return subprocess.run(
        [sys.executable, "-m", "chemvas", "review-cdxml", *map(str, args)],
        env=os.environ | {"PYTHONPATH": os.pathsep.join([str(tmp_path), str(APP)])},
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
    )


def test_product_cli_repairs_without_qt_and_never_overwrites_inputs(tmp_path):
    source, native, output = [
        tmp_path / n for n in ["정본.cdxml", "native.cdxml", "out.cdxml"]
    ]
    source.write_bytes(document())
    native.write_bytes(document(native=True))
    result = _cli(tmp_path, source, "--native", native, "--recover-palette", output)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["recovery"]["output_format"] == "CDXML"
    assert (
        output.read_bytes()
        == recover_native_cdxml_palette(document(), document(native=True))[0]
    )
    for occupied in [output, source, native]:
        before = occupied.read_bytes()
        refused = _cli(
            tmp_path, source, "--native", native, "--recover-palette", occupied
        )
        assert refused.returncode == 2 and "already exists" in refused.stderr
        assert occupied.read_bytes() == before
    assert source.read_bytes() == document()
    assert native.read_bytes() == document(native=True)


def test_product_cli_reports_font_change_without_accepting_it(tmp_path):
    case = FIXTURE["font_encodings"][0]
    source, native = tmp_path / "source.cdxml", tmp_path / "native.cdxml"
    source.write_text(case["producer_xml"])
    native.write_text(case["native_xml"])
    result = _cli(tmp_path, source, "--native", native)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["fonts"]["changed_text_objects"]
    assert report["full_fidelity_accepted"] is False


def test_product_cli_refuses_missing_native_without_creating_output(tmp_path):
    source, output = tmp_path / "source.cdxml", tmp_path / "out.cdxml"
    source.write_bytes(document())
    result = _cli(tmp_path, source, "--recover-palette", output)
    assert result.returncode == 2 and "requires --native" in result.stderr
    assert not output.exists()


@pytest.mark.parametrize(
    ("attribute", "default", "other"), [("color", 3, 2), ("bgcolor", 2, 3)]
)
def test_page_paint_defaults_inheritance_and_overrides(attribute, default, other):
    source, native = document(), document(native=True)
    explicit = f'{attribute}="{default}" '.encode()
    override = f'{attribute}="{other}" '.encode()
    page = native.replace(b"<page ", b"<page " + explicit)
    recover_native_cdxml_palette(source, page)
    with pytest.raises(ValueError, match="changed page color"):
        recover_native_cdxml_palette(
            source.replace(b"<page ", b"<page " + explicit),
            page.replace(b"<page " + explicit, b"<page " + override),
        )
    inherited = source.replace(b"<CDXML ", b"<CDXML " + override)
    target = native.replace(b"<CDXML ", b"<CDXML " + override)
    recover_native_cdxml_palette(
        inherited, target.replace(b"<page ", b"<page " + override)
    )
    with pytest.raises(ValueError, match="changed page color"):
        recover_native_cdxml_palette(
            inherited, target.replace(b"<page ", b"<page " + explicit)
        )


def test_split_runs_compare_sizes_per_character():
    split = document(native=True).replace(
        b">Caption", b'>Cap</s><s font="0" size="12.0" color="4">tion'
    )
    _, report = recover_native_cdxml_palette(document(), split)
    assert report["fonts"]["changed_text_objects"] == []
    changed = split.replace(b'12.0"', b'24"')
    [change] = inspect_cdxml_roundtrip(document(), changed)["fonts"][
        "changed_text_objects"
    ]
    assert change["size_pairs"] == [[12, 12], [12, 24]]
    assert change["changed_size_characters"] == 4
    assert change["changed_font_characters"] == change["changed_face_characters"] == 0


def test_cli_reports_size_only_and_rejects_page_recoloring(tmp_path):
    source, native, output = [
        tmp_path / name for name in ("source.cdxml", "native.cdxml", "out.cdxml")
    ]
    source.write_bytes(document())
    native.write_bytes(document(native=True).replace(b'size="12"', b'size="24"'))
    result = _cli(tmp_path, source, "--native", native)
    assert result.returncode == 0, result.stderr
    [change] = json.loads(result.stdout)["fonts"]["changed_text_objects"]
    assert change["size_pairs"] == [[12, 24]]
    assert change["changed_size_characters"] == len("Caption")
    native.write_bytes(document(native=True).replace(b"<page ", b'<page bgcolor="3" '))
    result = _cli(tmp_path, source, "--native", native, "--recover-palette", output)
    assert result.returncode == 2 and "changed page color" in result.stderr
    assert not output.exists()


@pytest.mark.parametrize(
    "change",
    ["equivalent", "recolor", "extra", "missing", "move", "embeddedobject", "unknown"],
)
def test_cli_pairs_curve_paint_before_palette_recovery(tmp_path, change):
    source, native, output = [
        tmp_path / name for name in ("source.cdxml", "native.cdxml", "out.cdxml")
    ]
    before, after = ET.fromstring(document()), ET.fromstring(document(native=True))
    for root in (before, after):
        ET.SubElement(
            root.find("page"), "embeddedobject", BoundingBox="0 0 1 1", PNG="89504e47"
        )
        ET.SubElement(
            root.find("page"),
            "curve",
            id="5",
            color="4",
            CurvePoints="0 0 1 2 3 4 5 6",
            ArrowheadHead="Full",
        )
    page = after.find("page")
    curve = page.find("curve")
    if change == "equivalent":
        curve.set("CurvePoints", "0.0 0 1 2 3 4 5 6")
    elif change == "recolor":
        curve.set("color", "3")
    elif change == "extra":
        ET.SubElement(page, "curve", dict(curve.attrib, id="6"))
    elif change == "missing":
        page.remove(curve)
    elif change == "move":
        page.remove(curve)
        page.find("graphic").append(curve)
    else:
        ET.SubElement(page, change, id="6", color="4")
    source.write_bytes(ET.tostring(before))
    native.write_bytes(ET.tostring(after))
    result = _cli(tmp_path, source, "--native", native, "--recover-palette", output)
    if change == "equivalent":
        assert result.returncode == 0, result.stderr
        assert (
            json.loads(result.stdout)["recovery"][
                "paired_logical_paint_colors_match_producer"
            ]
            is True
        )
        assert ET.parse(output).find(".//curve").get("color") == "4"
    else:
        assert result.returncode == 2, result.stderr
        assert "paired_logical_paint_colors_match_producer" not in result.stdout
        assert not output.exists()


def test_different_run_boundaries_count_overlapping_character_ranges():
    source = document().replace(
        b">Caption", b'>Ca</s><s font="0" size="16" color="4">ption'
    )
    target = document(native=True).replace(
        b">Caption", b'>Capti</s><s font="0" size="16" color="4">on'
    )
    [change] = inspect_cdxml_roundtrip(source, target)["fonts"]["changed_text_objects"]
    assert change["size_pairs"] == [[12, 12], [16, 12], [16, 16]]
    assert change["changed_size_characters"] == 3


def test_palette_recovery_preserves_byte_offsets_across_unusual_attribute_order():
    source = document()
    native = document(native=True)
    original = b'<color r="0.1451" g="0.1608" b="0.1882"/>'
    prefix = "<!-- 색상표 -->".encode()
    row = b"""<color b='0.1882' note="a > b"  r = "0.1451" g='0.1608' />"""
    native = native.replace(original, prefix + row + row)
    expected = row
    for value, channel in [(b"0.1882", 48), (b"0.1451", 37), (b"0.1608", 41)]:
        expected = expected.replace(value, format(channel / 255, ".17g").encode())
    output, _ = recover_native_cdxml_palette(source, native)
    assert output == native.replace(row, expected)


def test_recovery_preserves_explicit_end_tag_and_quoted_attribute_delimiters():
    attributes = b'r="0.1451" g="0.1608" b="0.1882"'
    original = b"<color " + attributes + b"/>"
    prefix = b"""<!-- <color r='1' g='0' b='0'/> --><color note='/> " >' """
    suffix = b"""  ><!-- unchanged --></color>"""
    native = document(native=True).replace(original, prefix + attributes + suffix)
    output, _ = recover_native_cdxml_palette(document(), native)
    canonical = b" ".join(
        f'{key}="{n / 255:.17g}"'.encode()
        for key, n in zip("rgb", (37, 41, 48), strict=True)
    )
    assert output == native.replace(attributes, canonical)
