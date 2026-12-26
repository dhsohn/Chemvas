"""Native abbreviation attachment stays on its chemical glyph at every angle."""

from __future__ import annotations

import json
import math
import os
from copy import deepcopy
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QByteArray, QEvent, QPointF, Qt
from PyQt6.QtGui import (
    QFontMetricsF,
    QImage,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QRawFont,
    QTransform,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QApplication

from chemvas.adapters.qt.renderer import Renderer
from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.ui.canvas.canvas_format_access import file_format_version_for
from chemvas.ui.canvas.canvas_geometry_logic import glyph_clearance_radius
from chemvas.ui.canvas.canvas_view import CanvasView
from chemvas.ui.canvas.graphics_items import glyph_clearance_path
from chemvas.ui.export.export_render_service import export_scene
from tests.document_file_helpers import read_exact_document, write_document

# One angle for each group of directions that runs the same drawing code,
# with both sides of the vertical, where the abbreviation flips, and two
# angles from the lower half, which that code mirrors.
ANGLES = [0, 45, 45 + 1e-6, 90 - 1e-4, 90, 90 + 1e-4, 135 + 1e-6, 270, 315 + 1e-6]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def canvas(app):
    view = CanvasView(renderer=Renderer())
    yield view
    view.close()
    view.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _draw(canvas, label, angle, style="single", *, isolated=False):
    radians = math.radians(angle)
    x, y = 80 * math.cos(radians), 80 * math.sin(radians)
    canvas.model = MoleculeModel(
        atoms={0: Atom("C", x, y), 1: Atom(label, 0, 0)},
        bonds=[] if isolated else [Bond(0, 1, 1, style=style)],
        atom_annotations={0: {"formal_charge": 1}},
    )
    expected_model = deepcopy(canvas.model)
    session = canvas.services.canvas_document_session_service
    session.apply_state(json.loads(json.dumps(session.snapshot_state())))
    assert canvas.model == expected_model
    return session


def _oxygen_ink_rect(item):
    """Locate O from displayed text and actual font outlines, not anchor metadata."""
    text = item.toPlainText()
    assert text in {"OMe", "MeO"}
    metrics = QFontMetricsF(item.font())
    prefix = text[: text.index("O")]
    margin = item.document().documentMargin()
    path = QPainterPath()
    path.addText(
        QPointF(margin + metrics.horizontalAdvance(prefix), margin + metrics.ascent()),
        item.font(),
        "O",
    )
    return item.mapToScene(path).boundingRect()


def _assert_oxygen_attachment(canvas, raw_label, angle):
    item = canvas.runtime_state.atom_graphics_state.atom_items[1]
    dx = math.cos(math.radians(angle))
    expected_text = raw_label if abs(dx) < 1e-9 else "MeO" if dx > 0 else "OMe"
    assert item.toPlainText() == expected_text
    atom = canvas.model.atoms[1]
    offset = canvas.renderer.style.atom_label_offset_px
    oxygen = _oxygen_ink_rect(item)
    # Font side bearings can offset an optical ink center by a fraction of a
    # pixel from the advance-cell center, but not by the width of the Me group.
    assert oxygen.center().x() == pytest.approx(atom.x + offset, abs=0.6)
    anchor = item.anchor_scene_rect()
    assert anchor is not None
    assert anchor.center().x() == pytest.approx(atom.x + offset, abs=1e-9)
    raw = QRawFont.fromFont(item.font())
    glyph = raw.pathForGlyph(raw.glyphIndexesForString("O")[0]).boundingRect()
    painted_baseline = oxygen.top() - glyph.top()
    assert painted_baseline == pytest.approx(
        atom.y - offset + (raw.pixelSize() - raw.descent()) / 2, abs=1e-9
    )
    assert oxygen.intersects(anchor)
    assert canvas.model.atoms[1].element == raw_label


@pytest.mark.parametrize("label", ["OMe", "MeO"])
@pytest.mark.parametrize("angle", ANGLES)
@pytest.mark.parametrize("style", ["single", "wedge", "hash"])
def test_oxygen_glyph_anchors_at_bonded_atom_without_model_changes(
    canvas, label, angle, style
):
    session = _draw(canvas, label, angle, style)
    before = deepcopy(session.snapshot_state())

    labels = canvas.services.atom_label_service
    labels.relayout_atom_labels({0, 1})
    _assert_oxygen_attachment(canvas, label, angle)
    canvas.bond_renderer.redraw_bond(0)
    _assert_oxygen_attachment(canvas, label, angle)

    after = session.snapshot_state()
    assert after["model"] == before["model"]
    assert after["marks"] == before["marks"]
    assert after["model"]["bonds"][0]["style"] == style


@pytest.mark.parametrize("offset", [0.0, 2.0, 5.0])
def test_configured_label_offset_is_applied_to_oxygen_not_abbreviation_center(
    canvas, offset
):
    canvas.renderer.style = replace(canvas.renderer.style, atom_label_offset_px=offset)
    _draw(canvas, "OMe", 90)
    _assert_oxygen_attachment(canvas, "OMe", 90)


@pytest.mark.parametrize("label,angle", [("NCS", 90), ("NH4+", 0), ("NH4+", 90)])
def test_unknown_vertical_and_unreversible_labels_keep_centered_fallback(
    canvas, label, angle
):
    _draw(canvas, label, angle)
    item = canvas.runtime_state.atom_graphics_state.atom_items[1]
    assert item.toPlainText() == label
    assert item.anchor_scene_rect() is None


@pytest.mark.parametrize("label", ["OMe", "MeO", "PhO", "NH4+"])
def test_isolated_labels_keep_typed_order_and_centered_fallback(canvas, label):
    _draw(canvas, label, 90, isolated=True)
    item = canvas.runtime_state.atom_graphics_state.atom_items[1]
    assert item.toPlainText() == label
    assert item.anchor_scene_rect() is None


def test_movement_rotation_and_native_reopen_refresh_attachment_only(canvas, tmp_path):
    session = _draw(canvas, "OMe", 90, "hash")
    original_model = deepcopy(canvas.model)
    mover = canvas.services.move_controller
    mover.move_atoms({0, 1}, 150, 120)
    _assert_oxygen_attachment(canvas, "OMe", 90)

    # Move only the neighbor around the fixed abbreviation: a native bond
    # geometry refresh must flip display order, never the stored chemical label.
    for angle in (30, 90, 150, 270):
        neighbor = canvas.model.atoms[0]
        anchor = canvas.model.atoms[1]
        target_x = anchor.x + 80 * math.cos(math.radians(angle))
        target_y = anchor.y + 80 * math.sin(math.radians(angle))
        mover.move_atoms({0}, target_x - neighbor.x, target_y - neighbor.y)
        _assert_oxygen_attachment(canvas, "OMe", angle)
        state = deepcopy(session.snapshot_state())
        path = tmp_path / f"rotated-{angle}.cdxml"
        write_document(path, state, file_format_version_for(canvas))
        read = read_exact_document(path)
        assert read.source_bytes == path.read_bytes()
        session.apply_state(read.document.state)
        _assert_oxygen_attachment(canvas, "OMe", angle)
        assert session.snapshot_state()["model"] == state["model"]
        assert session.snapshot_state()["marks"] == state["marks"]

    assert canvas.model.bonds == original_model.bonds
    assert canvas.model.atom_annotations == original_model.atom_annotations
    assert canvas.model.atoms[1].element == "OMe"


def _assert_bond_meets_counted_carbon(canvas, displayed):
    """The bond aims at the C of "H5C6" and stops in front of its label."""
    item = canvas.runtime_state.atom_graphics_state.atom_items[1]
    assert item.toPlainText() == displayed
    letters = next(run for run in reversed(item._layout.runs) if run.role == "normal")
    assert letters.text.endswith("C")
    metrics = QFontMetricsF(item.font())
    middle = (
        item.document().documentMargin()
        + letters.x
        + metrics.horizontalAdvance(letters.text)
        - metrics.horizontalAdvance("C") / 2
    )
    atom, neighbor = canvas.model.atoms[1], canvas.model.atoms[0]
    offset = canvas.renderer.style.atom_label_offset_px
    assert item.mapToScene(QPointF(middle, 0)).x() == pytest.approx(
        atom.x + offset, abs=0.6
    )
    (bond,) = canvas.runtime_state.bond_graphics_state.bond_items[0]
    line = bond.line()
    ends = sorted(
        (bond.mapToScene(point) for point in (line.p1(), line.p2())),
        key=lambda point: math.hypot(point.x() - atom.x, point.y() - atom.y),
    )
    assert ends[1].x() == pytest.approx(neighbor.x)
    assert ends[1].y() == pytest.approx(neighbor.y)
    axis = QPainterPath(ends[0])
    axis.lineTo(ends[1])
    stroker = QPainterPathStroker()
    stroker.setWidth(bond.pen().widthF())
    stroke = stroker.createStroke(axis)
    ink = item.mapToScene(item.glyph_path())
    assert not stroke.intersects(ink)
    # The space between C and its subscript varies by font. Measure the
    # endpoint gap to the label silhouette, keeping the ink check above.
    # Enlarge both paths so Qt resolves subpixel differences on curves.
    zoom = QTransform.fromScale(64, 64)
    silhouette = zoom.map(glyph_clearance_path(ink))
    clearance = glyph_clearance_radius(bond.pen().widthF())
    for radius, touches in ((clearance - 0.04, False), (clearance + 0.04, True)):
        probe = QPainterPath()
        probe.addEllipse(ends[0], radius, radius)
        assert zoom.map(probe).intersects(silhouette) == touches


@pytest.mark.parametrize("label,displayed", [("C6H5", "H5C6"), ("H5C6", "H5C6")])
@pytest.mark.parametrize("angle", [0, 30, 60, 300, 330])
def test_bond_meets_a_counted_carbon_at_the_end_of_its_label(
    canvas, tmp_path, label, displayed, angle
):
    session = _draw(canvas, label, angle)
    _assert_bond_meets_counted_carbon(canvas, displayed)
    state = deepcopy(session.snapshot_state())
    path = tmp_path / "counted.cdxml"
    write_document(path, state, file_format_version_for(canvas))
    session.apply_state(read_exact_document(path).document.state)
    _assert_bond_meets_counted_carbon(canvas, displayed)
    assert canvas.model.atoms[1].element == label


def _blue_glyph_components(image):
    pixels = {
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if (pixel := image.pixelColor(x, y)).alpha() > 64
        and pixel.blue() > pixel.red() + 40
    }
    components = []
    while pixels:
        first = pixels.pop()
        pending, component = [first], [first]
        while pending:
            x, y = pending.pop()
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    neighbor = x + dx, y + dy
                    if neighbor in pixels:
                        pixels.remove(neighbor)
                        pending.append(neighbor)
                        component.append(neighbor)
        if len(component) >= 4:
            xs, ys = zip(*component, strict=True)
            components.append((min(xs), min(ys), max(xs) + 1, max(ys) + 1))
    return sorted(components)


@pytest.mark.parametrize(
    "label,angle,style",
    [
        ("OMe", 180, "single"),
        ("MeO", 0, "hash"),
        ("OMe", 60, "single"),
        ("MeO", 90, "single"),
        ("OMe", 120, "wedge"),
        ("MeO", 270, "wedge"),
        ("OMe", 90, "hash"),
        ("MeO", 60, "hash"),
    ],
)
def test_native_oxygen_geometry_reaches_svg_and_png(
    canvas, tmp_path, label, angle, style
):
    session = _draw(canvas, label, angle, style)
    mutation = canvas.services.canvas_atom_mutation_service
    mutation.apply_atom_color(1, "#075CAD")
    _assert_oxygen_attachment(canvas, label, angle)
    before = deepcopy(session.snapshot_state())
    item = canvas.runtime_state.atom_graphics_state.atom_items[1]
    oxygen = _oxygen_ink_rect(item)
    svg_path, png_path = tmp_path / "attachment.svg", tmp_path / "attachment.png"
    svg_plan = export_scene(canvas.scene(), str(svg_path), fmt="svg", margin=4)
    png_plan = export_scene(canvas.scene(), str(png_path), fmt="png", margin=4, dpi=144)
    assert svg_plan == png_plan
    svg = svg_path.read_bytes()
    assert b"<path" in svg and b"<text" not in svg
    png = QImage(str(png_path))
    assert not png.isNull()
    renderer = QSvgRenderer(QByteArray(svg))
    assert renderer.isValid()
    rendered_svg = QImage(png.size(), QImage.Format.Format_ARGB32)
    rendered_svg.fill(Qt.GlobalColor.transparent)
    painter = QPainter(rendered_svg)
    try:
        renderer.render(painter)
    finally:
        painter.end()
    index = 0 if item.toPlainText() == "OMe" else -1
    raster_components = _blue_glyph_components(png)
    vector_components = _blue_glyph_components(rendered_svg)
    assert len(raster_components) == len(vector_components) == 3
    raster_oxygen, vector_oxygen = raster_components[index], vector_components[index]
    assert vector_oxygen == pytest.approx(raster_oxygen, abs=2)
    expected = (
        (oxygen.left() - png_plan.source_x) * png.width() / png_plan.source_w,
        (oxygen.top() - png_plan.source_y) * png.height() / png_plan.source_h,
        (oxygen.right() - png_plan.source_x) * png.width() / png_plan.source_w,
        (oxygen.bottom() - png_plan.source_y) * png.height() / png_plan.source_h,
    )
    assert raster_oxygen == pytest.approx(expected, abs=1.5)
    assert session.snapshot_state() == before
