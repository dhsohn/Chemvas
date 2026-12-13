"""Atom typography must survive a change of document and a second copy."""

import xml.etree.ElementTree as ET

import pytest

from chemvas.domain.document import validate_clipboard_selection_payload
from chemvas.features.cdxml_label_presentation import native_atom_labels
from chemvas.features.cdxml_native_writer import update_native_document
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_query_transfer import _cut_refused
from tests.test_native_structure_clipboard import _open, _paste


def _source(run, alignment="Justification"):
    return (
        _carbon_bond("NH2", "7", "2")
        .replace(
            b"<CDXML>",
            b'<CDXML LabelFont="3" LabelFace="96"><fonttable>'
            b'<font id="3" name="Georgia"/><font id="7" name="Verdana"/></fonttable>',
        )
        .replace(
            b"<t><s>",
            f'<t p="117.25 103.5" {alignment}="Right" LabelJustification="Right"><s{run}>'.encode(),
        )
    )


@pytest.mark.parametrize(
    "run,alignment,family,face,direction",
    [
        ("", "Justification", "Georgia", 0, "Left"),
        (' font="7" face="96"', "Justification", "Verdana", 96, "Left"),
        (' face="96"', "LabelAlignment", "Georgia", 96, "Right"),
    ],
)
def test_label_across_documents(views, run, alignment, family, face, direction):
    source, target = views
    _open(source, _source(run, alignment))
    session = _open(
        target,
        b'<CDXML LabelFont="3" LabelSize="15"><fonttable>'
        b'<font id="3" name="Courier"/><font id="9" name="Verdana"/></fonttable>'
        b'<page id="1" BoundingBox="0 0 400 300"/></CDXML>',
    )
    payload = _copy(source)
    assert _paste(target, payload)
    target.services.selection.select_all()
    assert target.services.scene_transform_controller.translate_selected_items(15, -5)
    saved = update_native_document(session.snapshot_state())
    root = ET.fromstring(saved)
    assert root.find("./fonttable/font[@id='3']").get("name") == "Courier"
    assert len(root.findall(f"./fonttable/font[@name='{family}']")) == 1
    _open(target, saved)
    (label,) = native_atom_labels(session.snapshot_state()).values()
    assert label.offset == pytest.approx((-2.75, 3.5))
    assert label.runs == (("NH2", family, 10, face),)
    assert label.justification == "Right"
    assert label.alignment == direction
    assert _copy(target)["native_structure"] == payload["native_structure"]


def test_retyped_atom_discards_obsolete_bold_run(views):
    source, target = views
    _open(source, _source(' face="1"'))
    _cut_refused(source, "face")
    source.services.atom_label_service.add_or_update_atom_label(
        1, "O", allow_merge=False
    )
    payload = _copy(source)
    assert _paste(target, payload)
    assert {a.element for a in target.model.atoms.values()} == {"C", "O"}


@pytest.mark.parametrize(
    "key,value",
    [
        ("label_offset", [True, 1]),
        ("label_offset", [1]),
        ("label_offset", [0, float("inf")]),
        ("label_font", "a\x00b"),
        ("label_font", 3),
        ("label_font", "x" * 256),
    ],
)
def test_invalid_presentation_rejected(views, key, value):
    _open(views[0], _source(""))
    payload = _copy(views[0])
    payload["native_structure"]["atom_attributes"]["1"][key] = value
    assert not validate_clipboard_selection_payload(payload)
