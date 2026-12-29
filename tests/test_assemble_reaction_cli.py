from __future__ import annotations

import hashlib
import json
import os
import random
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from chemvas.bootstrap import reaction_assembly
from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.reaction_assembly import assemble_reaction_cdxml
from tests.subprocess_support import CHILD_TIMEOUT

APP_ROOT = Path(__file__).resolve().parents[1] / "app"


def _normalized_input(*, shuffled: bool = False) -> bytes:
    parts = [
        (
            '<fragment id="10">'
            '<n id="11" p="0 0" Element="7" Charge="1"/><n id="12" p="20 0" Element="6"/>'
            '<b id="13" B="11" E="12"/>'
            "</fragment>"
        ),
        '<fragment id="20"><n id="21" p="0 0" Element="35" Charge="-1"/></fragment>',
        (
            '<fragment id="30">'
            '<n id="31" p="0 0" Element="6"/><n id="32" p="20 0" Element="8"/>'
            '<b id="33" B="31" E="32"/>'
            "</fragment>"
        ),
        '<fragment id="40"><n id="41" p="0 0" Element="7"/></fragment>',
        '<t id="50"><s font="3" size="12" face="1">+</s></t>',
        '<t id="51"><s font="3" size="10" face="1">Heat</s><s font="3" size="8" face="32">2</s></t>',
        '<graphic id="60" SupersededBy="62" GraphicType="Line" ArrowType="FullHead"/>',
        '<arrow id="62" ArrowheadHead="Full" ArrowheadTail="HalfHead"/>',
        (
            '<scheme id="70"><step id="71" '
            'ReactionStepReactants="10 20" '
            'ReactionStepProducts="30 50 40" '
            'ReactionStepArrows="60" '
            'ReactionStepObjectsAboveArrow="51"/></scheme>'
        ),
    ]
    if shuffled:
        random.Random(0).shuffle(parts)
    body = "".join(parts)
    return (
        '<CDXML CaptionFont="3" CaptionSize="10" BondLength="20">'
        '<fonttable><font id="3" name="Arial"/></fonttable>'
        f'<page id="1">{body}</page></CDXML>'
    ).encode()


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "from chemvas.bootstrap.application import main; main()",
            *args,
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
    )


def test_assemble_reaction_help_lists_required_output_option(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        ["chemvas", "assemble-reaction", "-h"],
    )
    with pytest.raises(SystemExit) as exit_info:
        reaction_assembly.run(["assemble-reaction", "-h"])
    assert exit_info.value.code == 0


def test_assemble_reaction_cli_writes_layout_and_preserves_role_ids(
    tmp_path: Path,
) -> None:
    source = tmp_path / "normalized.cdxml"
    output = tmp_path / "assembled.cdxml"
    source.write_bytes(_normalized_input())
    before_ids = {
        element.get("id")
        for element in ET.fromstring(source.read_bytes()).iter()
        if element.get("id")
    }

    result = _run("assemble-reaction", str(source), "--output", str(output))

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["format"] == "chemvas-assemble-reaction-report"
    assert report["written"] is True
    assert report["output_sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assembled = output.read_bytes()
    root = ET.fromstring(assembled)
    after_ids = {element.get("id") for element in root.iter() if element.get("id")}
    assert before_ids == after_ids
    page = root.find("page")
    assert page is not None
    assert page.get("BoundingBox")
    arrow = root.find('.//arrow[@id="62"]')
    assert arrow is not None
    assert arrow.get("Head3D")
    assert arrow.get("Tail3D")
    assert root.find('.//t[@id="50"]').get("p")
    graphic = root.find('.//graphic[@id="60"]')
    assert graphic is not None
    assert graphic.get("BoundingBox")
    reopened = parse_cdxml_document(assembled).state
    assert any(
        atom.get("element") == "Br" for atom in reopened["model"]["atoms"].values()
    )


def test_assemble_reaction_is_invariant_to_shuffled_page_order(tmp_path: Path) -> None:
    ordered = assemble_reaction_cdxml(_normalized_input())
    shuffled = assemble_reaction_cdxml(_normalized_input(shuffled=True))

    def geometry(raw: bytes) -> dict[str, tuple[str, str | None]]:
        root = ET.fromstring(raw)
        values: dict[str, tuple[str, str | None]] = {}
        for element in root.iter():
            identity = element.get("id")
            if identity is None:
                continue
            values[identity] = (element.get("p", ""), element.get("BoundingBox"))
        return values

    assert geometry(ordered) == geometry(shuffled)


def test_counterion_stays_adjacent_without_inserted_plus(tmp_path: Path) -> None:
    raw = assemble_reaction_cdxml(_normalized_input())
    root = ET.fromstring(raw)
    substrate = root.find('.//n[@id="11"]')
    counterion = root.find('.//n[@id="21"]')
    assert substrate is not None and counterion is not None
    sub_x = float(substrate.get("p", "0 0").split()[0])
    br_x = float(counterion.get("p", "0 0").split()[0])
    assert abs(br_x - sub_x) < 20
    assert float(counterion.attrib["p"].split()[1]) < float(
        substrate.attrib["p"].split()[1]
    )
    assert root.find('.//t[@id="50"]') is not None


def test_assemble_reaction_rejects_multi_step() -> None:
    raw = (
        _normalized_input()
        .decode()
        .replace(
            "</scheme>",
            '<step id="72" ReactionStepReactants="10" ReactionStepProducts="30" ReactionStepArrows="62"/></scheme>',
        )
    )
    with pytest.raises(ValueError, match="exactly one step"):
        assemble_reaction_cdxml(raw.encode())


def test_assemble_reaction_rejects_page_bounds_on_input() -> None:
    raw = (
        _normalized_input()
        .decode()
        .replace('<page id="1">', '<page id="1" BoundingBox="0 0 100 100">')
    )
    with pytest.raises(ValueError, match="page position bounds"):
        assemble_reaction_cdxml(raw.encode())


def test_render_document_accepts_assembled_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("PyQt6")
    output = tmp_path / "assembled.cdxml"
    output.write_bytes(assemble_reaction_cdxml(_normalized_input()))
    rendered = tmp_path / "assembled.svg"
    result = _run(
        "render-document",
        str(output),
        "--output",
        str(rendered),
    )
    assert result.returncode == 0, result.stderr
    assert rendered.stat().st_size > 0


def test_application_help_includes_assemble_reaction(
    tmp_path: Path,
) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(APP_ROOT)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from chemvas.bootstrap.application import main; main()",
            "--help",
        ],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=CHILD_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    assert "assemble-reaction" in result.stdout


def test_requested_width_preserves_a_fitting_layout_and_refuses_impossible_output(
    tmp_path: Path,
) -> None:
    source = tmp_path / "reaction.cdxml"
    source.write_bytes(_normalized_input())
    output = tmp_path / "wide.cdxml"
    result = _run(
        "assemble-reaction",
        str(source),
        "--output",
        str(output),
        "--max-width-pt",
        "1000",
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["svg_width_pt"] < 1000
    assert output.read_bytes() == assemble_reaction_cdxml(source.read_bytes())
    tiny = tmp_path / "tiny.cdxml"
    result = _run(
        "assemble-reaction", str(source), "--output", str(tiny), "--max-width-pt", "5"
    )
    assert result.returncode != 0
    assert not tiny.exists()


def test_partial_packing_uses_the_available_ink_width():
    from chemvas.features.reaction_assembly.layout import compute_placements
    from chemvas.features.reaction_assembly.packing import packed_body_origins
    from chemvas.features.reaction_assembly.validate import validate_normalized_reaction

    reaction = validate_normalized_reaction(ET.fromstring(_normalized_input()))
    placements = compute_placements(reaction)
    default, full_width = packed_body_origins(reaction, placements, max_width_pt=200)
    packed, width = packed_body_origins(reaction, placements, max_width_pt=160)

    assert width == pytest.approx(154, abs=2e-6)
    assert width < full_width
    assert packed[0] == default[0]
    assert packed[-1] < default[-1]


def test_contours_follow_outer_edges_across_overlaps_gaps_and_touching_bands():
    from chemvas.features.reaction_assembly.contours import ContourBand, _union_bands

    bands = [
        ContourBand(2, 6, 1, 5),
        ContourBand(0, 4, 0, 3),
        ContourBand(0, 2, 0, 7),
        ContourBand(4, 6, -1, 3),
        ContourBand(8, 9, 0, 1),
    ]
    assert _union_bands(bands) == [
        ContourBand(0, 2, 0, 7),
        ContourBand(2, 4, 0, 5),
        ContourBand(4, 6, -1, 5),
        ContourBand(8, 9, 0, 1),
    ]


def test_packing_reserves_diagonal_clearance() -> None:
    from chemvas.features.reaction_assembly.contours import ContourBand
    from chemvas.features.reaction_assembly.packing import _minimum_origin

    # With vertical separation of 3 and radial clearance 5, the horizontal
    # separation must still be 4. Looking only for intersecting bands gives 0.
    assert _minimum_origin(
        local_bands=(ContourBand(13, 20, 1, 5),),
        prior_world_bands=[ContourBand(0, 10, 5, 17)],
        clearance=5,
    ) == pytest.approx(20)


def test_empty_curve_survives_assembly_but_positioned_curve_requires_layout() -> None:
    curve = b'<curve id="1001" Z="216" color="4" FillType="Solid" CurveType="129" Closed="yes"/>'
    raw = _normalized_input().replace(b"</page>", curve + b"</page>")
    retained = ET.fromstring(assemble_reaction_cdxml(raw)).find(".//curve")
    assert retained is not None and retained.attrib == ET.fromstring(curve).attrib
    with pytest.raises(ValueError, match="unsupported decoration curve"):
        assemble_reaction_cdxml(raw.replace(b'Z="216"', b'CurvePoints="0 0 5 5"'))


def test_native_incomplete_ring_curve_and_drawable_control() -> None:
    root = ET.fromstring(assemble_reaction_cdxml(_normalized_input()))
    page = root.find("page")
    assert page is not None
    baseline = parse_cdxml_document(ET.tostring(root)).state["images"]
    vertices = ["0 0", "0 10", "10 20", "20 10", "20 0", "10 -10"]
    points = [p for p in vertices for _ in range(3)] + ["0 0", "0 0"]
    curve = ET.SubElement(
        page, "curve", id="1001", Closed="yes", CurveType="129", FillType="Solid"
    )
    curve.set("CurvePoints", " ".join(points))
    assert parse_cdxml_document(ET.tostring(root)).state["images"] == baseline
    curve.set("CurvePoints", " ".join(points + ["0 0"]))
    assert (
        len(parse_cdxml_document(ET.tostring(root)).state["images"])
        == len(baseline) + 1
    )


def test_fragment_bounds_fallback_includes_labels_but_skips_nested_atoms():
    from chemvas.features.reaction_assembly.geometry import fragment_atom_bounds

    fragment = ET.fromstring(
        '<fragment BoundingBox="0 0 0 0">'
        '<n p="1 2"><t BoundingBox="-10 -8 12 16"/>'
        '<fragment><n p="100 200"/></fragment></n>'
        '<n p="24 3"/></fragment>'
    )
    assert fragment_atom_bounds(fragment) == (-14, -12, 28, 20)
    with pytest.raises(ValueError, match="fragment has no positioned atoms"):
        fragment_atom_bounds(ET.Element("fragment"))


def test_contracted_label_replaces_atom_ink_but_preserves_bond_anchor():
    from chemvas.features.reaction_assembly.contours import (
        ContourBand,
        fragment_contour_bands,
    )

    fragment = ET.fromstring(
        '<fragment><n id="1" NodeType="Nickname" p="0 0">'
        '<t BoundingBox="4 4 12 8"/></n>'
        '<n id="2" NodeType="Fragment" p="10 0"/>'
        '<b B="1" E="2"/></fragment>'
    )
    assert fragment_contour_bands(fragment, half_bond_width=0.5) == [
        ContourBand(-1, -0.5, 9, 11),
        ContourBand(-0.5, 0.5, -0.5, 11),
        ContourBand(0.5, 1, 9, 11),
        ContourBand(4, 8, 4, 12),
    ]


def test_plus_condition_stays_below_arrow_and_out_of_product_separators():
    raw = (
        _normalized_input()
        .replace(b"<scheme ", b'<t id="52"><s size="10">+</s></t><scheme ')
        .replace(b"<step ", b'<step ReactionStepObjectsBelowArrow="52" ')
    )
    root = ET.fromstring(assemble_reaction_cdxml(raw, max_width_pt=200))
    separator = root.find("./page/t[@id='50']")
    condition = root.find("./page/t[@id='52']")
    assert separator is not None and condition is not None
    x, y = map(float, separator.attrib["p"].split())
    cx, cy = map(float, condition.attrib["p"].split())
    assert cx < x
    assert cy > y


def test_partial_packing_moves_conditions_and_counterion_with_their_anchors():
    from chemvas.features.reaction_assembly.layout import compute_placements
    from chemvas.features.reaction_assembly.packing import pack_placements
    from chemvas.features.reaction_assembly.validate import validate_normalized_reaction

    reaction = validate_normalized_reaction(ET.fromstring(_normalized_input()))
    original = compute_placements(reaction)
    packed, _ = pack_placements(reaction, original, max_width_pt=160)
    assert [p.element for p in packed] == [p.element for p in original]
    shifts = {
        p.element.attrib["id"]: q.x - p.x for p, q in zip(original, packed, strict=True)
    }
    assert shifts["62"] < 0
    assert shifts["51"] == pytest.approx(shifts["62"])
    assert shifts["20"] == shifts["10"] == 0


def test_packing_checks_earlier_protrusions_and_unsorted_local_bands():
    from chemvas.features.reaction_assembly.contours import ContourBand
    from chemvas.features.reaction_assembly.packing import _minimum_origin

    assert (
        _minimum_origin(
            local_bands=(ContourBand(0, 2, 15, 19), ContourBand(3, 5, -2, 3)),
            prior_world_bands=[ContourBand(3, 6, 0, 20), ContourBand(3, 5, 4, 10)],
            clearance=5,
        )
        == 27
    )


def test_text_measurement_inherits_first_explicit_size_for_earlier_runs():
    from chemvas.features.reaction_assembly.geometry import unattached_text_size

    text = ET.fromstring('<t><s>AB</s><s size="16" face="1">C</s><s>D</s></t>')
    size = unattached_text_size(text)
    assert size.width == pytest.approx((3 * 0.55 + 0.62) * 16)
    assert size.height == pytest.approx(1.2 * 16)
    with pytest.raises(ValueError, match="invalid text size"):
        unattached_text_size(ET.fromstring('<t><s size="">A</s></t>'))
