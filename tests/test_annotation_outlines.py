"""The outlines of orbitals, brackets, charges and dashed arrows."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QImage, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QStyleOptionGraphicsItem

from chemvas.domain.document import Arrow
from chemvas.features.annotations import bracket_path_commands, orbital_geometry
from chemvas.ui.annotations.native_arrows import NativeArrowStyle, native_arrow_paint
from chemvas.ui.canvas.graphics_items import ArrowPathItem
from chemvas.ui.export.layout_qa_service import _graphics_paint_scene_path
from chemvas.ui.scene.scene_decoration_access import add_mark_for
from chemvas.ui.transactions.scene_runtime import capture_primitive_graphics
from tests.native_canvas_support import app as app
from tests.native_canvas_support import canvas as canvas

CENTER = (30.0, -12.0)
BOND = 20.0


def _path(commands) -> QPainterPath:
    path = QPainterPath()
    for command, points in commands:
        {"M": path.moveTo, "L": path.lineTo, "C": path.cubicTo}[command](*points)
    return path


def _directions(kind: str) -> list[float]:
    """Where the far end of each lobe lies, clockwise from the right."""
    outlines, _node = orbital_geometry(CENTER, kind, BOND)
    angles = []
    for commands, _positive in outlines:
        path = _path(commands)
        assert (path.elementAt(0).x, path.elementAt(0).y) == pytest.approx(CENTER)
        points = [path.pointAtPercent(step / 200) for step in range(201)]
        tip = max(points, key=lambda p: math.dist(CENTER, (p.x(), p.y())))
        angle = math.degrees(math.atan2(tip.y() - CENTER[1], tip.x() - CENTER[0]))
        angles.append(angle % 360)
    return angles


@pytest.mark.parametrize(
    "kind, expected",
    [
        ("p", [180, 0]),
        ("sp", [180, 0]),
        ("sp2", [0, 120, 240]),
        ("sp3", [270, 155, 85, 20]),
        ("d", [45, 135, 225, 315]),
    ],
)
def test_every_lobe_points_away_from_the_nucleus(kind, expected):
    for angle, wanted in zip(_directions(kind), expected, strict=True):
        assert math.cos(math.radians(angle - wanted)) == pytest.approx(1, abs=1e-3)


@pytest.mark.parametrize("kind", ["p", "sp", "sp2", "sp3", "d"])
def test_lobes_do_not_cover_each_other(kind):
    # The fill is translucent, so an overlap shows as a dark patch.
    paths = [_path(commands) for commands, _ in orbital_geometry(CENTER, kind, BOND)[0]]
    for index, first in enumerate(paths):
        for second in paths[index + 1 :]:
            shared = first.intersected(second).boundingRect()
            assert min(shared.width(), shared.height()) < 0.3


@pytest.mark.parametrize("kind", ["parentheses_pair", "braces_pair"])
@pytest.mark.parametrize("box", [(0, 0, 60, 80), (5, 5, 90, 12), (0, 0, 8, 8)])
def test_round_brackets_stay_in_their_box_and_are_symmetric(kind, box):
    x, y, width, height = box
    commands = bracket_path_commands(box, kind, BOND)
    bounds = _path(commands).boundingRect()
    assert bounds.left() == pytest.approx(x, abs=0.01)
    assert bounds.right() == pytest.approx(x + width, abs=0.01)
    assert bounds.top() == pytest.approx(y, abs=0.01)
    assert bounds.bottom() == pytest.approx(y + height, abs=0.01)
    points = {
        (round(px, 6), round(py, 6))
        for _command, values in commands
        for px, py in zip(values[::2], values[1::2], strict=True)
    }
    assert points == {(px, round(2 * y + height - py, 6)) for px, py in points}


def test_a_parenthesis_is_a_circular_arc():
    commands = bracket_path_commands((0, 0, 60, 80), "parenthesis_left", BOND)
    path = _path(commands)
    tip, middle = path.pointAtPercent(0), path.pointAtPercent(0.5)
    depth, half = tip.x() - middle.x(), 40.0
    radius = (half * half + depth * depth) / (2 * depth)
    for step in range(101):
        point = path.pointAtPercent(step / 100)
        distance = math.dist((middle.x() + radius, 40.0), (point.x(), point.y()))
        assert distance == pytest.approx(radius, abs=0.01)


def test_only_the_point_of_a_brace_reaches_the_edge():
    path = _path(bracket_path_commands((0, 0, 60, 80), "brace_left", BOND))
    near = [
        path.pointAtPercent(step / 400).y()
        for step in range(401)
        if path.pointAtPercent(step / 400).x() < 1.0
    ]
    assert near
    assert all(abs(y - 40.0) < 3.0 for y in near)


def test_a_dashed_arrow_has_a_whole_head(canvas):
    item = canvas.services.scene_decoration_service.add_arrow(
        QPointF(10, 30), QPointF(110, 30), "dotted"
    )
    assert item.pen().style() == Qt.PenStyle.DashLine
    image = QImage(1200, 600, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    painter.scale(10, 10)
    item.paint(painter, QStyleOptionGraphicsItem())
    painter.end()

    def dark(x, y):
        return image.pixelColor(round(x * 10), round(y * 10)).lightness() < 128

    _shafts, heads, _pen = item.dashed_parts()
    assert heads.length() > 5
    for step in range(101):
        point = heads.pointAtPercent(step / 100)
        assert dark(point.x(), point.y())
    along = [dark(11 + step / 2, 30) for step in range(180)]
    assert any(along)
    assert not all(along)


@pytest.mark.parametrize("kind", ["dotted", "equilibrium"])
def test_a_zero_length_dashed_arrow_keeps_its_head(kind):
    record = Arrow(start=(10.0, 10.0), end=(10.0, 10.0), kind=kind)
    paint = native_arrow_paint(record, _native_style(kind=kind))
    item = ArrowPathItem()
    item.setPath(paint.path)
    item.setPen(paint.pen)
    item.head_start = paint.head_start
    shafts, heads, _pen = item.dashed_parts()
    assert shafts.length() == 0
    assert heads.length() > 1


def test_the_filled_head_of_a_bold_dashed_arrow_keeps_its_line_width():
    record = Arrow(start=(0.0, 0.0), end=(80.0, 0.0), kind="dotted")
    paint = native_arrow_paint(record, _native_style(bold=True))
    assert paint.pen.widthF() == 2.0
    assert paint.head_width == 0.6


def test_a_refused_edit_gives_a_dashed_arrow_its_head_back(canvas):
    decorations = canvas.services.scene_decoration_service
    item = decorations.add_arrow(QPointF(10, 30), QPointF(110, 30), "dotted")
    before = item.dashed_parts()
    snapshot = capture_primitive_graphics(item)
    other = decorations.add_arrow(QPointF(0, 0), QPointF(50, 0), "line_dashed")
    assert other.head_start is None
    item.setPath(other.path())
    item.head_start, item.head_width = None, 3.0
    assert snapshot.restore() == []
    assert item.dashed_parts() == before


def test_a_dashed_curve_stays_a_curve():
    item = ArrowPathItem()
    path = QPainterPath(QPointF(0, 0))
    path.quadTo(50, 100, 100, 0)
    item.setPath(path)
    item.setPen(QPen(Qt.GlobalColor.black, 1, Qt.PenStyle.DashLine))
    shafts, heads, _pen = item.dashed_parts()
    assert shafts == path
    assert heads.isEmpty()


def test_layout_checks_measure_only_the_dashes_that_are_drawn():
    record = Arrow(start=(0.0, 0.0), end=(1.0, 0.0), kind="dotted")
    paint = native_arrow_paint(record, _native_style(dash_length=0.0001))
    item = ArrowPathItem()
    item.setPath(paint.path)
    item.setPen(paint.pen)
    item.setBrush(paint.brush)
    item.head_start = paint.head_start
    painted = _graphics_paint_scene_path(item)
    assert painted.boundingRect().height() > 1


def _native_style(**changes) -> NativeArrowStyle:
    style = NativeArrowStyle(
        kind="dotted",
        width=0.6,
        bold_width=2.0,
        bold=False,
        head_size=3.6,
        head_width=1.2,
        spacing=1.8,
        solid=True,
        dashed=True,
        dash_length=2.5,
        z=0.0,
    )
    return replace(style, **changes)


@pytest.mark.parametrize(
    "box, bond",
    [((0, 0, 31.29, 11.2644), 20), ((100, 0, 60, 80), 1e-15), ((0, 0, 0, 0), 20)],
)
def test_a_parenthesis_survives_rounding(box, bond):
    for _command, points in bracket_path_commands(box, "parentheses_pair", bond):
        assert all(math.isfinite(value) for value in points)


def test_a_minus_charge_is_a_minus_sign_and_saved_as_before(canvas):
    build = canvas.services.scene_decoration_build_service.build_mark_item
    assert build("minus").toPlainText() == "\u2212"
    add_mark_for(canvas, QPointF(0, 0), kind="minus")
    state = canvas.services.canvas_document_session_service.snapshot_state()
    assert state["marks"][-1]["text"] == "-"
