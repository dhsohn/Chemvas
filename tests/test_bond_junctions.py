"""How the ends of centered double bonds and wedges meet the bonds beside them."""

import math

import pytest
from PyQt6.QtCore import QPointF

from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
from chemvas.domain.document import Atom, Bond
from chemvas.features.rendering import meeting_cotangent
from chemvas.ui.molecule.atom_label_access import add_or_update_atom_label
from tests.test_bond_geometry_dependents import (  # noqa: F401 - fixture
    _paint,
    _same,
    _verify_reopen_export,
    canvas,
)
from tests.test_cdxml_export import _export_cdxml, _simple_state

pytestmark = pytest.mark.usefixtures("qt_application")


def _at(length, degrees):
    angle = math.radians(degrees)
    return length * math.cos(angle), length * math.sin(angle)


def _fan(length, first, *angles, elements=None):
    """``first`` runs along the x axis into atom 1; the others fan out of it.

    The angles are those the later bonds make with the first at atom 1.
    """
    atoms = {0: Atom("C", -length, 0.0), 1: Atom("C", 0.0, 0.0)}
    bonds = [first]
    for index, degrees in enumerate(angles, 2):
        x, y = _at(length, 180.0 - degrees)
        element = (elements or {}).get(index, "C")
        atoms[index] = Atom(element, x, y)
        bonds.append(Bond(1, index))
    return _simple_state(atoms=atoms, bonds=bonds)


def _items(context, bond_id):
    return context.state.bond_graphics_state.bond_items[bond_id]


def _ends_at_atom_1(context):
    return sorted((i.line().p2().x(), i.line().p2().y()) for i in _items(context, 0))


def _distance_to_line(point, degrees):
    x, y = _at(1.0, 180.0 - degrees)
    return abs(point[0] * y - point[1] * x)


@pytest.mark.parametrize("length", [20, 40, 90])
@pytest.mark.parametrize("angle", [60, 90, 120, 145])
def test_both_strokes_of_a_centered_double_end_on_the_bonds_beside_them(length, angle):
    state = _fan(length, Bond(0, 1, 2, "double_center"), angle, -angle)
    with offscreen_document_scene(state, command="render") as context:
        ends = _ends_at_atom_1(context)
        assert len(ends) == 2
        for x, y in ends:
            assert _distance_to_line((x, y), math.copysign(angle, y)) < 1e-6
            assert (x > 0) == (angle > 90) or abs(x) < 1e-6
        # The far end has nothing to meet, so it stays square at its atom.
        assert [i.line().p1().x() for i in _items(context, 0)] == pytest.approx(
            [-length, -length]
        )


def test_a_carbonyl_meets_its_neighbors_and_they_close_the_corner():
    state = _fan(40, Bond(0, 1, 2, "double"), 120, -120)
    state["model"]["atoms"][0]["element"] = "O"
    with offscreen_document_scene(state, command="render") as context:
        for x, y in _ends_at_atom_1(context):
            assert x > 0
            assert _distance_to_line((x, y), math.copysign(120, y)) < 1e-6
        # Both single bonds reach one shared point on the side facing the oxygen.
        half = context.renderer.bond_line_width() / 2
        tips = [
            min((p.x(), p.y()) for p in _items(context, bond_id)[0].stroke_polygon())
            for bond_id in (1, 2)
        ]
        for tip in tips:
            assert tip == pytest.approx((-half / math.sin(math.radians(60)), 0.0))


@pytest.mark.parametrize(
    "style", ["double_center", "bold_center", "dotted_double_center", "double_either"]
)
def test_every_centered_double_leaves_the_corner_to_the_singles(style):
    state = _fan(40, Bond(0, 1, 2, style), 120, -120)
    with offscreen_document_scene(state, command="render") as context:
        half = context.renderer.bond_line_width() / 2
        for bond_id in (1, 2):
            polygon = _items(context, bond_id)[0].stroke_polygon()
            assert min((p.x(), p.y()) for p in polygon) == pytest.approx(
                (-half / math.sin(math.radians(60)), 0.0)
            )


def test_the_nearest_bond_on_a_side_decides_not_a_nearly_straight_one():
    for style, order in (("double_center", 2), ("wedge", 1)):
        ends = []
        for angles in ((120,), (120, 179)):
            state = _fan(40, Bond(0, 1, order, style), *angles)
            with offscreen_document_scene(state, command="render") as context:
                if style == "wedge":
                    polygon = _items(context, 0)[0].polygon()
                    ends.append([(p.x(), p.y()) for p in polygon])
                else:
                    ends.append(_ends_at_atom_1(context))
        near = [max(points, key=lambda point: point[0]) for points in ends]
        assert near[1] == pytest.approx(near[0])
        assert near[0][0] > 0.8


@pytest.mark.parametrize("style", ["double", "double_outer"])
def test_a_double_with_a_stroke_on_the_atom_keeps_its_inset(style):
    state = _fan(40, Bond(0, 1, 2, style), 120, -120)
    with offscreen_document_scene(state, command="render") as context:
        on_axis, beside = sorted(_ends_at_atom_1(context), key=lambda p: abs(p[1]))
        assert on_axis == pytest.approx((0.0, 0.0))
        assert beside[0] == pytest.approx(-abs(beside[1]) / math.tan(math.radians(60)))


def test_a_stroke_with_no_bond_on_its_side_stays_square():
    state = _fan(40, Bond(0, 1, 2, "double_center"), 120)
    with offscreen_document_scene(state, command="render") as context:
        free, meeting = sorted(_ends_at_atom_1(context))
        assert free[0] == pytest.approx(0.0)
        assert meeting[0] > 0


@pytest.mark.parametrize("angle", [150, 160, 170, 179, 179.999])
def test_a_nearly_straight_neighbor_cannot_pull_a_stroke_along_it(angle):
    furthest = -meeting_cotangent(math.cos(math.radians(150)))
    assert furthest == pytest.approx(math.sqrt(3))
    reach = -meeting_cotangent(math.cos(math.radians(angle)))
    assert 0 <= reach <= furthest + 1e-9
    assert -meeting_cotangent(math.cos(math.radians(180))) == 0


@pytest.mark.parametrize("length", [20, 40, 90])
@pytest.mark.parametrize("angle", [-120, -90, 75, 120])
def test_the_wide_end_of_a_wedge_lies_along_the_bond_it_meets(length, angle):
    state = _fan(length, Bond(0, 1, 1, "wedge"), angle)
    with offscreen_document_scene(state, command="render") as context:
        tip, *corners = [(p.x(), p.y()) for p in _items(context, 0)[0].polygon()]
        assert tip == pytest.approx((-length, 0.0))
        assert len(corners) == 2
        width = abs(corners[0][1] - corners[1][1])
        assert width == pytest.approx(
            context.renderer.bold_bond_pen().widthF() * 0.95, abs=1e-6
        )
        for corner in corners:
            assert _distance_to_line(corner, angle) < 1e-6


def test_a_wedge_between_two_bonds_meets_both_and_a_free_one_is_square():
    for angles in ((120, -120), ()):
        state = _fan(40, Bond(0, 1, 1, "wedge"), *angles)
        with offscreen_document_scene(state, command="render") as context:
            corners = [(p.x(), p.y()) for p in _items(context, 0)[0].polygon()][1:]
            for x, y in corners:
                if angles:
                    assert _distance_to_line((x, y), math.copysign(120, y)) < 1e-6
                else:
                    assert x == pytest.approx(0.0)


@pytest.mark.parametrize("angle", [5, 20, 160, 175, 179.9, 180])
def test_no_neighbor_tears_a_corner_off_a_wedge(angle):
    state = _fan(20, Bond(0, 1, 1, "wedge"), angle)
    with offscreen_document_scene(state, command="render") as context:
        half = context.renderer.bold_bond_pen().widthF() / 2
        for point in list(_items(context, 0)[0].polygon())[1:]:
            assert abs(point.x()) <= half * math.sqrt(3)


def test_a_very_short_wedge_keeps_a_straight_cut_through_its_atom():
    state = _fan(20, Bond(0, 1, 1, "wedge"), 150)
    state["model"]["atoms"][0]["x"] = -2.0
    with offscreen_document_scene(state, command="render") as context:
        _tip, one, two = [(p.x(), p.y()) for p in _items(context, 0)[0].polygon()]
        assert one[0] == pytest.approx(-two[0])
        assert one[1] == pytest.approx(-two[1])
        assert abs(one[0]) <= 0.9 + 1e-9


def test_a_projected_centered_ring_double_meets_its_ring_bonds():
    points = [(0, 0, 0), (40, 0, 30), (40, 30, 60), (0, 30, 30)]
    state = _simple_state(
        atoms={i: Atom("C", float(x), float(y)) for i, (x, y, _z) in enumerate(points)},
        bonds=[
            Bond(0, 1, 2, "double_center"),
            Bond(1, 2),
            Bond(2, 3),
            Bond(3, 0),
        ],
    )
    with offscreen_document_scene(state, command="render") as context:
        rotation = context.state.rotation_state
        rotation.projection_center_3d = (0.0, 0.0, 0.0)
        rotation.projection_anchor_2d = (0.0, 0.0)
        for i, (x, y, z) in enumerate(points):
            point = (float(x), float(y), float(z))
            context.state.atom_coords_3d_state.atom_coords_3d[i] = point
            atom = context.model.atoms[i]
            atom.x, atom.y = context.geometry.project_point_3d(point)
        bond = context.model.bond_for_id(0)
        atoms = context.model.atoms
        first, second, _normal = context.bonds.ring_double_segments(
            atoms[0],
            atoms[1],
            context.geometry.ring_center_for_bond(bond),
            0,
            1,
            center_3d=context.geometry.ring_center_3d_for_bond(bond),
            style="double_center",
        )
        # Below the bond is the inside of the ring; that stroke meets both bonds.
        inner = max((first, second), key=lambda s: s[1] + s[3])
        for end, near, far in ((inner[:2], 0, 3), (inner[2:], 1, 2)):
            ox, oy = atoms[near].x, atoms[near].y
            vx, vy = atoms[far].x - ox, atoms[far].y - oy
            cross = (end[0] - ox) * vy - (end[1] - oy) * vx
            assert abs(cross) / math.hypot(vx, vy) < 1e-6


@pytest.mark.parametrize("angles", [(), (120,), (-120,), (120, -120), (70, -70)])
def test_a_cut_wedge_still_exports_as_a_wedge(angles):
    raw, _plan = _export_cdxml(_fan(40, Bond(0, 1, 1, "wedge"), *angles))
    assert (
        raw.count(b'Display="WedgeBegin"' if isinstance(raw, bytes) else "WedgeBegin")
        == 1
    )


def _carbonyl(canvas, element="O"):  # noqa: F811
    state = _fan(40, Bond(0, 1, 2, "double"), 120, -120)
    state["model"]["atoms"][0]["element"] = element
    canvas.services.canvas_document_session_service.apply_state(state)
    canvas.services.history_service.clear()
    return _paint(canvas.render_context)


@pytest.mark.parametrize(("before", "after"), [("C", "O"), ("O", "C")])
def test_relabelling_the_far_atom_refits_the_corner(canvas, tmp_path, before, after):  # noqa: F811
    initial = _carbonyl(canvas, before)
    add_or_update_atom_label(canvas, 0, after)
    changed = _verify_reopen_export(canvas, tmp_path)
    assert changed[1] != initial[1] and changed[2] != initial[2]
    history = canvas.services.history_service
    history.undo()
    _same(_paint(canvas.render_context), initial)
    history.redo()
    _same(_paint(canvas.render_context), changed)


def test_restyling_the_double_refits_the_corner(canvas, tmp_path):  # noqa: F811
    initial = _carbonyl(canvas)
    canvas.services.scene_transform_controller.apply_bond_style(0, "double_outer", 2)
    changed = _verify_reopen_export(canvas, tmp_path)
    assert changed[1] != initial[1] and changed[2] != initial[2]
    history = canvas.services.history_service
    history.undo()
    _same(_paint(canvas.render_context), initial)
    history.redo()
    _same(_paint(canvas.render_context), changed)


def test_closing_a_ring_refits_the_bonds_beside_a_double(canvas, tmp_path):  # noqa: F811
    """A C=N outside a ring is centered and in one it is not."""
    corner = [_at(40, 60 * i) for i in range(6)]
    atoms = {i: Atom("C", x, y) for i, (x, y) in enumerate(corner)}
    atoms[1].element = "N"
    atoms[6] = Atom("C", 80.0, 0.0)
    state = _simple_state(
        atoms=atoms,
        bonds=[
            Bond(0, 1, 2, "double"),
            Bond(1, 2),
            Bond(2, 3),
            Bond(4, 5),
            Bond(5, 0),
            Bond(0, 6),
        ],
    )
    canvas.services.canvas_document_session_service.apply_state(state)
    history = canvas.services.history_service
    history.clear()
    opened = _paint(canvas.render_context)
    canvas.services.structure_build_service.add_bond_between_points(
        QPointF(*corner[3]), QPointF(*corner[4]), "single", 1
    )
    closed = _verify_reopen_export(canvas, tmp_path)
    assert closed.keys() - opened.keys() and closed[5] != opened[5]
    history.undo()
    _same(_paint(canvas.render_context), opened)
    history.redo()
    _same(_paint(canvas.render_context), closed)
    canvas.services.scene_delete_controller.delete_bond(max(closed))
    _same(
        {k: v for k, v in _paint(canvas.render_context).items() if k != max(closed)},
        opened,
    )
