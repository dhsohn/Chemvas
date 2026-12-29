"""Source-preserving editing contracts, using synthetic non-research drawings."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import xml.etree.ElementTree as ET
from unittest.mock import Mock

import pytest
from PyQt6.QtWidgets import QApplication

from chemvas.bootstrap.main_window import build_main_window
from chemvas.domain.document.cdxml_source import parse_native_xml, validate_cdxml_source
from chemvas.features.cdxml_document import (
    embed_document,
    parse_cdxml_document,
    read_cdxml_document,
)
from chemvas.features.cdxml_native_writer import update_native_document
from chemvas.ui.export.cdxml_native_text import write_native_caption
from chemvas.ui.window.main_window_ports import active_canvas_for_window

NATIVE = b"""<CDXML LabelFont="3" LabelSize="10" CaptionFont="3" CaptionSize="10" BondLength="20"><fonttable><font id="3" name="Arial"/></fonttable><page id="1" BoundingBox="0 0 400 300"><group id="2"><fragment id="3"><n id="4" p="50 60" AtomID="1"/><n id="5" p="70 60" NodeType="Fragment"><fragment id="6"><n id="7" p="70 60" Element="8" NumHydrogens="0"/><n id="8" p="90 60" NumHydrogens="3"/><n id="9" p="50 60" NodeType="ExternalConnectionPoint"/><b id="10" B="7" E="8"/><b id="11" B="7" E="9"/></fragment><t p="70 60"><s font="3" size="10" face="96">OMe</s></t></n><b id="12" B="4" E="5"/></fragment><t id="13" p="50 100" BoundingBox="50 90 110 101"><s font="3" size="10" face="1">Condition</s><s font="3" size="8" face="32">2</s></t><curve id="14" CurvePoints="120 60 120 60 130 40 150 40 160 60 160 60"/><arrow id="15" Head3D="200 80 0" Tail3D="150 80 0" ArrowheadHead="Full"/><scheme id="16"><step id="17" ReactionStepReactants="3" ReactionStepArrows="15"/></scheme></group></page></CDXML>"""


def imported():
    return parse_cdxml_document(NATIVE).state


def native(state):
    return ET.fromstring(
        update_native_document(state, note_writer=write_native_caption)
    )


def test_untouched_native_tree_is_preserved_including_nested_chemistry():
    state = imported()
    assert len(state["model"]["atoms"]) == 2
    assert state["model"]["atoms"][1]["element"] == "OMe"
    assert len(state["images"]) == 1
    assert len(state["arrows"]) == 1
    assert ET.canonicalize(update_native_document(state).decode()) == ET.canonicalize(
        state["cdxml_source"]["xml"]
    )


def test_moving_contracted_node_translates_definition_without_replacing_it():
    state = imported()
    state["model"]["atoms"][1]["x"] += 7
    root = native(state)
    node = root.find('.//n[@id="5"]')
    assert node.get("p") == "77 60"
    assert node.find('.//n[@id="7"]').get("p") == "77 60"
    assert node.find('.//b[@id="10"]').attrib == {"id": "10", "B": "7", "E": "8"}
    assert root.find(".//step").get("ReactionStepReactants") == "3"
    assert root.find('.//t[@id="13"]/s').get("face") == "1"


def test_moving_curve_keeps_native_control_points_and_reaction_reference():
    state = imported()
    state["images"][0]["x"] += 10
    root = native(state)
    assert (
        root.find(".//curve").get("CurvePoints")
        == "130 60 130 60 140 40 160 40 170 60 170 60"
    )
    assert root.find(".//step").get("ReactionStepArrows") == "15"


def test_deleted_arrow_is_removed_from_reaction_step():
    state = imported()
    state["arrows"].pop()
    state["cdxml_source"]["items"]["arrows"].pop()
    root = native(state)
    assert root.find(".//step").attrib == {"id": "17", "ReactionStepReactants": "3"}
    assert root.find(".//arrow") is None


def test_source_provenance_survives_snapshot_json_numbers():
    state = imported()
    state["model"]["atoms"][0]["y"] += 3
    raw = embed_document(update_native_document(state), state)
    reopened = parse_cdxml_document(raw).state
    assert reopened["model"]["atoms"]["0"]["y"] == -87
    assert "fragment" in reopened["cdxml_source"]["xml"]
    assert ET.canonicalize(
        update_native_document(reopened).decode()
    ) == ET.canonicalize(update_native_document(state).decode())


def test_new_generic_label_is_native_query_not_carbon():
    state = imported()
    state["model"]["atoms"][0]["element"] = "R2"
    root = native(state)
    node = root.find('.//n[@id="4"]')
    assert node.get("NodeType") == "GenericNickname"
    assert node.get("GenericNickname") == "R"
    assert node.get("Element") is None
    assert "".join(node.find("t").itertext()) == "R2"


_ELEMENT_EDIT_NATIVE = b"""<CDXML LabelFont="3" LabelSize="10" BondLength="20"><fonttable><font id="3" name="Arial"/></fonttable><page id="1" BoundingBox="0 0 200 200"><fragment id="2"><n id="3" p="50 50"/><n id="4" p="70 50" Element="8"><t p="70 50"><s font="3" size="10" face="96">O</s></t></n><b id="5" B="3" E="4"/></fragment></page></CDXML>"""

# Captured from update_native_document before the alias-label refuse fix.
_C_TO_N_NATIVE = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<CDXML LabelFont="3" LabelSize="10" BondLength="20">'
    b'<fonttable><font id="3" name="Arial" /></fonttable>'
    b'<page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
    b'<n id="3" p="50 50" Element="7"><t p="50 50">'
    b'<s font="3" size="10" face="96">N</s></t></n>'
    b'<n id="4" p="70 50" Element="8"><t p="70 50" id="6">'
    b'<s font="3" size="10" face="96">O</s></t></n>'
    b'<b id="5" B="3" E="4" /></fragment></page></CDXML>'
)


@pytest.mark.parametrize("symbol", ["Ac", "Ts", "Ar"])
def test_native_writer_refuses_ambiguous_and_alias_element_labels(symbol):
    state = parse_cdxml_document(_ELEMENT_EDIT_NATIVE).state
    state["model"]["atoms"][0]["element"] = symbol
    with pytest.raises(ValueError, match="requires an elemental label"):
        update_native_document(state)


def test_native_writer_refuses_adding_bonded_alias_label():
    state = parse_cdxml_document(_ELEMENT_EDIT_NATIVE).state
    state["model"]["atoms"][2] = {
        "element": "Ac",
        "x": 90.0,
        "y": -50.0,
        "color": "#000000",
        "explicit_label": True,
    }
    state["model"]["next_atom_id"] = 3
    state["model"]["bonds"].append(
        {"a": 0, "b": 2, "order": 1, "style": "single", "color": "#000000"}
    )
    with pytest.raises(ValueError, match="requires an elemental label"):
        update_native_document(state)


def test_native_writer_element_to_element_edit_matches_prior_bytes():
    state = parse_cdxml_document(_ELEMENT_EDIT_NATIVE).state
    state["model"]["atoms"][0]["element"] = "N"
    state["model"]["atoms"][0]["explicit_label"] = True
    assert update_native_document(state) == _C_TO_N_NATIVE


def test_qt_normalization_does_not_rewrite_untouched_rich_text(tmp_path):
    app = QApplication.instance() or QApplication([])
    window = build_main_window()
    canvas = active_canvas_for_window(window)
    path = tmp_path / "native.cdxml"
    path.write_bytes(NATIVE)
    box = Mock()
    try:
        service = window.services.document_action_service
        assert service.load_canvas_from_path(window, str(path), message_box=box)
        state = canvas.services.canvas_document_session_service.snapshot_state()
        assert ET.canonicalize(
            update_native_document(state, note_writer=write_native_caption).decode()
        ) == ET.canonicalize(state["cdxml_source"]["xml"])
        canvas.services.atom_label_service.apply_atom_label_prompt(0, "N")
        assert service.save_canvas_to_path(window, str(path), message_box=box), (
            box.warning.call_args
        )
        raw = path.read_bytes().split(b"\n<!-- ChemvasDocument:")[0]
        assert ET.fromstring(raw).find('.//n[@id="4"]').get("Element") == "7"
        assert read_cdxml_document(path).state["model"]["atoms"]["0"]["element"] == "N"
    finally:
        window.services.canvas_document_service.mark_clean(canvas)
        window.close()
        app.processEvents()


def test_new_caption_and_arrow_have_native_elements():
    app = QApplication.instance() or QApplication([])
    state = imported()
    state["notes"].append(dict(text="New", html="", x=0, y=0))
    state["cdxml_source"]["items"]["notes"].append(None)
    state["arrows"].append(dict(kind="arrow", start=[0, 0], end=[30, 0]))
    state["cdxml_source"]["items"]["arrows"].append(None)
    root = native(state)
    assert any("New" == "".join(t.itertext()) for t in root.iter("t"))
    assert len(list(root.iter("arrow"))) == 2
    app.processEvents()


def test_modified_caption_writes_rich_runs_without_losing_unrelated_objects():
    app = QApplication.instance() or QApplication([])
    state = imported()
    state["notes"][0]["text"] = "Edited"
    state["notes"][0]["html"] = (
        '<p><span style="font-size:14pt;font-weight:700">Edited</span></p>'
    )
    root = native(state)
    assert root.find('.//t[@id="13"]/s').get("size") == "14"
    assert root.find('.//t[@id="13"]/s').get("face") == "1"
    assert root.find(".//step").attrib == ET.fromstring(NATIVE).find(".//step").attrib
    app.processEvents()


def test_delete_undo_restores_source_note_identity():
    app = QApplication.instance() or QApplication([])
    window = build_main_window()
    canvas = active_canvas_for_window(window)
    session = canvas.services.canvas_document_session_service
    try:
        session.apply_state(imported())
        before = session.snapshot_state()
        note = canvas.runtime_state.note_items()[0]
        canvas.services.selection.select_note(note, additive=True)
        assert canvas.services.scene_delete_controller.delete_selected_items()
        assert session.snapshot_state()["cdxml_source"]["items"]["notes"] == []
        canvas.services.history_service.undo()
        assert session.snapshot_state() == before
        assert ET.canonicalize(
            update_native_document(
                session.snapshot_state(), note_writer=write_native_caption
            ).decode()
        ) == ET.canonicalize(before["cdxml_source"]["xml"])
    finally:
        window.services.canvas_document_service.mark_clean(canvas)
        window.close()
        app.processEvents()


@pytest.mark.parametrize("grouped", [False, True])
def test_delete_undo_recreates_native_arrow_and_caption_presentation(grouped):
    import gc

    from PyQt6.QtCore import QEvent

    from chemvas.ui.scene.scene_group_operations import group_selection_for

    app = QApplication.instance() or QApplication([])
    window = build_main_window()
    canvas = active_canvas_for_window(window)
    session = canvas.services.canvas_document_session_service
    history = canvas.services.history_service
    runtime = canvas.runtime_state
    raw = NATIVE.replace(b"<CDXML ", b'<CDXML LineWidth="0.75" ').replace(
        b'<t id="13" p="50 100"', b'<t id="13" p="50 100" Justification="Center"'
    )

    def projections():
        return (
            next(iter(runtime.scene_items_state.arrow_items.values())),
            runtime.note_items()[0],
        )

    def presentation():
        arrow, note = projections()
        path = arrow.path()
        return (
            arrow.pen().widthF(),
            [
                (path.elementAt(i).x, path.elementAt(i).y)
                for i in range(path.elementCount())
            ],
            arrow.zValue(),
            note.transform(),
            note.zValue(),
        )

    def delete_and_release():
        for item in projections():
            item.setSelected(True)
        if grouped:
            assert group_selection_for(canvas)
            assert len(runtime.group_state.groups) == 1
        assert canvas.services.scene_delete_controller.delete_selected_items()
        assert runtime.scene_items_state.arrow_items == {}
        assert runtime.note_items() == []
        # Only recreated projections exercise the materialization path.
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        gc.collect()
        assert runtime.scene_items_state.projections == {}

    try:
        session.apply_state(parse_cdxml_document(raw).state)
        loaded = presentation()
        assert loaded[0] == 0.75
        assert (loaded[3].dx(), loaded[3].dy()) != (0.0, 0.0)
        delete_and_release()
        deleted = session.snapshot_state()
        history.undo()
        restored = session.snapshot_state()
        assert presentation() == loaded
        history.redo()
        assert session.snapshot_state() == deleted
        history.undo()
        assert session.snapshot_state() == restored
        assert presentation() == loaded
    finally:
        window.services.canvas_document_service.mark_clean(canvas)
        window.close()
        app.processEvents()


def test_native_object_limit_includes_the_root_and_page():
    def xml(count):
        return "<CDXML><page>" + "<n/>" * count + "</page></CDXML>"

    assert parse_native_xml(xml(99_998)).tag == "CDXML"
    with pytest.raises(ValueError, match="Too many native CDXML objects"):
        parse_native_xml(xml(99_999))


def test_native_object_ids_ignore_fonts_and_objecttags_but_reject_duplicates():
    state = imported()
    source = state["cdxml_source"]
    # The fixture already has a font and a fragment with the same ID.
    source["xml"] = source["xml"].replace("</page>", '<objecttag id="4"/></page>')
    validate_cdxml_source(source, state)
    source["xml"] = source["xml"].replace("</page>", '<n id="4"/></page>')
    with pytest.raises(ValueError, match="Duplicate native CDXML object IDs"):
        validate_cdxml_source(source, state)


def test_malformed_baseline_bindings_rejected_before_save():
    state = imported()
    state["cdxml_source"]["baseline_items"]["notes"] = []
    with pytest.raises(ValueError, match="bindings"):
        update_native_document(state)


@pytest.mark.parametrize(
    "corrupt,kind",
    [
        # A key the baseline model never had: the writer looked it up blindly.
        (lambda s: s["atoms"].update({"99": s["atoms"].pop("0")}), "atoms"),
        # An atom bound to a fragment moved every atom inside it.
        (lambda s: s["atoms"].update({"0": "3"}), "atoms"),
        # A nested label atom is part of its contracted node, not an atom.
        (lambda s: s["atoms"].update({"0": "7"}), "atoms"),
        # A bond bound to a node wrote bond attributes onto the atom.
        (lambda s: s["bonds"].update({"0:1": "4"}), "bonds"),
        (lambda s: s["bonds"].update({"0:1": "10"}), "bonds"),
        (lambda s: s["bonds"].update({"0:2": s["bonds"].pop("0:1")}), "bonds"),
        (lambda s: s["bonds"].update({"0:1:2": s["bonds"].pop("0:1")}), "bonds"),
        # A bond whose native ends are not its atoms' bound nodes.
        (lambda s: s["atoms"].pop("1"), "bonds"),
    ],
)
def test_structure_bindings_must_match_baseline_and_native_roles(corrupt, kind):
    state = imported()
    corrupt(state["cdxml_source"])
    with pytest.raises(ValueError, match=f"Invalid CDXML {kind} bindings"):
        update_native_document(state)
    # A saved snapshot carrying the same bindings is refused on open.
    with pytest.raises(ValueError, match=f"Invalid CDXML {kind} bindings"):
        embed_document(NATIVE, state)


def test_structure_bindings_stay_valid_after_live_deletions():
    state = imported()
    state["model"]["atoms"].pop(1)
    state["model"]["bonds"].clear()
    root = native(state)
    assert root.find('.//*[@id="5"]') is None
    assert root.find('.//*[@id="12"]') is None
    assert root.find('.//*[@id="4"]') is not None


def test_deleting_native_charge_graphic_does_not_leave_hidden_charge():
    raw = NATIVE.replace(
        b'<curve id="14"',
        b'<graphic id="18" GraphicType="Symbol" SymbolType="Plus" BoundingBox="45 45 50 50"><represent attribute="Charge" object="4"/></graphic><curve id="14"',
    )
    state = parse_cdxml_document(raw).state
    index = state["cdxml_source"]["items"]["images"].index("18")
    state["images"].pop(index)
    state["cdxml_source"]["items"]["images"].pop(index)
    with pytest.raises(ValueError, match="chemical annotation"):
        update_native_document(state)


def embedded_native():
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGBA", (3, 2), "red").save(out, format="PNG")
    return NATIVE.replace(
        b"</page>",
        (
            '<embeddedobject id="30" BoundingBox="10 20 40 40" PNG="'
            + out.getvalue().hex()
            + '" EnhancedMetafile="original-metafile"><annotation Keyword="Name" Content="diagram"/></embeddedobject></page>'
        ).encode(),
    )


def test_embedded_png_display_and_native_metafile_survive_move():
    state = parse_cdxml_document(embedded_native()).state
    index = state["cdxml_source"]["items"]["images"].index("30")
    image = state["images"][index]
    assert (image["pixel_width"], image["pixel_height"]) == (3, 2)
    image["x"] += 5
    node = native(state).find(".//embeddedobject")
    assert node.get("BoundingBox") == "15 20 45 40"
    assert node.get("EnhancedMetafile") == "original-metafile"
    assert node.find("annotation").get("Content") == "diagram"


def test_image_move_transforms_only_direct_superseded_graphics():
    root = ET.fromstring(embedded_native())
    page = root.find("page")
    for identity, target in (("32", "31"), ("31", "30")):
        ET.SubElement(
            page,
            "graphic",
            id=identity,
            GraphicType="Line",
            BoundingBox="30 20 10 20",
            SupersededBy=target,
        )
    state = parse_cdxml_document(ET.tostring(root)).state
    index = state["cdxml_source"]["items"]["images"].index("30")
    state["images"][index]["x"] += 5

    saved = native(state)
    assert saved.find(".//graphic[@id='31']").get("BoundingBox") == "35 20 15 20"
    assert saved.find(".//graphic[@id='32']").get("BoundingBox") == "30 20 10 20"


def test_invalid_embedded_png_is_refused_without_metafile_execution():
    raw = embedded_native()
    root = ET.fromstring(raw)
    root.find(".//embeddedobject").set("PNG", "not-hex")
    with pytest.raises(ValueError, match="PNG encoding"):
        parse_cdxml_document(ET.tostring(root))


def test_empty_native_curve_is_preserved_without_display_object():
    raw = NATIVE.replace(b"</page>", b'<curve id="31" CurveType="12"/></page>')
    state = parse_cdxml_document(raw).state
    assert len(state["images"]) == 1
    assert len(state["arrows"]) == 1
    assert native(state).find('.//curve[@id="31"]').get("CurveType") == "12"


def test_large_native_workspace_retains_exact_coordinates():
    raw = NATIVE.replace(b"0 0 400 300", b"0 0 4320 5758")
    state = parse_cdxml_document(raw).state
    assert state["settings"]["sheet_custom_size_mm"] == pytest.approx(
        [1524, 5758 * 25.4 / 72]
    )
    assert native(state).find("page").get("BoundingBox") == "0 0 4320 5758"


def test_native_negative_quarter_arc_does_not_draw_three_quarters():
    raw = NATIVE.replace(
        b'Head3D="200 80 0" Tail3D="150 80 0"',
        b'Head3D="613.88 837 0" Tail3D="623.25 702 0" Center3D="551.06 764.81 0" AngularSize="-90"',
    )
    state = parse_cdxml_document(raw).state
    arrow = state["images"][1]
    assert arrow["width"] < 45
    assert 130 < arrow["height"] < 150
    assert native(state).find(".//arrow").get("AngularSize") == "-90"


@pytest.mark.parametrize("reverse", [False, True])
def test_native_fill_counts_stroke_boundary_contact_in_either_direction(reverse):
    a, b = ("2", "1") if reverse else ("1", "2")
    raw = (
        '<CDXML><page><fragment><n id="1" p="10 20"/><n id="2" p="80 20"/>'
        f'<b id="3" B="{a}" E="{b}" LineWidth="2" Z="10"/></fragment>'
        '<graphic id="4" GraphicType="Rectangle" RectangleType="Filled" BoundingBox="30 21 40 30"/>'
        '<graphic id="5" GraphicType="Rectangle" RectangleType="Filled" BoundingBox="30 21.01 40 30"/>'
        "</page></CDXML>"
    )
    state = parse_cdxml_document(raw.encode()).state
    assert [shape["z"] for shape in state["shapes"]] == [-3.0, 1.0]


def test_native_fills_use_their_own_contact_with_a_diagonal_bond():
    raw = (
        b'<CDXML><page><fragment><n id="1" p="0 0"/><n id="2" p="80 80"/>'
        b'<b id="3" B="1" E="2" Z="10"/></fragment>'
        b'<graphic id="4" GraphicType="Rectangle" RectangleType="Filled" BoundingBox="10 40 20 50"/>'
        b'<graphic id="5" GraphicType="Rectangle" RectangleType="Filled" BoundingBox="10 10 20 20"/>'
        b"</page></CDXML>"
    )
    state = parse_cdxml_document(raw).state
    assert [shape["z"] for shape in state["shapes"]] == [1.0, -3.0]


def test_native_background_fill_stays_below_bonds():
    raw = (
        NATIVE.replace(b'<n id="4"', b'<n Z="100" id="4"')
        .replace(b'<n id="5"', b'<n Z="100" id="5"')
        .replace(b'<b id="12"', b'<b Z="100" id="12"')
        .replace(
            b"</page>",
            b'<graphic id="32" Z="10" GraphicType="Rectangle" RectangleType="Filled" BoundingBox="10 10 100 100"/></page>',
        )
    )
    state = parse_cdxml_document(raw).state
    index = state["cdxml_source"]["items"]["shapes"].index("32")
    assert state["shapes"][index]["z"] < 0
    assert native(state).find('.//graphic[@id="32"]').get("Z") == "10"


@pytest.mark.parametrize(
    "index, expected", [(0, (0, 0, 0)), (1, (255, 255, 255)), (2, (255, 0, 0))]
)
def test_molecular_area_uses_cdxml_color_mapping(index, expected):
    import base64
    import io

    from PIL import Image

    raw = f'''<CDXML><colortable><color r="1" g="0" b="0"/><color r="0" g="0" b="0"/></colortable>
    <page id="1" Width="100" Height="100"><fragment id="2">
    <n id="3" p="10 10"/><n id="4" p="80 10"/><n id="5" p="40 80"/>
    </fragment><ColoredMolecularArea id="6" BasisObjects="3 4 5" bgcolor="{index}"/>
    </page></CDXML>'''.encode()
    state = parse_cdxml_document(raw).state
    with Image.open(
        io.BytesIO(base64.b64decode(state["images"][0]["data_base64"]))
    ) as image:
        assert (
            image.convert("RGB").getpixel((image.width // 2, image.height // 3))
            == expected
        )


def test_molecular_area_bond_references_match_their_distinct_endpoints():
    def projected_image(basis):
        raw = (
            '<CDXML><page id="1"><fragment id="2">'
            '<n id="3" p="10 10"/><n id="4" p="80 10"/><n id="5" p="40 80"/>'
            '<n id="6" p="150 150"/><b id="7" B="3" E="4"/><b id="8" B="4" E="5"/>'
            "</fragment>"
            f'<ColoredMolecularArea id="9" BasisObjects="{basis}" bgcolor="3"/>'
            "</page></CDXML>"
        )
        return parse_cdxml_document(raw.encode()).state["images"][0]

    assert projected_image("7 8 4") == projected_image("3 4 5")


@pytest.mark.parametrize("index", ["4", "99", "-1"])
def test_missing_molecular_area_color_is_refused(index):
    raw = f'''<CDXML><page id="1" Width="100" Height="100"><fragment id="2">
    <n id="3" p="10 10"/><n id="4" p="80 10"/><n id="5" p="40 80"/>
    </fragment><ColoredMolecularArea id="6" BasisObjects="3 4 5" bgcolor="{index}"/>
    </page></CDXML>'''.encode()
    with pytest.raises(ValueError, match="missing color"):
        parse_cdxml_document(raw)


def test_flat_graph_collisions_move_only_atoms_and_keep_bond_ordering():
    raw = (
        b'<CDXML><fonttable><font id="99" name="Arial"/></fonttable><page>'
        b'<fragment id="12"><n id="1" p="0 0" BondOrdering="1"/>'
        b'<n id="2" p="20 0"/><b id="1" B="1" E="2"/></fragment></page></CDXML>'
    )
    state = parse_cdxml_document(raw).state
    root = native(state)
    assert root.find('.//n[@id="13"]').get("BondOrdering") == "1"
    bond = root.find('.//b[@id="1"]')
    assert (bond.get("B"), bond.get("E")) == ("13", "2")

    with pytest.raises(ValueError, match="Duplicate native CDXML object IDs"):
        parse_cdxml_document(raw.replace(b'id="2"', b'id="1"'))


def test_anonymous_bonds_keep_distinct_bindings_through_edits_and_reopen():
    raw = (
        b'<CDXML><page><fragment><n id="1" p="0 0"/><n id="2" p="20 0"/>'
        b'<n id="3" p="40 0"/><n id="4" p="60 0"/>'
        b'<b B="1" E="2"/><b id="5" B="2" E="3" Order="2"/>'
        b'<b B="3" E="4" Display="WedgeBegin"/></fragment></page></CDXML>'
    )
    state = parse_cdxml_document(raw).state
    bindings = state["cdxml_source"]["bonds"]
    assert len(set(bindings.values())) == 3
    assert bindings["1:2"] == "5"
    state["model"]["bonds"][0].update(order=2, style="double")
    saved = update_native_document(state)
    reopened = parse_cdxml_document(saved).state
    assert reopened["cdxml_source"]["bonds"] == bindings
    assert [bond["order"] for bond in reopened["model"]["bonds"]] == [2, 2, 1]
    assert reopened["model"]["bonds"][2]["style"] == "wedge"

    referenced = raw.replace(b'id="1"', b'id="1" BondOrdering="6"')
    source = parse_cdxml_document(referenced).state["cdxml_source"]
    assert "6" not in source["bonds"].values()


@pytest.mark.parametrize("caption_dx", [0, 10, -5])
def test_bracket_caption_uses_only_its_own_displacement(caption_dx):
    raw = (
        b'<CDXML><page><graphic id="1" GraphicType="Bracket" BracketType="Square" '
        b'BoundingBox="100 50 100 120" LipSize="60">'
        b'<objecttag Name="bracketusage" Value="2" TagType="String">'
        b'<t p="106 121" BoundingBox="106 113 111 121"><s size="8">2</s></t>'
        b"</objecttag></graphic></page></CDXML>"
    )
    state = parse_cdxml_document(raw).state
    state["images"][0]["x"] += 10
    state["notes"][0]["x"] += caption_dx
    saved = native(state)
    assert saved.find(".//graphic").get("BoundingBox") == "110 50 110 120"
    caption = saved.find(".//objecttag/t")
    assert caption.get("p") == f"{106 + caption_dx} 121"
    assert (
        caption.get("BoundingBox") == f"{106 + caption_dx} 113 {111 + caption_dx} 121"
    )
    reopened = parse_cdxml_document(ET.tostring(saved)).state
    assert reopened["notes"][0]["x"] == pytest.approx(state["notes"][0]["x"])


def test_bracket_raster_is_stable_across_a_fractional_coordinate_boundary():
    def bracket(x):
        raw = (
            f'<CDXML LineWidth="1"><page><graphic id="1" GraphicType="Bracket" '
            f'BracketType="Square" BoundingBox="{x} 120 {x} 50"/></page></CDXML>'
        )
        return parse_cdxml_document(raw.encode()).state["images"][0]

    before = bracket("252.78")
    after = bracket("262.78")
    assert after["x"] == pytest.approx(before["x"] + 10)
    assert after["data_base64"] == before["data_base64"]
