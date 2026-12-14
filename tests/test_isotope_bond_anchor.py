import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QPainterPath, QPainterPathStroker, QTransform
from PyQt6.QtWidgets import QApplication

from chemvas.adapters.qt.renderer import Renderer
from chemvas.features.annotations import atom_label_presentation
from chemvas.ui.canvas.canvas_view import CanvasView
from chemvas.ui.canvas.graphics_items import AtomLabelItem


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


@pytest.fixture
def canvas(app):
    view = CanvasView(renderer=Renderer())
    try:
        yield view
    finally:
        view.close()
        view.deleteLater()


def _atom(canvas, text, x, y, *, explicit=True):
    atom_id = canvas.services.canvas_atom_mutation_service.add_atom(text, x, y)
    atom = canvas.model.atoms[atom_id]
    atom.element = text
    atom.explicit_label = explicit
    canvas.render_context.atom_labels.draw_atom(atom_id)
    return atom_id


def _bond(canvas, a, b, order=1, *, style=None):
    bond_id = canvas.services.canvas_bond_mutation_service.add_bond(a, b, order)
    if style is not None:
        bond = canvas.model.bond_for_id(bond_id)
        assert bond is not None
        bond.style = style
    canvas.bond_renderer.add_bond_graphics(bond_id)
    return bond_id


def _item(canvas, atom_id):
    item = canvas.runtime_state.atom_graphics_state.atom_items[atom_id]
    assert type(item) is AtomLabelItem
    return item


def _element_ink(item, element):
    assert item._layout is not None
    mass, symbol = item._layout.runs
    assert mass.role == "super"
    assert mass.text.isdecimal()
    assert symbol.role == "normal"
    assert symbol.text == element
    assert mass.baseline < symbol.baseline

    margin = item._doc_margin()
    path = QPainterPath()
    path.addText(
        QPointF(margin + symbol.x, margin + symbol.baseline),
        item.font(),
        element,
    )
    assert not path.isEmpty()
    return item.mapToScene(path)


def _assert_anchor(canvas, atom_id, element):
    atom = canvas.model.atoms[atom_id]
    item = _item(canvas, atom_id)
    assert item.anchor_at_end
    rect = item.anchor_scene_rect()
    assert rect is not None

    # Independent measurement of the normal run actually painted by Qt.
    ink = _element_ink(item, element).boundingRect()
    dx, dy = canvas.render_context.bonds.line_geometry.terminal_label_offset(atom_id)
    for center in (
        ink.center(),
        rect.center(),
        item.mapToScene(item.label_position_center()),
    ):
        assert center.x() == pytest.approx(atom.x + dx, abs=1e-6)
        assert center.y() == pytest.approx(atom.y + dy, abs=1e-6)

    return item


def test_glycine_isotope_element_centers(canvas):
    ids = [
        _atom(canvas, text, x, y)
        for text, x, y in (
            ("¹⁵N", 0, 30),
            ("¹³C", 44, 5),
            ("¹³C", 88, 30),
            ("¹⁸O", 88, 80),
            ("O", 132, 5),
        )
    ]
    _bond(canvas, ids[0], ids[1])
    _bond(canvas, ids[1], ids[2])
    _bond(canvas, ids[2], ids[3], 2, style="double_center")
    _bond(canvas, ids[2], ids[4])

    for atom_id, element in zip(ids[:4], ("N", "C", "C", "O"), strict=True):
        _assert_anchor(canvas, atom_id, element)

    first, second, _ = canvas.bond_renderer.plain_double_segments(
        88,
        30,
        88,
        80,
        style="double_center",
        a_id=ids[2],
        b_id=ids[3],
    )
    assert first[1] < first[3]
    assert second[1] < second[3]
    assert (first[0] + second[0]) / 2 == pytest.approx(88)
    assert (first[2] + second[2]) / 2 == pytest.approx(88)


def test_terminal_asymmetric_double_centers_isotope_between_strokes(canvas):
    a = _atom(canvas, "13C", 0, 0)
    b = _atom(canvas, "18O", 0, 50)
    _bond(canvas, a, b, 2, style="double")
    _assert_anchor(canvas, a, "C")
    _assert_anchor(canvas, b, "O")


@pytest.mark.parametrize(
    "text,element",
    [
        ("13C", "C"),
        ("[13C]", "C"),
        ("¹³C", "C"),
        ("18O", "O"),
        ("¹⁵N", "N"),
        ("37Cl", "Cl"),
        ("[37Cl]", "Cl"),
        ("³⁷Cl", "Cl"),
    ],
)
@pytest.mark.parametrize("explicit", [True, False])
@pytest.mark.parametrize("neighbor", [(55, 0), (-55, 0), (40, 35), (-40, -35)])
def test_isotope_direction_and_spelling(canvas, text, element, explicit, neighbor):
    a = _atom(canvas, text, 0, 0, explicit=explicit)
    b = _atom(canvas, "O", *neighbor)
    _bond(canvas, a, b)

    assert atom_label_presentation(canvas.model, a, text) == (
        text,
        element,
        True,
        None,
    )
    item = _assert_anchor(canvas, a, element)
    assert item.toPlainText() == text
    assert canvas.model.atoms[a].element == text


@pytest.mark.parametrize("rotation", [0, 6, 7, 10])
@pytest.mark.parametrize("style", ["wedge", "single"])
def test_internal_isotope_clears_incident_ink(canvas, rotation, style):
    # The first bond crosses the northwest layout threshold between 6 and 7°.
    transform = QTransform().rotate(rotation)
    start = transform.map(QPointF(-20.5125, -31.3924))
    end = transform.map(QPointF(37.443, -2.068))
    a = _atom(canvas, "C", start.x(), start.y(), explicit=False)
    b = _atom(canvas, "13C", 0, 0)
    c = _atom(canvas, "C", end.x(), end.y(), explicit=False)
    incoming = _bond(canvas, a, b, style=style)
    outgoing = _bond(canvas, b, c)

    item = _assert_anchor(canvas, b, "C")
    mass, _ = item.isotope_glyph_paths()
    ink = item.mapToScene(mass)
    width = canvas.render_context.renderer.bond_line_width()
    stroker = QPainterPathStroker()
    stroker.setWidth(width)
    padded = ink.united(stroker.createStroke(ink))
    graphics = canvas.runtime_state.bond_graphics_state.bond_items
    for bond_id in (incoming, outgoing):
        for stroke in graphics[bond_id]:
            assert not padded.intersects(stroke.mapToScene(stroke.shape()))

    # Trimming a bond back to the digits can hide a misplaced superscript.
    axis = QPainterPath()
    axis.lineTo(start)
    stroker.setWidth(2 * width)
    assert not ink.intersects(stroker.createStroke(axis))
    assert ink.boundingRect().center().manhattanLength() < start.manhattanLength() / 2
    canvas.render_context.atom_labels.relayout_atom_label(b)
    _assert_anchor(canvas, b, "C")
    assert item.mapToScene(item.isotope_glyph_paths()[0]) == ink


def test_scaled_adjacent_isotopes_keep_element_centers(canvas):
    a = _atom(canvas, "¹³C", 0, 0)
    b = _atom(canvas, "[18O]", 14, 0)
    _bond(canvas, a, b)

    for atom_id, element in ((a, "C"), (b, "O")):
        item = _assert_anchor(canvas, atom_id, element)
        scale = item.scale()
        assert 0 < scale < 1
        assert item.transformOriginPoint() == item.label_position_center()
        for _ in range(3):
            canvas.render_context.atom_labels.relayout_atom_label(atom_id)
            _assert_anchor(canvas, atom_id, element)
            assert item.scale() == pytest.approx(scale)


@pytest.mark.parametrize("text", ["D", "T"])
def test_hydrogen_shorthand_remains_plain(canvas, text):
    a = _atom(canvas, text, 0, 0)
    b = _atom(canvas, "O", 45, 0)
    _bond(canvas, a, b)
    item = _item(canvas, a)
    assert item.toPlainText() == text
    assert item._layout is None
    assert not item.anchor_at_end


@pytest.mark.parametrize("origin", [(-65, 0), (-55, -35)])
def test_incoming_bond_reaches_element_clearance(canvas, origin):
    from chemvas.ui.scene.scene_geometry import _glyph_line_clip_t

    a = _atom(canvas, "C", *origin, explicit=False)
    b = _atom(canvas, "¹³C", 0, 0)
    bond_id = _bond(canvas, a, b)
    item = _assert_anchor(canvas, b, "C")
    element = _element_ink(item, "C")
    line_item = canvas.runtime_state.bond_graphics_state.bond_items[bond_id][0]
    line = line_item.line()
    start = QPointF(*origin)
    end = QPointF(0, 0)
    width = canvas.render_context.renderer.bond_line_width()
    clipped = _glyph_line_clip_t(start, end, element, width)
    assert clipped is not None
    expected = start + (end - start) * clipped[0]
    assert line.length() > 0
    assert line.x2() == pytest.approx(expected.x(), abs=0.15)
    assert line.y2() == pytest.approx(expected.y(), abs=0.15)
