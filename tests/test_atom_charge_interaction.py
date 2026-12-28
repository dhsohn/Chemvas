from __future__ import annotations

from itertools import combinations
from unittest import mock

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QPainterPath, QPainterPathStroker
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chemvas.domain.document import deserialize_model_state
from chemvas.features.document_composition import compose_document_state
from chemvas.ui.canvas.input_view_access import set_zoom_for
from chemvas.ui.scene.scene_decoration_access import add_mark_for, add_mark_for_atom_for
from tests.canvas_factory import build_canvas_view
from tests.document_file_helpers import read_document


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


@pytest.fixture
def canvas(app):
    view = build_canvas_view()
    view.resize(700, 500)
    view.show()
    app.processEvents()
    yield view
    view.services.canvas_scene_reset_service.clear_scene()
    view.close()


def load(canvas, element="N", *, order=1, zoom=4):
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "C", "x": -20, "y": 0},
                {"id": 1, "element": "C", "x": 0, "y": 0},
                {"id": 2, "element": element, "x": 20, "y": 0},
            ],
            "bonds": [
                {"a": 0, "b": 1, "order": 1},
                {"a": 1, "b": 2, "order": order},
            ],
        }
    )
    canvas.services.canvas_document_session_service.apply_state(state)
    set_zoom_for(canvas, zoom)
    canvas.centerOn(10, 0)
    QApplication.processEvents()


def snapshot(canvas):
    return canvas.services.canvas_document_session_service.snapshot_state()


def shortcut(canvas, text, *, pos=None):
    pos = QPointF(20, 0) if pos is None else pos
    canvas.services.hover.update_hover_highlight(pos)
    event = QKeyEvent(
        QEvent.Type.KeyPress, ord(text), Qt.KeyboardModifier.NoModifier, text
    )
    assert canvas.services.chemdraw_shortcut_service.handle_shortcut(event)


def click(canvas, pos):
    QTest.mouseClick(
        canvas.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        canvas.mapFromScene(pos),
    )
    QApplication.processEvents()


def assert_one_step_undo(canvas, before, after):
    canvas.services.history_service.undo()
    assert snapshot(canvas) == before
    canvas.services.history_service.redo()
    assert snapshot(canvas) == after


@pytest.mark.parametrize("element,x", [("O", 10), ("N", 12), ("Cl", 10)])
@pytest.mark.parametrize("order", [1, 2])
@pytest.mark.parametrize("zoom", [0.5, 4])
def test_visible_bond_is_not_hidden_by_label_input_box(canvas, element, x, order, zoom):
    load(canvas, element, order=order, zoom=zoom)
    pos = QPointF(x, 0)
    item = canvas.services.hit_testing_service.item_at_scene_pos(pos)
    assert (item.data(0), item.data(1)) == ("bond", 1)
    preferred = canvas.services.selection.preferred_structure_hit_at_scene_pos(pos)
    assert (preferred.kind, preferred.id) == ("bond", 1)
    atom = canvas.services.hit_testing_service.item_at_scene_pos(QPointF(20, 0))
    assert (atom.data(0), atom.data(1)) == ("atom", 2)


@pytest.mark.parametrize("tool", ["select", "color", "delete"])
def test_real_pointer_edit_targets_bond_and_undo_keeps_heteroatom(canvas, tool):
    load(canvas, "O")
    before = snapshot(canvas)
    canvas.services.tool_mode_controller.set_tool(tool)
    if tool == "color":
        canvas.services.tool_controller.tools["color"].set_color("#336699")
    click(canvas, QPointF(10, 0))
    assert len(canvas.model.atoms) == 3
    if tool == "select":
        selected = canvas.scene().selectedItems()
        assert any(item.data(0) == "bond" and item.data(1) == 1 for item in selected)
        assert not any(item.data(0) == "atom" for item in selected)
    elif tool == "color":
        assert canvas.model.bonds[1].color == "#336699"
        assert canvas.model.atoms[2].color == "#000000"
        assert_one_step_undo(canvas, before, snapshot(canvas))
    else:
        assert canvas.model.bonds[1] is None
        assert_one_step_undo(canvas, before, snapshot(canvas))


def test_bond_shortcut_changes_order_without_sprouting_acetyl(canvas):
    load(canvas, "O")
    before = snapshot(canvas)
    shortcut(canvas, "2", pos=QPointF(10, 0))
    assert len(canvas.model.atoms) == 3
    assert canvas.model.bonds[1].order == 2
    assert_one_step_undo(canvas, before, snapshot(canvas))


def test_new_bond_press_away_from_hover_keeps_the_previous_double_bond(canvas):
    load(canvas, "O")
    canvas.services.tool_mode_controller.set_tool("bond")
    midpoint = QPointF(10, 0)
    shortcut(canvas, "2", pos=midpoint)
    assert canvas.model.bonds[1].order == 2
    assert canvas.runtime_state.hover_preview_state.bond_id == 1
    before = snapshot(canvas)

    # The next press can arrive without a move clearing the previous hover.
    viewport = canvas.viewport()
    start = canvas.mapFromScene(QPointF(50, 30))
    end = canvas.mapFromScene(QPointF(70, 30))
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    QApplication.processEvents()

    assert canvas.model.bonds[1].order == 2
    assert len(canvas.model.atoms) == 5
    assert canvas.model.bonds[2].order == 1
    assert_one_step_undo(canvas, before, snapshot(canvas))

    canvas.services.hover.update_hover_highlight(midpoint)
    click(canvas, midpoint)
    assert canvas.model.bonds[1].order == 1


@pytest.mark.parametrize(
    ("hover", "old_hit", "press", "target"),
    [
        (QPointF(-20, 0), (0, None), QPointF(20, 0), 2),
        (QPointF(10, 0), (None, 1), QPointF(50, 30), 3),
    ],
)
def test_atom_label_press_uses_the_new_endpoint_or_empty_space(
    canvas, hover, old_hit, press, target
):
    load(canvas, "C")
    tools = canvas.services.tool_mode_controller
    tools.set_tool("text")
    tools.set_atom_symbol("O")
    canvas.services.hover.update_hover_highlight(hover)
    state = canvas.runtime_state.hover_preview_state
    assert (state.atom_id, state.bond_id) == old_hit
    before = snapshot(canvas)

    click(canvas, press)

    oxygen = [i for i, atom in canvas.model.atoms.items() if atom.element == "O"]
    assert oxygen == [target]
    atom = canvas.model.atoms[target]
    assert QPointF(atom.x, atom.y) == press
    assert_one_step_undo(canvas, before, snapshot(canvas))


@pytest.mark.parametrize("label", ["", "C", "CO2Me"])
def test_accepting_unchanged_atom_prompt_preserves_label_and_redo(canvas, label):
    load(canvas, label or "C")
    if label == "C":
        shortcut(canvas, "c")
    before = snapshot(canvas)
    shortcut(canvas, "o")
    oxygen = snapshot(canvas)
    history = canvas.services.history_service
    history.undo()
    assert snapshot(canvas) == before

    tools = canvas.services.tool_mode_controller
    tools.set_tool("text")
    tools.set_atom_symbol("")
    with mock.patch(
        "chemvas.ui.tools.text_tool.prompt_atom_symbol",
        side_effect=lambda _parent, initial: initial,
    ) as prompt:
        click(canvas, QPointF(20, 0))
    prompt.assert_called_once_with(canvas, label)
    assert snapshot(canvas) == before
    history.redo()
    assert snapshot(canvas) == oxygen


@pytest.mark.parametrize("element", ["CO2Me", "NH2", "NH2-stacked", "Cl"])
def test_full_label_ink_stays_pickable_without_changing_export_geometry(
    canvas, element
):
    load(canvas, "NH2" if element == "NH2-stacked" else element)
    item = canvas.runtime_state.atom_graphics_state.atom_items[2]
    if element == "NH2-stacked":
        item.set_stack_anchor("N", hydrogens_below=True)
        item.setPos(QPointF(20, 0) - item.anchor_center())
    before = item.export_scene_bounding_rect(), item.glyph_path()
    ink = item.glyph_path()
    for polygon in ink.toSubpathPolygons():
        point = polygon.boundingRect().center()
        assert item.contains(point)
        picked = canvas.services.hit_testing_service.item_at_scene_pos(
            item.mapToScene(point)
        )
        assert picked is item
    assert (item.export_scene_bounding_rect(), item.glyph_path()) == before


@pytest.mark.parametrize(("element", "quick"), [("NH2", False), ("CO2Me", True)])
@pytest.mark.parametrize("inward", [False, True])
def test_bond_drag_connects_at_label_edge_beside_another_bond(
    canvas, tmp_path, element, quick, inward
):
    label_id = canvas.model.add_atom(element, 0, 0)
    builder = canvas.services.structure_build_service
    builder.render_model()
    set_zoom_for(canvas, 4)
    canvas.centerOn(0, 0)
    QApplication.processEvents()
    label = canvas.runtime_state.atom_graphics_state.atom_items[label_id]
    ink = label.mapToScene(label.glyph_path()).boundingRect()
    edge = canvas.mapFromScene(QPointF(ink.right(), ink.center().y())) - QPoint(2, 0)
    pos = canvas.mapToScene(edge)
    assert pos.x() > 7

    # Within the bond tool's pick radius of a separate double bond, but
    # outside the radius of every atom center.
    a = canvas.model.add_atom("C", pos.x() + 5, pos.y() - 10)
    b = canvas.model.add_atom("C", pos.x() + 5, pos.y() + 10)
    canvas.model.add_bond(a, b, 2)
    builder.render_model()
    canvas.services.tool_mode_controller.set_tool("bond")
    canvas.services.hover.update_hover_highlight(pos)
    assert canvas.runtime_state.hover_preview_state.atom_id == label_id
    before = snapshot(canvas)
    free = canvas.mapFromScene(QPointF(-25, -35))
    start, end = (free, edge) if inward else (edge, free)
    viewport = canvas.viewport()
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    if not quick:
        QTest.mouseMove(viewport, end, delay=30)
        if inward:
            assert canvas.services.tool_controller.active.angle_guide is None
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    QApplication.processEvents()

    assert canvas.model.bonds[0].order == 2
    assert len(canvas.model.atoms) == 4
    assert len(canvas.model.bonds) == 2
    bond = canvas.model.bonds[1]
    assert (bond.a, bond.b) == ((3, label_id) if inward else (label_id, 3))
    after = snapshot(canvas)
    assert_one_step_undo(canvas, before, after)
    session = canvas.services.canvas_document_session_service
    path = tmp_path / "attached.cdxml"
    assert session.save_to_file(str(path)) == []
    session.apply_state(read_document(path).state)
    assert snapshot(canvas)["model"] == after["model"]


@pytest.mark.parametrize("tool", ["select", "delete", "color", "context"])
@pytest.mark.parametrize("zoom", [1, 4])
def test_picking_upper_minus_ignores_padding_of_lower_minus(canvas, tool, zoom):
    load(canvas, "C", zoom=zoom)
    upper = add_mark_for_atom_for(canvas, 2, QPointF(23, -3), kind="minus")
    lower = add_mark_for_atom_for(canvas, 2, QPointF(23, 3), kind="minus")
    pos = canvas.services.scene_decoration_build_service.mark_center(upper)
    before = snapshot(canvas)
    if tool == "context":
        hit = canvas.services.hit_testing_service.item_at_scene_pos(
            pos, prefer_marks=True
        )
        assert hit is upper
        return
    canvas.services.tool_mode_controller.set_tool(tool)
    if tool == "color":
        canvas.services.tool_controller.tools["color"].set_color("#336699")
    click(canvas, pos)
    assert len(canvas.model.atoms) == 3
    assert canvas.model.atoms[2].color == "#000000"
    if tool == "select":
        assert canvas.scene().selectedItems() == [upper]
        return
    if tool == "delete":
        assert canvas.runtime_state.mark_items() == [lower]
        assert canvas.model.atom_annotations[2] == {"formal_charge": -1}
    else:
        assert upper.data(1)["color"] == "#336699"
        assert not lower.data(1).get("color")
    assert_one_step_undo(canvas, before, snapshot(canvas))


@pytest.mark.parametrize("element", ["C", "N"])
@pytest.mark.parametrize("tool", ["select", "delete"])
def test_bound_charge_can_be_picked_without_editing_its_atom(canvas, element, tool):
    load(canvas, element)
    add_mark_for_atom_for(canvas, 2, QPointF(20, 0), kind="plus")
    before = snapshot(canvas)
    mark = canvas.runtime_state.mark_items()[0]
    center = canvas.services.scene_decoration_build_service.mark_center(mark)
    canvas.services.tool_mode_controller.set_tool(tool)
    click(canvas, center)
    assert len(canvas.model.atoms) == 3
    if tool == "select":
        assert mark.isSelected()
        assert not any(
            item.data(0) in {"atom", "bond"} for item in canvas.scene().selectedItems()
        )
    else:
        assert not canvas.runtime_state.mark_items()
        assert canvas.model.atom_annotations == {}
        assert_one_step_undo(canvas, before, snapshot(canvas))


@pytest.mark.parametrize(
    "element,kinds,annotation",
    [
        ("N", ["plus"] * 2, {"formal_charge": 2}),
        ("C", ["minus"] * 2, {"formal_charge": -2}),
        ("N", ["circled_plus"] * 2, {"formal_charge": 2}),
        ("O", ["radical"] * 2, {"radical_electrons": 2}),
        ("N", ["plus", "radical"], {"formal_charge": 1, "radical_electrons": 1}),
        ("NH2", ["plus"] * 6, {"formal_charge": 6}),
    ],
)
def test_repeated_mark_clicks_preview_and_add_separate_symbols(
    canvas, element, kinds, annotation
):
    load(canvas, element)
    pos = QPointF(20, 0)
    for kind in kinds:
        canvas.services.tool_mode_controller.set_mark_kind(kind)
        before = snapshot(canvas)
        canvas.services.hover.update_hover_highlight(pos)
        preview = canvas.runtime_state.hover_preview_state.items[-1].scenePos()
        click(canvas, pos)
        after = snapshot(canvas)
        assert after["marks"][:-1] == before["marks"]
        assert canvas.runtime_state.mark_items()[-1].scenePos() == preview
        assert_one_step_undo(canvas, before, after)
    assert canvas.model.atom_annotations[2] == annotation
    boxes = [
        item.export_scene_bounding_rect() for item in canvas.runtime_state.mark_items()
    ]
    assert len(boxes) == len(kinds)
    assert all(not a.intersects(b) for a, b in combinations(boxes, 2))


@pytest.mark.parametrize("kind", ["plus", "radical", "circled_minus", "shortcut"])
@pytest.mark.parametrize("obstacle", ["bond", "atom"])
def test_new_mark_avoids_nearby_ink(canvas, kind, obstacle):
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "N", "x": 0, "y": 0},
                {
                    "id": 1,
                    "element": "C" if obstacle == "bond" else "O",
                    "x": 12,
                    "y": -12,
                },
            ],
            "bonds": [{"a": 0, "b": 1, "order": 1}] if obstacle == "bond" else [],
        }
    )
    canvas.services.canvas_document_session_service.apply_state(state)
    set_zoom_for(canvas, 4)
    canvas.centerOn(0, 0)
    QApplication.processEvents()
    pos = QPointF()
    before = snapshot(canvas)
    if kind == "shortcut":
        shortcut(canvas, "+", pos=pos)
    else:
        canvas.services.tool_mode_controller.set_mark_kind(kind)
        canvas.services.hover.update_hover_highlight(pos)
        preview = canvas.runtime_state.hover_preview_state.items[-1].scenePos()
        click(canvas, pos)
        assert canvas.runtime_state.mark_items()[-1].scenePos() == preview
    (mark,) = canvas.runtime_state.mark_items()
    assert mark.data(1)["atom_id"] == 0
    if kind == "radical":
        glyph = QPainterPath()
        glyph.addEllipse(mark.rect())
    elif kind == "circled_minus":
        glyph = QPainterPathStroker(mark.pen()).createStroke(mark.path())
    else:
        glyph = mark.glyph_path()
    ink = mark.mapToScene(glyph)
    if obstacle == "bond":
        for stroke in canvas.runtime_state.bond_graphics_state.bond_items[0]:
            assert not ink.intersects(stroke.mapToScene(stroke.shape()))
    else:
        label = canvas.runtime_state.atom_graphics_state.atom_items[1]
        assert not ink.intersects(label.mapToScene(label.glyph_path()))
    assert_one_step_undo(canvas, before, snapshot(canvas))


@pytest.mark.parametrize("zoom", [0.5, 4])
@pytest.mark.parametrize("target", ["neighbour", "symbol"])
def test_circled_mark_ownership_and_clearance_between_atoms(canvas, zoom, target):
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "N", "x": -10, "y": 0},
                {"id": 1, "element": "N", "x": 10, "y": 0},
                {"id": 2, "element": "C", "x": 20, "y": -17.32},
                {"id": 3, "element": "C", "x": 20, "y": 17.32},
            ],
            "bonds": [{"a": 1, "b": i, "order": 1} for i in (0, 2, 3)],
        }
    )
    canvas.services.canvas_document_session_service.apply_state(state)
    set_zoom_for(canvas, zoom)
    canvas.centerOn(0, 0)
    QApplication.processEvents()
    canvas.services.tool_mode_controller.set_mark_kind("circled_plus")
    click(canvas, QPointF(-10, 0))
    (first,) = canvas.runtime_state.mark_items()
    assert first.data(1)["atom_id"] == 0
    before = snapshot(canvas)
    if target == "neighbour":
        canvas.services.tool_mode_controller.set_mark_kind("circled_minus")
        position = QPointF(10, 0)
        expected = {0: {"formal_charge": 1}, 1: {"formal_charge": -1}}
    else:
        position = first.scenePos()
        expected = {0: {"formal_charge": 2}}
    cursor = canvas.mapToScene(canvas.mapFromScene(position))
    canvas.services.hover.update_hover_highlight(cursor)
    preview = canvas.runtime_state.hover_preview_state.items[-1].scenePos()
    click(canvas, cursor)
    _, second = canvas.runtime_state.mark_items()
    assert second.scenePos() == preview
    assert canvas.model.atom_annotations == expected
    assert not first.export_scene_bounding_rect().intersects(
        second.export_scene_bounding_rect()
    )
    assert snapshot(canvas)["marks"][0] == before["marks"][0]
    assert_one_step_undo(canvas, before, snapshot(canvas))


@pytest.mark.parametrize("text", ["++++++", "------", "+-", "-+"])
def test_charge_shortcuts_are_visible_and_each_step_is_exactly_undoable(canvas, text):
    load(canvas)
    for char in text:
        before = snapshot(canvas)
        shortcut(canvas, char)
        after = snapshot(canvas)
        assert_one_step_undo(canvas, before, after)
    assert canvas.model.atom_annotations.get(2, {}).get(
        "formal_charge", 0
    ) == text.count("+") - text.count("-")
    assert len(canvas.runtime_state.mark_items()) == abs(
        text.count("+") - text.count("-")
    )
    rects = [
        item.mapToScene(item.glyph_path()).boundingRect()
        for item in canvas.runtime_state.mark_items()
    ]
    assert all(not a.intersects(b) for a, b in combinations(rects, 2))


def test_charge_cancels_last_opposite_mark_preserving_manual_radical_and_free_marks(
    canvas,
):
    load(canvas)
    first = add_mark_for_atom_for(canvas, 2, QPointF(10, -10), kind="minus")
    radical = add_mark_for_atom_for(canvas, 2, QPointF(30, 10), kind="radical")
    last = add_mark_for_atom_for(canvas, 2, QPointF(30, -10), kind="minus")
    plus = add_mark_for_atom_for(canvas, 2, QPointF(10, 10), kind="plus")
    free = add_mark_for(canvas, QPointF(70, 20), kind="minus")
    before = snapshot(canvas)
    shortcut(canvas, "+")
    assert canvas.runtime_state.mark_items() == [first, radical, plus, free]
    assert last.scene() is None
    assert_one_step_undo(canvas, before, snapshot(canvas))
    assert deserialize_model_state(snapshot(canvas)["model"]).atom_annotations == {
        2: {"radical_electrons": 1}
    }


@pytest.mark.parametrize("has_opposite", [False, True])
def test_failed_charge_history_publication_restores_exact_state(canvas, has_opposite):
    load(canvas)
    if has_opposite:
        add_mark_for_atom_for(canvas, 2, QPointF(20, 0), kind="minus")
    before = snapshot(canvas)
    items = list(canvas.runtime_state.mark_items())
    with mock.patch.object(
        canvas.services.history_service,
        "push",
        side_effect=RuntimeError("publication failed"),
    ):
        with pytest.raises(RuntimeError, match="publication failed"):
            shortcut(canvas, "+")
    assert snapshot(canvas) == before
    assert canvas.runtime_state.mark_items() == items


@pytest.mark.parametrize("element", ["C", "N"])
def test_select_then_drag_bound_charge_preserves_atom_and_exact_undo(canvas, element):
    load(canvas, element)
    add_mark_for_atom_for(canvas, 2, QPointF(20, 0), kind="plus")
    mark = canvas.runtime_state.mark_items()[0]
    center = canvas.services.scene_decoration_build_service.mark_center(mark)
    before = snapshot(canvas)
    canvas.services.tool_mode_controller.set_tool("select")
    click(canvas, center)
    assert mark.isSelected()
    start = canvas.mapFromScene(center)
    end = (
        start + canvas.mapFromScene(QPointF(25, 0)) - canvas.mapFromScene(QPointF(0, 0))
    )
    QTest.mousePress(
        canvas.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        start,
    )
    QTest.mouseMove(canvas.viewport(), end, delay=30)
    QTest.mouseRelease(
        canvas.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        end,
    )
    QApplication.processEvents()
    assert canvas.services.scene_decoration_build_service.mark_center(
        mark
    ).x() == pytest.approx(center.x() + 25)
    assert snapshot(canvas)["model"] == before["model"]
    assert mark.data(1)["atom_id"] == 2
    assert_one_step_undo(canvas, before, snapshot(canvas))


@pytest.mark.parametrize("element", ["C", "O", "N", "NH2"])
@pytest.mark.parametrize("zoom", [0.5, 4])
def test_mark_preview_and_click_bind_at_own_charge_position_but_keep_free_symbols(
    canvas, element, zoom
):
    load(canvas, element, zoom=zoom)
    marks = canvas.services.canvas_mark_scene_service
    pos = marks.mark_center_for_pointer(QPointF(20, 0), 2, kind="minus")
    canvas.services.tool_mode_controller.set_mark_kind("minus")
    canvas.services.hover.update_hover_highlight(pos)
    assert canvas.runtime_state.hover_preview_state.atom_id == 2
    before = snapshot(canvas)
    click(canvas, pos)
    assert canvas.runtime_state.mark_items()[0].data(1)["atom_id"] == 2
    assert canvas.model.atom_annotations[2]["formal_charge"] == -1
    assert_one_step_undo(canvas, before, snapshot(canvas))
    free_pos = QPointF(100, 100)
    canvas.services.hover.update_hover_highlight(free_pos)
    assert canvas.runtime_state.hover_preview_state.atom_id is None
    click(canvas, free_pos)
    assert canvas.runtime_state.mark_items()[-1].data(1)["atom_id"] is None


@pytest.mark.parametrize(
    "element,kind,x,y",
    [
        ("N", "circled_plus", 0, 0),
        ("O", "circled_minus", 2, 0),
        ("NH2", "circled_plus", 0, -2),
    ],
)
def test_circled_charge_preview_and_click_clear_label_on_chosen_ray(
    canvas, element, kind, x, y
):
    load(canvas, element)
    pos = QPointF(20 + x, y)
    canvas.services.tool_mode_controller.set_mark_kind(kind)
    canvas.services.hover.update_hover_highlight(pos)
    preview = canvas.runtime_state.hover_preview_state.items[-1].scenePos()
    before = snapshot(canvas)
    click(canvas, pos)
    (mark,) = canvas.runtime_state.mark_items()
    assert mark.data(1)["atom_id"] == 2
    assert mark.scenePos() == preview
    offset = mark.scenePos() - QPointF(20, 0)
    if not (x or y):
        x, y = 1, -1
    assert offset.x() * y == pytest.approx(offset.y() * x)
    assert offset.x() * x + offset.y() * y > 0
    label = canvas.runtime_state.atom_graphics_state.atom_items[2]
    stroke = QPainterPathStroker(mark.pen()).createStroke(mark.path())
    assert not mark.mapToScene(stroke).intersects(label.mapToScene(label.glyph_path()))
    assert_one_step_undo(canvas, before, snapshot(canvas))


@pytest.mark.parametrize(
    "element,kind,x,y",
    [
        ("Cl", "plus", 0, 0),
        ("N", "minus", 3, 0),
        ("N", "radical", 3, -3),
        ("NH2", "radical", 3, 0),
    ],
)
def test_new_mark_ink_is_clear_of_its_label(canvas, element, kind, x, y):
    load(canvas, element)
    pos = QPointF(20 + x, y)
    canvas.services.tool_mode_controller.set_mark_kind(kind)
    canvas.services.hover.update_hover_highlight(pos)
    preview = canvas.runtime_state.hover_preview_state.items[-1].scenePos()
    before = snapshot(canvas)
    click(canvas, pos)
    (mark,) = canvas.runtime_state.mark_items()
    assert mark.data(1)["atom_id"] == 2
    assert mark.scenePos() == preview
    if kind == "radical":
        path = QPainterPath()
        path.addEllipse(mark.rect())
    else:
        path = mark.glyph_path()
    label = canvas.runtime_state.atom_graphics_state.atom_items[2]
    assert not mark.mapToScene(path).intersects(label.mapToScene(label.glyph_path()))
    assert_one_step_undo(canvas, before, snapshot(canvas))


@pytest.mark.parametrize("kind,text", [("circled_minus", "+"), ("circled_plus", "-")])
def test_shortcut_cancels_circled_charge_in_one_undoable_step(canvas, kind, text):
    load(canvas)
    add_mark_for_atom_for(canvas, 2, QPointF(30, -10), kind=kind)
    before = snapshot(canvas)
    shortcut(canvas, text)
    assert not canvas.runtime_state.mark_items()
    assert canvas.model.atom_annotations == {}
    assert_one_step_undo(canvas, before, snapshot(canvas))


def test_charge_layout_survives_save_reopen_without_reflowing_manual_marks(
    canvas, tmp_path
):
    load(canvas)
    owner = canvas.services.canvas_mark_scene_service
    expected = owner.mark_center_for_pointer(QPointF(20, 0), 2, kind="plus")
    shortcut(canvas, "+")
    assert (
        canvas.services.scene_decoration_build_service.mark_center(
            canvas.runtime_state.mark_items()[0]
        )
        == expected
    )
    manual = add_mark_for_atom_for(canvas, 2, QPointF(10, 10), kind="radical")
    manual_state = dict(manual.data(1))
    for _ in range(5):
        shortcut(canvas, "+")
    assert manual.data(1) == manual_state
    before = snapshot(canvas)
    path = tmp_path / "charges.cdxml"
    session = canvas.services.canvas_document_session_service
    assert session.save_to_file(str(path)) == []
    session.apply_state(read_document(path).state)
    assert snapshot(canvas) == before


def test_mark_preview_and_click_bind_at_long_alias_glyph_edge(canvas):
    load(canvas, "CO2Me")
    label = canvas.runtime_state.atom_graphics_state.atom_items[2]
    rect = label.glyph_path().boundingRect()
    edge = label.mapToScene(QPointF(rect.right(), rect.center().y()))
    pixel = canvas.mapFromScene(edge) - QPoint(1, 0)
    pos = canvas.mapToScene(pixel)
    assert label.contains(label.mapFromScene(pos))
    assert pos.x() > 30
    canvas.services.tool_mode_controller.set_mark_kind("minus")
    canvas.services.hover.update_hover_highlight(pos)
    assert canvas.runtime_state.hover_preview_state.atom_id == 2
    click(canvas, pos)
    assert canvas.runtime_state.mark_items()[0].data(1)["atom_id"] == 2
    assert canvas.model.atom_annotations[2]["formal_charge"] == -1


@pytest.mark.parametrize("has_opposite", [False, True])
def test_charge_shortcut_rejects_disabled_history_and_restores_exact_state(
    canvas, has_opposite
):
    load(canvas)
    if has_opposite:
        add_mark_for_atom_for(canvas, 2, QPointF(20, 0), kind="minus")
    history = canvas.services.history_service
    history.state.enabled = False
    before = snapshot(canvas)
    items = list(canvas.runtime_state.mark_items())
    stacks = history.capture_stack_snapshot()
    with pytest.raises(RuntimeError, match="History is disabled"):
        shortcut(canvas, "+")
    assert snapshot(canvas) == before
    assert canvas.runtime_state.mark_items() == items
    history.verify_stack_snapshot(stacks)


@pytest.mark.parametrize("kind", ["plus", "circled_minus", "radical"])
def test_mark_tool_does_not_change_atom_under_foreground_note(canvas, kind):
    load(canvas)
    note = canvas.services.note_controller.create_text_note(QPointF(-5, -8), "Caption")
    canvas.services.tool_mode_controller.set_mark_kind(kind)
    point = QPointF()
    assert canvas.services.selection.item_at_scene_pos(point) is note
    before = snapshot(canvas)
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    visible = QPointF(-20, 0)
    canvas.services.hover.update_hover_highlight(visible)
    assert canvas.runtime_state.hover_preview_state.atom_id == 0
    canvas.services.hover.update_hover_highlight(point)
    assert not canvas.runtime_state.hover_preview_state.items
    assert canvas.runtime_state.hover_preview_state.atom_id is None
    click(canvas, point)
    assert snapshot(canvas) == before
    assert history.capture_stack_snapshot() == stacks
    canvas.services.hover.update_hover_highlight(visible)
    assert canvas.runtime_state.hover_preview_state.atom_id == 0
    click(canvas, visible)
    (mark,) = canvas.runtime_state.mark_items()
    assert mark.data(1)["atom_id"] == 0
    assert_one_step_undo(canvas, before, snapshot(canvas))
