"""Native source typography is measured independently of global drawing style."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from copy import deepcopy
from html import escape

import pytest
from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QFontInfo, QFontMetricsF, QTextBlockFormat, QTextCharFormat
from PyQt6.QtWidgets import QApplication

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_label_presentation import native_atom_labels
from chemvas.features.cdxml_native_writer import update_native_document
from chemvas.ui.canvas.document_scene import detached_document_scene
from chemvas.ui.molecule.native_atom_labels import NativeAtomLabel, NativeAtomLabelItem

SOURCE = b"""<CDXML LabelSize="10" LabelFont="3" BondLength="20"><fonttable><font id="3" name="Arial"/></fonttable><page id="1" BoundingBox="0 0 200 200"><fragment id="2">
<n id="3" p="50 50" Element="7"><t p="51.805 51.95" LabelAlignment="Right" LabelJustification="Right"><s font="3" size="5" face="96">NH</s></t></n>
<n id="4" p="80 50" Element="7"><t p="78.195 51.95" BoundingBox="78.195 47.75 81.805 56.15" LabelAlignment="Below"><s font="3" size="5" face="96">NH</s></t></n>
<n id="5" p="110 50" NodeType="GenericNickname"><t p="108 52.33"><s font="3" size="6" face="1">K</s><s font="3" size="6" face="33">1</s></t></n>
<n id="6" p="140 50" Element="8"><t p="136 53.9"><s font="3" size="10" face="96">O</s></t></n>
</fragment></page></CDXML>"""


@pytest.fixture(scope="module", autouse=True)
def app():
    app = QApplication.instance() or QApplication([])
    yield app


def state():
    return parse_cdxml_document(SOURCE).state


def baseline(item):
    item.boundingRect()
    layout = item.document().begin().layout()
    line = layout.lineAt(0)
    return item.y() + (layout.position().y() + line.y() + line.ascent()) * item.scale()


# Bare element node copied from a ChemDraw document: one-line text, a box only
# as tall as the glyph, and a vertical alignment that must not stack an H.
BARE_SOURCE = """<CDXML LabelSize="10" LabelFont="3" BondLength="20"{root_face}><fonttable><font id="3" name="Arial"/></fonttable><colortable><color r="1" g="1" b="1"/><color r="0" g="0" b="0"/></colortable><page id="1" BoundingBox="0 0 1200 600"><fragment id="2">
<n id="4717" p="966.47 274.53" Element="{number}" NumHydrogens="0"><t p="963.13 278.43" BoundingBox="963.13 270.09 969.80 278.43" LabelJustification="Left" LabelAlignment="{alignment}"><s font="3" size="10" color="0"{run_face}>{symbol}</s></t></n>
<n id="4718" p="949.15 264.53"/><n id="4719" p="983.79 264.53"/>
<b id="4720" B="4717" E="4718"/><b id="4721" B="4717" E="4719"/>
</fragment></page></CDXML>"""


def assert_single_unclipped_line(item, text):
    document = item.document()
    assert document.blockCount() == 1
    block = document.begin()
    assert (
        block.blockFormat().lineHeightType()
        != QTextBlockFormat.LineHeightTypes.FixedHeight.value
    )
    item.boundingRect()
    layout = block.layout()
    line = layout.lineAt(0)
    origin = layout.position() + QPointF(line.x(), line.y() + line.ascent())
    glyph = QFontMetricsF(item.font()).tightBoundingRect(text).translated(origin)
    # One local unit is 0.01 pt at the 100x shaping scale.
    assert QRectF(QPointF(), document.size()).contains(glyph.adjusted(1, 1, -1, -1))


def test_native_sizes_baselines_and_direction_do_not_use_global_style():
    document = state()
    before = deepcopy(document)
    with detached_document_scene(document) as context:
        items = context.state.atom_graphics_state.atom_items
        assert all(isinstance(i, NativeAtomLabelItem) for i in items.values())
        assert items[0].toPlainText() == "HN"
        assert items[1].toPlainText() == "N\nH"
        for atom_id, expected_size in enumerate((5, 5, 6, 10)):
            assert (
                QFontInfo(items[atom_id].font()).pixelSize() * items[atom_id].scale()
                == expected_size
            )
        context.atom_labels.draw_atom(0)
        assert QFontInfo(items[0].font()).pixelSize() * items[0].scale() == 5
        assert baseline(items[0]) == pytest.approx(-48.05)
        line = items[0].document().begin().layout().lineAt(0)
        assert items[0].x() + line.naturalTextWidth() * items[
            0
        ].scale() == pytest.approx(-48.195)
        assert baseline(items[1]) == pytest.approx(-48.05)
        first = items[1].document().begin()
        second = first.next()
        assert (second.layout().position().y() - first.layout().position().y()) * items[
            1
        ].scale() == pytest.approx(4.2, abs=1 / 64)
        assert items[2].document().begin().begin().fragment().charFormat().font().bold()
        iterator = items[2].document().begin().begin()
        iterator += 1
        assert (
            iterator.fragment().charFormat().verticalAlignment()
            == QTextCharFormat.VerticalAlignment.AlignSubScript
        )
        assert document == before
    assert update_native_document(document) == update_native_document(before)


def test_native_label_follows_move_and_edit_then_restores_original_typography():
    with detached_document_scene(state()) as context:
        atom = context.model.atoms[0]
        original = context.state.atom_graphics_state.atom_items[0]
        old_x, old_y = original.x(), original.y()
        atom.x += 7
        atom.y += 9
        context.atom_labels.relayout_atom_label(0)
        assert original.x() == pytest.approx(old_x + 7)
        assert original.y() == pytest.approx(old_y + 9)
        atom.element = "Cl"
        context.atom_labels.relayout_atom_label(0)
        assert not isinstance(
            context.state.atom_graphics_state.atom_items[0], NativeAtomLabelItem
        )
        atom.element = "NH"
        context.atom_labels.relayout_atom_label(0)
        restored = context.state.atom_graphics_state.atom_items[0]
        assert restored.toPlainText() == "HN"
        assert baseline(restored) == pytest.approx(-39.05)


@pytest.mark.parametrize("size", ["nan", "inf", "0", "-2", "1001"])
def test_invalid_native_label_sizes_are_rejected(size):
    source = SOURCE.replace(b'size="5"', f'size="{size}"'.encode())
    document = parse_cdxml_document(source).state
    with pytest.raises(ValueError, match="label size"):
        with detached_document_scene(document):
            pass


def test_above_label_and_source_free_scene():
    document = parse_cdxml_document(
        SOURCE.replace(b'LabelAlignment="Below"', b'LabelAlignment="Above"'),
    ).state
    with detached_document_scene(document) as context:
        assert context.state.atom_graphics_state.atom_items[1].toPlainText() == "H\nN"
    document.pop("cdxml_source")
    with detached_document_scene(document) as context:
        assert not context.state.atom_graphics_state.native_labels
        assert not any(
            isinstance(i, NativeAtomLabelItem)
            for i in context.state.atom_graphics_state.atom_items.values()
        )


@pytest.mark.parametrize("alignment", ["Below", "Above"])
@pytest.mark.parametrize(("symbol", "number"), [("P", 15), ("O", 8), ("Cl", 17)])
@pytest.mark.parametrize(
    ("root_face", "run_face"),
    [("", ""), (' LabelFace="96"', ""), ("", ' face="96"'), ("", ' face="0"')],
    ids=["face-omitted", "document-face-96", "run-face-96", "run-face-0"],
)
def test_bare_element_above_or_below_keeps_source_text_and_full_glyph(
    alignment, symbol, number, root_face, run_face
):
    raw = BARE_SOURCE.format(
        root_face=root_face,
        number=number,
        alignment=alignment,
        run_face=run_face,
        symbol=symbol,
    ).encode()
    document = parse_cdxml_document(raw).state
    with detached_document_scene(document) as context:
        atom = context.model.atoms[0]
        item = context.state.atom_graphics_state.atom_items[0]
        assert isinstance(item, NativeAtomLabelItem)
        assert item.toPlainText() == symbol
        assert_single_unclipped_line(item, symbol)
        assert baseline(item) == pytest.approx(atom.y + 278.43 - 274.53)
        assert item.x() == pytest.approx(atom.x + 963.13 - 966.47)


@pytest.mark.parametrize("alignment", ["Below", "Above"])
def test_single_line_multi_run_label_with_vertical_alignment_is_unclipped(alignment):
    # Node 5 (bold K, subscript 1) given a glyph-tight box and a vertical
    # alignment: still one line, with its baseline and run formatting intact.
    document = parse_cdxml_document(
        SOURCE.replace(
            b'<t p="108 52.33">',
            b'<t p="108 52.33" BoundingBox="108 48.04 113.34 53.53" '
            + f'LabelAlignment="{alignment}">'.encode(),
        ),
    ).state
    with detached_document_scene(document) as context:
        atom = context.model.atoms[2]
        item = context.state.atom_graphics_state.atom_items[2]
        assert isinstance(item, NativeAtomLabelItem)
        assert item.toPlainText() == "K1"
        assert_single_unclipped_line(item, "K")
        assert baseline(item) == pytest.approx(atom.y + 52.33 - 50)
        iterator = item.document().begin().begin()
        first = iterator.fragment()
        assert first.text() == "K"
        assert first.charFormat().font().bold()
        iterator += 1
        second = iterator.fragment()
        assert second.text() == "1"
        assert (
            second.charFormat().verticalAlignment()
            == QTextCharFormat.VerticalAlignment.AlignSubScript
        )


def test_reused_native_item_drops_previous_stack_pitch():
    item = NativeAtomLabelItem()
    stacked = NativeAtomLabel(
        "NH", (0.0, 0.0), (("NH", "Arial", 5.0, 96),), "Below", "Left", 4.2
    )
    item.apply_native(stacked, "#000000")
    assert item.toPlainText() == "N\nH"
    bare = NativeAtomLabel(
        "P", (0.0, 0.0), (("P", "Arial", 10.0, 96),), "Below", "Left", 4.17
    )
    item.apply_native(bare, "#000000")
    assert item.toPlainText() == "P"
    assert_single_unclipped_line(item, "P")


def test_fractional_native_font_size_survives_qt_pixel_rounding():
    document = parse_cdxml_document(SOURCE.replace(b'size="5"', b'size="4.9"')).state
    with detached_document_scene(document) as context:
        item = context.state.atom_graphics_state.atom_items[0]
        assert QFontInfo(item.font()).pixelSize() * item.scale() == pytest.approx(4.9)
        assert baseline(item) == pytest.approx(-48.05)


def test_rotated_native_atom_label_keeps_baseline_anchor():
    from PyQt6.QtCore import QPointF

    document = parse_cdxml_document(
        SOURCE.replace(b'p="136 53.9"', b'p="136 53.9" RotationAngle="5308416"'),
    ).state
    with detached_document_scene(document) as context:
        item = context.state.atom_graphics_state.atom_items[3]
        layout = item.document().begin().layout()
        local_anchor = QPointF(0, layout.position().y() + layout.lineAt(0).ascent())
        anchor = item.mapToScene(local_anchor)
        assert anchor.x() == pytest.approx(36)
        assert anchor.y() == pytest.approx(-46.1)
        assert item.rotation() == 81
        context.model.atoms[3].x += 3
        context.atom_labels.relayout_atom_label(3)
        assert item.mapToScene(local_anchor) == anchor + QPointF(3, 0)


@pytest.mark.parametrize("separator", ["", "\n      ", "\n\t"])
@pytest.mark.parametrize("first,last", [("K", "+"), (" K  ", "+\nR ")])
def test_run_whitespace_keeps_native_identity_and_literal_formatting(
    separator, first, last
):
    runs = separator.join(
        (
            f'<s font="3" size="8" face="1">{escape(first)}</s>',
            '<s font="3" size="8" face="32">2</s>',
            f'<s font="3" size="8" face="64">{escape(last)}</s>',
        )
    )
    raw = (
        '<CDXML><fonttable><font id="3" name="Arial"/></fonttable>'
        '<page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
        '<n id="3" p="50 50" NodeType="GenericNickname" LabelDisplay="Center">'
        '<t id="4" p="50 54" LabelJustification="Center" LabelAlignment="Right">'
        f"{separator}{runs}{separator}</t></n></fragment></page></CDXML>"
    ).encode()
    document = parse_cdxml_document(raw).state
    original = deepcopy(document)
    literal = first + "2" + last
    assert document["model"]["atoms"][0]["element"] == literal.strip()
    with detached_document_scene(document) as context:
        item = context.state.atom_graphics_state.atom_items[0]
        assert isinstance(item, NativeAtomLabelItem)
        assert item.toPlainText() == literal
        assert baseline(item) == pytest.approx(-46)
        line = item.document().begin().layout().lineAt(0)
        assert item.x() + line.naturalTextWidth() * item.scale() / 2 == pytest.approx(
            -50
        )
        fragments = item.document().begin().begin()
        assert fragments.fragment().charFormat().font().bold()
        fragments += 1
        assert fragments.fragment().text() == "2"
        assert (
            fragments.fragment().charFormat().verticalAlignment()
            == QTextCharFormat.VerticalAlignment.AlignSubScript
        )
        fragments += 1
        assert (
            fragments.fragment().charFormat().verticalAlignment()
            == QTextCharFormat.VerticalAlignment.AlignSuperScript
        )
    assert document == original
    reopened = parse_cdxml_document(update_native_document(document)).state
    assert reopened["model"] == document["model"]


@pytest.mark.parametrize(
    "display,child_alignment,expected",
    [
        ("Center", "Right", "NH2"),
        ("Left", "Below", "NH2"),
        ("Right", "Left", "NH2"),
        ("Right", "Right", "NH2"),
        ("Above", "Left", "NH2"),
        ("Below", "Right", "NH2"),
        ("Auto", "Right", "H2N"),
        ("Auto", "Above", "H2\nN"),
        ("Auto", "Below", "N\nH2"),
        ("", "Right", "H2N"),
        ("", "Below", "N\nH2"),
    ],
)
@pytest.mark.parametrize(
    "justification,fraction", [("Left", 0), ("Center", 0.5), ("Right", 1)]
)
def test_node_label_display_controls_direction_not_text_baseline_anchor(
    display, child_alignment, expected, justification, fraction
):
    # Owner's Windows ChemDraw 25 Open/SaveAs raster shows NH2 for explicit
    # Right and H2N for Auto + resolved Right; both retain source text NH2.
    # The owner's second native raster also keeps explicit Above/Below on one
    # line. Auto vertical cases preserve the existing resolved-child projection;
    # they do not assert how ChemDraw recalculates Auto from attached bonds.
    node_style = f' LabelDisplay="{display}"' if display else ""
    raw = (
        '<CDXML><fonttable><font id="3" name="Arial"/></fonttable>'
        '<page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
        f'<n id="3" p="50 50" Element="7" NumHydrogens="2"{node_style}>'
        f'<t id="4" p="52 54" LabelAlignment="{child_alignment}" '
        f'LabelJustification="{justification}">'
        '<s font="3" size="8" face="96">NH2</s></t></n>'
        "</fragment></page></CDXML>"
    ).encode()
    document = parse_cdxml_document(raw).state
    before = deepcopy(document)
    with detached_document_scene(document) as context:
        item = context.state.atom_graphics_state.atom_items[0]
        assert item.toPlainText() == expected
        assert context.model.atoms[0].element == "NH2"
        assert baseline(item) == pytest.approx(-46)
        line = item.document().begin().layout().lineAt(0)
        assert (
            item.x() + line.naturalTextWidth() * item.scale() * fraction
            == pytest.approx(-48)
        )
    assert document == before
    assert update_native_document(document) == update_native_document(before)


@pytest.mark.parametrize("display,text", [("Above", "H2\nN"), ("Below", "N\nH2")])
def test_explicit_vertical_label_keeps_authored_lines(display, text):
    # Owner's native raster retains these authored lines in explicit stacks.
    raw = (
        '<CDXML><fonttable><font id="3" name="Arial"/></fonttable>'
        '<page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
        f'<n id="3" p="50 50" Element="7" LabelDisplay="{display}">'
        '<t id="4" p="52 54" LabelAlignment="Right" LabelJustification="Left">'
        f'<s font="3" size="8" face="96">{text}</s></t></n>'
        "</fragment></page></CDXML>"
    ).encode()
    document = parse_cdxml_document(raw).state
    before = deepcopy(document)
    with detached_document_scene(document) as context:
        item = context.state.atom_graphics_state.atom_items[0]
        assert isinstance(item, NativeAtomLabelItem)
        assert item.toPlainText() == text
        assert baseline(item) == pytest.approx(-46)
        assert item.x() == pytest.approx(-48)
    assert document == before
    assert update_native_document(document) == update_native_document(before)


@pytest.mark.parametrize("size", ["5.123456789", "8.2437732235"])
def test_high_precision_atom_label_size_already_uses_native_font(size):
    document = parse_cdxml_document(
        SOURCE.replace(b'size="5"', f'size="{size}"'.encode())
    ).state
    with detached_document_scene(document) as context:
        item = context.state.atom_graphics_state.atom_items[0]
        assert QFontInfo(item.font()).pixelSize() * item.scale() == pytest.approx(
            float(size), abs=0.005
        )


@pytest.mark.parametrize("label", ["Ph", "R2"])
def test_centered_literal_nickname_does_not_gain_chemical_reversal(label):
    raw = (
        '<CDXML><fonttable><font id="3" name="Arial"/></fonttable>'
        '<page id="1" BoundingBox="0 0 200 200"><fragment id="2">'
        '<n id="3" p="50 50" NodeType="GenericNickname" LabelDisplay="Center">'
        '<t id="4" p="50 54" LabelAlignment="Right" LabelJustification="Center">'
        f'<s font="3" size="8" face="0">{label}</s></t></n>'
        "</fragment></page></CDXML>"
    ).encode()
    document = parse_cdxml_document(raw).state
    with detached_document_scene(document) as context:
        item = context.state.atom_graphics_state.atom_items[0]
        assert item.toPlainText() == label
        assert context.model.atoms[0].element == label
        item.boundingRect()
        line = item.document().begin().layout().lineAt(0)
        assert item.x() + line.naturalTextWidth() * item.scale() / 2 == pytest.approx(
            context.model.atoms[0].x
        )


def test_legacy_unstyled_atom_text_keeps_existing_projection():
    raw = b'<CDXML><page id="1" BoundingBox="0 0 200 200"><fragment id="2"><n id="3" p="50 50" Element="8"><t> O </t></n></fragment></page></CDXML>'
    assert parse_cdxml_document(raw).state["model"]["atoms"][0]["element"] == "O"


@pytest.mark.parametrize(("program", "display"), [("Chemvas", "MeO"), ("Other", "OMe")])
def test_chemvas_trailing_group_keeps_oxygen_next_to_the_bond(program, display):
    raw = f"""<CDXML CreationProgram="{program}"><page><fragment id="2">
    <n id="3" p="50 60" NodeType="Nickname">
    <t p="55 63" Justification="Right" LabelJustification="Right" InterpretChemically="no"><s size="10">OMe</s></t></n>
    <n id="4" p="80 60"/><b id="5" B="3" E="4"/></fragment></page></CDXML>"""
    document = parse_cdxml_document(raw.encode()).state
    with detached_document_scene(document) as context:
        assert context.model.atoms[0].element == "OMe"
        assert context.state.atom_graphics_state.atom_items[0].toPlainText() == display


@pytest.mark.parametrize(("direction", "display"), [("Left", "CF3"), ("Right", "F3C")])
def test_chemvas_formula_subscript_follows_reversed_group(direction, display):
    raw = f"""<CDXML CreationProgram="Chemvas"><page><fragment id="2">
    <n id="3" p="50 60" NodeType="Nickname">
    <t p="55 63" Justification="{direction}" LabelJustification="{direction}" InterpretChemically="no"><s size="10">CF3</s></t></n>
    <n id="4" p="80 60"/><b id="5" B="3" E="4"/></fragment></page></CDXML>"""
    with detached_document_scene(parse_cdxml_document(raw.encode()).state) as context:
        item = context.state.atom_graphics_state.atom_items[0]
        assert item.toPlainText() == display
        it = item.document().begin().begin()
        subscripts = []
        while not it.atEnd():
            fragment = it.fragment()
            if (
                fragment.charFormat().verticalAlignment()
                == QTextCharFormat.VerticalAlignment.AlignSubScript
            ):
                subscripts.append(fragment.text())
            it += 1
        assert subscripts == ["3"]


def test_adjacent_label_runs_merge_without_changing_original_formula_eligibility():
    xml = (
        '<CDXML CreationProgram="Chemvas"><page><n id="1" p="0 0" NodeType="Nickname">'
        '<t p="0 0" Justification="Left" LabelJustification="Left">'
        + "<s>C</s>" * 1024
        + '<s>H</s><s face="32">2</s><s>O</s></t></n></page></CDXML>'
    )
    source = {"xml": xml, "atoms": {"0": "1"}}
    label = native_atom_labels({"cdxml_source": source})[0]
    assert label.text == "C" * 1024 + "H2O"
    assert label.runs == (
        ("C" * 1024 + "H", "Arial", 10, 0),
        ("2", "Arial", 10, 32),
        ("O", "Arial", 10, 0),
    )
    source["xml"] = xml.replace('<s face="32">2</s>', "<s>2</s>")
    label = native_atom_labels({"cdxml_source": source})[0]
    assert len(label.runs) == 1
    assert not label.chemvas_formula
