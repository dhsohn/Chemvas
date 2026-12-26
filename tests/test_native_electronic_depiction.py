"""Native electronic attributes and isotope labels in external CDXML."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from copy import deepcopy
from typing import TYPE_CHECKING

import pytest

from chemvas.bootstrap.document_cli_shared import offscreen_canvas
from chemvas.bootstrap.document_render import _render_document
from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from chemvas.features.cdxml_render_preprocessing import native_annotation_render_state
from chemvas.features.document_patch import inspect_document_graph

if TYPE_CHECKING:
    from pathlib import Path


def _oxygen(attrs="", caption="", graphic=""):
    label = f"<t><s>{caption}</s></t>" if caption else ""
    return (
        '<CDXML><page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
        '<n id="3" p="50 80" Element="6"/>'
        f'<n id="4" p="80 80" Element="8" {attrs}>{label}</n>'
        '<b id="5" B="3" E="4" Order="1"/>'
        f"{graphic}</fragment></page></CDXML>"
    ).encode()


@pytest.mark.parametrize("hydrogens", ["", 'NumHydrogens="1"'])
def test_automatic_oh_keeps_oxygen_mass(hydrogens):
    raw = _oxygen(f'Isotope="18" {hydrogens}')
    state = parse_cdxml_document(raw).state
    assert inspect_document_graph(state)["atoms"][1]["isotope"] == 18
    prepared = parse_cdxml_document(raw, preprocess_for_render=True).state
    assert prepared["model"]["atoms"][1]["element"] == "¹⁸OH"
    state["model"]["atoms"][1]["x"] += 1
    saved = ET.fromstring(update_native_document(state)).find('.//n[@id="4"]')
    assert saved.get("Isotope") == "18"
    assert saved.find("t") is None


@pytest.mark.parametrize(
    "display", ["Solid", "WedgeBegin", "WedgeEnd", "WedgedHashBegin", "WedgedHashEnd"]
)
def test_neutral_oxygen_includes_hydrogen_for_both_stereo_directions(display):
    raw = _oxygen('Isotope="18" Radical="0"').replace(
        b'Order="1"', f'Order="1" Display="{display}"'.encode()
    )
    state = parse_cdxml_document(raw, preprocess_for_render=True).state
    assert state["model"]["atoms"][1]["element"] == "¹⁸OH"
    assert native_annotation_render_state(state) is state


def test_graph_only_zero_radical_matches_omitted_radical():
    raw = _oxygen('Radical="0"').replace(b' p="50 80"', b"").replace(b' p="80 80"', b"")
    state = parse_cdxml_document(raw, preprocess_for_render=True).state
    assert state["model"]["atoms"][1]["element"] == "OH"


@pytest.mark.parametrize(
    ("attrs", "caption", "expected"),
    [
        ('NumHydrogens="1"', "", "OH"),
        ('NumHydrogens="1" Isotope="18"', "", "¹⁸OH"),
        ('Isotope="18"', "OH", "¹⁸OH"),
        ('NumHydrogens="1" Isotope="18"', "custom", "custom"),
    ],
)
def test_detached_hydroxyl_preserves_authored_labels(attrs, caption, expected):
    state = parse_cdxml_document(_oxygen(attrs, caption)).state
    original = deepcopy(state)
    projection = native_annotation_render_state(state)
    assert projection["model"]["atoms"][1]["element"] == expected
    assert state == original


@pytest.mark.parametrize(
    ("attrs", "expected", "kinds"),
    [
        ('Charge="-1"', {"formal_charge": -1}, ["minus"]),
        ('Radical="Doublet"', {"radical_electrons": 1}, ["radical"]),
        ('Radical="Triplet"', {"radical_electrons": 2}, ["radical", "radical"]),
        (
            'Charge="1" Radical="Doublet"',
            {"formal_charge": 1, "radical_electrons": 1},
            ["plus", "radical"],
        ),
    ],
)
def test_inspect_and_render_native_electrons_without_rewriting_source(
    attrs, expected, kinds
):
    raw = _oxygen(attrs)
    state = parse_cdxml_document(raw).state
    original = deepcopy(state)
    report = inspect_document_graph(state)
    assert report["atoms"][1]["annotation"] == expected
    assert report["components"][0]["radical_electrons"] == expected.get(
        "radical_electrons", 0
    )
    projection = native_annotation_render_state(state)
    assert [m["kind"] for m in projection["marks"]] == kinds
    assert all(m["atom_id"] == 1 for m in projection["marks"])
    assert len({(m["x"], m["y"]) for m in projection["marks"]}) == len(kinds)
    assert state == original
    state["model"]["atoms"][1]["x"] += 1
    saved = update_native_document(state)
    assert (
        inspect_document_graph(parse_cdxml_document(saved).state)["atoms"][1][
            "annotation"
        ]
        == expected
    )
    assert ET.fromstring(saved).find(".//graphic") is None


@pytest.mark.parametrize(
    ("attrs", "caption"),
    [
        ('Charge="-1"', "O−"),
        ('Charge="-1"', "O⁻"),
        ('Charge="1"', "O⊕"),
        ('Radical="Doublet"', "O•"),
        ('Radical="Doublet" Charge="-1"', "O·−"),
        ('Radical="Doublet" Charge="-1"', "O−·"),
        ('Radical="Doublet" Charge="1"', "•⁺O"),
        ('Radical="Doublet" Charge="1"', "O+ •"),
    ],
)
def test_inline_electronic_ink_is_not_duplicated(attrs, caption):
    state = parse_cdxml_document(_oxygen(attrs, caption)).state
    assert native_annotation_render_state(state) is state


@pytest.mark.parametrize(
    ("attrs", "caption", "kinds"),
    [
        ('Radical="Triplet"', "O•", ["radical"]),
        ('Radical="3"', "•O", ["radical"]),
        ('Radical="Triplet" Charge="1"', "O+ •", ["radical"]),
        ('Radical="3" Charge="-1"', "O•", ["minus", "radical"]),
        ('Radical="Triplet"', "O••", []),
        ('Radical="3"', "•O•", []),
        ('Radical="Triplet" Charge="-1"', "·O−•", []),
        ('Radical="Triplet"', "•", ["radical"]),
    ],
)
def test_triplet_projects_only_missing_terminal_ink(attrs, caption, kinds):
    state = parse_cdxml_document(_oxygen(attrs, caption)).state
    original = deepcopy(state)
    annotation = inspect_document_graph(state)["atoms"][1]["annotation"]
    assert annotation["radical_electrons"] == 2
    projection = native_annotation_render_state(state)
    assert [m["kind"] for m in projection["marks"]] == kinds
    assert all(m["atom_id"] == 1 for m in projection["marks"])
    if not kinds:
        assert projection is state
    assert native_annotation_render_state(projection) is projection
    assert state == original


@pytest.mark.parametrize(
    ("attrs", "caption", "kind"),
    [('Charge="1"', "N-Boc", "plus"), ('Radical="Doublet"', "N1.5", "radical")],
)
def test_internal_punctuation_does_not_hide_an_electronic_mark(attrs, caption, kind):
    raw = _oxygen(attrs, caption).replace(b'Element="8"', b'Element="7"')
    state = parse_cdxml_document(raw).state
    assert [m["kind"] for m in native_annotation_render_state(state)["marks"]] == [kind]


@pytest.mark.parametrize("caption", ["O−", "O⁻·", "−O", "O±−"])
def test_opposite_inline_sign_is_refused(caption):
    state = parse_cdxml_document(_oxygen('Charge="1"', caption)).state
    with pytest.raises(ValueError, match="conflicts with native charge"):
        native_annotation_render_state(state)


@pytest.mark.parametrize(
    ("attribute", "value", "symbol"),
    [("Charge", "-1", "Minus"), ("Radical", "Doublet", "Electron")],
)
def test_represented_graphic_is_not_duplicated(attribute, value, symbol):
    graphic = (
        f'<graphic id="6" GraphicType="Symbol" SymbolType="{symbol}" '
        f'BoundingBox="90 75 94 79"><represent attribute="{attribute}" object="4"/></graphic>'
    )
    raw = _oxygen(f'{attribute}="{value}"', graphic=graphic)
    state = parse_cdxml_document(raw, preprocess_for_render=True).state
    assert len(state["images"]) == 1
    assert native_annotation_render_state(state) is state


def test_radical_ion_only_adds_the_missing_mark():
    state = parse_cdxml_document(_oxygen('Charge="1" Radical="Doublet"', "O+")).state
    projection = native_annotation_render_state(state)
    assert [m["kind"] for m in projection["marks"]] == ["radical"]


@pytest.mark.parametrize("attrs", ['Radical="Unknown"', 'Charge="999999"'])
def test_unrepresentable_electrons_fail_before_render(attrs):
    state = parse_cdxml_document(_oxygen(attrs)).state
    with pytest.raises(ValueError, match="native"):
        native_annotation_render_state(state)
    assert not state["marks"]


@pytest.mark.usefixtures("qt_application")
@pytest.mark.parametrize("fmt", ["svg", "png", "pdf"])
def test_native_figure_output_distinguishes_unlabeled_species(tmp_path: Path, fmt):
    results = []
    for name, attrs in [
        ("oh", ""),
        ("heavy", 'Isotope="18"'),
        ("o", 'NumHydrogens="0"'),
        ("anion", 'NumHydrogens="0" Charge="-1"'),
        ("radical", 'NumHydrogens="0" Radical="Doublet"'),
    ]:
        raw = _oxygen(attrs)
        source = tmp_path / f"{name}.cdxml"
        source.write_bytes(raw)
        result = _render_document(
            source, output=tmp_path / f"{name}.{fmt}", background="white", dpi=150
        )
        assert source.read_bytes() == raw
        results.append(result)
    assert len({r["output_sha256"] for r in results}) == len(results)
    assert results[3]["graphics_records"] == results[4]["graphics_records"] == 4


@pytest.mark.parametrize("scope", ["sheet", "selection"])
def test_canvas_exports_native_electrons_without_changing_the_document(tmp_path, scope):
    from PyQt6.QtGui import QImage

    images = []
    for index, attrs in enumerate(("", 'Charge="-1"', 'Radical="Doublet"')):
        state = parse_cdxml_document(_oxygen('NumHydrogens="0" ' + attrs)).state
        with offscreen_canvas(state, command="test-native") as (canvas, service):
            canvas.runtime_state.atom_graphics_state.atom_items[1].setSelected(True)
            before = service.snapshot_state()
            output = tmp_path / f"native-{index}.png"
            plan = service.plan_figure_export(scope=scope)
            written = service.export_figure(str(output), fmt="png", scope=scope)
            assert (written.out_w_pt, written.out_h_pt) == (
                plan.out_w_pt,
                plan.out_h_pt,
            )
            assert service.snapshot_state() == before
            images.append(QImage(str(output)))
    assert all(not image.isNull() for image in images)
    assert images[0] != images[1] != images[2] != images[0]


@pytest.mark.parametrize("attrs", ['Radical="Doublet"', 'Charge="-1"', 'Charge="1"'])
def test_native_mark_clears_the_oxygen_glyph(attrs):
    from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
    from chemvas.ui.export.layout_qa_service import (
        _atom_label_scene_path,
        _sheet_item_bounds,
    )

    state = parse_cdxml_document(_oxygen(attrs)).state
    with offscreen_document_scene(
        native_annotation_render_state(state), command="test-native"
    ) as scene:
        label = _atom_label_scene_path(scene.state.atom_graphics_state.atom_items[1])
        bounds = _sheet_item_bounds(scene.state.scene_items("mark_items")[0])
        assert bounds.left() > label.boundingRect().right()


@pytest.mark.parametrize("order", [1, 2, 3])
@pytest.mark.parametrize("reverse", [False, True])
def test_an_imported_charge_clears_a_multiple_bond(order, reverse):
    from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
    from chemvas.ui.export.layout_qa_service import check_scene_layout

    x = 50 if reverse else 110
    raw = (
        '<CDXML><page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
        '<n id="3" p="80 80" Element="7" Charge="1" NumHydrogens="0"/>'
        f'<n id="4" p="{x} 80" Element="6"/>'
        f'<b id="5" B="3" E="4" Order="{order}"/></fragment></page></CDXML>'
    ).encode()
    state = native_annotation_render_state(parse_cdxml_document(raw).state)
    with offscreen_document_scene(state, command="test-native") as scene:
        assert len(scene.state.scene_items("mark_items")) == 1
        assert check_scene_layout(scene)["counts"]["charge-bond-overlap"] == 0


def test_imported_charge_clears_bonds_on_both_sides_of_nitrogen():
    from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
    from chemvas.ui.export.layout_qa_service import check_scene_layout

    raw = (
        b'<CDXML><page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
        b'<n id="3" p="80 80" Element="7" Charge="1" NumHydrogens="0"/>'
        b'<n id="4" p="110 80" Element="6"/>'
        b'<n id="5" p="50 65" Element="6"/>'
        b'<b id="6" B="3" E="4" Order="3"/>'
        b'<b id="7" B="3" E="5" Order="1"/></fragment></page></CDXML>'
    )
    state = native_annotation_render_state(parse_cdxml_document(raw).state)
    original = deepcopy(state)
    with offscreen_document_scene(state, command="test-native") as scene:
        (charge,) = scene.state.scene_items("mark_items")
        assert charge.isVisible() and charge.toPlainText() == "+"
        counts = check_scene_layout(scene)["counts"]
        assert counts["charge-bond-overlap"] == counts["charge-atom-overlap"] == 0
    assert state == original


def test_imported_charge_with_authored_offset_stays_in_place():
    from chemvas.bootstrap.document_cli_shared import offscreen_document_scene

    state = parse_cdxml_document(_oxygen('Charge="1" NumHydrogens="0"')).state
    state["marks"] = [{"atom_id": 1, "kind": "plus", "dx": 16.0, "dy": -5.0}]
    with offscreen_document_scene(
        native_annotation_render_state(state), command="test-native"
    ) as scene:
        (charge,) = scene.state.scene_items("mark_items")
        atom = scene.model.atoms[1]
        center = charge.sceneBoundingRect().center()
        assert center.x() == pytest.approx(atom.x + 16)
        assert center.y() == pytest.approx(atom.y - 5)
