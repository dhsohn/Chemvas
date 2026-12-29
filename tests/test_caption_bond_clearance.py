"""Caption moves must miss painted bond ink, not only the centerline."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from chemvas.domain.document.bond_line_offsets import bond_line_offsets
from chemvas.features.export.cdxml_caption_clearance import require_clear_translation

Box = tuple[float, float, float, float]
BOLD_BOX: Box = (160, 170, 190, 176)


def _rejects(xml: str, box: Box, dy: float) -> bool:
    root = ET.fromstring(xml)
    try:
        require_clear_translation(root, {0: [box]}, {0: [0.0, dy]})
    except ValueError as exc:
        assert str(exc) == "CDXML caption reflow creates a new collision with bond"
        return True
    return False


def _bond(body: str, **root: str) -> str:
    attrs = " ".join(f'{key}="{value}"' for key, value in root.items())
    return f"<CDXML {attrs}><page>{body}</page></CDXML>"


def test_bold_in_export_rejects_dy_minus_25_that_line_width_misses():
    """y=127.73, BoldWidth=50.47, LineWidth=22.94, box (160,170,190,176)."""
    bold = _bond(
        '<n id="1" p="100 127.73"/><n id="2" p="250 127.73"/>'
        '<b id="3" B="1" E="2" Order="1" Display="Bold" BoldWidth="50.47"/>',
        LineWidth="22.94",
        BoldWidth="50.47",
    )
    thin = bold.replace(' Display="Bold" BoldWidth="50.47"', "")
    assert _rejects(bold, BOLD_BOX, -25)
    assert not _rejects(thin, BOLD_BOX, -25)
    # 170-17 = 153, just past the bold edge at 127.73+25.235.
    assert not _rejects(bold, BOLD_BOX, -17)
    # Already inside the strip; sliding along it is not a new contact.
    assert not _rejects(bold, (160, 145, 190, 151), -1)


def test_bold_flat_cap_does_not_block_past_the_endpoint():
    bond = _bond(
        '<n id="1" p="100 127.73"/><n id="2" p="159 127.73"/>'
        '<b id="3" B="1" E="2" Display="Bold" BoldWidth="50.47"/>',
        LineWidth="22.94",
        BoldWidth="50.47",
    )
    assert not _rejects(bond, (160, 200, 190, 206), -80)


def test_diagonal_bold_uses_the_stroke_not_its_bounding_box():
    bond = _bond(
        '<n id="1" p="0 0"/><n id="2" p="100 100"/>'
        '<b id="3" B="1" E="2" Display="Bold"/>',
        LineWidth="1",
        BoldWidth="2",
    )
    assert not _rejects(bond, (0, 200, 10, 210), -110)
    assert _rejects(bond, (40, 200, 60, 210), -160)


def test_double_left_offset_rejects_where_center_and_right_clear():
    def document(position: str) -> str:
        return _bond(
            '<n id="1" p="0 0"/><n id="2" p="100 0"/>'
            f'<b id="3" B="1" E="2" Order="2" DoublePosition="{position}" '
            'BondSpacing="20"/>',
            LineWidth="2",
        )

    # 20% of the 100-pt bond. Left line at y=20; center lines at ±10.
    box = (40, 30, 60, 36)
    assert _rejects(document("Left"), box, -12)
    assert not _rejects(document("Center"), box, -12)
    assert not _rejects(document("Right"), box, -12)


def test_triple_offset_uses_the_bond_length_not_document_bond_length():
    bond = _bond(
        '<n id="1" p="0 0"/><n id="2" p="100 0"/><b id="3" B="1" E="2" Order="3"/>',
        LineWidth="2",
        BondLength="50",
        BondSpacing="20",
    )
    # Outer lines at ±20. A BondLength reading would put them at ±10.
    assert _rejects(bond, (40, 30, 60, 36), -12)
    assert not _rejects(bond, (40, 40, 60, 46), -32)


@pytest.mark.parametrize("display", ["WedgeBegin", "WedgedHashBegin"])
def test_wedge_wide_end_rejects_and_narrow_end_clears(display: str):
    bond = _bond(
        f'<n id="1" p="0 0"/><n id="2" p="100 0"/>'
        f'<b id="3" B="1" E="2" Display="{display}"/>',
        LineWidth="10",
        BoldWidth="40",
    )
    assert _rejects(bond, (90, 40, 100, 46), -20)
    assert not _rejects(bond, (0, 40, 8, 46), -30)


def test_wedge_end_swaps_the_wide_end():
    bond = _bond(
        '<n id="1" p="0 0"/><n id="2" p="100 0"/>'
        '<b id="3" B="1" E="2" Display="WedgeEnd"/>',
        LineWidth="10",
        BoldWidth="40",
    )
    assert _rejects(bond, (0, 40, 8, 46), -30)
    assert not _rejects(bond, (90, 40, 100, 46), -20)


def test_wedge_pen_extends_past_bold_width_alone():
    bond = _bond(
        '<n id="1" p="0 0"/><n id="2" p="100 0"/>'
        '<b id="3" B="1" E="2" Display="WedgeBegin"/>',
        LineWidth="10",
        BoldWidth="40",
    )
    # At x=98 the bold-only half-width is 19.6; bold plus pen reaches 24.5.
    assert _rejects(bond, (96, 50, 100, 53), -29)


def test_absolute_spacing_and_bond_override():
    bond = _bond(
        '<n id="1" p="0 0"/><n id="2" p="100 0"/>'
        '<b id="3" B="1" E="2" Order="2" DoublePosition="Left"/>',
        LineWidth="2",
        BondSpacingAbs="20",
    )
    box = (40, 30, 60, 36)
    assert _rejects(bond, box, -12)
    assert not _rejects(bond.replace("<b ", '<b BondSpacing="5" '), box, -12)


@pytest.mark.parametrize(
    ("position", "expected"),
    [
        (None, (0.0, 20.0)),
        ("Left", (0.0, 20.0)),
        ("Right", (0.0, -20.0)),
        ("Center", (-10.0, 10.0)),
    ],
)
def test_shared_double_offsets(position: str | None, expected: tuple[float, ...]):
    assert bond_line_offsets(2, 20.0, position) == expected


def test_shared_single_and_triple_offsets_ignore_double_position():
    assert bond_line_offsets(1, 20.0, "Right") == (0.0,)
    assert bond_line_offsets(3, 20.0, "Right") == (-20.0, 0.0, 20.0)


def _horizontal(order: str, position: str | None = None) -> str:
    side = "" if position is None else f' DoublePosition="{position}"'
    return _bond(
        '<n id="1" p="0 0"/><n id="2" p="100 0"/>'
        f'<b id="3" B="1" E="2" Order="{order}"{side} BondSpacing="20"/>',
        LineWidth="2",
    )


# Each box starts just clear of one candidate line and is moved onto it.
_ONTO_LEFT: tuple[Box, float] = ((40, 30, 60, 36), -12)  # line at y=20
_ONTO_CENTERED: tuple[Box, float] = ((40, 14, 60, 18), -6)  # line at y=10
_ONTO_RIGHT: tuple[Box, float] = ((40, -36, 60, -30), 12)  # line at y=-20


@pytest.mark.parametrize("order", ["1.5", "2"])
@pytest.mark.parametrize(
    ("position", "left", "centered", "right"),
    [
        (None, True, False, False),
        ("Left", True, False, False),
        ("Center", False, True, False),
        ("Right", False, False, True),
    ],
)
def test_double_and_one_and_a_half_positions(
    order: str, position: str | None, left: bool, centered: bool, right: bool
):
    document = _horizontal(order, position)
    assert _rejects(document, *_ONTO_LEFT) is left
    assert _rejects(document, *_ONTO_CENTERED) is centered
    assert _rejects(document, *_ONTO_RIGHT) is right


@pytest.mark.parametrize("order", ["2.5", "3"])
def test_two_and_a_half_paints_the_outer_triple_lines(order: str):
    document = _horizontal(order)
    assert _rejects(document, *_ONTO_LEFT)
    assert _rejects(document, *_ONTO_RIGHT)


@pytest.mark.parametrize("order", ["1.5", "2"])
@pytest.mark.parametrize("position", [None, "Auto"])
def test_bold_double_defaults_to_center(order, position):
    document = _horizontal(order, position).replace("<b id=", '<b Display="Bold" id=')
    assert _rejects(document, *_ONTO_CENTERED)
    assert not _rejects(document, *_ONTO_LEFT)


@pytest.mark.parametrize(
    "order,display,box,dy",
    [
        ("2", "Wavy", (123, 84, 127, 86), 10),
        ("2", "Bold", (145, 112, 155, 114), -3),
        ("3", "Bold", (145, 122, 155, 124), -3),
    ],
)
def test_multiple_bond_collision_uses_each_painted_stroke(order, display, box, dy):
    document = _bond(
        '<n id="1" p="100 100"/><n id="2" p="200 100"/>'
        f'<b id="3" B="1" E="2" Order="{order}" Display="{display}"/>',
        BondSpacing="20",
        BoldWidth="10",
        LineWidth="0.6",
    )
    assert _rejects(document, box, dy)


def test_miter_at_visible_bold_junction_blocks_reflow():
    document = _bond(
        '<n id="1" p="100 100"/><n id="2" p="200 100"/><n id="3" p="100 200"/>'
        '<b id="4" B="1" E="2" Display="Bold"/><b id="5" B="3" E="1" Display="Bold"/>',
        BoldWidth="10",
    )
    assert _rejects(document, (96, 66, 98, 68), 30)
    assert not _rejects(document, (93, 66, 94, 68), 30)


@pytest.mark.parametrize("order,y", [("1", 100), ("2", 110)])
def test_dotted_radius_and_gaps(order, y):
    document = _bond(
        '<n id="1" p="100 100"/><n id="2" p="200 100"/>'
        f'<b id="3" B="1" E="2" Display="Dash" Order="{order}" DoublePosition="Center"/>',
        LineWidth="4",
        HashSpacing="10",
        BondSpacing="20",
    )
    assert _rejects(document, (144.9, y + 22.1, 145.1, y + 22.2), -20)
    assert not _rejects(document, (149.9, y + 20, 150.1, y + 20.1), -20)


@pytest.mark.parametrize("label", ['Element="7"/>', '><t Visible="no"/></n>'])
def test_labeled_junction_suppresses_bold_join_even_with_hidden_text(label):
    document = _bond(
        f'<n id="1" p="100 100" {label}<n id="2" p="200 100"/><n id="3" p="100 200"/>'
        '<b id="4" B="1" E="2" Display="Bold"/><b id="5" B="3" E="1" Display="Bold"/>',
        BoldWidth="10",
    )
    assert not _rejects(document, (96, 66, 98, 68), 30)
