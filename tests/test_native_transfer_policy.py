"""Native attributes the clipboard cannot carry refuse before Cut; defaults still copy."""

from __future__ import annotations

import pytest

from chemvas.features.cdxml_native_transfer_policy import ring_bond_counts
from tests.test_native_clipboard_attributes import _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_query_transfer import QUERY, _cut_refused
from tests.test_native_structure_clipboard import _open

_ATOM = b'<n id="10" p="100 100" Element="6"'
_BOND = b'<b id="12" B="10" E="11"/>'
_PAGE = b'<page id="1" BoundingBox="0 0 400 300">'
_ROOT = b'<CDXML BondLength="20">'

# One tag-level edit per case, so each attribute is the only difference.
RING = (
    b'<CDXML BondLength="20"><page id="1" BoundingBox="0 0 400 300"><fragment id="2">'
    b'<n id="10" p="100 100" Element="6" RingBondCount="As Drawn"/>'
    b'<n id="11" p="120 100"/><n id="12" p="120 120"/><n id="13" p="100 120"/>'
    b'<n id="14" p="80 100"/>'
    b'<b id="20" B="10" E="11"/><b id="21" B="11" E="12"/>'
    b'<b id="22" B="12" E="13"/><b id="23" B="13" E="10"/>'
    b'<b id="24" B="10" E="14"/></fragment></page></CDXML>'
)


def _with_atom(attr: str) -> bytes:
    return QUERY.replace(_ATOM, _ATOM + b" " + attr.encode(), 1)


@pytest.mark.parametrize(
    "attr",
    [
        'RxnStereo="Inversion"',
        'IsotopicAbundance="Enriched"',
        'HDot="yes"',
        'HDash="yes"',
        'RxnParticipation="Reactant"',
        'ShowAtomNumber="yes"',
        'AtomNumber="3"',
        'VendorQuery="future"',
        'Visible="no"',
        'LabelDisplay="Right"',
        'LabelJustification="Right"',
        'Translation="Any"',
        'LinkCountMin="1"',
        'AltGroupID="7"',
    ],
)
def test_unsupported_atom_attributes_refuse_before_cut(views, attr):
    source, _ = views
    _open(source, _with_atom(attr))
    _cut_refused(source, attr.split("=")[0])


@pytest.mark.parametrize(
    "old,new,needle",
    [
        (_PAGE, b'<page id="1" BoundingBox="0 0 400 300" Visible="no">', "Visible"),
        (_ROOT, b'<CDXML BondLength="20" Visible="no">', "Visible"),
        (
            b'<fragment id="2">',
            b'<fragment id="2" LabelJustification="Right">',
            "LabelJustification",
        ),
    ],
)
def test_inherited_presentation_refuses_before_cut(views, old, new, needle):
    source, _ = views
    _open(source, QUERY.replace(old, new, 1))
    _cut_refused(source, needle)


def test_atom_override_can_restore_a_visible_default(views):
    source, _ = views
    raw = QUERY.replace(b'<fragment id="2">', b'<fragment id="2" Visible="no">', 1)
    raw = raw.replace(_ATOM, _ATOM + b' Visible="yes"', 1)
    raw = raw.replace(b'<n id="11" ', b'<n id="11" Visible="yes" ', 1)
    raw = raw.replace(_BOND, _BOND[:-2] + b' Visible="yes"/>')
    _open(source, raw)
    assert _copy(source)["native_structure"]["atom_attributes"]


@pytest.mark.parametrize(
    "attr",
    [
        'Visible="no"',
        'ShowBondQuery="no"',
        'ShowBondStereo="yes"',
        'RxnParticipation="MakeOrBreak"',
        'VendorBondQuery="future"',
    ],
)
def test_unsupported_bond_attributes_refuse_before_cut(views, attr):
    source, _ = views
    _open(source, QUERY.replace(_BOND, _BOND[:-2] + b" " + attr.encode() + b"/>"))
    _cut_refused(source, attr.split("=")[0])


def test_default_presentation_still_copies(views):
    source, _ = views
    attrs = (
        'RxnStereo="None" IsotopicAbundance="Unspecified" RxnParticipation="Unspecified" '
        'HDot="no" HDash="no" ShowAtomNumber="no" Visible="yes" LabelDisplay="Auto" '
        'LabelJustification="Auto"'
    )
    raw = _with_atom(attrs).replace(
        _BOND, _BOND[:-2] + b' Visible="yes" ShowBondQuery="yes"/>'
    )
    _open(source, raw)
    payload = _copy(source)
    assert payload["native_structure"]["atom_attributes"]["0"]["RingBondCount"] == (
        "As Drawn"
    )


def test_complete_ring_with_as_drawn_atom_copies(views):
    source, _ = views
    _open(source, RING)
    attrs = _copy(source)["native_structure"]["atom_attributes"]
    assert attrs["0"]["RingBondCount"] == "As Drawn"


def test_cut_ring_refuses_even_when_the_query_atom_is_interior(views):
    source, _ = views
    _open(source, RING)
    # Atom 0 keeps both of its ring bonds' endpoints only if 1 and 3 stay; dropping
    # atom 2 breaks the ring while atom 0 has no unselected neighbor in the ring.
    source.services.selection.restore_ids({0, 1, 3, 4}, set())
    _cut_refused(source, "RingBondCount")


def test_ring_bond_counts_ignore_bridges():
    counts = ring_bond_counts([(0, 1), (1, 2), (2, 0), (2, 3)])
    assert [counts[i] for i in range(4)] == [2, 2, 2, 0]
    assert not ring_bond_counts([(0, 1), (1, 2)])


def test_native_trailing_anchor_survives_paste_and_recopy(views):
    import xml.etree.ElementTree as ET

    from chemvas.features.cdxml_native_writer import update_native_document
    from tests.test_native_clipboard_attributes import _carbon_bond
    from tests.test_native_structure_clipboard import _paste

    source, target = views
    raw = _carbon_bond("O", "8", "1").replace(
        b"<t>", b'<t LabelAlignment="Right" LabelJustification="Right">'
    )
    _open(source, raw)
    assert _paste(target, _copy(source))
    state = target.services.canvas_document_session_service.snapshot_state()
    text = ET.fromstring(update_native_document(state)).find(".//n/t")
    assert text.get("LabelJustification") == text.get("LabelAlignment") == "Right"
    assert any(
        record.get("trailing_label")
        for record in _copy(target)["native_structure"]["atom_attributes"].values()
    )
