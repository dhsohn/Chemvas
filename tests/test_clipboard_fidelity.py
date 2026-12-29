from __future__ import annotations

import gc
import json
import math
import os
import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

import pytest

from chemvas.domain.document.schema import CLIPBOARD_SELECTION_VERSION
from chemvas.ui.canvas.canvas_scene_items_state import require_scene_record_id

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chemvas.ui.canvas.canvas_document_state import snapshot_canvas_document_state
from chemvas.ui.canvas.canvas_group_state import register_group_for
from chemvas.ui.canvas.input_view_access import set_zoom_for
from chemvas.ui.molecule.structure_mutation_access import add_bond_for
from chemvas.ui.scene.scene_clipboard_controller import SceneClipboardController
from chemvas.ui.scene.scene_clipboard_copy_service import (
    copy_selection_to_clipboard_for_canvas,
)
from chemvas.ui.scene.scene_decoration_access import add_mark_for_atom_for
from chemvas.ui.selection.selection_queries import (
    selected_ids_for,
    selection_items_for_copy_for,
)
from tests.canvas_factory import build_canvas_view


@pytest.fixture(scope="module", autouse=True)
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


@pytest.fixture
def canvas(app):
    view = build_canvas_view()
    yield view
    view.close()
    view.deleteLater()
    app.processEvents()


def _copy(canvas):
    clipboard = Mock()
    assert copy_selection_to_clipboard_for_canvas(
        canvas,
        clipboard=clipboard,
        payload_provider=SceneClipboardController(
            canvas
        ).selection_payload_for_clipboard,
    )
    return clipboard.setMimeData.call_args.args[0]


def _image_bytes(image):
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return image.constBits().asstring(image.sizeInBytes())


def _ring(canvas):
    points = [
        (40 * math.cos(i * math.pi / 3), 40 * math.sin(i * math.pi / 3))
        for i in range(6)
    ]
    ids = [
        canvas.services.canvas_atom_mutation_service.add_atom("C", x, y)
        for x, y in points
    ]
    for i in range(6):
        bond_id = add_bond_for(canvas, ids[i], ids[(i + 1) % 6], 1 + i % 2)
        canvas.bond_renderer.add_bond_graphics(bond_id)
    fill = canvas.services.scene_item_controller.create_scene_item_from_state(
        {
            "points": points,
            "atom_ids": ids,
            "color": "#aaccff",
            "alpha": 0.3,
            "kind": "ring",
        }
    )
    return ids, fill


@pytest.mark.parametrize(
    "edges, atom_count, orders",
    [((0,), 2, [1]), ((0, 2), 4, [1, 2, 1]), ((0, 2, 4), 6, [1, 2, 1, 2, 1, 2])],
)
def test_selected_ring_bonds_export_the_same_structure_as_copy(
    canvas, tmp_path, edges, atom_count, orders
):
    from chemvas.core.molfile import read_molfile

    ids, _ = _ring(canvas)
    extra = canvas.services.canvas_atom_mutation_service.add_atom("Cl", 85, 0)
    branch = add_bond_for(canvas, ids[0], extra)
    canvas.bond_renderer.add_bond_graphics(branch)
    for edge in edges:
        canvas.runtime_state.bond_graphics_state.bond_items.get(edge, [])[
            0
        ].setSelected(True)
    payload = SceneClipboardController(canvas).selection_payload_for_clipboard()
    path = tmp_path / "selection.mol"
    canvas.services.canvas_document_session_service.export_mol(
        str(path), selected_only=True
    )
    model = read_molfile(path)
    assert len(model.atoms) == atom_count
    assert [bond.order for bond in model.bonds] == orders
    assert [(bond.a, bond.b, bond.order) for bond in model.bonds] == [
        (bond["a"], bond["b"], bond["order"]) for bond in payload["bonds"]
    ]
    assert selected_ids_for(canvas) == (set(), set(edges))


def test_atom_only_selection_copies_induced_bonds_and_complete_ring(canvas, tmp_path):
    ids, fill = _ring(canvas)
    # A neighbouring branch and its annotation must not expand this to a component.
    extra = canvas.services.canvas_atom_mutation_service.add_atom("O", 85, 0)
    external_bond = add_bond_for(canvas, ids[0], extra)
    canvas.bond_renderer.add_bond_graphics(external_bond)
    external_mark = add_mark_for_atom_for(canvas, extra, QPointF(95, -10), kind="minus")
    for atom_id in ids:
        canvas.runtime_state.atom_graphics_state.atom_dots[atom_id].setSelected(True)
    original = snapshot_canvas_document_state(canvas)
    selected = set(canvas.scene().selectedItems())
    items = selection_items_for_copy_for(canvas)
    assert fill in items
    assert all(
        item in items
        for bond_id in range(6)
        for item in canvas.runtime_state.bond_graphics_state.bond_items.get(bond_id, [])
    )
    assert external_mark not in items
    assert all(
        item not in items
        for item in canvas.runtime_state.bond_graphics_state.bond_items.get(
            external_bond, []
        )
    )
    mime = _copy(canvas)
    image = mime.imageData()
    assert any(_image_bytes(image)[3::4])
    assert mime.hasFormat("image/svg+xml") and mime.hasFormat("application/pdf")
    payload = SceneClipboardController(canvas).selection_payload_for_clipboard()
    assert [len(payload[key]) for key in ("atoms", "bonds", "rings", "marks")] == [
        6,
        6,
        1,
        0,
    ]
    service = canvas.services.canvas_document_session_service
    for fmt in ("svg", "png", "pdf"):
        output = tmp_path / f"selection.{fmt}"
        service.export_figure(str(output), fmt=fmt, scope="selection")
        assert output.stat().st_size > 100
    assert snapshot_canvas_document_state(canvas) == original
    assert set(canvas.scene().selectedItems()) == selected


def test_bond_selection_copies_bound_charge_but_mark_only_stays_independent(canvas):
    carbon = canvas.services.canvas_atom_mutation_service.add_atom("C", 0, 0)
    oxygen = canvas.services.canvas_atom_mutation_service.add_atom("O", 40, 0)
    bond = add_bond_for(canvas, carbon, oxygen)
    canvas.bond_renderer.add_bond_graphics(bond)
    mark = add_mark_for_atom_for(canvas, oxygen, QPointF(52, -12), kind="minus")
    canvas.runtime_state.bond_graphics_state.bond_items.get(bond, [])[0].setSelected(
        True
    )
    assert mark in selection_items_for_copy_for(canvas)
    mime = _copy(canvas)
    marked = mime.imageData()
    mark.setVisible(False)
    unmarked = _copy(canvas).imageData()
    mark.setVisible(True)
    assert _image_bytes(marked) != _image_bytes(unmarked)
    controller = SceneClipboardController(canvas)
    assert len(controller.selection_payload_for_clipboard()["marks"]) == 1
    canvas.scene().clearSelection()
    mark.setSelected(True)
    assert selection_items_for_copy_for(canvas) == [mark]
    payload = controller.selection_payload_for_clipboard()
    assert not payload["atoms"] and not payload["bonds"]
    assert payload["marks"][0]["atom_id"] is None


def test_note_copy_matches_deselected_render_without_changing_note(canvas):
    note = canvas.services.scene_item_controller.create_scene_item_from_state(
        {"text": "Scheme 1", "x": 10, "y": 10, "kind": "note"}
    )
    note.setSelected(True)
    text, html = note.toPlainText(), note.toHtml()
    selected_image = _copy(canvas).imageData()
    note.setSelected(False)
    canvas.runtime_state.selection_state.selected_notes = [note]
    unselected_image = _copy(canvas).imageData()
    assert selected_image.size() == unselected_image.size()
    assert _image_bytes(selected_image) == _image_bytes(unselected_image)
    assert (note.toPlainText(), note.toHtml()) == (text, html)
    assert not note._outline_mode


@pytest.mark.parametrize("border", [True, False], ids=["border-off", "fill-at-zero"])
def test_only_painted_note_boxes_expand_copy_and_figure_bounds(canvas, border):
    note = canvas.services.scene_item_controller.create_scene_item_from_state(
        {"text": "1a  92%", "x": 10, "y": 10, "kind": "note"}
    )
    note.setSelected(True)
    session = canvas.services.canvas_document_session_service

    def dimensions():
        selection = session.plan_figure_export(scope="selection", sizing="col1")
        sheet = session.plan_figure_export(scope="sheet", sizing="col1")
        assert selection == sheet
        mime = _copy(canvas)
        svg = ET.fromstring(bytes(mime.data("image/svg+xml")))
        return selection, mime.imageData().size(), svg.attrib["viewBox"]

    plain = dimensions()
    style = canvas.services.style_controller
    style.set_note_appearance(
        {
            "note_padding": 26.0,
            "note_border_enabled": border,
            "note_box_enabled": not border,
            "note_box_alpha": 0.5,
        }
    )
    decorated = dimensions()
    assert decorated[0].source_w > plain[0].source_w
    assert decorated[1].width() > plain[1].width()
    assert decorated[2] != plain[2]
    style.set_note_appearance({"note_border_enabled": False, "note_box_alpha": 0.0})
    assert dimensions() == plain


@pytest.mark.parametrize("x", [200, 11_000])
def test_unpainted_shape_preserves_copy_bounds_and_native_payload(canvas, x):
    _ring(canvas)
    assert canvas.services.selection.select_all()
    original = _copy(canvas).imageData()
    canvas.services.scene_decoration_service.add_shape(
        QRectF(x, -60, 80, 120), shape_kind="rect", stroke_style="none"
    )
    assert canvas.services.selection.select_all()
    mime = _copy(canvas)
    assert mime.imageData() == original
    payload = json.loads(bytes(mime.data(canvas.CLIPBOARD_SELECTION_MIME)))
    (shape,) = payload["scene_items"]
    assert shape["kind"] == "shape" and shape["stroke_style"] == "none"


@pytest.mark.parametrize("paint", ["outline", "fill"])
def test_unpainted_shape_can_be_copied_alone_and_painted(canvas, paint):
    services = canvas.services
    shape = services.scene_decoration_service.add_shape(
        QRectF(200, -60, 80, 120), shape_kind="rect", stroke_style="none"
    )
    shape.setSelected(True)
    assert services.scene_clipboard_controller.copy_selection_to_clipboard()
    assert services.scene_clipboard_controller.paste_selection_from_clipboard()
    (pasted,) = canvas.scene().selectedItems()
    assert pasted is not shape and pasted.data(0) == "shape"
    if paint == "outline":
        services.tool_mode_controller.set_shape_stroke("solid")
    else:
        services.canvas_color_mutation_service.apply_color_to_item(
            pasted, QColor("red")
        )
    image = _copy(canvas).imageData()
    assert any(_image_bytes(image)[3::4])
    assert services.selection.select_all()
    assert _copy(canvas).imageData() == image


def test_qt_rubber_band_note_copy_omits_selection_frame(canvas, app):
    note = canvas.services.scene_item_controller.create_scene_item_from_state(
        {"text": "Scheme 1", "x": 10, "y": 10, "kind": "note"}
    )
    canvas.services.tool_mode_controller.set_tool("select")
    canvas.resize(700, 500)
    canvas.show()
    canvas.centerOn(note.sceneBoundingRect().center())
    app.processEvents()
    rect = note.sceneBoundingRect().adjusted(-15, -15, 15, 15)
    start, end = (
        canvas.mapFromScene(rect.topLeft()),
        canvas.mapFromScene(rect.bottomRight()),
    )
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end, delay=10)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert note.isSelected()
    selected_image = _copy(canvas).imageData()
    note.setSelected(False)
    canvas.runtime_state.selection_state.selected_notes = [note]
    assert _image_bytes(selected_image) == _image_bytes(_copy(canvas).imageData())


def test_copy_failure_restores_visibility_and_outline_and_keeps_clipboard(canvas):
    ids, _ = _ring(canvas)
    carbon = canvas.runtime_state.atom_graphics_state.atom_dots[ids[0]]
    carbon.setSelected(True)
    note = canvas.services.scene_item_controller.create_scene_item_from_state(
        {"text": "Scheme 1", "x": 10, "y": 10, "kind": "note"}
    )
    other = canvas.services.scene_item_controller.create_scene_item_from_state(
        {"text": "not selected", "x": 10, "y": 100, "kind": "note"}
    )
    note.setSelected(True)
    clipboard = Mock()
    state = snapshot_canvas_document_state(canvas)
    items = set(canvas.scene().items())
    with patch(
        "chemvas.ui.scene.scene_clipboard_copy_service.build_clipboard_mime_data",
        side_effect=ValueError("renderer failed"),
    ):
        with pytest.raises(ValueError, match="renderer failed"):
            copy_selection_to_clipboard_for_canvas(
                canvas,
                clipboard=clipboard,
                payload_provider=SceneClipboardController(
                    canvas
                ).selection_payload_for_clipboard,
            )
    assert set(canvas.scene().items()) == items
    assert carbon.isSelected() and note.isSelected() and other.isVisible()
    assert not note._outline_mode
    assert snapshot_canvas_document_state(canvas) == state
    clipboard.setMimeData.assert_not_called()


@pytest.mark.parametrize(
    "indices, visible", [([0], {0}), ([0, 2, 3], {0}), ([1, 3], {1, 3})]
)
def test_carbon_copied_without_its_bonds_is_visible_in_each_format(
    canvas, indices, visible
):
    ids, _ = _ring(canvas)
    for index in indices:
        canvas.runtime_state.atom_graphics_state.atom_dots[ids[index]].setSelected(True)
    before = snapshot_canvas_document_state(canvas)
    original_items = set(canvas.scene().items())
    mime = _copy(canvas)
    encoded = bytes(mime.data(canvas.CLIPBOARD_SELECTION_MIME)).decode()
    payload = json.loads(encoded)
    assert {a["id"] for a in payload["atoms"] if a["explicit_label"]} == visible
    assert mime.hasFormat("image/svg+xml") and mime.hasFormat("application/pdf")
    assert any(_image_bytes(mime.imageData())[3::4])
    assert set(canvas.scene().items()) == original_items
    assert snapshot_canvas_document_state(canvas) == before
    assert selected_ids_for(canvas) == (set(indices), set())

    target = build_canvas_view()
    try:
        assert (
            target.services.scene_clipboard_controller.paste_selection_from_clipboard(
                payload_provider=lambda: (payload, encoded)
            )
        )
        labels = target.runtime_state.atom_graphics_state.atom_items
        assert [label.toPlainText() for label in labels.values()] == ["C"] * len(
            visible
        )
        target.services.history_service.undo()
        assert not target.model.atoms
        target.services.history_service.redo()
        assert len(target.runtime_state.atom_graphics_state.atom_items) == len(visible)
    finally:
        target.close()
        target.deleteLater()


@pytest.mark.parametrize("indices", [(0,), (0, 3), (0, 3, 4)])
def test_figure_selection_includes_carbons_detached_from_the_ring(
    canvas, tmp_path, indices
):
    from chemvas.ui.export.figure_export_service import FigureExportService
    from chemvas.ui.export.reviewed_cdxml_snapshot import canvas_figure_scene

    ids, _ = _ring(canvas)
    for index in indices:
        canvas.runtime_state.atom_graphics_state.atom_dots[ids[index]].setSelected(True)
    session = canvas.services.canvas_document_session_service
    before = session.snapshot_state()
    original_items = set(canvas.scene().items())
    selection = set(canvas.scene().selectedItems())
    sheet = session.plan_figure_export()
    with canvas_figure_scene(canvas, fmt="png", scope="selection") as (context, items):
        preview, plan = FigureExportService(context).preview_figure_export(
            selection=items, scope="selection"
        )
    assert any(_image_bytes(preview)[3::4])
    assert plan.source_x < 40 < plan.source_x + plan.source_w
    assert session.plan_figure_export(scope="selection") == plan
    out = tmp_path / "atom.png"
    assert session.export_figure(str(out), fmt="png", scope="selection") == plan
    image = QImage(str(out))
    assert not image.isNull()
    assert any(_image_bytes(image)[3::4])
    assert session.plan_figure_export() == sheet
    assert set(canvas.scene().items()) == original_items
    assert set(canvas.scene().selectedItems()) == selection
    assert session.snapshot_state() == before


def test_figure_selection_cleans_up_carbon_labels_on_failure(canvas, tmp_path):
    ids, _ = _ring(canvas)
    dot = canvas.runtime_state.atom_graphics_state.atom_dots[ids[0]]
    dot.setSelected(True)
    before = set(canvas.scene().items())
    path = tmp_path / "output.svg"
    path.write_bytes(b"old")
    with (
        patch(
            "chemvas.ui.export.figure_export_service.render_export_plan",
            side_effect=ValueError("render failed"),
        ),
        pytest.raises(ValueError, match="render failed"),
    ):
        canvas.services.canvas_document_session_service.export_figure(
            str(path), scope="selection"
        )
    assert set(canvas.scene().items()) == before
    assert dot.isSelected()
    assert path.read_bytes() == b"old"


def test_copy_leaves_intentionally_hidden_and_marked_carbons_alone(canvas):
    ids, _ = _ring(canvas)
    hidden = canvas.services.canvas_atom_mutation_service.add_atom("C", 100, 0)
    add_mark_for_atom_for(canvas, ids[0], QPointF(50, -10), kind="plus")
    for atom_id in (ids[0], hidden):
        canvas.runtime_state.atom_graphics_state.atom_dots[atom_id].setSelected(True)
    payload = SceneClipboardController(canvas).selection_payload_for_clipboard()
    assert len(payload["marks"]) == 1
    assert not any(a["explicit_label"] for a in payload["atoms"])


def test_copy_distinguishes_radical_dots_from_detached_carbons(canvas):
    ids, _ = _ring(canvas)
    add_mark_for_atom_for(canvas, ids[0], QPointF(50, -10), kind="radical")
    for atom_id in (ids[0], ids[3]):
        canvas.runtime_state.atom_graphics_state.atom_dots[atom_id].setSelected(True)
    mime = _copy(canvas)
    payload = json.loads(bytes(mime.data(canvas.CLIPBOARD_SELECTION_MIME)))
    assert [a["id"] for a in payload["atoms"] if a["explicit_label"]] == [ids[3]]
    assert [(m["mark_kind"], m["atom_id"]) for m in payload["marks"]] == [
        ("radical", ids[0])
    ]
    assert mime.hasFormat("image/svg+xml") and mime.hasFormat("application/pdf")


def test_partial_ring_does_not_copy_whole_fill_or_unselected_atom(canvas):
    ids, fill = _ring(canvas)
    for atom_id in ids[:3]:
        canvas.runtime_state.atom_graphics_state.atom_dots[atom_id].setSelected(True)
    items = selection_items_for_copy_for(canvas)
    assert fill not in items
    assert all(
        canvas.runtime_state.atom_graphics_state.atom_dots[atom_id] not in items
        for atom_id in ids[3:]
    )
    payload = SceneClipboardController(canvas).selection_payload_for_clipboard()
    assert [len(payload[key]) for key in ("atoms", "bonds", "rings")] == [3, 2, 0]
    assert all(
        item in items
        for bond_id in (0, 1)
        for item in canvas.runtime_state.bond_graphics_state.bond_items.get(bond_id, [])
    )


def test_copy_preserves_group_identity_and_explicit_decorations(canvas):
    ids, _ = _ring(canvas)
    note = canvas.services.scene_item_controller.create_scene_item_from_state(
        {"text": "Compound A", "x": -20, "y": 60, "kind": "note"}
    )
    for atom_id in ids:
        canvas.runtime_state.atom_graphics_state.atom_dots[atom_id].setSelected(True)
    note.setSelected(True)
    group_id = register_group_for(
        canvas, set(ids), [require_scene_record_id(item) for item in [note]]
    )
    group = canvas.runtime_state.group_state.groups[group_id]
    controller = SceneClipboardController(canvas)
    payload = controller.selection_payload_for_clipboard()
    original = snapshot_canvas_document_state(canvas)
    assert len(payload["groups"]) == 1 and len(payload["scene_items"]) == 1
    assert note in selection_items_for_copy_for(canvas)
    _copy(canvas)
    assert canvas.runtime_state.group_state.groups[group_id] is group
    assert group.item_ids == [require_scene_record_id(note)] and group.atom_ids == set(
        ids
    )
    assert controller.selection_payload_for_clipboard() == payload
    assert snapshot_canvas_document_state(canvas) == original


def test_paste_keeps_crossing_arrows_in_paint_order_inside_a_group(canvas):
    create = canvas.services.scene_item_controller.create_scene_item_from_state
    bottom = create(
        {"kind": "arrow", "start": (-40, 0), "end": (40, 0), "color": "#ff0000"}
    )
    top = create(
        {"kind": "arrow", "start": (0, -40), "end": (0, 40), "color": "#0000ff"}
    )
    note = create({"kind": "note", "text": "Step", "x": 50, "y": 50})
    register_group_for(
        canvas, set(), [require_scene_record_id(item) for item in (bottom, top, note)]
    )
    canvas.services.selection.select_all()
    controller = canvas.services.scene_clipboard_controller
    # Qt does not guarantee selectedItems() order. Notes have separate selection.
    with patch.object(canvas.scene(), "selectedItems", return_value=[top, bottom]):
        payload = controller.selection_payload_for_clipboard()
    assert controller.paste_selection_from_clipboard(
        payload_provider=lambda: (payload, json.dumps(payload))
    )
    history = canvas.services.history_service
    for replay in (False, True):
        if replay:
            history.undo()
            history.redo()
        copied = canvas.runtime_state.arrow_items()[2:]
        crossing = copied[0].sceneBoundingRect().center()
        assert [
            item.pen().color().name()
            for item in canvas.scene().items(crossing)
            if item in copied
        ] == ["#0000ff", "#ff0000"]
        original, pasted = snapshot_canvas_document_state(canvas)["groups"]
        assert original["items"] == [["arrows", 0], ["arrows", 1], ["notes", 0]]
        assert pasted["items"] == [["arrows", 2], ["arrows", 3], ["notes", 1]]


@pytest.mark.parametrize("kind", ["atom", "mark", "note"])
def test_paste_scrolls_to_offscreen_selection_without_moving_the_copy(
    canvas, app, kind
):
    services = canvas.services
    if kind == "note":
        note = services.scene_item_controller.create_scene_item_from_state(
            {"kind": "note", "text": "Step 1", "x": 0, "y": 0}
        )
        services.selection.select_note(note)
    else:
        atom = services.canvas_atom_mutation_service.add_atom("N", 0, 0)
        mark = add_mark_for_atom_for(canvas, atom, QPointF(12, -12), kind="plus")
        if kind == "atom":
            services.atom_label_service.atom_item_for_id(atom).setSelected(True)
        else:
            mark.setSelected(True)
    canvas.resize(700, 500)
    canvas.show()
    app.processEvents()
    set_zoom_for(canvas, 4)
    canvas.centerOn(260, -160)

    def visible():
        return canvas.mapToScene(canvas.viewport().rect()).boundingRect()

    assert not visible().contains(QPointF(18, 18))
    clipboard = services.scene_clipboard_controller
    assert clipboard.copy_selection_to_clipboard()
    before = snapshot_canvas_document_state(canvas)
    try:
        QTest.keyClick(
            canvas.viewport(), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier
        )
        pasted = snapshot_canvas_document_state(canvas)
        assert pasted != before
        if kind == "atom":
            assert pasted["model"]["atoms"][1]["x"] == 18
            assert pasted["marks"][-1]["atom_id"] == 1
        if kind == "mark":
            assert pasted["marks"][-1]["atom_id"] is None
        items = selection_items_for_copy_for(canvas)
        assert items
        for item in items:
            assert visible().contains(item.sceneBoundingRect())
        services.history_service.undo()
        assert snapshot_canvas_document_state(canvas) == before
        services.history_service.redo()
        assert snapshot_canvas_document_state(canvas) == pasted
        canvas.centerOn(36, 36)
        view = visible()
        assert clipboard.paste_selection_from_clipboard()
        assert visible() == view
    finally:
        app.clipboard().clear()


def test_qt_atom_click_copy_paste_and_undo_keep_images_and_payload_consistent(
    canvas, app
):
    ids, _ = _ring(canvas)
    canvas.services.tool_mode_controller.set_tool("select")
    canvas.resize(700, 500)
    canvas.show()
    canvas.centerOn(0, 0)
    app.processEvents()
    before = snapshot_canvas_document_state(canvas)
    for atom_id in ids:
        point = (
            canvas.runtime_state.atom_graphics_state.atom_dots[atom_id]
            .sceneBoundingRect()
            .center()
        )
        QTest.mouseClick(
            canvas.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ShiftModifier,
            canvas.mapFromScene(point),
        )
    assert selected_ids_for(canvas) == (set(ids), set())
    QTest.keyClick(canvas.viewport(), Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    mime = app.clipboard().mimeData()
    assert mime.hasFormat("image/svg+xml") and mime.hasFormat("application/pdf")
    assert any(_image_bytes(mime.imageData())[3::4])
    assert snapshot_canvas_document_state(canvas) == before
    target = build_canvas_view()
    try:
        target.show()
        app.processEvents()
        QTest.keyClick(
            target.viewport(), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier
        )
        state = snapshot_canvas_document_state(target)
        assert len(state["model"]["atoms"]) == len(state["model"]["bonds"]) == 6
        assert len(state["ring_fills"]) == 1
        history = target.services.history_service
        history.undo()
        assert not snapshot_canvas_document_state(target)["model"]["atoms"]
        history.redo()
        assert snapshot_canvas_document_state(target) == state
    finally:
        target.close()
        target.deleteLater()
        app.clipboard().clear()
        app.processEvents()


def test_batch_paste_rolls_back_partial_index_then_retries(canvas):
    _ring(canvas)
    canvas.services.selection.select_all()
    controller = canvas.services.scene_clipboard_controller
    payload = controller.selection_payload_for_clipboard()
    raw = json.dumps(payload)
    original = snapshot_canvas_document_state(canvas)
    graph = canvas.services.canvas_bond_mutation_service.graph_service
    index = graph.add_bond_index

    def interrupt(bond_id, a, b):
        if bond_id == 7:
            raise RuntimeError("interrupted index update")
        index(bond_id, a, b)

    def paste():
        return controller.paste_selection_from_clipboard(
            payload_provider=lambda: (payload, raw)
        )

    with patch.object(graph, "add_bond_index", side_effect=interrupt):
        with pytest.raises(RuntimeError, match="interrupted index update"):
            paste()
    assert snapshot_canvas_document_state(canvas) == original
    assert graph.bond_id_between(0, 1) == 0
    assert graph.bond_id_between(6, 7) is None
    assert canvas.runtime_state.scene_clipboard_state.paste_count == 0
    assert paste()
    assert graph.bond_id_between(6, 7) == 6
    assert graph.bond_in_cycle(6)
    pasted = snapshot_canvas_document_state(canvas)
    canvas.services.history_service.undo()
    assert snapshot_canvas_document_state(canvas) == original
    canvas.services.history_service.redo()
    assert snapshot_canvas_document_state(canvas) == pasted
    assert graph.bond_in_cycle(6)


def _linear_chain_payload(n_atoms: int) -> dict:
    atoms = [
        {"id": i, "element": "C", "x": float(i * 10), "y": 0.0} for i in range(n_atoms)
    ]
    bonds = [
        {"a": i, "b": i + 1, "order": 1, "style": "single", "color": "#000000"}
        for i in range(n_atoms - 1)
    ]
    return {
        "format": "chemvas-selection",
        "version": CLIPBOARD_SELECTION_VERSION,
        "atoms": atoms,
        "bonds": bonds,
        "rings": [],
        "marks": [],
        "scene_items": [],
    }


def test_paste_batch_avoids_repeated_full_bond_scans(canvas):
    class CountingBonds(list):
        visits = 0

        def __iter__(self):
            for entry in super().__iter__():
                self.visits += 1
                yield entry

    bonds = CountingBonds()
    canvas.model.bonds = bonds
    payload = _linear_chain_payload(40)
    assert canvas.services.scene_clipboard_controller.paste_selection_from_clipboard(
        payload_provider=lambda: (payload, json.dumps(payload))
    )
    assert len(bonds) == 39
    # Allow several linear passes for history, graphics and selection. Just
    # one growing scan per insertion already visits 741 entries.
    assert bonds.visits < 10 * len(bonds)


@pytest.mark.parametrize(
    "kind, count", [("atom", 1), ("atom", 6), ("bond", 6)], ids=["one", "all", "bonds"]
)
def test_cut_ring_structure_without_its_fill_can_be_undone(canvas, kind, count):
    ids = _ring(canvas)[0]  # Keep no reference that would preserve the fill view.
    items = [
        item
        for item in canvas.scene().items()
        if item.data(0) == kind and (count > 1 or item.data(1) == ids[0])
    ]
    canvas.services.selection.set_items_selected(items, True, block_signals=False)
    before = snapshot_canvas_document_state(canvas)
    controller = canvas.services.scene_clipboard_controller
    history = canvas.services.history_service

    with patch.object(controller, "_clipboard", return_value=Mock()):
        assert controller.copy_selection_to_clipboard(cutting=True)
    assert canvas.services.scene_delete_controller.delete_selected_items()
    del items
    gc.collect()
    assert not canvas.runtime_state.ring_items()

    for _ in range(2):
        history.undo()
        assert snapshot_canvas_document_state(canvas) == before
        (fill,) = canvas.runtime_state.ring_items()
        assert [(point.x(), point.y()) for point in fill.polygon()] == [
            (canvas.model.atoms[i].x, canvas.model.atoms[i].y) for i in ids
        ]
        del fill
        history.redo()
        gc.collect()
        assert not canvas.runtime_state.ring_items()
