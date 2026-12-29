from __future__ import annotations

import copy
import math
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsTextItem,
)

from chemvas.domain.document import AnnotationCollection
from chemvas.ui.canvas.canvas_atom_graphics_state import CanvasAtomGraphicsState
from chemvas.ui.canvas.canvas_bond_graphics_state import CanvasBondGraphicsState
from chemvas.ui.canvas.canvas_scene_items_state import CanvasSceneItemsState
from chemvas.ui.canvas.sheet_setup_state import SheetSetupState
from chemvas.ui.export.layout_qa_service import check_canvas_layout
from tests.runtime_state import canvas_runtime_state
from tests.scene_render_context import attach_scene_render_context


@pytest.fixture(scope="module", autouse=True)
def application() -> QApplication:
    # Keep one owner alive across offscreen canvases and standalone text items.
    # Recreating QApplication between cases can crash in Qt scene setup.
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    app.setQuitOnLastWindowClosed(False)
    return app


def _molecular_state(*, charge: int = 0, attached_to_endpoint: bool = False):
    from chemvas.features.document_composition import compose_document_state

    charged_id = 0 if attached_to_endpoint else 2
    atoms = [
        {"id": 0, "element": "C", "x": -40.0, "y": 0.0},
        {"id": 1, "element": "C", "x": 40.0, "y": 0.0},
        {"id": 2, "element": "H", "x": 0.0, "y": 80.0 if charge else 0.0},
    ]
    if charge:
        atoms[charged_id]["formal_charge"] = charge
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": atoms,
            "bonds": [{"a": 0, "b": 1, "order": 1}],
        }
    )
    if charge:
        state["marks"][0].update(
            x=0.0, y=0.0, dx=-atoms[charged_id]["x"], dy=-atoms[charged_id]["y"]
        )
    return state


def test_atom_nonincident_bond_collision_is_identified_without_mutation() -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    state = _molecular_state()
    original = copy.deepcopy(state)
    with offscreen_canvas(state, command="test-atom-bond-ink") as (canvas, service):
        before = service.snapshot_state()
        report = check_canvas_layout(canvas)
        matches = [w for w in report["warnings"] if w["code"] == "atom-bond-overlap"]
        assert len(matches) == 1
        assert matches[0]["items"] == [
            {"kind": "atom", "id": 2},
            {"kind": "bond", "atom_ids": [0, 1]},
        ]
        assert service.snapshot_state() == before
        assert state == original
        canvas.runtime_state.atom_graphics_state.atom_items[2].moveBy(0.0, 50.0)
        assert check_canvas_layout(canvas)["counts"]["atom-bond-overlap"] == 0


@pytest.mark.parametrize("charge", [-1, 1])
@pytest.mark.parametrize("attached_to_endpoint", [False, True])
def test_attached_charge_bond_collision_includes_its_own_incident_bond(
    charge: int, attached_to_endpoint: bool
) -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    state = _molecular_state(charge=charge, attached_to_endpoint=attached_to_endpoint)
    with offscreen_canvas(state, command="test-charge-bond-ink") as (canvas, service):
        before = service.snapshot_state()
        report = check_canvas_layout(canvas)
        matches = [w for w in report["warnings"] if w["code"] == "charge-bond-overlap"]
        assert len(matches) == 1
        assert matches[0]["items"] == [
            {"kind": "mark", "index": 0, "atom_id": 0 if attached_to_endpoint else 2},
            {"kind": "bond", "atom_ids": [0, 1]},
        ]
        assert service.snapshot_state() == before
        canvas.runtime_state.mark_items()[0].moveBy(0.0, 50.0)
        assert check_canvas_layout(canvas)["counts"]["charge-bond-overlap"] == 0


@pytest.mark.parametrize("charge", [-1, 1])
@pytest.mark.parametrize("attached_to_endpoint", [False, True])
def test_charge_ink_overlaps_own_or_other_atom_label(
    charge: int, attached_to_endpoint: bool
) -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.ui.canvas.graphics_items import note_paint_scene_path
    from chemvas.ui.export.layout_qa_service import _atom_label_scene_path

    state = _molecular_state(charge=charge, attached_to_endpoint=attached_to_endpoint)
    with offscreen_canvas(state, command="test-charge-atom-ink") as (canvas, _):
        mark = canvas.runtime_state.mark_items()[0]
        atom = canvas.runtime_state.atom_graphics_state.atom_items[2]
        label = _atom_label_scene_path(atom)
        bounds = label.boundingRect()
        offset = bounds.center() - note_paint_scene_path(mark).boundingRect().center()
        mark.moveBy(offset.x(), offset.y())
        overlap = label.intersected(note_paint_scene_path(mark)).boundingRect()
        report = check_canvas_layout(canvas)
        assert report["counts"]["charge-atom-overlap"] == 1
        warning = next(
            w for w in report["warnings"] if w["code"] == "charge-atom-overlap"
        )
        assert warning["items"] == [
            {"kind": "mark", "index": 0, "atom_id": 0 if attached_to_endpoint else 2},
            {"kind": "atom", "id": 2},
        ]
        assert warning["bounds"] == pytest.approx(overlap.getRect(), abs=1e-6)

        # Fit the mark between the H stems above the crossbar.
        mark.setScale(0.1)
        gap = bounds.center() - QPointF(0.0, bounds.height() * 0.25)
        offset = gap - note_paint_scene_path(mark).boundingRect().center()
        mark.moveBy(offset.x(), offset.y())
        assert bounds.contains(note_paint_scene_path(mark).boundingRect())
        assert check_canvas_layout(canvas)["counts"]["charge-atom-overlap"] == 0


@pytest.mark.parametrize("shared_atom", [False, True])
def test_bond_overlap_requires_visible_ink_and_disjoint_atoms(
    shared_atom: bool,
) -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.features.document_composition import compose_document_state

    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "C", "x": -40.0, "y": 0.0},
                {"id": 1, "element": "C", "x": 40.0, "y": 0.0},
                {"id": 2, "element": "C", "x": 0.0, "y": -40.0},
                {"id": 3, "element": "C", "x": 0.0, "y": 40.0},
            ],
            "bonds": [
                {"a": 0, "b": 1, "order": 1},
                {"a": 1 if shared_atom else 2, "b": 3, "order": 1},
            ],
        }
    )
    with offscreen_canvas(state, command="test-bond-overlap") as (canvas, _):
        items = canvas.runtime_state.bond_graphics_state.bond_items
        # Force the same painted crossing even for bonds with a common endpoint.
        items[1][0].setLine(0.0, -40.0, 0.0, 40.0)
        line = items[0][0]
        line.setLine(-12.0, 0.0, 68.0, 0.0)
        code = "bond-bond-overlap"
        assert check_canvas_layout(canvas)["counts"][code] == int(not shared_atom)
        line.setVisible(False)
        assert check_canvas_layout(canvas)["counts"][code] == 0
        line.setVisible(True)
        pen = QPen(QColor("black"), 2.0)
        pen.setDashPattern([1.0, 20.0])
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        line.setPen(pen)
        assert check_canvas_layout(canvas)["counts"][code] == 0


def test_atom_own_incident_bond_is_excluded_even_when_its_ink_crosses() -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    state = _molecular_state()
    state["model"]["atoms"][0].update(element="H", x=0.0)
    state["model"]["atoms"][2]["y"] = 80.0
    with offscreen_canvas(state, command="test-own-bond-exclusion") as (canvas, _):
        # Deliberately extend the real painted line through its own endpoint
        # glyph, so this tests exclusion rather than normal label trimming.
        canvas.runtime_state.bond_graphics_state.bond_items[0][0].setLine(
            -40.0, 0.0, 40.0, 0.0
        )
        assert check_canvas_layout(canvas)["counts"]["atom-bond-overlap"] == 0


@pytest.mark.parametrize("kind", ["atom", "charge", "bond"])
@pytest.mark.parametrize("hidden_by", ["visibility", "opacity", "color"])
def test_molecular_ink_checks_ignore_hidden_or_transparent_paint(
    kind: str, hidden_by: str
) -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    state = _molecular_state(charge=1 if kind == "charge" else 0)
    with offscreen_canvas(state, command="test-invisible-molecular-ink") as (canvas, _):
        code = "charge-bond-overlap" if kind == "charge" else "atom-bond-overlap"
        assert check_canvas_layout(canvas)["counts"][code] == 1
        item = (
            canvas.runtime_state.mark_items()[0]
            if kind == "charge"
            else canvas.runtime_state.bond_graphics_state.bond_items[0][0]
            if kind == "bond"
            else canvas.runtime_state.atom_graphics_state.atom_items[2]
        )
        if hidden_by == "visibility":
            item.setVisible(False)
        elif hidden_by == "opacity":
            item.setOpacity(0.0)
        elif kind == "bond":
            pen = item.pen()
            pen.setColor(QColor(0, 0, 0, 0))
            item.setPen(pen)
        else:
            item.setDefaultTextColor(QColor(0, 0, 0, 0))
        assert check_canvas_layout(canvas)["counts"][code] == 0


@pytest.mark.parametrize("charge", [0, 1])
def test_actual_molecular_dash_gap_is_not_a_collision(charge: int) -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    state = _molecular_state(charge=charge)
    code = "charge-bond-overlap" if charge else "atom-bond-overlap"
    with offscreen_canvas(state, command="test-molecular-dash-gap") as (canvas, _):
        line = canvas.runtime_state.bond_graphics_state.bond_items[0][0]
        line.setLine(-12.0, 0.0, 68.0, 0.0)
        pen = QPen(QColor("black"), 2.0)
        pen.setDashPattern([1.0, 20.0])
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        line.setPen(pen)
        assert check_canvas_layout(canvas)["counts"][code] == 0
        pen.setStyle(Qt.PenStyle.SolidLine)
        line.setPen(pen)
        assert check_canvas_layout(canvas)["counts"][code] == 1


@pytest.mark.parametrize("charge", [0, 1])
def test_actual_molecular_dot_gap_is_not_a_collision(charge: int) -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    state = _molecular_state(charge=charge)
    state["model"]["bonds"][0]["style"] = "dotted"
    code = "charge-bond-overlap" if charge else "atom-bond-overlap"
    with offscreen_canvas(state, command="test-molecular-dot-gap") as (canvas, _):
        item = canvas.runtime_state.bond_graphics_state.bond_items[0][0]
        path = QPainterPath()
        path.addEllipse(QPointF(-15.0, 0.0), 2.0, 2.0)
        path.addEllipse(QPointF(15.0, 0.0), 2.0, 2.0)
        item.setPath(path)
        assert check_canvas_layout(canvas)["counts"][code] == 0
        path.addEllipse(QPointF(0.0, 0.0), 2.0, 2.0)
        item.setPath(path)
        assert check_canvas_layout(canvas)["counts"][code] == 1


def test_unattached_charge_and_attached_radical_are_not_charge_glyphs() -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    state = _molecular_state(charge=1)
    with offscreen_canvas(state, command="test-charge-only-scope") as (canvas, _):
        mark = canvas.runtime_state.mark_items()[0]
        metadata = dict(mark.data(1))
        for change in ({"atom_id": None}, {"kind": "dot"}):
            mark.setData(1, {**metadata, **change})
            assert check_canvas_layout(canvas)["counts"]["charge-bond-overlap"] == 0


def test_note_whitespace_does_not_collide_with_another_note() -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.features.document_composition import compose_document_state

    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [],
            "bonds": [],
            "notes": [
                {"text": "A                 B", "x": 0.0, "y": 0.0},
                {"text": "C", "x": 30.0, "y": 0.0},
            ],
        }
    )
    with offscreen_canvas(state, command="test-layout") as (canvas, _):
        assert check_canvas_layout(canvas)["ok"] is True


def test_note_whitespace_does_not_collide_with_shape_border() -> None:
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.features.document_composition import compose_document_state

    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [],
            "bonds": [],
            "notes": [{"text": "A                 B", "x": 0.0, "y": 0.0}],
            "shapes": [
                {
                    "shape_kind": "rect",
                    "left": 30.0,
                    "top": -20.0,
                    "right": 150.0,
                    "bottom": 60.0,
                    "stroke_style": "solid",
                }
            ],
        }
    )
    with offscreen_canvas(state, command="test-layout") as (canvas, _):
        assert check_canvas_layout(canvas)["ok"] is True


def _canvas(
    *, notes: list[QGraphicsTextItem], shapes: list[QGraphicsPathItem], sheet: QRectF
) -> SimpleNamespace:
    canvas = SimpleNamespace(
        runtime_state=canvas_runtime_state(
            atom_graphics_state=CanvasAtomGraphicsState(),
            bond_graphics_state=CanvasBondGraphicsState(),
            scene_items_state=CanvasSceneItemsState(
                note_items=dict(enumerate(notes)),
                shape_items=dict(enumerate(shapes)),
            ),
            note_state=AnnotationCollection(order=list(range(len(notes)))),
            shape_state=AnnotationCollection(order=list(range(len(shapes)))),
            sheet_setup_state=SheetSetupState(rect=sheet),
        )
    )
    attach_scene_render_context(canvas)
    return canvas


@pytest.mark.parametrize(
    "html,visible",
    [
        ("<ul><li><br/></li></ul>", True),
        ("<ol><li><br/></li></ol>", True),
        ('<ul><li style="white-space:pre-wrap"> </li></ul>', True),
        ("<p><br/></p>", False),
    ],
)
@pytest.mark.parametrize("transparent", [False, True])
def test_sheet_containment_includes_native_empty_list_markers(
    html, visible, transparent
):
    scene = QGraphicsScene()
    note = QGraphicsTextItem()
    scene.addItem(note)
    note.setHtml(html)
    if transparent:
        note.setDefaultTextColor(QColor(0, 0, 0, 0))
    note.setPos(1000, 0)
    # Qt is the independent oracle: an empty list can still paint a marker.
    bounds = note.boundingRect()
    image = QImage(200, 100, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    from PyQt6.QtWidgets import QStyleOptionGraphicsItem

    note.paint(painter, QStyleOptionGraphicsItem(), None)
    painter.end()
    has_ink = any(
        image.pixelColor(x, y).alpha()
        for y in range(image.height())
        for x in range(image.width())
    )
    assert has_ink == (visible and not transparent)
    assert bounds.width() < 200 and bounds.height() < 100
    canvas = _canvas(notes=[note], shapes=[], sheet=QRectF(-100, -100, 200, 200))
    assert check_canvas_layout(canvas, sheet_only=True)["counts"][
        "outside-sheet"
    ] == int(has_ink)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_sheet_containment_includes_italic_ink_outside_the_text_box(rotation):
    from PyQt6.QtWidgets import QStyleOptionGraphicsItem

    from chemvas.ui.export.export_scope import item_export_bounds

    note = QGraphicsTextItem("j")
    font = QFont("Times New Roman", 72)
    font.setItalic(True)
    note.setFont(font)
    image = QImage(250, 250, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.translate(40, 40)
    note.paint(painter, QStyleOptionGraphicsItem(), None)
    painter.end()
    # Independent native raster oracle: italic paint overhangs the text box.
    assert any(image.pixelColor(x, y).alpha() for x in range(39) for y in range(250))
    sheet = QRectF(-421, -297.5, 842, 595)
    note.setRotation(rotation)
    box = item_export_bounds(note)
    dx, dy = {
        0: (sheet.left() + 1 - box.left(), 0),
        90: (0, sheet.top() + 1 - box.top()),
        180: (sheet.right() - 1 - box.right(), 0),
        270: (0, sheet.bottom() - 1 - box.bottom()),
    }[rotation]
    note.moveBy(dx, dy)
    assert sheet.contains(item_export_bounds(note))
    canvas = _canvas(notes=[note], shapes=[], sheet=sheet)
    assert check_canvas_layout(canvas, sheet_only=True)["counts"]["outside-sheet"] == 1
    note.setPos(0, 0)
    assert check_canvas_layout(canvas, sheet_only=True)["ok"] is True


@pytest.mark.parametrize(
    "kind",
    [
        "atom",
        "dot",
        "bond",
        "note",
        "shape",
        "ring",
        "arrow",
        "arrow-label",
        "mark",
        "ts_bracket",
        "orbital",
    ],
)
@pytest.mark.parametrize("edge", ["left", "right", "top", "bottom"])
def test_sheet_containment_covers_each_native_item_and_edge_without_mutation(
    kind, edge
):
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.features.document_composition import compose_document_state
    from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for

    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "C", "x": -40.0, "y": 0.0},
                {"id": 1, "element": "C", "x": 0.0, "y": 0.0},
                {"id": 2, "element": "C", "x": -20.0, "y": 35.0},
                {"id": 3, "element": "O", "x": 70.0, "y": 0.0, "formal_charge": -1},
                {"id": 4, "element": "C", "x": 100.0, "y": 100.0},
            ],
            "bonds": [
                {"a": a, "b": b, "order": 1} for a, b in [(0, 1), (1, 2), (2, 0)]
            ],
            "ring_fills": [{"atom_ids": [0, 1, 2], "color": "#ffeeaa", "alpha": 0.5}],
            "notes": [{"text": "Label", "x": -120.0, "y": 60.0}],
            "arrows": [
                {
                    "kind": "arrow",
                    "start": [-100.0, -50.0],
                    "end": [100.0, -50.0],
                    "labels": {"above": "THF"},
                }
            ],
            "shapes": [
                {
                    "shape_kind": "rect",
                    "left": -100.0,
                    "top": 100.0,
                    "right": -40.0,
                    "bottom": 120.0,
                    "stroke_style": "solid",
                }
            ],
            "ts_brackets": [
                {
                    "bracket_kind": "square_pair",
                    "left": -150.0,
                    "top": -100.0,
                    "right": -100.0,
                    "bottom": -60.0,
                }
            ],
        }
    )
    with offscreen_canvas(state, command="test-sheet-item") as (canvas, service):
        canvas.services.scene_item_controller.create_scene_item_from_state(
            {
                "kind": "orbital",
                "orbital_kind": "p",
                "center": (150.0, 0.0),
                "scale": 1.0,
                "rotation": 35.0,
            }
        )
        arrow = canvas.runtime_state.arrow_items()[0]
        label = next(
            child for child in arrow.childItems() if child.data(0) == "arrow_label"
        )
        item = {
            "atom": canvas.runtime_state.atom_graphics_state.atom_items[3],
            "dot": canvas.runtime_state.atom_graphics_state.atom_dots[4],
            "bond": canvas.runtime_state.bond_graphics_state.bond_items[0][0],
            "note": canvas.runtime_state.note_items()[0],
            "shape": canvas.runtime_state.shape_items()[0],
            "ring": canvas.runtime_state.ring_items()[0],
            "arrow": arrow,
            "arrow-label": label,
            "mark": canvas.runtime_state.mark_items()[0],
            "ts_bracket": canvas.runtime_state.ts_bracket_items()[0],
            "orbital": canvas.runtime_state.orbital_items()[0],
        }[kind]
        if kind == "dot":
            # Implicit-carbon hit dots are transparent by default. Exercise
            # an actually painted dot, not an invisible selection target.
            item.setBrush(QBrush(QColor("black")))
        assert check_canvas_layout(canvas, sheet_only=True)["ok"] is True
        sheet = sheet_rect_for(canvas)
        dx, dy = {
            "left": (-2 * sheet.width(), 0),
            "right": (2 * sheet.width(), 0),
            "top": (0, -2 * sheet.height()),
            "bottom": (0, 2 * sheet.height()),
        }[edge]
        item.moveBy(dx, dy)
        before = service.snapshot_state()
        report = check_canvas_layout(canvas, sheet_only=True)
        assert report["ok"] is False
        expected_kind = "atom" if kind == "dot" else kind
        assert any(w["items"][0]["kind"] == expected_kind for w in report["warnings"])
        assert service.snapshot_state() == before
        assert (
            check_canvas_layout(canvas)["counts"]["outside-sheet"]
            == report["counts"]["outside-sheet"]
        )
        item.setVisible(False)
        assert check_canvas_layout(canvas, sheet_only=True)["ok"] is True
        item.setVisible(True)
        item.setOpacity(0)
        assert check_canvas_layout(canvas, sheet_only=True)["ok"] is True
        item.setOpacity(1)
        item.moveBy(-dx, -dy)
        assert check_canvas_layout(canvas, sheet_only=True)["ok"] is True


@pytest.mark.parametrize(
    "style,order",
    [("single", 1), ("wedge", 1), ("hash", 1), ("double", 2), ("triple", 3)],
)
def test_sheet_containment_counts_multistroke_bond_once(style, order):
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.features.document_composition import compose_document_state

    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "C", "x": 1000.0, "y": 0.0},
                {"id": 1, "element": "C", "x": 1040.0, "y": 0.0},
            ],
            "bonds": [{"a": 0, "b": 1, "order": order, "style": style}],
        }
    )
    with offscreen_canvas(state, command="test-sheet-bond") as (canvas, _):
        warnings = check_canvas_layout(canvas, sheet_only=True)["warnings"]
        assert [w["items"] for w in warnings if w["items"][0]["kind"] == "bond"] == [
            [{"kind": "bond", "atom_ids": [0, 1]}]
        ]


@pytest.mark.parametrize("delta,expected", [(-0.1, 0), (0.0, 0), (0.1, 1)])
def test_sheet_boundary_includes_painted_stroke_not_just_endpoints(delta, expected):
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.features.document_composition import compose_document_state
    from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for

    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "C", "x": -40.0, "y": 0.0},
                {"id": 1, "element": "C", "x": 0.0, "y": 0.0},
            ],
            "bonds": [{"a": 0, "b": 1, "order": 1}],
        }
    )
    with offscreen_canvas(state, command="test-sheet-stroke-edge") as (canvas, _):
        item = canvas.runtime_state.bond_graphics_state.bond_items[0][0]
        item.moveBy(
            0, sheet_rect_for(canvas).bottom() - item.pen().widthF() / 2 + delta
        )
        assert (
            check_canvas_layout(canvas, sheet_only=True)["counts"]["outside-sheet"]
            == expected
        )


@pytest.mark.parametrize(
    "html",
    [
        "<p><b>Bold</b> and <i>italic</i></p><p>second line</p>",
        '<p><span style="font-size: 24pt">Large</span> small</p>',
    ],
)
def test_transformed_rich_text_still_reports_visible_overlap(html: str) -> None:
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    notes = [QGraphicsTextItem(), QGraphicsTextItem()]
    for note in notes:
        note.setHtml(html)
        note.setRotation(37)
        note.setScale(1.5)
        note.setPos(100, 100)
    canvas = _canvas(notes=notes, shapes=[], sheet=QRectF(-1000, -1000, 2000, 2000))
    assert check_canvas_layout(canvas)["counts"]["text-text-overlap"] == 1
    notes[1].setPos(500, 500)
    assert check_canvas_layout(canvas)["ok"] is True


def test_transparent_text_fragment_does_not_report_visible_overlap() -> None:
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    note = QGraphicsTextItem()
    note.setHtml('<span style="color: transparent">Hidden</span>')
    other = QGraphicsTextItem("Hidden")
    canvas = _canvas(
        notes=[note, other], shapes=[], sheet=QRectF(-100, -100, 1000, 1000)
    )
    assert check_canvas_layout(canvas)["ok"] is True
    note.setHtml('<span style="color: black">Hidden</span>')
    assert check_canvas_layout(canvas)["counts"]["text-text-overlap"] == 1


@pytest.mark.parametrize(
    "style",
    [
        "color:transparent;background-color:red",
        "text-decoration:underline",
        "text-decoration:overline",
        "text-decoration:line-through",
    ],
)
def test_painted_rich_text_whitespace_is_checked(style: str) -> None:
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    notes = [QGraphicsTextItem(), QGraphicsTextItem()]
    for note in notes:
        note.setHtml(f'<span style="{style}">&nbsp;&nbsp;&nbsp;</span>')
        note.setPos(100, 100)
        note.setRotation(23)
        note.setScale(1.5)
    canvas = _canvas(notes=notes, shapes=[], sheet=QRectF(0, 0, 10, 10))
    report = check_canvas_layout(canvas)
    assert report["counts"]["text-text-overlap"] == 1
    assert report["counts"]["outside-sheet"] == 2


@pytest.mark.parametrize(
    "style",
    [
        "color:transparent;background-color:red",
        "text-decoration:underline",
        "text-decoration:overline",
        "text-decoration:line-through",
    ],
)
@pytest.mark.parametrize("alignment", ["baseline", "super", "sub"])
def test_rich_text_border_collision_matches_native_paint(
    style: str, alignment: str
) -> None:
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    note = QGraphicsTextItem()
    note.setHtml(
        f'<span style="font-size:24pt;vertical-align:{alignment};{style}">A{"&nbsp;" * 12}B</span>'
    )
    scene = QGraphicsScene()
    scene.addItem(note)
    bounds = note.sceneBoundingRect()
    scale = 4
    image = QImage(
        int(bounds.width() * scale) + 1,
        int(bounds.height() * scale) + 1,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    scene.render(
        painter, QRectF(0, 0, bounds.width() * scale, bounds.height() * scale), bounds
    )
    painter.end()
    column = int(bounds.width() * scale / 2)
    painted_rows = [
        row
        for row in range(image.height())
        if image.pixelColor(column, row).alpha() > 200
    ]
    assert painted_rows, "Qt must actually paint the whitespace for this regression"
    row = painted_rows[len(painted_rows) // 2]
    x, y = bounds.x() + (column + 0.5) / scale, bounds.y() + (row + 0.5) / scale
    border = QPainterPath()
    border.addRect(QRectF(x - 0.05, y - 0.05, 0.1, 0.1))
    shape = QGraphicsPathItem(border)
    shape.setPen(QPen(QColor("black"), 0.1))
    canvas = _canvas(notes=[note], shapes=[shape], sheet=QRectF(-100, -100, 1000, 1000))
    assert check_canvas_layout(canvas)["counts"]["text-shape-border-overlap"] == 1


@pytest.mark.parametrize(
    ("html", "width"),
    [
        (
            '<span style="color:transparent;background-color:red">abc אב</span><span style="color:transparent">גד xyz</span>',
            -1,
        ),
        ('<span style="color:transparent;background-color:red">A B C D E F</span>', 65),
        ('<span style="color:transparent;background-color:red">A<br>B</span>', 65),
        ('<p style="color:transparent;background-color:red">A B</p>', 65),
        (
            '<span style="font-size:24pt;color:transparent">Big </span><span style="font-size:12pt;color:transparent;background-color:red">small</span>',
            -1,
        ),
        (
            '<span style="font-size:24pt;color:transparent">Big </span><span style="font-size:12pt;vertical-align:super;color:transparent;background-color:red">small</span>',
            -1,
        ),
        (
            '<span style="font-size:24pt;color:transparent">Big </span><span style="font-size:12pt;vertical-align:sub;color:transparent;background-color:red">small</span>',
            -1,
        ),
        (
            '<p style="color:transparent;background-color:red">A</p><p style="color:transparent">much longer line</p>',
            -1,
        ),
    ],
)
def test_rich_background_visual_runs_match_native_paint(html: str, width: int) -> None:
    from chemvas.ui.canvas.graphics_items import note_paint_scene_path

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    note = QGraphicsTextItem()
    note.setFont(QFont("Sans", 24))
    note.setHtml(html)
    note.setTextWidth(width)
    scene = QGraphicsScene()
    scene.addItem(note)
    bounds = note.sceneBoundingRect()
    image = QImage(
        int(bounds.width()) + 1,
        int(bounds.height()) + 1,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    scene.render(painter, bounds, bounds)
    painter.end()
    paint = note_paint_scene_path(note)
    checked = 0
    for y in range(2, image.height() - 2):
        for x in range(2, image.width() - 2):
            # Ignore antialiased boundaries; compare interiors and clear gaps
            # against the renderer rather than deriving expected layout metrics.
            neighborhood = {
                image.pixelColor(x + dx, y + dy).alpha()
                for dx in (-1, 0, 1)
                for dy in (-1, 0, 1)
            }
            if neighborhood not in ({0}, {255}):
                continue
            assert paint.contains(QPointF(x + 0.5, y + 0.5)) == (neighborhood == {255})
            checked += 1
    assert checked > 100


@pytest.mark.parametrize("decorated", [False, True])
def test_fragment_geometry_visits_only_intersecting_lines(
    monkeypatch, decorated: bool
) -> None:
    from PyQt6.QtGui import QTextLayout

    from chemvas.ui.canvas.graphics_items import note_paint_scene_path

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    note = QGraphicsTextItem()
    decoration = "background-color:yellow;" if decorated else ""
    note.setHtml(
        (
            f'<span style="{decoration}color:red">A </span><span style="{decoration}color:blue">B </span>'
        )
        * 400
    )
    note.setTextWidth(100)
    note.boundingRect()
    calls = []
    original = QTextLayout.lineAt

    def counted_line_at(layout, index):
        calls.append(index)
        return original(layout, index)

    monkeypatch.setattr(QTextLayout, "lineAt", counted_line_at)
    assert not note_paint_scene_path(note).isEmpty()
    if decorated:
        assert 0 < len(calls) <= 1600
    else:
        assert not calls


def test_dashed_shape_gap_does_not_report_a_text_border_overlap() -> None:
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    shape_path = QPainterPath()
    shape_path.addRect(QRectF(0.0, 0.0, 100.0, 40.0))
    shape = QGraphicsPathItem(shape_path)
    pen = QPen(QColor("black"), 2.0, Qt.PenStyle.DashLine)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    shape.setPen(pen)
    shape.setBrush(QBrush(QColor(0, 0, 0, 0)))
    # With Qt's [4, 2] DashLine pattern at width 2, this glyph sits wholly in
    # the first unpainted top-border gap (x=8..12, accounting for round caps).
    note = QGraphicsTextItem("I")
    note.setFont(QFont("Sans", 10))
    note.setScale(0.04)
    note.setPos(9.2, -0.4)
    canvas = _canvas(
        notes=[note],
        shapes=[shape],
        sheet=QRectF(-20.0, -20.0, 160.0, 100.0),
    )

    report = check_canvas_layout(canvas)

    assert report["counts"]["text-shape-border-overlap"] == 0
    assert report["ok"] is True
    pen.setStyle(Qt.PenStyle.SolidLine)
    shape.setPen(pen)
    assert check_canvas_layout(canvas)["counts"]["text-shape-border-overlap"] == 1


def test_fully_transparent_shape_outside_sheet_is_ignored() -> None:
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    path = QPainterPath()
    path.addRect(QRectF(100.0, 100.0, 20.0, 20.0))
    shape = QGraphicsPathItem(path)
    shape.setPen(QPen(Qt.PenStyle.NoPen))
    shape.setBrush(QBrush(QColor(0, 0, 0, 0)))
    canvas = _canvas(
        notes=[],
        shapes=[shape],
        sheet=QRectF(-10.0, -10.0, 20.0, 20.0),
    )

    report = check_canvas_layout(canvas)

    assert report["counts"]["outside-sheet"] == 0
    assert report["warning_count"] == 0
    assert report["ok"] is True


def _note_line_state(kind="line"):
    from chemvas.features.document_composition import compose_document_state

    return compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [],
            "bonds": [],
            "notes": [{"text": "H", "x": 0.0, "y": 0.0}],
            "arrows": [{"kind": kind, "start": [-40.0, 0.0], "end": [40.0, 0.0]}],
        }
    )


def _center_note_ink(note, point):
    from chemvas.ui.canvas.graphics_items import note_paint_scene_path

    center = note_paint_scene_path(note).boundingRect().center()
    note.moveBy(point.x() - center.x(), point.y() - center.y())


@pytest.mark.parametrize("kind", ["line", "line_dashed", "line_bold", "arrow"])
def test_standalone_note_crossing_native_line_ink_is_reported(kind):
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    state = _note_line_state(kind)
    original = copy.deepcopy(state)
    with offscreen_canvas(state, command="test-note-line") as (canvas, service):
        before = service.snapshot_state()
        note = canvas.runtime_state.note_items()[0]
        _center_note_ink(note, QPointF(0, 0))
        report = check_canvas_layout(canvas)
        matches = [w for w in report["warnings"] if w["code"] == "text-arrow-overlap"]
        assert len(matches) == 1
        assert matches[0]["items"] == [
            {"kind": "note", "index": 0},
            {"kind": "arrow", "index": 0},
        ]
        assert state == original
        # Inspection itself does not modify persisted geometry.
        after_move = service.snapshot_state()
        assert check_canvas_layout(canvas) == report
        assert service.snapshot_state() == after_move
        assert before["arrows"] == after_move["arrows"]
        note.moveBy(0, 25)
        assert check_canvas_layout(canvas)["counts"]["text-arrow-overlap"] == 0


@pytest.mark.parametrize("target", ["note", "arrow"])
@pytest.mark.parametrize("hidden_by", ["visibility", "opacity", "color"])
def test_note_arrow_collision_ignores_hidden_paint(target, hidden_by):
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    with offscreen_canvas(_note_line_state(), command="test-note-hidden") as (
        canvas,
        _,
    ):
        note = canvas.runtime_state.note_items()[0]
        arrow = canvas.runtime_state.arrow_items()[0]
        _center_note_ink(note, QPointF(0, 0))
        assert check_canvas_layout(canvas)["counts"]["text-arrow-overlap"] == 1
        item = note if target == "note" else arrow
        if hidden_by == "visibility":
            item.setVisible(False)
        elif hidden_by == "opacity":
            item.setOpacity(0)
        elif target == "note":
            item.setDefaultTextColor(Qt.GlobalColor.transparent)
        else:
            pen = item.pen()
            pen.setColor(Qt.GlobalColor.transparent)
            item.setPen(pen)
        assert check_canvas_layout(canvas)["counts"]["text-arrow-overlap"] == 0


def test_note_in_actual_arrow_dash_gap_is_clear():
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    with offscreen_canvas(_note_line_state(), command="test-note-dash-gap") as (
        canvas,
        _,
    ):
        note = canvas.runtime_state.note_items()[0]
        note.setScale(0.03)
        _center_note_ink(note, QPointF(7, 0))
        arrow = canvas.runtime_state.arrow_items()[0]
        path = QPainterPath(QPointF(0, 0))
        path.lineTo(80, 0)
        arrow.setPath(path)
        pen = QPen(Qt.GlobalColor.black)
        pen.setWidthF(1)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        pen.setDashPattern([2, 10])
        arrow.setPen(pen)
        assert arrow.shape().contains(QPointF(7, 0))
        assert check_canvas_layout(canvas)["counts"]["text-arrow-overlap"] == 0
        pen.setStyle(Qt.PenStyle.SolidLine)
        arrow.setPen(pen)
        assert check_canvas_layout(canvas)["counts"]["text-arrow-overlap"] == 1


def test_arrow_in_glyph_hole_and_adjacent_leader_are_clear():
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.ui.canvas.graphics_items import note_paint_scene_path

    with offscreen_canvas(_note_line_state(), command="test-glyph-hole") as (canvas, _):
        note = canvas.runtime_state.note_items()[0]
        note.setPlainText("O")
        note.setFont(QFont("Arial", 40))
        _center_note_ink(note, QPointF(0, 0))
        ink = note_paint_scene_path(note)
        assert not ink.contains(QPointF(0, 0))
        arrow = canvas.runtime_state.arrow_items()[0]
        path = QPainterPath(QPointF(-1, 0))
        path.lineTo(1, 0)
        arrow.setPath(path)
        assert check_canvas_layout(canvas)["counts"]["text-arrow-overlap"] == 0
        # A leader terminates before the ink; its own label padding is immaterial.
        edge = ink.boundingRect().right()
        path = QPainterPath(QPointF(edge + 3, 0))
        path.lineTo(edge + 30, 0)
        arrow.setPath(path)
        assert check_canvas_layout(canvas)["counts"]["text-arrow-overlap"] == 0
        arrow.moveBy(-5, 0)
        assert check_canvas_layout(canvas)["counts"]["text-arrow-overlap"] == 1


def test_note_built_in_underline_is_not_a_separate_arrow():
    note = QGraphicsTextItem()
    note.setHtml('<span style="text-decoration:underline">number 12</span>')
    scene = QGraphicsScene()
    scene.addItem(note)
    canvas = _canvas(notes=[note], shapes=[], sheet=QRectF(-100, -100, 500, 500))
    assert check_canvas_layout(canvas)["ok"] is True


@pytest.mark.parametrize(
    "budget",
    [
        "MAX_INTERSECTION_ELEMENTS",
        "MAX_INTERSECTION_COMPLEXITY",
        "MAX_TOTAL_PATH_ELEMENTS",
    ],
)
def test_collision_path_complexity_rejects_before_reporting_warnings(
    monkeypatch, budget
):
    from chemvas.ui.export import layout_qa_service

    scene = QGraphicsScene()
    notes = [QGraphicsTextItem("same ink"), QGraphicsTextItem("same ink")]
    for note in notes:
        scene.addItem(note)
    canvas = _canvas(notes=notes, shapes=[], sheet=QRectF(-100, -100, 500, 500))
    assert check_canvas_layout(canvas)["counts"]["text-text-overlap"] == 1
    monkeypatch.setattr(layout_qa_service, budget, 1)
    with pytest.raises(ValueError, match="layout .*limit"):
        check_canvas_layout(canvas)
    assert check_canvas_layout(canvas, sheet_only=True)["ok"] is True


def test_extreme_dash_expansion_is_refused_before_native_stroking(monkeypatch):
    from chemvas.ui.export import layout_qa_service

    path = QPainterPath(QPointF(0, 0))
    path.lineTo(1_000_000, 0)
    pen = QPen(Qt.GlobalColor.black)
    pen.setWidthF(1)
    pen.setDashPattern([1, 1])

    class NoExpansion:
        def setWidth(self, value):
            pass

        def setCapStyle(self, value):
            pass

        def setJoinStyle(self, value):
            pass

        def createStroke(self, path):
            raise AssertionError("native allocation occurred before budget validation")

    monkeypatch.setattr(layout_qa_service, "QPainterPathStroker", NoExpansion)
    with pytest.raises(ValueError, match="layout dashed-stroke limit"):
        layout_qa_service._stroke_path(path, pen)


def test_standalone_note_does_not_become_a_molecular_bond_label():
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.features.document_composition import compose_document_state

    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "C", "x": -40.0, "y": 0.0},
                {"id": 1, "element": "C", "x": 40.0, "y": 0.0},
            ],
            "bonds": [{"a": 0, "b": 1, "order": 1}],
            "notes": [{"text": "H", "x": 0.0, "y": 0.0}],
        }
    )
    with offscreen_canvas(state, command="test-note-bond-category") as (canvas, _):
        _center_note_ink(canvas.runtime_state.note_items()[0], QPointF(0, 0))
        assert check_canvas_layout(canvas)["ok"] is True


@pytest.mark.parametrize(
    ("third_x", "code"), [(20, "bond-bond-overlap"), (-20, "hidden-carbon")]
)
def test_same_ray_or_straight_implicit_single_bonds(third_x, code):
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.features.document_composition import compose_document_state

    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": i, "element": "C", "x": x, "y": x / 2}
                for i, x in enumerate((0, 40, third_x))
            ],
            "bonds": [{"a": 1, "b": 0, "order": 1}, {"a": 0, "b": 2, "order": 1}],
        }
    )
    with offscreen_canvas(state, command="test-ray") as (canvas, _):
        report = check_canvas_layout(canvas)
        assert report["counts"][code] == 1
        assert not report["ok"]
        assert check_canvas_layout(canvas, sheet_only=True)["ok"]


def test_qa_reports_bonds_without_a_painted_path_even_if_items_are_absent():
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    state = _molecular_state()
    with offscreen_canvas(state, command="test-empty-path") as (canvas, _):
        line = canvas.runtime_state.bond_graphics_state.bond_items[0][0]
        line.setLine(0, 0, 0, 0)
        for i in range(2):
            if i:
                canvas.runtime_state.bond_graphics_state.bond_items.clear()
            report = check_canvas_layout(canvas)
            assert report["counts"]["invisible-bond"] == 1
            assert report["warnings"][0]["items"] == [
                {"kind": "bond", "atom_ids": [0, 1]}
            ]
            assert check_canvas_layout(canvas, sheet_only=True)["ok"]


@pytest.mark.parametrize("connected", [True, False])
def test_coincident_atoms_in_existing_document_are_diagnosed(connected):
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    state = _molecular_state()
    state["model"]["atoms"][1].update(x=-40.0 if connected else 0.0)
    with offscreen_canvas(state, command="test-coincident") as (canvas, _):
        report = check_canvas_layout(canvas)
        assert report["counts"]["coincident-atoms"] == 1
        if connected:
            assert report["counts"]["zero-length-bond"] == 1
            assert report["counts"]["invisible-bond"] == 0
        assert check_canvas_layout(canvas, sheet_only=True)["ok"]


@pytest.mark.parametrize("style", ["wedge", "bold_center", "bold_in", "bold_out"])
@pytest.mark.parametrize(("x", "y"), [(12, 0), (8, 8)])
def test_fully_clipped_bond_polygons_have_no_visible_area(style, x, y):
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas
    from chemvas.features.document_composition import compose_document_state

    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "O", "x": 0, "y": 0},
                {"id": 1, "element": "O", "x": x, "y": y},
            ],
            "bonds": [{"a": 0, "b": 1, "order": 1, "style": style}],
        }
    )
    with offscreen_canvas(state, command="test-polygon") as (canvas, _):
        counts = check_canvas_layout(canvas)["counts"]
        assert counts["invisible-bond"] == 1
        assert counts["obscured-bond"] == 0
        assert counts["outside-sheet"] == 0


def _composed(atoms, bonds):
    from chemvas.features.document_composition import compose_document_state

    return compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": atoms,
            "bonds": bonds,
        }
    )


def _report(state, command):
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    with offscreen_canvas(state, command=command) as (canvas, _):
        return check_canvas_layout(canvas), check_canvas_layout(canvas, sheet_only=True)


def _assert_shape(warning):
    assert warning["severity"] == "warning"
    assert len(warning["bounds"]) == 4
    assert all(isinstance(v, float) and math.isfinite(v) for v in warning["bounds"])
    for item in warning["items"]:
        assert item["kind"] in {"atom", "bond"}
        ids = [item["id"]] if item["kind"] == "atom" else item["atom_ids"]
        assert all(type(i) is int for i in ids)
        if item["kind"] == "bond":
            assert ids == sorted(ids) and len(ids) == 2


def _labelled_bond(label, side, style="single", *, reverse=False, explicit=True):
    """The reported case: C(0,0), a label at 30 degrees, and C(0,20)."""
    x = 17.32 if side == "right" else -17.32
    label_atom = {"id": 1, "element": label, "x": x, "y": -10.0}
    if explicit:
        label_atom["explicit_label"] = True
    atoms = [
        {"id": 0, "element": "C", "x": 0.0, "y": 0.0},
        label_atom,
        {"id": 2, "element": "C", "x": 0.0, "y": 20.0},
    ]
    a, b = (1, 0) if reverse else (0, 1)
    bonds = [
        {"a": a, "b": b, "order": 1, "style": style},
        {"a": 0, "b": 2, "order": 1},
    ]
    return _composed(atoms, bonds)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("side", "style"),
    [
        ("left", "wedge"),
        ("left", "hash"),
        ("left", "single"),
        ("left", "hash_plain"),
        ("left", "wavy"),
        ("right", "wedge"),
        ("right", "hash"),
    ],
)
def test_label_that_hides_its_own_bond_is_obscured(side, style, reverse):
    report, sheet = _report(
        _labelled_bond("NH2", side, style, reverse=reverse), "test-obscured"
    )
    assert report["counts"]["obscured-bond"] == report["warning_count"] == 1
    assert report["counts"]["invisible-bond"] == 0
    (warning,) = report["warnings"]
    assert warning["items"] == [
        {"kind": "atom", "id": 1},
        {"kind": "bond", "atom_ids": [0, 1]},
    ]
    _assert_shape(warning)
    left = -17.32 if side == "left" else 0.0
    assert warning["bounds"] == pytest.approx([left, -10.0, 17.32, 10.0])
    assert "H2N or HO" in warning["message"] and "lengthen" in warning["message"]
    assert sheet["ok"] and sheet["counts"] == {"outside-sheet": 0}


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("style", ["single", "wedge"])
@pytest.mark.parametrize("label", ["OMe", "MeO", "HO", "H2N", "CF3", "CO2H"])
def test_anchored_labels_at_default_length_are_not_obscured(
    label, style, side, reverse
):
    report, _ = _report(
        _labelled_bond(label, side, style, reverse=reverse), "test-anchored"
    )
    assert report["ok"], report["warnings"]


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("label", ["NH2", "OH"])
def test_automatic_hydride_labels_are_not_obscured(label, side):
    report, _ = _report(
        _labelled_bond(label, side, "wedge", explicit=False), "test-hydride"
    )
    assert report["ok"], report["warnings"]


def test_label_painted_outside_its_ring_is_not_obscured():
    from chemvas.features.document_composition import compose_document_state

    radius = 10 / math.sin(math.pi / 8)
    atoms = [
        {
            "id": index,
            "element": "C",
            "x": radius * math.cos(index * math.pi / 4),
            "y": radius * math.sin(index * math.pi / 4),
        }
        for index in range(8)
    ]
    atoms.append({"id": 8, "element": "OH", "x": radius - 20, "y": 0})
    bonds = [{"a": index, "b": (index + 1) % 8, "order": 1} for index in range(8)]
    bonds.append({"a": 0, "b": 8, "order": 1})
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 2,
            "atoms": atoms,
            "bonds": bonds,
        }
    )
    report, _ = _report(state, "test-moved")
    assert report["counts"]["obscured-bond"] == 0, report["warnings"]


@pytest.mark.parametrize("side", ["left", "right"])
def test_dotted_bond_under_a_label_is_not_obscured(side):
    report, _ = _report(_labelled_bond("NH2", side, "dotted"), "test-dotted")
    assert report["ok"], report["warnings"]


@pytest.mark.parametrize("angle", [0, 30, 90])
@pytest.mark.parametrize(
    ("first", "second", "order"),
    [
        ({"element": "N"}, {"element": "O"}, 1),
        ({"element": "S"}, {"element": "O"}, 2),
        ({"element": "C", "isotope": 13}, {"element": "O", "isotope": 18}, 2),
        ({"element": "N"}, {"element": "N"}, 1),
        ({"element": "N"}, {"element": "N"}, 3),
        ({"element": "P"}, {"element": "O"}, 1),
        ({"element": "C", "isotope": 13}, {"element": "C"}, 1),
        ({"element": "D"}, {"element": "C"}, 1),
    ],
)
def test_bonds_between_two_labels_are_not_obscured(first, second, order, angle):
    radians = math.radians(angle)
    atoms = [
        {"id": 0, "x": 0.0, "y": 0.0, "explicit_label": True, **first},
        {
            "id": 1,
            "x": 20 * math.cos(radians),
            "y": -20 * math.sin(radians),
            "explicit_label": True,
            **second,
        },
    ]
    report, _ = _report(
        _composed(atoms, [{"a": 0, "b": 1, "order": order}]), "test-two-labels"
    )
    assert report["ok"], report["warnings"]


def _star(element, orders, *, styles=None, center=None, ligands=None):
    atoms = [{"id": 0, "element": element, "x": 0.0, "y": 0.0, **(center or {})}]
    bonds = []
    for index, order in enumerate(orders, start=1):
        angle = 2 * math.pi * index / len(orders)
        ligand = (ligands or {}).get(index, {"element": "C"})
        atoms.append(
            {
                "id": index,
                "x": 20 * math.cos(angle),
                "y": 20 * math.sin(angle),
                **ligand,
            }
        )
        bond = {"a": 0, "b": index, "order": order}
        if styles and index in styles:
            bond["style"] = styles[index]
        bonds.append(bond)
    return _composed(atoms, bonds)


@pytest.mark.parametrize(
    "state",
    [
        pytest.param(
            lambda: _star(
                "C",
                [2, 2, 3],
                ligands={1: {"element": "O"}, 2: {"element": "O"}, 3: {"element": "N"}},
            ),
            id="bond-orders-7",
        ),
        pytest.param(lambda: _star("C", [1] * 5), id="five-single"),
        pytest.param(
            lambda: _star("N", [1] * 4, center={"formal_charge": -1}),
            id="charged",
        ),
    ],
)
def test_overvalent_atoms_reuse_the_editor_policy(state):
    report, sheet = _report(state(), "test-overvalent")
    assert report["counts"]["overvalent-atom"] == report["warning_count"] == 1
    (warning,) = report["warnings"]
    assert warning["items"] == [{"kind": "atom", "id": 0}]
    assert warning["bounds"] == [0.0, 0.0, 0.0, 0.0]
    _assert_shape(warning)
    assert sheet["ok"]


@pytest.mark.parametrize(
    "state",
    [
        pytest.param(lambda: _star("C", [1] * 4), id="tetravalent"),
        pytest.param(
            lambda: _star("C", [1] * 5, styles={5: "dotted"}), id="dotted-partial"
        ),
        pytest.param(
            lambda: _star("C", [1] * 5, center={"radical_electrons": 1}),
            id="radical",
        ),
        pytest.param(
            lambda: _star("N", [1] * 4, center={"formal_charge": 1}),
            id="ammonium",
        ),
        pytest.param(
            lambda: _star(
                "S", [1] * 6, ligands={i: {"element": "F"} for i in range(7)}
            ),
            id="hypervalent",
        ),
        pytest.param(
            lambda: _star("C", [1] * 5, ligands={5: {"element": "Pd"}}),
            id="metal",
        ),
        pytest.param(
            # An explicit NH2 label is an alias to the valence policy, which
            # leaves its neighbor unassessed.
            lambda: _star(
                "C",
                [2, 2, 2, 1],
                ligands={
                    1: {"element": "O"},
                    2: {"element": "O"},
                    3: {"element": "N"},
                    4: {"element": "NH2", "explicit_label": True},
                },
            ),
            id="alias-neighbor",
        ),
    ],
)
def test_overvalence_keeps_conservative_exemptions(state):
    report, _ = _report(state(), "test-valence-exempt")
    assert report["counts"]["overvalent-atom"] == 0, report["warnings"]


def _zigzag(lengths, *, styles=None, start=(0.0, 0.0), first_id=0):
    x, y = start
    atoms = [{"id": first_id, "element": "C", "x": x, "y": y}]
    bonds = []
    for index, length in enumerate(lengths):
        angle = math.radians(30 if index % 2 == 0 else -30)
        x, y = x + length * math.cos(angle), y + length * math.sin(angle)
        atoms.append({"id": first_id + index + 1, "element": "C", "x": x, "y": y})
        bond = {"a": first_id + index, "b": first_id + index + 1, "order": 1}
        if styles and index in styles:
            bond["style"] = styles[index]
        bonds.append(bond)
    return atoms, bonds


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("lengths", "pair", "ratio"),
    [
        ([20, 20, 47, 20, 20, 20], [2, 3], "2.35"),
        ([20, 20, 20, 20, 47], [4, 5], "2.35"),
        ([20, 20, 20, 20, 7], [4, 5], "0.35"),
    ],
)
def test_uneven_bond_length_is_reported_against_the_median(
    lengths, pair, ratio, reverse
):
    atoms, bonds = _zigzag(lengths)
    if reverse:
        bonds = [{**bond, "a": bond["b"], "b": bond["a"]} for bond in bonds]
    report, sheet = _report(_composed(atoms, bonds), "test-uneven")
    assert report["counts"]["uneven-bond-length"] == report["warning_count"] == 1
    (warning,) = report["warnings"]
    assert warning["items"] == [{"kind": "bond", "atom_ids": pair}]
    _assert_shape(warning)
    assert f"{ratio} times the median length 20.0" in warning["message"]
    assert sheet["ok"]


def test_isolated_ring_with_a_dragged_atom_reports_both_bonds_in_order():
    atoms = [
        {
            "id": i,
            "element": "C",
            "x": 60.0 if i == 0 else 20 * math.cos(math.radians(60 * i)),
            "y": 20 * math.sin(math.radians(60 * i)),
        }
        for i in range(6)
    ]
    bonds = [{"a": i, "b": (i + 1) % 6, "order": 1} for i in range(6)]
    report, _ = _report(_composed(atoms, bonds), "test-ring-uneven")
    warnings = [w for w in report["warnings"] if w["code"] == "uneven-bond-length"]
    assert [w["items"] for w in warnings] == [
        [{"kind": "bond", "atom_ids": [0, 1]}],
        [{"kind": "bond", "atom_ids": [0, 5]}],
    ]


def _ring(lengths_per_side, *, first_id=0):
    """A closed polygon whose sides are scaled independently."""
    count = len(lengths_per_side)
    atoms, x, y = [], 0.0, 0.0
    for index, length in enumerate(lengths_per_side):
        atoms.append({"id": first_id + index, "element": "C", "x": x, "y": y})
        angle = 2 * math.pi * index / count
        x, y = x + length * math.cos(angle), y + length * math.sin(angle)
    bonds = [
        {"a": first_id + i, "b": first_id + (i + 1) % count, "order": 1}
        for i in range(count)
    ]
    return atoms, bonds


def _silent_length_cases():
    two_scales = _zigzag([20] * 6)
    larger = _zigzag([50] * 6, start=(0.0, 150.0), first_id=7)
    octagon = [
        {
            "id": i,
            "element": "C",
            "x": 26.13 * math.cos(math.pi * i / 4),
            "y": 26.13 * math.sin(math.pi * i / 4),
        }
        for i in range(8)
    ]
    bridged = [{"a": i, "b": (i + 1) % 8, "order": 1} for i in range(8)]
    bridged.append({"a": 0, "b": 4, "order": 1})
    boat = [(10.0, 12.5), (-10.0, 12.5), (-25.0, -12.5)]
    boat += [(-6.0, -5.5), (6.0, -5.5), (25.0, -12.5)]
    # A 12-membered ring drawn as a long oval.
    macro_lengths = [50, 20, 20, 20, 20, 20, 50, 20, 20, 20, 20, 20]
    return {
        "ratio-2.0": _zigzag([20, 20, 20, 20, 40]),
        "ratio-0.45": _zigzag([20, 20, 20, 20, 9]),
        "too-few-bonds": _zigzag([20, 20, 47, 20]),
        "dotted": _zigzag([20, 20, 47, 20, 20, 20], styles={2: "dotted"}),
        "two-scales": (two_scales[0] + larger[0], two_scales[1] + larger[1]),
        "bridged": (octagon, bridged),
        "boat": (
            [
                {"id": i, "element": "C", "x": x, "y": y}
                for i, (x, y) in enumerate(boat)
            ],
            [{"a": i, "b": (i + 1) % 6, "order": 1} for i in range(6)],
        ),
        "macrocycle": _ring(macro_lengths),
        "cyclopropane": _ring([20, 20, 20]),
    }


@pytest.mark.parametrize("name", list(_silent_length_cases()))
def test_uneven_bond_length_is_conservative(name):
    atoms, bonds = _silent_length_cases()[name]
    report, _ = _report(_composed(atoms, bonds), "test-length-silent")
    assert report["counts"]["uneven-bond-length"] == 0, report["warnings"]


def test_perspective_projection_is_exempt_from_bond_lengths():
    from chemvas.bootstrap.document_cli_shared import offscreen_canvas

    atoms, bonds = _zigzag([20, 20, 47, 20, 20, 20])
    with offscreen_canvas(_composed(atoms, bonds), command="test-3d") as (canvas, _):
        assert check_canvas_layout(canvas)["counts"]["uneven-bond-length"] == 1
        coords = canvas.render_context.state.atom_coords_3d_state.atom_coords_3d
        coords[3] = (0.0, 0.0, 10.0)
        assert check_canvas_layout(canvas)["counts"]["uneven-bond-length"] == 0


def test_prevalidated_collision_entries_still_enforce_path_count(monkeypatch):
    from chemvas.ui.export import layout_spatial

    scene = QGraphicsScene()
    notes = [QGraphicsTextItem("A"), QGraphicsTextItem("B")]
    for note in notes:
        scene.addItem(note)
    canvas = _canvas(notes=notes, shapes=[], sheet=QRectF(-100, -100, 500, 500))
    monkeypatch.setattr(layout_spatial, "MAX_COLLISION_PATHS", 1)
    with pytest.raises(ValueError, match="layout path-count limit of 1"):
        check_canvas_layout(canvas)
