"""Shared CDXML bond metrics: actual B–E length, absolute spacing, transfer."""

import xml.etree.ElementTree as ET
from dataclasses import FrozenInstanceError

import pytest

from chemvas.domain.document.clipboard_structure import validate_clipboard_structure
from chemvas.features.cdxml_bond_metrics import (
    BondDimensions,
    bond_line_separation,
    inherited_transfer_bond_metrics,
    resolve_bond_dimensions,
    resolved_native_bond_metrics,
)
from chemvas.features.export.cdxml_bond_geometry import BondStroke, iter_painted_bond
from chemvas.features.export.cdxml_consumer_scene import _Scene


def _parents(root: ET.Element) -> dict[ET.Element, ET.Element]:
    return {child: parent for parent in root.iter() for child in parent}


def _nodes(root: ET.Element) -> dict[str, ET.Element]:
    return {
        identity: element
        for element in root.iter("n")
        if (identity := element.get("id"))
    }


def _document(root_attrs: str, body: str) -> ET.Element:
    return ET.fromstring(
        f"<CDXML {root_attrs}>"
        f'<page id="1"><fragment id="2">{body}</fragment></page></CDXML>'
    )


def _bond(root: ET.Element, native_id: str = "5") -> ET.Element:
    bond = root.find(f".//b[@id='{native_id}']")
    assert bond is not None
    return bond


def test_canvas_and_export_share_actual_length_not_document_bond_length():
    """Cross-feature: one separation for canvas spacing and export strokes."""
    root = _document(
        'BondLength="14.4" BondSpacing="18"',
        '<n id="3" p="0 0"/><n id="4" p="40 0"/>'
        '<b id="5" B="3" E="4" Order="2" DoublePosition="Left" BondLength="99"/>',
    )
    bond = _bond(root)
    parents = _parents(root)
    separation = bond_line_separation(bond, parents, 40)
    assert separation == pytest.approx(7.2)
    metrics = resolved_native_bond_metrics(bond, parents, _nodes(root))
    assert metrics["bond_spacing_px"] == pytest.approx(separation)
    assert metrics["bond_line_width"] == pytest.approx(0.6)
    assert metrics["bold_bond_width"] == pytest.approx(2.0)
    assert metrics["hash_spacing_px"] == pytest.approx(2.5)
    strokes = [
        piece
        for piece in iter_painted_bond(_Scene(root), bond, (0.0, 0.0), (40.0, 0.0))
        if isinstance(piece, BondStroke)
    ]
    assert strokes[0].width == pytest.approx(metrics["bond_line_width"])
    assert sorted(stroke.start[1] for stroke in strokes) == pytest.approx(
        [0.0, separation]
    )


def test_absolute_spacing_and_local_percentage_use_the_same_rule():
    root = _document(
        'BondSpacing="18" BondSpacingAbs="9" BondLength="100"',
        '<n id="3" p="0 0"/><n id="4" p="40 0"/>'
        '<b id="5" B="3" E="4" Order="2" DoublePosition="Left"/>'
        '<b id="6" B="3" E="4" Order="2" BondSpacing="10" DoublePosition="Left"/>',
    )
    parents = _parents(root)
    absolute = _bond(root, "5")
    override = _bond(root, "6")
    assert bond_line_separation(absolute, parents, 40) == pytest.approx(9)
    assert bond_line_separation(override, parents, 40) == pytest.approx(4)
    absolute_strokes = [
        piece
        for piece in iter_painted_bond(_Scene(root), absolute, (0.0, 0.0), (40.0, 0.0))
        if isinstance(piece, BondStroke)
    ]
    assert sorted(stroke.start[1] for stroke in absolute_strokes) == pytest.approx(
        [0.0, 9.0]
    )
    assert inherited_transfer_bond_metrics(absolute, parents) == {
        "LineWidth": 0.6,
        "BondSpacingAbs": 9,
    }
    assert inherited_transfer_bond_metrics(override, parents) == {
        "LineWidth": 0.6,
        "BondSpacing": 10,
    }


def test_closer_percentage_does_not_hide_an_inherited_absolute_gap():
    root = ET.fromstring(
        '<CDXML BondSpacingAbs="9" BondLength="14.4"><page id="1">'
        '<group id="9" BondSpacing="50"><fragment id="2">'
        '<n id="3" p="0 0"/><n id="4" p="40 0"/>'
        '<b id="5" B="3" E="4" Order="2" BondLength="99"/>'
        "</fragment></group></page></CDXML>"
    )
    bond = _bond(root)
    parents = _parents(root)
    assert bond_line_separation(bond, parents, 40) == pytest.approx(9)
    assert inherited_transfer_bond_metrics(bond, parents)["BondSpacingAbs"] == 9


def test_inherited_percentage_and_bold_width_follow_the_nearest_ancestor():
    root = ET.fromstring(
        '<CDXML BondSpacing="18" BoldWidth="2"><page id="1" BondSpacing="12">'
        '<group id="9" BoldWidth="3.5"><fragment id="2">'
        '<n id="3" p="10 0"/><n id="4" p="50 20"/>'
        '<b id="5" B="3" E="4" Order="2" Display="Bold"/>'
        "</fragment></group></page></CDXML>"
    )
    bond = _bond(root)
    parents = _parents(root)
    length = (40**2 + 20**2) ** 0.5
    assert bond_line_separation(bond, parents, length) == pytest.approx(length * 0.12)
    assert inherited_transfer_bond_metrics(bond, parents) == {
        "LineWidth": 0.6,
        "BondSpacing": 12,
        "BoldWidth": 3.5,
    }


@pytest.mark.parametrize(
    "attrs,message",
    [
        ('BondSpacing="nan"', "BondSpacing"),
        ('BondSpacing="0"', "BondSpacing"),
        ('BondSpacing="-1"', "BondSpacing"),
        ('BondSpacing="1000.1"', "BondSpacing"),
        ('LineWidth="inf"', "LineWidth"),
        ('HashSpacing="0"', "HashSpacing"),
        ('BoldWidth="nope"', "BoldWidth"),
    ],
)
def test_invalid_metrics_fail_closed(attrs, message):
    root = _document(
        attrs,
        '<n id="3" p="0 0"/><n id="4" p="40 0"/><b id="5" B="3" E="4" Order="2"/>',
    )
    bond = _bond(root)
    with pytest.raises(ValueError, match=f"native bond {message}"):
        resolved_native_bond_metrics(bond, _parents(root), _nodes(root))


def test_missing_endpoints_fail_closed():
    root = _document("", '<b id="5" B="3" E="4" Order="2"/>')
    with pytest.raises(ValueError, match="native bond endpoints"):
        resolved_native_bond_metrics(_bond(root), _parents(root), _nodes(root))


def test_transfer_keeps_line_width_and_style_specific_metrics():
    root = _document(
        'BondSpacing="15" BoldWidth="4" BondSpacingAbs="8"',
        '<n id="3" p="0 0"/><n id="4" p="40 0"/>'
        '<b id="5" B="3" E="4" BondSpacing="12" BoldWidth="3"/>'
        '<b id="6" B="3" E="4" Order="3"/>'
        '<b id="7" B="3" E="4" Display="Bold"/>'
        '<b id="8" B="3" E="4" Display="WedgeBegin" Order="2" BondSpacing="12"/>'
        '<b id="9" B="3" E="4" Order="1.5"/>'
        '<b id="10" B="3" E="4" Display="Dash"/>',
    )
    parents = _parents(root)
    assert inherited_transfer_bond_metrics(_bond(root, "5"), parents) == {
        "LineWidth": 0.6
    }
    assert inherited_transfer_bond_metrics(_bond(root, "6"), parents) == {
        "LineWidth": 0.6,
        "BondSpacingAbs": 8,
    }
    assert inherited_transfer_bond_metrics(_bond(root, "7"), parents) == {
        "LineWidth": 0.6,
        "BoldWidth": 4,
    }
    assert inherited_transfer_bond_metrics(_bond(root, "8"), parents) == {
        "LineWidth": 0.6,
        "BoldWidth": 4,
    }
    assert inherited_transfer_bond_metrics(_bond(root, "9"), parents) == {
        "HashSpacing": 2.5,
        "LineWidth": 0.6,
        "BondSpacingAbs": 8,
    }
    assert inherited_transfer_bond_metrics(_bond(root, "10"), parents) == {
        "HashSpacing": 2.5,
        "LineWidth": 0.6,
    }


@pytest.mark.parametrize(
    "attrs,message",
    [
        ('BondSpacing="nan"', "BondSpacing"),
        ('LineWidth="inf"', "LineWidth"),
        ('HashSpacing="-1"', "HashSpacing"),
    ],
)
def test_explicit_invalid_metric_on_a_plain_single_is_refused(attrs, message):
    root = _document(
        "",
        f'<n id="3" p="0 0"/><n id="4" p="40 0"/><b id="5" B="3" E="4" {attrs}/>',
    )
    with pytest.raises(ValueError, match=f"native bond {message}"):
        inherited_transfer_bond_metrics(_bond(root), _parents(root))


def test_zero_length_percentage_stores_no_gap():
    root = _document(
        'BondSpacing="18"',
        '<n id="3" p="0 0"/><n id="4" p="0 0"/><b id="5" B="3" E="4" Order="2"/>',
    )
    bond = _bond(root)
    parents = _parents(root)
    metrics = resolved_native_bond_metrics(bond, parents, _nodes(root))
    assert metrics["bond_spacing_px"] == 0
    assert inherited_transfer_bond_metrics(bond, parents) == {
        "LineWidth": 0.6,
        "BondSpacing": 18,
    }


def test_zero_length_absolute_gap_keeps_its_unit():
    root = _document(
        'BondSpacingAbs="8"',
        '<n id="3" p="0 0"/><n id="4" p="0 0"/><b id="5" B="3" E="4" Order="2"/>',
    )
    bond = _bond(root)
    parents = _parents(root)
    metrics = resolved_native_bond_metrics(bond, parents, _nodes(root))
    assert metrics["bond_spacing_px"] == pytest.approx(8)
    assert inherited_transfer_bond_metrics(bond, parents) == {
        "LineWidth": 0.6,
        "BondSpacingAbs": 8,
    }


def test_plain_carbon_and_implicit_defaults_keep_units():
    """LineWidth on a bare C–C; style metrics even when the source omits them."""
    bare = _document(
        "",
        '<n id="3" p="0 0"/><n id="4" p="40 0"/>'
        '<b id="5" B="3" E="4"/>'
        '<b id="6" B="3" E="4" Order="2"/>'
        '<b id="7" B="3" E="4" Order="3"/>'
        '<b id="8" B="3" E="4" Display="Bold"/>'
        '<b id="9" B="3" E="4" Display="WedgeBegin"/>'
        '<b id="10" B="3" E="4" Display="WedgedHashEnd"/>',
    )
    parents = _parents(bare)
    assert inherited_transfer_bond_metrics(_bond(bare, "5"), parents) == {
        "LineWidth": 0.6
    }
    for native_id in ("6", "7"):
        assert inherited_transfer_bond_metrics(_bond(bare, native_id), parents) == {
            "LineWidth": 0.6,
            "BondSpacing": 18,
        }
    for native_id in ("8", "9"):
        assert inherited_transfer_bond_metrics(_bond(bare, native_id), parents) == {
            "LineWidth": 0.6,
            "BoldWidth": 2,
        }
    assert inherited_transfer_bond_metrics(_bond(bare, "10"), parents) == {
        "LineWidth": 0.6,
        "HashSpacing": 2.5,
        "BoldWidth": 2,
    }
    styled = _document(
        'LineWidth="1.2" HashSpacing="3.25" BoldWidth="5"',
        '<n id="3" p="0 0"/><n id="4" p="40 0"/>'
        '<b id="5" B="3" E="4" LineWidth="0.4"/>'
        '<b id="6" B="3" E="4" Display="WedgedHashBegin" Order="2"/>',
    )
    parents = _parents(styled)
    assert inherited_transfer_bond_metrics(_bond(styled, "5"), parents) == {
        "LineWidth": 0.4
    }
    assert inherited_transfer_bond_metrics(_bond(styled, "6"), parents) == {
        "LineWidth": 1.2,
        "HashSpacing": 3.25,
        "BoldWidth": 5,
    }


def test_bond_dimensions_resolve_actual_length_and_stay_frozen():
    root = _document(
        'BondLength="14.4" LineWidth="0.9" HashSpacing="3" BoldWidth="4" '
        'BondSpacingAbs="8"',
        '<n id="3" p="0 0"/><n id="4" p="30 40"/>'
        '<b id="5" B="3" E="4" Order="2" BondLength="99"/>',
    )
    dims = resolve_bond_dimensions(_bond(root), _parents(root))
    assert dims == BondDimensions(
        line_width=0.9,
        hash_spacing=3,
        bold_width=4,
        spacing=("BondSpacingAbs", 8),
    )
    assert dims.separation(50) == 8
    with pytest.raises(FrozenInstanceError):
        dims.line_width = 1


def _plain_native_structure(metrics: dict[str, float]) -> dict:
    return {
        "version": 3,
        "atoms": [{"id": 0, "element": "C"}, {"id": 1, "element": "C"}],
        "bonds": [{"a": 0, "b": 1, "order": 1, "style": "single"}],
        "native_structure": {
            "orders": {},
            "definitions": {},
            "bond_attributes": {"0:1": metrics},
        },
    }


def test_plain_line_width_is_valid_native_structure():
    validate_clipboard_structure(_plain_native_structure({"LineWidth": 0.6}))
    validate_clipboard_structure(
        _plain_native_structure(
            {"LineWidth": 0.6, "HashSpacing": 2.5, "BoldWidth": 2, "BondSpacing": 18}
        )
    )
    with pytest.raises(ValueError, match="Invalid native clipboard structure"):
        validate_clipboard_structure(_plain_native_structure({"LineWidth": 0}))
    with pytest.raises(ValueError, match="Invalid native clipboard structure"):
        validate_clipboard_structure(
            _plain_native_structure({"LineWidth": 0.6, "HashSpacing": 1000.1})
        )
    with pytest.raises(ValueError, match="Invalid native clipboard structure"):
        validate_clipboard_structure(
            _plain_native_structure(
                {"LineWidth": 0.6, "BondSpacing": 18, "BondSpacingAbs": 8}
            )
        )
