"""Copy keeps free text editable and leaves absent anchors absent."""

import xml.etree.ElementTree as ET

import pytest

from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import OMe, _open, _paste


def _unresolved(label, number):
    raw = _carbon_bond(label, number, "0").replace(b' NumHydrogens="0"', b"")
    if label == "O":
        raw = raw.replace(b"<t>", b'<t p="120 100">')
    return raw.replace(
        b'<n id="3" p="100 100"/>',
        b'<n id="3" p="100 100"><t p="100 100"><s>Ar</s></t></n>',
    )


@pytest.mark.parametrize(
    "label,number", [("O", "8"), ("Cl", "17"), ("OH", "8"), ("NH2", "7")]
)
def test_presentation_only_does_not_promote_unknown_alias(views, label, number):
    source, target = views
    _open(source, _unresolved(label, number))
    payload = _copy(source)
    assert "native_structure" not in payload
    assert _paste(target, payload)
    assert {a.element for a in target.model.atoms.values()} == {"Ar", label}
    assert len(target.model.bonds) == 1


def test_unknown_alias_does_not_strip_chemistry(views):
    source, _ = views
    _open(
        source,
        _unresolved("O", "8").replace(b'Element="8"', b'Element="8" NumHydrogens="0"'),
    )
    with pytest.raises(ValueError, match="Cut will not delete"):
        _copy(source)


@pytest.mark.parametrize(
    "raw",
    [
        _carbon_bond("Cl", "17", "0"),
        _carbon_bond("OH", "8", "1"),
        _carbon_bond("NH2", "7", "2"),
        OMe,
    ],
)
def test_copy_does_not_invent_native_anchors(views, tmp_path, raw):
    source, target = views
    root = ET.fromstring(raw)
    for text in root.findall(".//n/t"):
        text.attrib.pop("p", None)
    _open(source, ET.tostring(root))
    payload = _copy(source)
    assert _paste(target, payload)
    assert not target.runtime_state.atom_graphics_state.native_labels
    path = tmp_path / "labels.cdxml"
    target.services.canvas_document_session_service.save_to_file(str(path))
    nodes = ET.parse(path).findall(".//n/t")
    assert nodes and all("p" not in t.attrib for t in nodes)
    assert not any(
        "label_offset" in attrs
        for attrs in _copy(target)["native_structure"]
        .get("atom_attributes", {})
        .values()
    )
