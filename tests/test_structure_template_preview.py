from __future__ import annotations

import math
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, QRectF, QSize
from PyQt6.QtGui import QColor, QFont, QFontMetricsF
from PyQt6.QtWidgets import QApplication

from chemvas.domain.structure_templates import STRUCTURE_TEMPLATES, structure_template
from chemvas.ui.scene.structure_template_preview import (
    StructureTemplatePreview,
    _bond_segments,
    _labels,
    _neighbours,
    _smallest_ring,
    _trim_to_labels,
    render_structure_template_pixmap,
)

WHITE = QColor("#ffffff")
INK = QColor("#232322")


# Created at import: the font probe below runs while the module is collected.
APPLICATION = QApplication.instance() or QApplication([])


def _points(template, scale=50.0):
    return [QPointF(atom.x * scale, atom.y * scale) for atom in template.atoms]


def _midpoint(segment):
    return (segment[0].x() + segment[1].x()) / 2, (segment[0].y() + segment[1].y()) / 2


def _length(segment):
    return math.hypot(segment[1].x() - segment[0].x(), segment[1].y() - segment[0].y())


def _count_pixels(image, predicate):
    return sum(
        predicate(image.pixelColor(x, y))
        for y in range(image.height())
        for x in range(image.width())
    )


def _is_blue(color):
    return color.blue() > color.red() + 80 and color.blue() > color.green() + 50


def _is_red(color):
    return color.red() > color.green() + 120 and color.red() > color.blue() + 120


def _is_dark(color):
    return color.lightness() < 128


def _has_font_glyphs():
    return QFontMetricsF(QFont()).horizontalAdvance("N") > 0


needs_fonts = pytest.mark.skipif(
    not _has_font_glyphs(), reason="no usable font in this Qt platform"
)


@pytest.mark.parametrize("template", STRUCTURE_TEMPLATES, ids=lambda t: t.key)
def test_every_bond_is_drawn_with_its_order(template):
    points = _points(template)
    neighbours = _neighbours(template)
    for index, bond in enumerate(template.bonds):
        segments = _bond_segments(template, index, points, neighbours, 8.0)
        assert len(segments) == bond.order


def test_ring_double_bond_puts_second_line_inside_the_ring():
    template = structure_template("pyridine")
    points = _points(template)
    neighbours = _neighbours(template)
    index = next(i for i, bond in enumerate(template.bonds) if bond.order == 2)
    main, inner = _bond_segments(template, index, points, neighbours, 8.0)
    assert math.hypot(*_midpoint(inner)) < math.hypot(*_midpoint(main))
    assert _length(inner) < _length(main)


def test_terminal_double_bond_is_centred_on_the_bond():
    template = structure_template("ac2o")
    points = _points(template)
    neighbours = _neighbours(template)
    index = next(
        i
        for i, bond in enumerate(template.bonds)
        if bond.order == 2 and 1 in (len(neighbours[bond.a]), len(neighbours[bond.b]))
    )
    bond = template.bonds[index]
    first, second = _bond_segments(template, index, points, neighbours, 8.0)
    middle = _midpoint((points[bond.a], points[bond.b]))
    assert _length(first) == pytest.approx(_length(second))
    centre = (
        (_midpoint(first)[0] + _midpoint(second)[0]) / 2,
        (_midpoint(first)[1] + _midpoint(second)[1]) / 2,
    )
    assert centre == pytest.approx(middle)
    assert math.dist(_midpoint(first), _midpoint(second)) == pytest.approx(8.0)


def test_smallest_ring_finds_five_and_six_membered_rings_only():
    for key, size in (("pyrrole", 5), ("pyridine", 6)):
        template = structure_template(key)
        neighbours = _neighbours(template)
        rings = {
            len(ring)
            for index in range(len(template.bonds))
            if (ring := _smallest_ring(template, index, neighbours)) is not None
        }
        assert rings == {size}
    # Only the bond joining the two rings is outside a ring.
    template = structure_template("bipyridine")
    neighbours = _neighbours(template)
    links = [
        index
        for index in range(len(template.bonds))
        if _smallest_ring(template, index, neighbours) is None
    ]
    assert len(links) == 1


def test_bonds_stop_at_atom_labels():
    start = QPointF(0.0, 0.0)
    end = QPointF(100.0, 0.0)
    box = QRectF(90.0, -5.0, 20.0, 10.0)
    assert _trim_to_labels((start, end), None, None) == (start, end)
    trimmed = _trim_to_labels((start, end), None, box)
    assert trimmed is not None
    assert trimmed[1].x() == pytest.approx(90.0)
    both = _trim_to_labels((start, end), QRectF(-10.0, -5.0, 20.0, 10.0), box)
    assert both is not None
    assert both[0].x() == pytest.approx(10.0)
    assert both[1].x() == pytest.approx(90.0)
    assert _trim_to_labels((start, end), QRectF(-10, -5, 200, 10), box) is None


@needs_fonts
def test_labels_mark_heteroatoms_and_explicit_hydrogens_only():
    font = QFont()
    font.setPixelSize(20)

    def texts(key):
        template = structure_template(key)
        labels = _labels(template, _points(template), font, WHITE, INK)
        return sorted(label.text for label in labels.values())

    assert texts("pyridine") == ["N"]
    assert texts("pyrrole") == ["H", "N"]
    assert texts("tscl") == ["Cl", "O", "O", "S"]
    assert texts("tbscl") == ["Cl", "Si"]


@needs_fonts
def test_thumbnail_colours_heteroatoms():
    size = QSize(160, 160)
    pyridine = render_structure_template_pixmap(
        structure_template("pyridine"), size
    ).toImage()
    furan = render_structure_template_pixmap(
        structure_template("furan"), size
    ).toImage()
    assert _count_pixels(pyridine, _is_blue) > 10
    assert _count_pixels(pyridine, _is_red) == 0
    assert _count_pixels(furan, _is_red) > 10
    assert _count_pixels(furan, _is_blue) == 0


@pytest.mark.parametrize("template", STRUCTURE_TEMPLATES, ids=lambda t: t.key)
def test_thumbnail_fits_inside_its_padding(template):
    size = QSize(120, 100)
    image = render_structure_template_pixmap(template, size).toImage()
    inked = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y) != WHITE
    ]
    assert inked
    xs = [x for x, _ in inked]
    ys = [y for _, y in inked]
    # Padding keeps strokes and labels off the edge.
    assert min(xs) >= 1
    assert max(xs) <= size.width() - 2
    assert min(ys) >= 1
    assert max(ys) <= size.height() - 2


def test_thumbnail_is_sharp_at_high_device_pixel_ratio():
    template = structure_template("pyridine")
    size = QSize(120, 120)
    plain = render_structure_template_pixmap(template, size)
    retina = render_structure_template_pixmap(template, size, device_pixel_ratio=2.0)
    assert (plain.width(), plain.height()) == (120, 120)
    assert (retina.width(), retina.height()) == (240, 240)
    assert retina.devicePixelRatio() == 2.0
    assert retina.deviceIndependentSize().toSize() == size
    # Same drawing, so the dark pixels cover about four times the area.
    ratio = _count_pixels(retina.toImage(), _is_dark) / _count_pixels(
        plain.toImage(), _is_dark
    )
    assert 3.0 < ratio < 5.0


def test_widget_paints_template_and_placeholder():
    widget = StructureTemplatePreview()
    widget.resize(240, 220)
    assert widget.template() is None
    empty = widget.grab().toImage()
    widget.set_template(structure_template("thiophene"))
    assert widget.template() == structure_template("thiophene")
    assert "Thiophene" in widget.accessibleDescription()
    filled = widget.grab().toImage()
    assert filled != empty
    widget.set_template(None)
    assert widget.grab().toImage() == empty


def test_list_icons_keep_all_bond_strokes_after_label_clipping(monkeypatch):
    from chemvas.ui.scene import structure_template_preview as preview

    strokes = []

    def track(segment, start, end):
        line = _trim_to_labels(segment, start, end)
        strokes.append(line)
        return line

    monkeypatch.setattr(preview, "_trim_to_labels", track)
    for template in STRUCTURE_TEMPLATES:
        strokes.clear()
        render_structure_template_pixmap(template, QSize(54, 40))
        assert len(strokes) == sum(bond.order for bond in template.bonds)
        assert all(line is not None for line in strokes), template.key
