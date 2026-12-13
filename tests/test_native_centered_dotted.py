"""Native DoublePosition Center on a dotted double, outside the UI cycle."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from chemvas.core.molfile import MolfileError, write_molfile
from chemvas.domain.document import (
    CLIPBOARD_SELECTION_VERSION,
    VALID_BOND_STYLES,
    MoleculeModel,
    validate_clipboard_selection_payload,
)
from chemvas.domain.document.bond_line_offsets import bond_line_offsets
from chemvas.domain.document.cdxml_stereo_descriptors import bond_edit_keeps_stereo
from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from chemvas.features.rendering import (
    DOTTED_DOUBLE_STYLE_CENTER,
    base_plain_double_style_for_dotted_variant,
    cycle_plain_bond_style,
    dotted_double_variant_for_style,
    incompatible_bond_style_reason,
    is_dotted_double_bond_style,
    is_positionable_double_bond_style,
    native_double_position,
    style_for_double_position,
    style_for_existing_bond_overlay,
    style_for_recorded_double_position,
)
from chemvas.features.rendering.bond_style import DOTTED_DOUBLE_STYLE_SEQUENCE

_STYLE = DOTTED_DOUBLE_STYLE_CENTER


def _native(attributes: str) -> bytes:
    return (
        '<CDXML BondLength="20"><page id="1" BoundingBox="0 0 80 40">'
        '<fragment id="2"><n id="3" p="10 10"/><n id="4" p="40 10"/>'
        f'<b id="5" B="3" E="4" {attributes}/></fragment></page></CDXML>'
    ).encode()


def _opened(attributes: str) -> dict:
    bond = parse_cdxml_document(_native(attributes)).state["model"]["bonds"][0]
    assert bond["order"] == 2
    return bond


def _written(state: dict) -> ET.Element:
    bond = ET.fromstring(update_native_document(state)).find(".//b")
    assert bond is not None
    return bond


def _selection(
    order: int, native_order: tuple[str, bool] | None = None
) -> dict[str, object]:
    atom = {"element": "C", "y": 0.0, "color": "#000000", "explicit_label": False}
    payload: dict[str, object] = {
        "format": "chemvas-selection",
        "version": CLIPBOARD_SELECTION_VERSION,
        "atoms": [{"id": 0, "x": 0.0, **atom}, {"id": 1, "x": 20.0, **atom}],
        "bonds": [
            {"a": 0, "b": 1, "order": order, "style": _STYLE, "color": "#000000"}
        ],
        "rings": [],
        "marks": [],
        "scene_items": [],
    }
    if native_order is not None:
        payload["native_structure"] = {
            "orders": {"0:1": [native_order[0], native_order[1]]},
            "definitions": {},
        }
    return payload


def test_center_is_ordered_with_dotted_doubles_and_stays_out_of_the_ui_cycle() -> None:
    assert DOTTED_DOUBLE_STYLE_SEQUENCE == (
        "dotted_double",
        _STYLE,
        "dotted_double_outer",
    )
    assert _STYLE in VALID_BOND_STYLES
    assert incompatible_bond_style_reason(_STYLE, 2) is None
    assert incompatible_bond_style_reason(_STYLE, 1) is not None
    assert is_dotted_double_bond_style(_STYLE, 2)
    assert not is_dotted_double_bond_style(_STYLE, 1)
    assert not is_positionable_double_bond_style(_STYLE, 2)
    assert style_for_double_position(_STYLE, 2, "double_center") is None
    assert dotted_double_variant_for_style("double_center", 2) is None
    assert style_for_existing_bond_overlay("double_center", 2, "dotted", 1) == (
        "double_center",
        2,
    )
    assert cycle_plain_bond_style("double_center", 2) == ("double_outer", 2)


def test_recorded_center_maps_to_centered_dotted_renderer_offsets() -> None:
    assert style_for_recorded_double_position("dotted", "Center") == _STYLE
    assert style_for_recorded_double_position("dotted", "Left") == "dotted_double"
    assert (
        style_for_recorded_double_position("dotted", "Right") == "dotted_double_outer"
    )
    assert style_for_recorded_double_position("dotted", "Auto") is None
    assert style_for_recorded_double_position("dotted", None) is None
    assert base_plain_double_style_for_dotted_variant(_STYLE, 2) == "double_center"
    assert native_double_position(_STYLE, 2) == "Center"
    assert bond_line_offsets(2, 10.0, "Center") == (-5.0, 5.0)
    assert native_double_position("dotted_double", 2) == "Left"
    assert native_double_position("dotted_double_outer", 2) == "Right"


@pytest.mark.parametrize(
    ("attributes", "style"),
    [
        ('Order="1.5" Display="Solid" DoublePosition="Center"', _STYLE),
        ('Order="1.5" Display="Dash" DoublePosition="Center"', _STYLE),
        ('Order="2" Display="Dash" DoublePosition="Center"', _STYLE),
        ('Order="1.5" Display="Solid"', "dotted_double"),
        ('Order="1.5" Display="Dash" DoublePosition="Auto"', "dotted_double"),
        ('Order="2" Display="Solid" DoublePosition="Center"', "double_center"),
        ('Order="1.5" Display="Bold" DoublePosition="Center"', "bold_center"),
    ],
)
def test_explicit_center_is_read_only_for_dotted_native_orders(
    attributes: str, style: str
) -> None:
    assert _opened(attributes)["style"] == style


def test_writer_stores_center_and_keeps_fractional_order_and_stereo() -> None:
    state = parse_cdxml_document(_native("")).state
    state["model"]["bonds"][0].update(order=2, style=_STYLE)
    created = _written(state)
    assert (
        created.get("Display"),
        created.get("Order"),
        created.get("DoublePosition"),
    ) == ("Dash", "2", "Center")
    reopened = parse_cdxml_document(update_native_document(state)).state
    bond = reopened["model"]["bonds"][0]
    assert (bond["style"], bond["order"]) == (_STYLE, 2)

    for display in ("Solid", "Dash"):
        attributes = " ".join(
            (
                'Order="1.5"',
                f'Display="{display}"',
                'DoublePosition="Left"',
                'BS="E"',
                'CIP="E"',
            )
        )
        state = parse_cdxml_document(_native(attributes)).state
        bond = state["model"]["bonds"][0]
        assert bond["style"] == "dotted_double"
        edited = {**bond, "style": _STYLE}
        assert bond_edit_keeps_stereo(bond, edited)
        assert not bond_edit_keeps_stereo(bond, {**bond, "style": "double_center"})
        bond["style"] = _STYLE
        saved = _written(state)
        assert saved.get("Order") == "1.5"
        assert saved.get("Display") == display
        assert saved.get("DoublePosition") == "Center"
        assert saved.get("BS") == "E" and saved.get("CIP") == "E"


def test_molfile_rejects_centered_dotted_contact() -> None:
    model = MoleculeModel()
    left = model.add_atom("C", 0.0, 0.0)
    right = model.add_atom("C", 30.0, 0.0)
    model.add_bond(left, right, 2)
    bond = model.bonds[0]
    assert bond is not None
    bond.style = _STYLE
    with pytest.raises(MolfileError, match="contact"):
        write_molfile(model)


def test_clipboard_accepts_centered_dotted_order_and_fractional_displays() -> None:
    assert validate_clipboard_selection_payload(_selection(2))
    assert not validate_clipboard_selection_payload(_selection(1))
    assert validate_clipboard_selection_payload(_selection(2, ("1.5", True)))
    assert validate_clipboard_selection_payload(_selection(2, ("1.5", False)))
    rejected = _selection(2, ("1.5", True))
    rejected["bonds"][0]["style"] = "double"
    assert not validate_clipboard_selection_payload(rejected)
