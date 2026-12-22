"""Incident strokes must reach the isotope element without crossing its mass."""

from itertools import pairwise
from math import cos, hypot, radians, sin

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QFontMetricsF, QPainterPath

from chemvas.bootstrap.document_cli_shared import offscreen_document_scene
from chemvas.domain.document import Atom, Bond
from chemvas.domain.document.bond_line_offsets import CANVAS_DOUBLE_SPACING_FACTOR
from chemvas.features.annotations import SUB_SCALE
from chemvas.ui.canvas.graphics_items import _scaled_font
from chemvas.ui.scene.scene_geometry import _glyph_line_clip_t
from tests.test_cdxml_export import _simple_state
from tests.test_isotope_bond_anchor import _element_ink

pytestmark = pytest.mark.usefixtures("qt_application")

DIRECTIONS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]


def _mass_ink(item):
    mass, element = item._layout.runs
    assert (mass.role, element.role) == ("super", "normal")
    margin = item.document().documentMargin()
    path = QPainterPath()
    path.addText(
        QPointF(margin + mass.x, margin + mass.baseline),
        _scaled_font(item.font(), SUB_SCALE),
        mass.text,
    )
    return item.mapToScene(path)


@pytest.mark.parametrize("length", [23, 48])
@pytest.mark.parametrize("order", [1, 2])
@pytest.mark.parametrize(("dx", "dy"), DIRECTIONS)
def test_incident_strokes_clear_mass(length, order, dx, dy):
    step = length / hypot(dx, dy)
    bond = Bond(0, 1) if order == 1 else Bond(0, 1, order=2, style="double_center")
    state = _simple_state(
        atoms={0: Atom("13C", 0, 0), 1: Atom("15N", dx * step, dy * step)},
        bonds=[bond],
    )
    with offscreen_document_scene(state, command="test-mass") as context:
        strokes = context.state.bond_graphics_state.bond_items[0]
        assert len(strokes) == order
        for stroke in strokes:
            assert stroke.isVisible() and stroke.line().length() > 0
        for atom_id, sign in [(0, 1), (1, -1)]:
            item = context.state.atom_graphics_state.atom_items[atom_id]
            assert item.anchor_at_end
            ink = _mass_ink(item)
            assert not ink.isEmpty()
            assert item.mapToScene(item.glyph_path()).intersects(ink)
            for stroke in strokes:
                assert not stroke.mapToScene(stroke.shape()).intersects(ink)

            # Trimming at the mass can also avoid overlap. Check placement
            # independently so a bond ending at the digits cannot pass.
            mass, element = item._layout.runs
            metrics = QFontMetricsF(item.font())
            em = metrics.ascent() + metrics.descent()
            rise = (element.baseline - mass.baseline) / em
            if dx * sign == -1 and dy * sign == -1:
                assert rise >= 0.88 - 1e-6
                small = QFontMetricsF(_scaled_font(item.font(), SUB_SCALE))
                assert mass.x + small.horizontalAdvance(mass.text) / 2 == pytest.approx(
                    element.x + metrics.horizontalAdvance(element.text) / 2
                )
            else:
                assert mass.x == 0 and element.x > 0
                if dx * sign == -1 and dy == 0:
                    assert rise >= 0.72 - 1e-6
                else:
                    assert rise == pytest.approx(0.34)


@pytest.mark.parametrize("length", [23, 48])
@pytest.mark.parametrize(("dx", "dy"), DIRECTIONS)
def test_centered_double_reaches_both_elements(length, dx, dy):
    norm = hypot(dx, dy)
    dx, dy = dx / norm, dy / norm
    start = QPointF()
    end = QPointF(length * dx, length * dy)
    state = _simple_state(
        atoms={0: Atom("13C", 0, 0), 1: Atom("18O", end.x(), end.y())},
        bonds=[Bond(0, 1, order=2, style="double_center")],
    )
    with offscreen_document_scene(state, command="test-mass") as context:
        items = context.state.atom_graphics_state.atom_items
        width = context.renderer.bond_line_width()
        half = context.renderer.bond_spacing() * CANVAS_DOUBLE_SPACING_FACTOR / 2
        offsets = ((-dy * half, dx * half), (dy * half, -dx * half))
        carbon = _glyph_line_clip_t(
            start, end, _element_ink(items[0], "C"), width, offsets
        )
        oxygen = _glyph_line_clip_t(
            start, end, _element_ink(items[1], "O"), width, offsets
        )
        assert carbon is not None and oxygen is not None
        expected = length * (oxygen[0] - carbon[1])
        assert expected > 0
        strokes = context.state.bond_graphics_state.bond_items[0]
        assert len(strokes) == 2
        for stroke in strokes:
            assert stroke.isVisible()
            assert stroke.line().length() == pytest.approx(expected, abs=0.15)


@pytest.mark.parametrize(
    ("label", "symbol"), [("37Cl", "Cl"), ("127I", "I"), ("238U", "U")]
)
@pytest.mark.parametrize("angle", range(0, 360, 5))
def test_single_bond_reaches_element_clearance(label, symbol, angle):
    theta = radians(angle)
    end = QPointF(48 * cos(theta), 48 * sin(theta))
    state = _simple_state(
        atoms={0: Atom(label, 0, 0), 1: Atom("C", end.x(), end.y())},
        bonds=[Bond(0, 1)],
    )
    with offscreen_document_scene(state, command="test-mass") as context:
        item = context.state.atom_graphics_state.atom_items[0]
        element = _element_ink(item, symbol)
        assert element.boundingRect().center().manhattanLength() < 1e-6
        width = context.renderer.bond_line_width()
        clipped = _glyph_line_clip_t(QPointF(), end, element, width)
        assert clipped is not None
        expected = end * clipped[1]
        line = context.state.bond_graphics_state.bond_items[0][0].line()
        assert line.x1() == pytest.approx(expected.x(), abs=0.15)
        assert line.y1() == pytest.approx(expected.y(), abs=0.15)


def test_rotating_bond_restores_inline_layout_without_refitting_to_stack():
    state = _simple_state(atoms={0: Atom("13C", 0, 0), 1: Atom("C", 15, 0)})
    with offscreen_document_scene(state, command="test-mass") as context:
        item = context.state.atom_graphics_state.atom_items[0]
        neighbor = context.model.atoms[1]
        original = item._layout
        scale = item.scale()
        assert 0 < scale < 1
        for x, y in [(-12, -9), (-15, 0), (0, -15)]:
            neighbor.x, neighbor.y = x, y
            context.atom_labels.relayout_atom_label(0)
            assert (item._layout == original) == (x == 0)
            assert not context.atom_labels.relayout_atom_label(0)
            assert item.scale() == pytest.approx(scale)


@pytest.mark.parametrize("style", ["hash", "wedge"])
@pytest.mark.parametrize("reverse", [False, True])
def test_stereo_mass_clears_full_trim_band(style, reverse):
    x, y = -19.292, -32.157
    a, b = (1, 0) if reverse else (0, 1)
    state = _simple_state(
        atoms={
            0: Atom("13C", 0, 0),
            1: Atom("C", x, y),
            2: Atom("N", 37.495, -0.629),
            3: Atom("C", -18.203, 32.786),
        },
        bonds=[Bond(a, b, style=style), Bond(0, 2), Bond(0, 3)],
    )
    with offscreen_document_scene(state, command="test-mass") as context:
        item = context.state.atom_graphics_state.atom_items[0]
        width = context.renderer.bond_line_width()
        half = context.renderer.bold_bond_pen().widthF() / 2
        length = hypot(x, y)
        ox, oy = -y * half / length, x * half / length
        offsets = ((-ox, -oy), (ox, oy))
        ink = _mass_ink(item)
        assert not ink.isEmpty()
        assert _glyph_line_clip_t(QPointF(), QPointF(x, y), ink, width, offsets) is None
        context.atom_labels.relayout_atom_label(0)
        assert _mass_ink(item) == ink


@pytest.mark.parametrize("style", ["hash", "wedge"])
@pytest.mark.parametrize("angle", range(0, 360, 5))
def test_terminal_deuterium_preserves_stereobond_through_rotation(style, angle):
    # At 55 and 60 degrees the superscript used to erase the entire Si–²H
    # stem. Nonempty scene items alone do not guarantee visible stereo ink.
    atoms = {0: Atom("Si", 0, 0)}
    for index, label in enumerate(("²H", "C", "F", "Cl")):
        theta = radians(angle + index * 90)
        atoms[index + 1] = Atom(label, 20 * cos(theta), 20 * sin(theta))
    state = _simple_state(
        atoms=atoms,
        bonds=[Bond(0, 1, style=style), Bond(0, 2), Bond(0, 3), Bond(0, 4)],
    )
    with offscreen_document_scene(state, command="test-mass") as context:
        labels = context.state.atom_graphics_state.atom_items
        strokes = context.state.bond_graphics_state.bond_items[0]
        assert all(stroke.isVisible() for stroke in strokes)
        if style == "hash":
            lengths = [stroke.line().length() for stroke in strokes]
            assert len(lengths) >= 3 and lengths[0] > 0
            assert all(a < b for a, b in pairwise(lengths))
        else:
            polygon = strokes[0].polygon()
            tip, left, right = polygon
            assert (left - right).manhattanLength() > 0
            assert (tip - (left + right) / 2).manhattanLength() > 0
        ink = [stroke.mapToScene(stroke.shape()) for stroke in strokes]
        assert not any(a.intersects(b) for a, b in pairwise(ink))
        for label in labels.values():
            glyphs = label.mapToScene(label.glyph_path())
            assert not any(stroke.intersects(glyphs) for stroke in ink)


def test_short_hash_strokes_recover_normal_width_after_extension():
    state = _simple_state(
        atoms={0: Atom("C", 0, 0), 1: Atom("C", 2, 0)},
        bonds=[Bond(0, 1, style="hash")],
    )
    with offscreen_document_scene(state, command="test-mass") as context:
        items = context.state.bond_graphics_state.bond_items[0]
        nominal = context.renderer.bond_line_width()
        preview = context.bonds.draw_hash_bond(0, 0, 2, 0, 0, 1)
        for strokes in (items, preview):
            assert all(0 < s.pen().widthF() < nominal for s in strokes)
        context.model.atoms[1].x = 20
        context.bonds.update_bond_geometry(0)
        assert all(s.pen().widthF() == pytest.approx(nominal) for s in items)


def test_terminal_default_double_reaches_oxygen_past_mass():
    x, y = -35.018, 13.415
    state = _simple_state(
        atoms={0: Atom("C", x, y), 1: Atom("18O", 0, 0)},
        bonds=[Bond(0, 1, order=2, style="double")],
    )
    with offscreen_document_scene(state, command="test-mass") as context:
        item = context.state.atom_graphics_state.atom_items[1]
        element = _element_ink(item, "O")
        center = element.boundingRect().center()
        start = center + QPointF(x, y)
        width = context.renderer.bond_line_width()
        half = context.renderer.bond_spacing() * CANVAS_DOUBLE_SPACING_FACTOR / 2
        length = hypot(x, y)
        ox, oy = -y * half / length, x * half / length
        offsets = ((-ox, -oy), (ox, oy))
        assert (
            _glyph_line_clip_t(start, center, _mass_ink(item), width, offsets) is None
        )
        clipped = _glyph_line_clip_t(start, center, element, width, offsets)
        assert clipped is not None
        expected = length * (1 - clipped[0])
        strokes = context.state.bond_graphics_state.bond_items[0]
        assert len(strokes) == 2
        for stroke in strokes:
            assert stroke.isVisible()
            delta = stroke.line().p2() - center
            along = (delta.x() * x + delta.y() * y) / length
            assert along == pytest.approx(expected, abs=0.15)
