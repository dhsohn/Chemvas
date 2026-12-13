"""Only explicit native elemental identity resolves ambiguous Ar labels."""

import xml.etree.ElementTree as ET

import pytest

from chemvas.domain.document import validate_clipboard_selection_payload
from chemvas.features.cdxml_native_writer import native_element_identity
from chemvas.ui.export.export_cdxml import (
    CdxmlLabelBinding,
    CdxmlUnsupportedObjectError,
    preflight_cdxml,
    serialize_cdxml,
)
from tests.test_cdxml_export import _resolved_export
from tests.test_native_atom_identity_transfer import _blocked_cut
from tests.test_native_clipboard_attributes import _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_paste_preflight import _cut_and_paste
from tests.test_native_structure_clipboard import _open, _paste

ARGON = (
    b'<CDXML><page id="1" BoundingBox="0 0 400 300"><fragment id="2">'
    b'<n id="3" p="100 100" Element="18"><t p="95 105"><s>Ar</s></t></n>'
    b"</fragment></page></CDXML>"
)


def _assert_argon(raw):
    (node,) = ET.fromstring(raw).iter("n")
    assert node.get("Element") == "18"
    assert node.findtext("t/s") == "Ar"


def test_positioned_argon_cut_paste_export_save_and_recopy(views, tmp_path):
    source, target = views
    _open(source, ARGON)
    _cut_and_paste(source, target)
    assert not source.model.atoms
    context = target.render_context
    items, plan = _resolved_export(context)
    preflight_cdxml(context, items, plan)
    _assert_argon(serialize_cdxml(context, items, plan))
    with pytest.raises(CdxmlUnsupportedObjectError, match="conflicts"):
        preflight_cdxml(
            context,
            items,
            plan,
            label_bindings={
                next(iter(target.model.atoms)): CdxmlLabelBinding.generic_aryl()
            },
        )
    path = tmp_path / "argon.cdxml"
    target.services.canvas_document_session_service.save_to_file(str(path))
    _assert_argon(path.read_bytes())
    _open(target, path.read_bytes())
    assert _paste(source, _copy(target))
    assert _copy(source)["native_structure"]["atomic_numbers"] == {
        str(next(iter(source.model.atoms))): 18
    }


@pytest.mark.parametrize(
    "identity", [b'Element="7"', b'Element="18" NodeType="Unspecified"']
)
def test_conflicting_argon_refused_before_cut(views, identity):
    source, _ = views
    session = _open(source, ARGON.replace(b'Element="18"', identity))
    _blocked_cut(source, session, "element label")


@pytest.mark.parametrize(
    "numbers", [{}, {"1": 18}, {"0": 17}, {"0": 18.0}, {"0": True}]
)
def test_invalid_atomic_numbers(views, numbers):
    source, _ = views
    _open(source, ARGON)
    payload = _copy(source)
    payload["native_structure"]["atomic_numbers"] = numbers
    assert not validate_clipboard_selection_payload(payload)


def test_no_inference_or_alias_promotion(views):
    source, _ = views
    assert native_element_identity("Ar") is None
    _open(source, ARGON.replace(b'Element="18"', b""))
    assert "native_structure" not in _copy(source)
    _open(source, ARGON)
    payload = _copy(source)
    payload["atoms"][0]["element"] = "Ac"
    payload["native_structure"]["atomic_numbers"] = {"0": 89}
    assert not validate_clipboard_selection_payload(payload)
