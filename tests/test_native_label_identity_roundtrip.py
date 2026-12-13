"""A copied native label keeps the identity and appearance it has on screen."""

import xml.etree.ElementTree as ET

import pytest

from chemvas.features.cdxml_native_writer import update_native_document
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import _open, _paste


def _formatted(label, number, charge=""):
    return (
        _carbon_bond(label, number, "0")
        .replace(b' NumHydrogens="0"', charge.encode())
        .replace(
            b"<CDXML>",
            b'<CDXML><fonttable><font id="7" name="Verdana"/></fonttable>',
        )
        .replace(
            b"<t><s>",
            b'<t p="117 103.5"><s font="7" size="14" face="96">',
        )
    )


@pytest.mark.parametrize(
    "label,charge,kind", [("O-", -1, "minus"), ("O⊖", -1, "circled_minus")]
)
def test_signed_label_keeps_presentation_and_charge(views, label, charge, kind):
    source, target = views
    _open(source, _formatted(label, "8", f' Charge="{charge}"'))
    payload = _copy(source)
    atom = next(a for a in payload["atoms"] if a["element"] == "O")
    assert atom["annotation"] == {"formal_charge": charge}
    assert [m["mark_kind"] for m in payload["marks"]] == [kind]
    assert payload["native_structure"]["atom_attributes"][str(atom["id"])] == {
        "label_font": "Verdana",
        "label_size": 14.0,
        "label_offset": [-3.0, 3.5],
    }
    assert _paste(target, payload)
    session = target.services.canvas_document_session_service
    root = ET.fromstring(update_native_document(session.snapshot_state()))
    node = root.find(".//n[t]")
    assert node.get("Charge") == str(charge)
    assert node.findtext("t/s") == "O"
    assert node.find("t/s").get("size") == "14.0"
    position = [float(v) for v in node.find("t").get("p").split()]
    origin = [float(v) for v in node.get("p").split()]
    assert [position[0] - origin[0], position[1] - origin[1]] == pytest.approx(
        [-3, 3.5]
    )


def test_uncharged_signed_label_stays_unpromoted_text(views):
    source, target = views
    _open(source, _formatted("O-", "8"))
    payload = _copy(source)
    assert "native_structure" not in payload
    assert _paste(target, payload)
    assert "O-" in {a.element for a in target.model.atoms.values()}


def test_hidden_carbon_label_can_be_copied(views):
    source, target = views
    _open(source, _formatted("C", "6"))
    source.services.atom_label_service.add_or_update_atom_label(
        1, "C", show_carbon=False
    )
    assert not source.model.atoms[1].explicit_label
    payload = _copy(source)
    assert "atom_attributes" not in payload["native_structure"]
    assert _paste(target, payload)
    assert not any(atom.explicit_label for atom in target.model.atoms.values())


def test_split_formula_runs_render_like_their_paste(views):
    source, target = views
    raw = _carbon_bond("NH2", "7", "2").replace(
        b"<t><s>NH2</s>",
        b'<t p="117 103.5" LabelAlignment="Right" LabelJustification="Right">'
        b'<s face="96">NH</s><s face="96">2</s>',
    )
    _open(source, raw)
    original = source.services.atom_label_service.atom_item_for_id(1)
    assert original.toPlainText() == "H2N"
    assert _paste(target, _copy(source))
    pasted = next(i for i, a in target.model.atoms.items() if a.element == "NH2")
    item = target.services.atom_label_service.atom_item_for_id(pasted)
    assert item.toPlainText() == original.toPlainText()


def test_signed_enhanced_atom_copies_after_charge_normalization(views):
    source, target = views
    _open(
        source,
        _formatted(
            "N+", "7", ' Charge="1" EnhancedStereoType="And" EnhancedStereoGroup="1"'
        ),
    )
    payload = _copy(source)
    assert _paste(target, payload)
    session = target.services.canvas_document_session_service
    root = ET.fromstring(update_native_document(session.snapshot_state()))
    node = root.find('.//n[@Element="7"]')
    assert node.get("Charge") == "1"
    assert node.get("EnhancedStereoType") == "And"


@pytest.mark.parametrize("mixed", [False, True])
def test_pasted_custom_font_allows_new_default_label(views, tmp_path, mixed):
    source, target = views
    _open(source, _formatted("O", "8"))
    assert _paste(target, _copy(source))
    carbon = next(i for i, a in target.model.atoms.items() if a.element == "C")
    target.services.atom_label_service.add_or_update_atom_label(
        carbon, "C", show_carbon=True
    )
    if mixed:
        from tests.test_native_annotation_guard import _ellipse

        assert _ellipse(target) is not None
    path = tmp_path / "fonts.cdxml"
    target.services.canvas_document_session_service.save_to_file(str(path))
    root = ET.parse(path)
    fonts = {f.get("id"): f.get("name") for f in root.findall("./fonttable/font")}
    labels = {s.text: fonts[s.attrib["font"]] for s in root.findall(".//n/t/s")}
    assert labels["O"] == "Verdana"
    assert labels["C"] == "Arial"
