"""Default heteroatom double bonds share a centerline with their labels."""

import pytest

from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
from chemvas.domain.document import Atom, Bond
from chemvas.domain.document.bond_line_offsets import CANVAS_DOUBLE_SPACING_FACTOR
from tests.test_cdxml_export import _simple_state

pytestmark = pytest.mark.usefixtures("qt_application")


def _stroke_offsets(ctx):
    # All fixtures put bond 0 along the x axis. Check both trimmed ends.
    offsets = []
    for item in ctx.state.bond_graphics_state.bond_items[0]:
        line = item.line()
        start = item.mapToScene(line.p1())
        end = item.mapToScene(line.p2())
        assert abs(end.x() - start.x()) > 1
        assert start.y() == pytest.approx(end.y())
        offsets.append(start.y())
    assert len(offsets) == 2
    return sorted(offsets)


def _spacing(ctx):
    return ctx.renderer.bond_spacing() * CANVAS_DOUBLE_SPACING_FACTOR


@pytest.mark.parametrize(
    "left,right,style",
    [
        ("C", "O", "double"),
        ("C", "N", "single"),
        ("N", "O", "double"),
        ("S", "O", "double"),
        ("Se", "C", "double"),
    ],
)
def test_default_double_centers_strokes_and_terminal_labels(left, right, style):
    state = _simple_state(
        atoms={0: Atom(left, 0, 0), 1: Atom(right, 60, 0)},
        bonds=[Bond(0, 1, order=2, style=style)],
    )
    with offscreen_document_scene(state, command="render") as ctx:
        half = _spacing(ctx) / 2
        assert _stroke_offsets(ctx) == pytest.approx([-half, half])
        assert ctx.model.bond_for_id(0).style == style
        for i, element in enumerate((left, right)):
            atom = ctx.model.atoms[i]
            assert (atom.x, atom.y) == (60 * i, 0)
            if element == "C":
                continue
            label = ctx.state.atom_graphics_state.atom_items[i]
            center = label.mapToScene(label.label_position_center())
            offset = ctx.renderer.style.atom_label_offset_px
            assert (center.x(), center.y()) == pytest.approx((atom.x + offset, -offset))
            assert ctx.bonds.line_geometry.terminal_label_offset_for(
                i, display_positions={1: (36, 48)}
            ) == (0, 0)


@pytest.mark.parametrize("exocyclic", [True, False])
def test_ring_membership_is_decided_per_bond(exocyclic):
    atoms = {
        0: Atom("C", 0, 0),
        1: Atom("O" if exocyclic else "N", 60, 0),
        2: Atom("C", -30, 45),
        3: Atom("C", -30, -45) if exocyclic else Atom("C", 60, 45),
    }
    bonds = [
        Bond(0, 1, order=2, style="double"),
        Bond(0, 2),
        Bond(2, 3),
        Bond(3, 0 if exocyclic else 1),
    ]
    state = _simple_state(atoms=atoms, bonds=bonds)
    with offscreen_document_scene(state, command="render") as ctx:
        spacing = _spacing(ctx)
        expected = [-spacing / 2, spacing / 2] if exocyclic else [0, spacing]
        assert _stroke_offsets(ctx) == pytest.approx(expected)


@pytest.mark.parametrize(
    "element,style",
    [
        ("C", "double"),
        ("H", "double"),
        ("OMe", "double"),
        ("O", "double_outer"),
        ("O", "double_left"),
    ],
)
def test_non_elements_carbon_hydrogen_and_explicit_sides_keep_axis(element, style):
    state = _simple_state(
        atoms={0: Atom("C", 0, 0), 1: Atom(element, 60, 0)},
        bonds=[Bond(0, 1, order=2, style=style)],
    )
    with offscreen_document_scene(state, command="render") as ctx:
        offsets = _stroke_offsets(ctx)
        assert sorted(map(abs, offsets)) == pytest.approx([0, _spacing(ctx)])
        if element == "O":
            label = ctx.state.atom_graphics_state.atom_items[1]
            center = label.mapToScene(label.label_position_center())
            assert (
                center.y() + ctx.renderer.style.atom_label_offset_px
                == pytest.approx(sum(offsets) / 2)
            )


@pytest.mark.parametrize("style", ["bold_in", "dotted_double", "double"])
def test_special_families_and_native_directed_side_keep_axis(style, monkeypatch):
    state = _simple_state(
        atoms={0: Atom("C", 0, 0), 1: Atom("O", 60, 0)},
        bonds=[Bond(0, 1, order=2, style=style)],
    )
    with offscreen_document_scene(state, command="render") as ctx:
        geometry = ctx.bonds.line_geometry
        if style == "double":
            graphics = ctx.state.bond_graphics_state
            monkeypatch.setattr(type(graphics), "metrics_for", lambda *args: object())
            graphics.automatic_sides.pop((0, 1), None)
        first, second, _ = geometry.plain_double_segments(
            0, 0, 60, 0, style="double", a_id=0, b_id=1
        )
        assert sorted([abs(first[1]), abs(second[1])]) == pytest.approx(
            [0, _spacing(ctx)]
        )


def test_centered_default_survives_cdxml_export():
    from tests.test_cdxml_export import _export_cdxml, _parse_cdxml

    state = _simple_state(
        atoms={0: Atom("C", 0, 0), 1: Atom("O", 60, 0)},
        bonds=[Bond(0, 1, order=2, style="double")],
    )
    data, _ = _export_cdxml(state)
    assert _parse_cdxml(data).find(".//b").get("DoublePosition") == "Center"
