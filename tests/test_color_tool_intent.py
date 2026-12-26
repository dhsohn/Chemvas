"""Actual Color controls preserve intent and independent annotation colors."""

from types import SimpleNamespace
from unittest import mock

import pytest
from PyQt6.QtCore import QMetaObject, QPointF, Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QColorDialog, QGraphicsTextItem, QToolButton

from chemvas.features.document_composition import compose_document_state
from chemvas.ui.annotations.state import mark_state_dict_for
from chemvas.ui.canvas.canvas_atom_graphics_state import visible_atom_item_for
from chemvas.ui.scene.scene_decoration_access import add_mark_for, add_mark_for_atom_for
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    active_tool_name_for_window,
    color_tool_for_window,
)
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


def _color_mode(window):
    QTest.qWait(1)
    action = window.ui_references.tool_actions["color"]
    button = next(
        b for b in window.findChildren(QToolButton) if b.defaultAction() is action
    )
    assert button.isVisible() and button.isEnabled()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QTest.qWait(1)
    assert active_tool_name_for_window(window) == "color"


def _swatch(window, name):
    button = window.findChild(QToolButton, f"color_swatch_{name.lower()}")
    assert button is not None and button.isVisible()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QTest.qWait(1)
    return button


def _click(canvas, point):
    QTest.mouseClick(
        canvas.viewport(), Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(point)
    )
    QTest.qWait(1)


def _colors(canvas):
    return canvas.services.canvas_color_mutation_service


@pytest.fixture
def colored_molecule(drawing, tmp_path):
    window, canvas = drawing
    state = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 1,
            "atoms": [
                {"id": 0, "element": "C", "x": -40, "y": 0},
                {"id": 1, "element": "N", "x": 0, "y": 0, "color": "#D84A3A"},
            ],
            "bonds": [{"a": 0, "b": 1, "order": 1, "color": "#000"}],
        }
    )
    canvas.services.canvas_document_session_service.apply_state(state)
    mark = add_mark_for_atom_for(canvas, 1, QPointF(15, -15), kind="plus")
    canvas.services.scene_decoration_build_service.apply_mark_color(mark, "#2E8B57")
    assert window.services.document_action_service.save_canvas_to_path(
        window, str(tmp_path / "colors.cdxml")
    )
    return window, canvas


def test_undo_recolor_selected_molecule_restores_saved_colors(colored_molecule):
    window, canvas = colored_molecule
    canvas.services.selection.select_all()
    session = canvas.services.canvas_document_session_service
    before = session.snapshot_state()
    _color_mode(window)
    _swatch(window, "Blue")
    after = session.snapshot_state()
    blue = color_tool_for_window(window).current_color
    assert after["model"]["atoms"][1]["color"] == blue
    assert after["model"]["bonds"][0]["color"] == blue
    assert after["marks"][0]["color"] == blue
    history = canvas.services.history_service
    history.undo()
    assert session.snapshot_state() == before
    assert not window.services.canvas_document_service.is_dirty(canvas)
    history.redo()
    assert session.snapshot_state() == after


def test_painting_same_rgb_keeps_saved_colors_and_redo(colored_molecule):
    window, canvas = colored_molecule
    session = canvas.services.canvas_document_session_service
    before = session.snapshot_state()
    mark = canvas.runtime_state.mark_items()[0]
    center = canvas.services.scene_decoration_build_service.mark_center(mark)
    _color_mode(window)
    _swatch(window, "Blue")
    _click(canvas, center)
    after = session.snapshot_state()
    assert after != before
    history = canvas.services.history_service
    history.undo()
    stacks = history.capture_stack_snapshot()

    for name, point in (
        ("Red", QPointF()),
        ("Black", QPointF(-20, 0)),
        ("Green", center),
    ):
        _swatch(window, name)
        _click(canvas, point)
    assert session.snapshot_state() == before
    assert not window.services.canvas_document_service.is_dirty(canvas)
    history.verify_stack_snapshot(stacks)
    history.redo()
    assert session.snapshot_state() == after


@pytest.mark.parametrize("direct", [True, False])
def test_no_swatch_never_repaints_a_loaded_colored_selection(drawing, tmp_path, direct):
    window, canvas = drawing
    atom_id = canvas.services.canvas_atom_mutation_service.add_atom("N", 0, 0)
    item = visible_atom_item_for(canvas, atom_id)
    _colors(canvas).apply_color_to_items([item], QColor("#008800"))
    actions = window.services.document_action_service
    path = tmp_path / "colored.cdxml"
    assert actions.save_canvas_to_path(window, str(path))
    assert actions.load_canvas_from_path(window, str(path))
    canvas = active_canvas_for_window(window)
    canvas.centerOn(0, 0)
    item = visible_atom_item_for(canvas, atom_id)
    item.setSelected(True)
    _color_mode(window)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    selected = set(canvas.scene().selectedItems())
    assert not window.services.canvas_document_service.is_dirty(canvas)
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    point = item.sceneBoundingRect().center() if direct else QPointF(110, 90)
    _click(canvas, point)
    after = canvas.services.canvas_document_session_service.snapshot_state()
    dirty_after = window.services.canvas_document_service.is_dirty(canvas)
    window.services.canvas_document_service.mark_clean(canvas)
    assert after == before
    assert not dirty_after
    assert set(canvas.scene().selectedItems()) == selected
    history.verify_stack_snapshot(stacks)
    assert "choose a swatch" in window.statusBar().currentMessage()


def test_color_palette_reflects_only_the_actual_tool_color(drawing):
    window, canvas = drawing
    _color_mode(window)
    buttons = [
        b
        for b in window.findChildren(QToolButton)
        if b.objectName().startswith("color_swatch_")
    ]
    assert len(buttons) == 16
    assert all(b.isCheckable() for b in buttons)
    assert not any(b.isChecked() for b in buttons)
    for name in ("Red", "Blue", "Blue"):
        chosen = _swatch(window, name)
        assert [b for b in buttons if b.isChecked()] == [chosen]
        assert (
            color_tool_for_window(window).current_color
            in window.statusBar().currentMessage()
        )
        window.ui_references.tool_actions["select"].trigger()
        _color_mode(window)
        assert [b for b in buttons if b.isChecked()] == [chosen]
    assert not canvas.services.canvas_document_session_service.snapshot_state()[
        "model"
    ]["atoms"]
    second = window.services.canvas_document_service.new_canvas(window)
    assert second is not canvas
    _color_mode(window)
    assert not any(b.isChecked() for b in buttons)
    assert color_tool_for_window(window).current_color is None
    window.tab_references.canvas_tabs.setCurrentWidget(canvas)
    _color_mode(window)
    assert [b for b in buttons if b.isChecked()] == [chosen]


@pytest.mark.parametrize("kind", ["plus", "radical", "circled_minus"])
@pytest.mark.parametrize("bound", [False, True])
def test_palette_colors_selected_marks_independently_with_one_undo(
    drawing, tmp_path, kind, bound
):
    window, canvas = drawing
    atom_id = canvas.services.canvas_atom_mutation_service.add_atom("N", 0, 0)
    point = QPointF(35, -25)
    item = (
        add_mark_for_atom_for(canvas, atom_id, point, kind=kind)
        if bound
        else add_mark_for(canvas, point, kind=kind)
    )
    item.setSelected(True)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    atom_color = canvas.model.atoms[atom_id].color
    _color_mode(window)
    _swatch(window, "Blue")
    chosen = color_tool_for_window(window)._last_color
    assert item.data(1).get("color") == chosen
    actual = (
        item.defaultTextColor()
        if isinstance(item, QGraphicsTextItem)
        else (item.brush().color() if kind == "radical" else item.pen().color())
    )
    assert actual == QColor(chosen)
    assert canvas.model.atoms[atom_id].color == atom_color
    after = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    # Changing the atom later never overwrites this mark's independent swatch.
    mark_before = mark_state_dict_for(canvas, item)
    _colors(canvas).apply_color_to_items(
        [visible_atom_item_for(canvas, atom_id)], QColor("#dd1122")
    )
    assert mark_state_dict_for(canvas, item) == mark_before
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    session = canvas.services.canvas_document_session_service
    first, second = tmp_path / "colored.png", tmp_path / "reopened.png"
    session.export_figure(str(first), fmt="png")
    actions = window.services.document_action_service
    path = tmp_path / "colored-mark.cdxml"
    assert actions.save_canvas_to_path(window, str(path))
    assert actions.load_canvas_from_path(window, str(path))
    reopened = active_canvas_for_window(window)
    assert reopened.services.canvas_document_session_service.snapshot_state() == after
    reopened.services.canvas_document_session_service.export_figure(
        str(second), fmt="png"
    )
    assert not QImage(str(first)).isNull()
    assert QImage(str(first)) == QImage(str(second))


@pytest.mark.parametrize("kind", ["plus", "radical", "circled_minus"])
@pytest.mark.parametrize("bound", [False, True])
def test_picked_swatch_direct_and_empty_click_target_marks(drawing, kind, bound):
    window, canvas = drawing
    atom_id = canvas.services.canvas_atom_mutation_service.add_atom("N", 0, 0)
    point = QPointF(35, -25)
    item = (
        add_mark_for_atom_for(canvas, atom_id, point, kind=kind)
        if bound
        else add_mark_for(canvas, point, kind=kind)
    )
    # A manually placed bound mark remains bound, but has no overlapping ink.
    canvas.services.move_controller.move_item(item, 45, -25)
    _color_mode(window)
    _swatch(window, "Red")
    before = canvas.services.canvas_document_session_service.snapshot_state()
    _click(canvas, item.sceneBoundingRect().center())
    assert (
        mark_state_dict_for(canvas, item)["color"]
        == color_tool_for_window(window).current_color
    )
    after = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    item.setSelected(True)
    _click(canvas, QPointF(130, 90))
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


@pytest.mark.parametrize("kind", ["plus", "radical", "circled_minus"])
@pytest.mark.parametrize("failure", ["disabled", "raise"])
def test_mark_color_publication_failure_restores_metadata_ink_and_history(
    drawing, monkeypatch, kind, failure
):
    _window, canvas = drawing
    first = add_mark_for(canvas, QPointF(20, 20), kind=kind)
    second = add_mark_for(canvas, QPointF(60, 20), kind=kind)
    second.setSelected(True)
    history = canvas.services.history_service
    before = canvas.services.canvas_document_session_service.snapshot_state()
    stacks = history.capture_stack_snapshot()
    before_state = [mark_state_dict_for(canvas, item) for item in (first, second)]

    def ink(item):
        return (
            (item.defaultTextColor(),)
            if isinstance(item, QGraphicsTextItem)
            else (item.pen(), item.brush())
        )

    before_ink = [ink(item) for item in (first, second)]

    def fail(_command):
        raise RuntimeError("synthetic publication failure")

    with monkeypatch.context() as patch:
        if failure == "disabled":
            patch.setattr(history.state, "enabled", False)
        else:
            patch.setattr(history, "push", fail)
        with pytest.raises(RuntimeError):
            _colors(canvas).apply_color_to_items([first, second], QColor("#123456"))
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert [
        mark_state_dict_for(canvas, item) for item in (first, second)
    ] == before_state
    assert [ink(item) for item in (first, second)] == before_ink
    assert second.isSelected()
    history.verify_stack_snapshot(stacks)
    _colors(canvas).apply_color_to_items([first, second], QColor("#123456"))
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


def test_hidden_carbon_keeps_its_representation_and_explains_stored_color(drawing):
    window, canvas = drawing
    atom_id = canvas.services.canvas_atom_mutation_service.add_atom("C", 0, 0)
    item = canvas.runtime_state.atom_graphics_state.atom_dots[atom_id]
    before_brush = item.brush()
    _color_mode(window)
    _swatch(window, "Red")
    _click(canvas, QPointF(0, 0))
    assert (
        canvas.model.atoms[atom_id].color == color_tool_for_window(window)._last_color
    )
    assert item.brush() == before_brush
    assert "implicit carbon" in window.statusBar().currentMessage()
    assert "stored" in window.statusBar().currentMessage()


def test_deferred_palette_does_not_paint_a_different_canvas(drawing, monkeypatch):
    window, first = drawing
    documents = window.services.canvas_document_service
    second = documents.new_canvas(window)
    atom_id = second.services.canvas_atom_mutation_service.add_atom("N", 0, 0)
    visible_atom_item_for(second, atom_id).setSelected(True)
    window.tab_references.canvas_tabs.setCurrentWidget(first)
    _color_mode(window)
    pending = []
    # The same production callback used by an actual palette mouse click,
    # but retain its timer so the interleaving is deterministic.
    routing = window.services.tool_routing_service
    original = routing.apply_color_preset
    monkeypatch.setattr(
        routing,
        "apply_color_preset",
        lambda window, value: original(
            window,
            value,
            qtimer=SimpleNamespace(
                singleShot=lambda delay, callback: pending.append(callback)
            ),
        ),
    )
    _swatch(window, "Red")
    assert len(pending) == 1
    first_before = first.services.canvas_document_session_service.snapshot_state()
    first_stacks = first.services.history_service.capture_stack_snapshot()
    window.tab_references.canvas_tabs.setCurrentWidget(second)
    second_before = second.services.canvas_document_session_service.snapshot_state()
    second_stacks = second.services.history_service.capture_stack_snapshot()
    pending.pop()()
    second_after = second.services.canvas_document_session_service.snapshot_state()
    documents.mark_clean(second)
    assert (
        first.services.canvas_document_session_service.snapshot_state() == first_before
    )
    assert second_after == second_before
    first.services.history_service.verify_stack_snapshot(first_stacks)
    second.services.history_service.verify_stack_snapshot(second_stacks)
    assert color_tool_for_window(window).current_color is None
    assert "canvas changed" in window.statusBar().currentMessage()
    assert "choose a swatch" in window.statusBar().currentMessage()


@pytest.mark.parametrize("mode", ["color", "ring_fill"])
def test_custom_palette_color_cancel_apply_undo_and_save(
    drawing, tmp_path, monkeypatch, mode
):
    window, canvas = drawing
    if mode == "color":
        atom_id = canvas.services.canvas_atom_mutation_service.add_atom("N", 0, 0)
        visible_atom_item_for(canvas, atom_id).setSelected(True)
        _color_mode(window)
    else:
        canvas.services.structure_build_service.add_benzene_ring(QPointF(0, 0))
        canvas.runtime_state.ring_items()[0].setSelected(True)
        QTest.mouseClick(
            window.findChild(QToolButton, "toolButton_ring_fill"),
            Qt.MouseButton.LeftButton,
        )
        QTest.qWait(1)
    button = window.findChild(QToolButton, f"{mode}_more_colors")
    assert button is not None and button.isVisible()
    before = canvas.services.canvas_document_session_service.snapshot_state()
    history = canvas.services.history_service
    stacks = history.capture_stack_snapshot()
    picked = [QColor(), QColor("#123456")]
    initial_colors = []

    def choose(initial, parent, title):
        initial_colors.append(initial.name())
        assert title == ("Color" if mode == "color" else "Ring Fill")
        return picked.pop(0)

    monkeypatch.setattr(QColorDialog, "getColor", choose)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QTest.qWait(1)
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.verify_stack_snapshot(stacks)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QTest.qWait(1)
    if mode == "color":
        assert canvas.model.atoms[atom_id].color == "#123456"
        assert color_tool_for_window(window).current_color == "#123456"
        assert not any(
            b.isChecked()
            for b in window.findChildren(QToolButton)
            if b.objectName().startswith("color_swatch_")
        )
    else:
        assert canvas.runtime_state.ring_items()[0].brush().color().name() == "#c4ccd5"
    after = canvas.services.canvas_document_session_service.snapshot_state()
    assert after != before
    history.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    history.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    actions = window.services.document_action_service
    path = tmp_path / "custom-color.cdxml"
    assert actions.save_canvas_to_path(window, str(path))
    assert actions.load_canvas_from_path(window, str(path))
    assert (
        active_canvas_for_window(
            window
        ).services.canvas_document_session_service.snapshot_state()
        == after
    )
    assert initial_colors == ["#000000", "#000000"]


def _cpp_toggle(button: QToolButton) -> None:
    QMetaObject.invokeMethod(button, "toggle", Qt.ConnectionType.DirectConnection)


def _swatches(window):
    return [
        b
        for b in window.findChildren(QToolButton)
        if b.objectName().startswith("color_swatch_")
    ]


def test_reflect_color_state_is_side_effect_free(drawing):
    window, canvas = drawing
    atoms = canvas.services.canvas_atom_mutation_service
    atom_id = atoms.add_atom("C", 0, 0)
    visible_atom_item_for(canvas, atom_id).setSelected(True)
    _color_mode(window)
    red = window.findChild(QToolButton, "color_swatch_red")
    QTest.mouseClick(red, Qt.MouseButton.LeftButton)
    QTest.qWait(10)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    stacks = canvas.services.history_service.capture_stack_snapshot()
    window.ui_references.tool_actions["select"].trigger()
    _color_mode(window)
    assert red.isChecked()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    canvas.services.history_service.verify_stack_snapshot(stacks)


def test_checked_color_swatch_toggle_applies_once_to_reflected_preset(drawing):
    window, canvas = drawing
    red_hex = "#d84a3a"
    atoms = canvas.services.canvas_atom_mutation_service
    first_id = atoms.add_atom("C", 0, 0)
    second_id = atoms.add_atom("C", 80, 0)
    first_item = visible_atom_item_for(canvas, first_id)
    second_item = visible_atom_item_for(canvas, second_id)

    _color_mode(window)
    red = window.findChild(QToolButton, "color_swatch_red")
    QTest.mouseClick(red, Qt.MouseButton.LeftButton)
    QTest.qWait(10)
    first_item.setSelected(True)
    _cpp_toggle(red)
    QTest.qWait(10)
    assert canvas.model.atoms[first_id].color == red_hex
    first_only = canvas.services.canvas_document_session_service.snapshot_state()

    first_item.setSelected(False)
    second_item.setSelected(True)
    window.ui_references.tool_actions["select"].trigger()
    _color_mode(window)
    assert red.isChecked()
    blue = window.findChild(QToolButton, "color_swatch_blue")
    assert not blue.isChecked()

    routing = window.services.tool_routing_service
    with mock.patch.object(
        routing, "apply_color_preset", wraps=routing.apply_color_preset
    ) as apply_preset:
        _cpp_toggle(red)
        QTest.qWait(10)
        apply_preset.assert_called_once_with(window, red_hex)

    assert canvas.model.atoms[second_id].color == red_hex
    assert canvas.model.atoms[first_id].color == red_hex
    assert red.isChecked()
    assert not blue.isChecked()
    assert sum(1 for b in _swatches(window) if b.isChecked()) == 1

    history = canvas.services.history_service
    history.undo()
    assert (
        canvas.services.canvas_document_session_service.snapshot_state() == first_only
    )
    history.redo()
    assert (
        canvas.model.atoms[second_id].color == red_hex
        and canvas.model.atoms[first_id].color == red_hex
    )

    QTest.mouseClick(blue, Qt.MouseButton.LeftButton)
    QTest.qWait(10)
    assert [b for b in _swatches(window) if b.isChecked()] == [blue]
