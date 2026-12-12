"""Bond order/style pairs that native CDXML can store, and the ones it cannot."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from chemvas.bootstrap import document_patch as cli
from chemvas.domain.document import CANVAS_FILE_VERSION, Bond, build_document_payload
from chemvas.domain.document.cdxml_stereo_descriptors import bond_edit_keeps_stereo
from chemvas.features.cdxml_document import embed_document, parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from chemvas.features.document_composition import compose_document_state
from chemvas.features.rendering import incompatible_bond_style_reason
from chemvas.ui.tools.bond_tool_logic import apply_active_bond_style
from tests.test_document_patch_external_cdxml import _CO_NATIVE, _sha_patch


def _composition(order: int, style: str) -> dict[str, object]:
    return {
        "format": "chemvas-document-composition",
        "version": 1,
        "atoms": [
            {"id": 0, "element": "C", "x": 0, "y": 0},
            {"id": 1, "element": "C", "x": 30, "y": 0},
        ],
        "bonds": [{"a": 0, "b": 1, "order": order, "style": style}],
    }


def _native_bond(attributes: str) -> bytes:
    return (
        '<CDXML BondLength="20"><page id="1" BoundingBox="0 0 80 40">'
        '<fragment id="2"><n id="3" p="10 10"/><n id="4" p="40 10"/>'
        f'<b id="5" B="3" E="4" {attributes}/></fragment></page></CDXML>'
    ).encode()


def _stripped(raw: bytes) -> bytes:
    return ET.tostring(ET.fromstring(raw))


@pytest.mark.parametrize(
    ("order", "style"),
    [
        (2, "single"),
        (3, "single"),
        (1, "bold_in"),
        (1, "bold_center"),
        (1, "bold_out"),
        (2, "bold_in"),
        (2, "bold_center"),
        (2, "bold_out"),
        (3, "bold_in"),
        (2, "dotted_double"),
        (2, "dotted_double_outer"),
        (1, "hash_plain"),
        (1, "wavy"),
        (1, "dotted"),
    ],
)
def test_intentional_styles_stay_composable(order: int, style: str) -> None:
    assert incompatible_bond_style_reason(style, order) is None
    bond = compose_document_state(_composition(order, style))["model"]["bonds"][0]
    assert (bond["order"], bond["style"]) == (order, style)
    state = parse_cdxml_document(_native_bond("")).state
    state["model"]["bonds"][0].update(order=order, style=style)
    reopened = parse_cdxml_document(_stripped(update_native_document(state))).state
    assert reopened["model"]["bonds"][0]["order"] == order


@pytest.mark.parametrize(
    ("order", "style"),
    [(2, "hash_plain"), (3, "dotted"), (2, "wavy"), (1, "double"), (2, "triple")],
)
def test_composition_rejects_pairs_native_cannot_keep(order: int, style: str) -> None:
    with pytest.raises(ValueError, match="incompatible"):
        compose_document_state(_composition(order, style))


def test_legacy_document_read_still_accepts_stored_pairs() -> None:
    state = compose_document_state(_composition(2, "single"))
    assert build_document_payload(state, CANVAS_FILE_VERSION)
    state["model"]["bonds"][0]["style"] = "hash_plain"
    assert build_document_payload(state, CANVAS_FILE_VERSION)["state"]["model"][
        "bonds"
    ][0] == {"a": 0, "b": 1, "order": 2, "style": "hash_plain", "color": "#000000"}


@pytest.mark.parametrize(
    ("order", "style", "dry_run"),
    [
        (2, "hash_plain", True),
        (2, "hash_plain", False),
        (3, "dotted", True),
        (3, "dotted", False),
        (2, "wavy", True),
        (2, "wavy", False),
    ],
)
def test_update_bond_on_native_document_rejects_dry_run_and_write(
    tmp_path, capsys: pytest.CaptureFixture[str], order: int, style: str, dry_run: bool
) -> None:
    source = tmp_path / "native.cdxml"
    source.write_bytes(_CO_NATIVE)
    patch = tmp_path / "patch.json"
    patch.write_text(
        _sha_patch(
            _CO_NATIVE,
            [
                {
                    "op": "update_bond",
                    "a": 0,
                    "b": 1,
                    "changes": {"order": order, "style": style},
                }
            ],
        )
    )
    output = tmp_path / "rejected.cdxml"
    args = ["apply-patch", str(source), str(patch)]
    args += ["--dry-run"] if dry_run else ["--output", str(output)]
    with pytest.raises(SystemExit) as error:
        cli.run(args)
    assert error.value.code == 2
    assert "incompatible" in capsys.readouterr().err
    assert source.read_bytes() == _CO_NATIVE
    assert not output.exists()


@pytest.mark.parametrize(
    ("style", "display", "position"),
    [
        ("bold_out", "Bold", "Right"),
        ("bold_center", "Bold", "Center"),
        ("bold_in", "Bold", "Left"),
        ("dotted_double_outer", "Dash", "Right"),
        ("dotted_double", "Dash", "Left"),
    ],
)
def test_stripped_snapshot_keeps_double_position(
    style: str, display: str, position: str
) -> None:
    state = parse_cdxml_document(_native_bond("")).state
    state["model"]["bonds"][0].update(order=2, style=style)
    wrapped = embed_document(update_native_document(state), state)
    assert b"ChemvasDocument:" in wrapped
    native = _stripped(wrapped)
    assert b"ChemvasDocument:" not in native
    bond = ET.fromstring(native).find(".//b")
    assert bond is not None
    assert (bond.get("Display"), bond.get("Order"), bond.get("DoublePosition")) == (
        display,
        "2",
        position,
    )
    reopened = parse_cdxml_document(native).state["model"]["bonds"][0]
    assert (reopened["style"], reopened["order"]) == (style, 2)


@pytest.mark.parametrize(
    ("attributes", "style"),
    [
        ('Order="2" Display="Bold"', "bold_center"),
        ('Order="2" Display="Dash"', "dotted_double"),
        ('Order="2" Display="Bold" DoublePosition="Auto"', "bold_center"),
        ('Order="2" Display="Dash" DoublePosition="Auto"', "dotted_double"),
        ('Order="2" DoublePosition="Auto"', "double"),
    ],
)
def test_missing_double_position_keeps_legacy_default(
    attributes: str, style: str
) -> None:
    bond = parse_cdxml_document(_native_bond(attributes)).state["model"]["bonds"][0]
    assert bond["style"] == style
    assert bond["order"] == 2


@pytest.mark.parametrize(
    ("display", "before", "after", "position"),
    [
        ("Bold", "bold_center", "bold_out", "Right"),
        ("Dash", "dotted_double", "dotted_double_outer", "Right"),
        ("Solid", "dotted_double", "dotted_double_outer", "Right"),
    ],
)
def test_presentation_side_keeps_fractional_order_and_stereo(
    display: str, before: str, after: str, position: str
) -> None:
    state = parse_cdxml_document(
        _native_bond(f'Order="1.5" Display="{display}" BS="E" CIP="E"')
    ).state
    bond = state["model"]["bonds"][0]
    assert bond["style"] == before
    assert bond_edit_keeps_stereo(bond, {**bond, "style": after})
    bond["style"] = after
    saved = ET.fromstring(update_native_document(state)).find(".//b")
    assert saved is not None
    assert saved.get("Order") == "1.5"
    assert saved.get("Display") == display
    assert saved.get("DoublePosition") == position
    assert saved.get("BS") == "E" and saved.get("CIP") == "E"
    native = _stripped(update_native_document(state))
    reopened = parse_cdxml_document(native).state["model"]["bonds"][0]
    assert (reopened["style"], reopened["order"]) == (after, 2)


def test_writer_refuses_pairs_that_fail_or_change_meaning_on_reimport() -> None:
    state = parse_cdxml_document(_native_bond("")).state
    for order, style in ((2, "hash_plain"), (3, "dotted"), (2, "wavy")):
        state["model"]["bonds"][0].update(order=order, style=style)
        with pytest.raises(ValueError, match="incompatible"):
            update_native_document(state)


def test_bond_tool_refuses_incompatible_order_and_keeps_bold_order() -> None:
    applied: list[tuple[str, int]] = []
    notices: list[str] = []

    def apply_style(style: str, order: int) -> None:
        applied.append((style, order))

    assert apply_active_bond_style(
        Bond(0, 1, 1, "single"),
        "triple",
        2,
        apply_style=apply_style,
        cycle_style=lambda: applied.append(("cycle", 0)),
        notify_error=notices.append,
    )
    assert applied == []
    assert "incompatible" in notices[0]
    notices.clear()
    assert apply_active_bond_style(
        Bond(0, 1, 3, "triple"),
        "bold_in",
        1,
        apply_style=apply_style,
        cycle_style=lambda: None,
        notify_error=notices.append,
    )
    assert applied == [("bold_in", 3)]
    assert notices == []
