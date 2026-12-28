"""The selection frame, its rotation knob, and the outline that replaced the fill."""

import math

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QSpinBox, QToolButton

from chemvas.ui.canvas.pick_radius_access import atom_pick_radius_for
from chemvas.ui.molecule.atom_label_access import add_or_update_atom_label
from chemvas.ui.molecule.structure_mutation_access import add_bond_for
from chemvas.ui.scene.scene_decoration_access import (
    add_mark_for,
    add_mark_for_atom_for,
    add_shape_for,
    add_ts_bracket_for,
)
from chemvas.ui.selection.selection_handles import curved_midpoint
from chemvas.ui.selection.selection_outline_paths import simplified_outline_path
from chemvas.ui.window.main_window_config import (
    HANDLE_SCREEN_PX,
    ROTATION_HANDLE_STEM_PX,
    ROTATION_HANDLE_TYPE,
)
from chemvas.ui.window.main_window_ports import (
    history_service_for_window,
    select_all_for_window,
    set_bond_length_for_window,
    set_zoom_percent_for_window,
)
from tests.gui_workflow_support import _click, _key, _redo
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing
from tests.gui_workflow_support import qt_errors as qt_errors


def _ctrl(canvas, key):
    _key(canvas, key, Qt.KeyboardModifier.ControlModifier)


def _bonded_pair(canvas):
    a = canvas.services.canvas_atom_mutation_service.add_atom("C", -20.0, 0.0)
    b = canvas.services.canvas_atom_mutation_service.add_atom("C", 20.0, 0.0)
    bond_id = add_bond_for(canvas, a, b)
    canvas.bond_renderer.add_bond_graphics(bond_id)
    return a, b


def _select_all(window, canvas) -> None:
    # Select everything and settle the outline before reading it: under a
    # loaded CI runner the selection signal can land after the assertion.
    select_all_for_window(window)
    QApplication.processEvents()
    canvas.services.selection.update_selection_outline()
    QApplication.processEvents()


def _positions(canvas, *atom_ids):
    return [
        (canvas.model.atom_for_id(i).x, canvas.model.atom_for_id(i).y) for i in atom_ids
    ]


def _outlines(canvas, kind):
    return [
        item
        for item in canvas.runtime_state.selection_state.outlines
        if (item.data(2) or {}).get("kind") == kind
    ]


def _knob(canvas):
    knobs = [
        item
        for item in canvas.runtime_state.selection_state.outlines
        if item.data(1) == ROTATION_HANDLE_TYPE
    ]
    assert len(knobs) == 1
    return knobs[0]


def _knob_screen_pos(canvas, knob) -> QPoint:
    # The knob hangs a stem plus its own radius above the frame's top-centre,
    # in screen pixels, whatever the zoom.
    anchor = canvas.mapFromScene(knob.pos())
    return anchor - QPoint(0, round(ROTATION_HANDLE_STEM_PX + HANDLE_SCREEN_PX / 2))


@pytest.mark.parametrize(
    "gesture", ["selection", "handle", "rotation", "drag", "scroll"]
)
def test_stationary_release_after_view_change_keeps_the_last_preview(
    drawing, qt_errors, gesture
):
    window, canvas = drawing
    add = canvas.services.scene_decoration_service.add_arrow
    add(QPointF(18, 30), QPointF(83, 30), "arrow")
    add(QPointF(-70, 40), QPointF(-20, 40), "arrow")
    history = canvas.services.history_service
    history.undo()
    stacks = history.capture_stack_snapshot()
    assert stacks.redo_stack
    canvas.services.tool_mode_controller.set_tool("select")
    set_zoom_percent_for_window(window, 285)
    canvas.centerOn(0, 0)
    point = QPointF(46, 30)
    _click(canvas, point)
    canvas.services.selection.update_selection_outline()
    start = canvas.mapFromScene(point)
    if gesture == "handle":
        start = canvas.mapFromScene(QPointF(83, 30))
    elif gesture == "rotation":
        start = _knob_screen_pos(canvas, _knob(canvas))
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    view = canvas.viewport()
    left = Qt.MouseButton.LeftButton
    QTest.mousePress(view, left, pos=start)
    tool = canvas.services.tool_controller.active
    assert tool.has_active_gesture
    if gesture == "handle":
        assert tool._active_handle is not None
    elif gesture == "rotation":
        assert tool._rotation_session is not None
    if gesture == "drag":
        start += QPoint(-85, 40)
        QTest.mouseMove(view, start)
    preview = snapshot()
    position = canvas.mapToScene(start)
    if gesture == "scroll":
        bar = canvas.verticalScrollBar()
        bar.setValue(bar.value() + 60)
    else:
        _key(canvas, Qt.Key.Key_F5)
    assert canvas.mapToScene(start) != position
    QTest.mouseRelease(view, left, pos=start)
    assert not qt_errors
    assert snapshot() == preview
    if gesture == "drag":
        assert preview != before
        history.undo()
        assert snapshot() == before
    else:
        history.verify_stack_snapshot(stacks)


def _swept(canvas, start: QPoint, center_scene: QPointF, degrees: float) -> QPoint:
    center = canvas.mapFromScene(center_scene)
    dx, dy = start.x() - center.x(), start.y() - center.y()
    radians = math.radians(degrees)
    return QPoint(
        round(center.x() + dx * math.cos(radians) - dy * math.sin(radians)),
        round(center.y() + dx * math.sin(radians) + dy * math.cos(radians)),
    )


ORIGIN = QPointF(0.0, 0.0)


def _drag_knob(canvas, degrees, *, center=ORIGIN, cancel=False, after_move=None):
    start = _knob_screen_pos(canvas, _knob(canvas))
    end = _swept(canvas, start, center, degrees)
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end, 30)
    if after_move is not None:
        after_move()
    if cancel:
        _key(canvas, Qt.Key.Key_Escape)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    QApplication.processEvents()


def _assert_rotated(canvas, atom_ids, before, degrees, *, center=ORIGIN):
    radians = math.radians(degrees)
    for atom_id, (x, y) in zip(atom_ids, before, strict=True):
        dx, dy = x - center.x(), y - center.y()
        expected = (
            center.x() + dx * math.cos(radians) - dy * math.sin(radians),
            center.y() + dx * math.sin(radians) + dy * math.cos(radians),
        )
        atom = canvas.model.atom_for_id(atom_id)
        assert abs(atom.x - expected[0]) < 0.6, (atom_id, atom.x, expected)
        assert abs(atom.y - expected[1]) < 0.6, (atom_id, atom.y, expected)


def test_two_bonded_atoms_get_a_frame_and_a_rotation_knob(drawing):
    window, canvas = drawing
    _bonded_pair(canvas)
    _select_all(window, canvas)

    assert len(_outlines(canvas, "frame")) == 1
    knob = _knob(canvas)
    assert knob.data(0) == "handle"
    frame = _outlines(canvas, "frame")[0]
    assert knob.pos() == QPointF(
        frame.path().boundingRect().center().x(), frame.path().boundingRect().top()
    )


def test_a_lone_atom_gets_no_frame(drawing):
    window, canvas = drawing
    canvas.services.canvas_atom_mutation_service.add_atom("C", 0.0, 0.0)
    _select_all(window, canvas)

    assert _outlines(canvas, "frame") == []
    assert [
        item
        for item in canvas.runtime_state.selection_state.outlines
        if item.data(0) == "handle"
    ] == []


def test_a_single_arrow_gets_a_frame(drawing):
    window, canvas = drawing
    canvas.services.scene_decoration_service.add_arrow(
        QPointF(-30.0, 0.0), QPointF(30.0, 0.0), "arrow"
    )
    _select_all(window, canvas)

    assert len(_outlines(canvas, "frame")) == 1
    _knob(canvas)


def _select_item_and_bond(window, canvas, point):
    window.ui_references.tool_action_for_key("select").trigger()
    _click(canvas, point)
    QTest.mouseClick(
        canvas.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ShiftModifier,
        canvas.mapFromScene(ORIGIN),
    )
    QApplication.processEvents()


@pytest.mark.parametrize(
    ("kind", "method"), [("line", "keys"), ("curved_single", "keys"), ("line", "knob")]
)
def test_rotated_endpoint_edits_only_its_line_in_a_mixed_selection(
    drawing, kind, method
):
    window, canvas = drawing
    set_zoom_percent_for_window(window, 200)
    ids = _bonded_pair(canvas)
    item = canvas.services.scene_decoration_service.add_arrow(
        QPointF(-60, 60), QPointF(60, 60), kind
    )
    _select_item_and_bond(window, canvas, item.path().pointAtPercent(0.25))
    handles = canvas.runtime_state.handle_state
    assert handles.target is item and handles.active_handles
    if method == "knob":
        _drag_knob(canvas, 45, center=QPointF(0, 30))
    else:
        _key(canvas, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)

    record = canvas.render_context.arrows.record(item)
    start, end = QPointF(*record.start), QPointF(*record.end)
    expected = [start, end]
    if record.control is not None:
        expected.insert(1, curved_midpoint(start, QPointF(*record.control), end))
    assert [handle.scenePos() for handle in handles.active_handles] == expected
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    turned = snapshot()
    positions = _positions(canvas, *ids)
    view = canvas.viewport()
    pos = canvas.mapFromScene(end)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=pos)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=pos + QPoint(30, 24))
    edited = canvas.render_context.arrows.record(item)
    assert edited.start == record.start and edited.end != record.end
    assert _positions(canvas, *ids) == positions
    after = snapshot()
    _ctrl(canvas, Qt.Key.Key_Z)
    assert snapshot() == turned
    assert [handle.scenePos() for handle in handles.active_handles] == expected
    _redo(canvas)
    assert snapshot() == after
    assert handles.active_handles[-1].scenePos() == QPointF(*edited.end)


@pytest.mark.parametrize("kind", ["shape", "orbital"])
def test_flipping_a_mixed_selection_moves_the_visible_handles_with_the_item(
    drawing, kind
):
    window, canvas = drawing
    _bonded_pair(canvas)
    point = QPointF(0, 60)
    if kind == "shape":
        item = add_shape_for(canvas, QRectF(-30, 40, 60, 40), shape_kind="rect")
    else:
        item = canvas.services.scene_decoration_service.add_orbital(point)
    _select_item_and_bond(window, canvas, point)
    handles = canvas.runtime_state.handle_state
    assert handles.target is item and handles.active_handles
    before = [h.scenePos() for h in handles.active_handles]
    center = item.sceneBoundingRect().center()
    _key(
        canvas,
        Qt.Key.Key_V,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    delta = item.sceneBoundingRect().center() - center
    assert delta.y() < -20
    assert [h.scenePos() for h in handles.active_handles] == [p + delta for p in before]
    _ctrl(canvas, Qt.Key.Key_Z)
    assert [h.scenePos() for h in handles.active_handles] == before
    _redo(canvas)
    assert [h.scenePos() for h in handles.active_handles] == [p + delta for p in before]


def _asymmetric_group(window, canvas):
    ids = _bonded_pair(canvas)
    arrow = canvas.services.scene_decoration_service.add_arrow(
        QPointF(20, 60), QPointF(140, 60), "arrow"
    )
    note = canvas.services.note_controller.create_text_note(QPointF(0, 20), "A")
    _select_all(window, canvas)
    _ctrl(canvas, Qt.Key.Key_G)
    return ids, arrow, note


def _turn_group(window, canvas, degrees, method):
    if method == "keys":
        key = Qt.Key.Key_Up if degrees < 0 else Qt.Key.Key_Down
        _key(canvas, key, Qt.KeyboardModifier.AltModifier)
        return
    angle = window.findChild(QSpinBox, "rotateAngleInput")
    if method == "menu":
        edit = next(a.menu() for a in window.menuBar().actions() if a.text() == "Edit")
        next(
            a for a in edit.actions() if a.text().split("\t")[0] == "Rotate..."
        ).trigger()
        QApplication.processEvents()
        assert angle.hasFocus()
        QTest.keyClicks(angle, str(degrees))
        _key(angle, Qt.Key.Key_Return)
        return
    button = window.findChild(QToolButton, "rotateApplyButton")
    assert angle.isVisible() and button.isEnabled()
    angle.setValue(degrees)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()


@pytest.mark.parametrize("first", ["keys", "button", "menu"])
@pytest.mark.parametrize("second", ["keys", "button", "menu"])
def test_opposite_rotations_keep_a_group_in_place_and_undo_separately(
    drawing, first, second
):
    window, canvas = drawing
    ids, arrow, note = _asymmetric_group(window, canvas)
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    positions = _positions(canvas, *ids)
    arrow_center = arrow.sceneBoundingRect().center()
    note_center = note.sceneBoundingRect().center()

    _turn_group(window, canvas, -15, first)
    _assert_rotated(canvas, ids, positions, -15, center=QPointF(60, 30))
    turned = snapshot()
    _turn_group(window, canvas, 15, second)
    for actual, expected in zip(_positions(canvas, *ids), positions, strict=True):
        assert actual == pytest.approx(expected)
    assert (arrow.sceneBoundingRect().center() - arrow_center).manhattanLength() < 1e-8
    assert (note.sceneBoundingRect().center() - note_center).manhattanLength() < 1e-8
    assert note.rotation() == 0
    after = snapshot()
    assert after["groups"] == before["groups"]
    _ctrl(canvas, Qt.Key.Key_Z)
    assert snapshot() == turned
    _redo(canvas)
    assert snapshot() == after


@pytest.mark.parametrize("interrupt", ["reselect", "nudge", "undo_redo"])
def test_rotation_keys_use_current_bounds_after_a_new_selection_or_edit(
    drawing, interrupt
):
    window, canvas = drawing
    ids, arrow, note = _asymmetric_group(window, canvas)
    _key(canvas, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    if interrupt == "reselect":
        _click(canvas, QPointF(-100, 100))
        _click(canvas, note.sceneBoundingRect().center())
    elif interrupt == "nudge":
        _key(canvas, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    else:
        _ctrl(canvas, Qt.Key.Key_Z)
        _redo(canvas)
    controller = canvas.services.scene_transform_controller
    center = controller._rotation_center(set(ids), [arrow, note])
    assert (center - QPointF(60, 30)).manhattanLength() > 5
    positions = _positions(canvas, *ids)
    _key(canvas, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    _assert_rotated(canvas, ids, positions, 15, center=center)


def test_dragging_the_knob_rotates_the_selection_as_one_history_step(drawing):
    window, canvas = drawing
    set_zoom_percent_for_window(window, 200)
    a, b = _bonded_pair(canvas)
    _select_all(window, canvas)
    before = _positions(canvas, a, b)
    history = history_service_for_window(window)
    count = len(history.state.history)

    _drag_knob(canvas, 90.0)

    _assert_rotated(canvas, (a, b), before, 90.0)
    assert len(history.state.history) == count + 1
    # The frame followed the turn and still offers its knob.
    _knob(canvas)
    _ctrl(canvas, Qt.Key.Key_Z)
    assert _positions(canvas, a, b) == before
    _redo(canvas)
    _assert_rotated(canvas, (a, b), before, 90.0)


@pytest.mark.parametrize("preview", [False, True])
def test_group_rotation_uses_release_when_the_last_move_is_missing(drawing, preview):
    window, canvas = drawing
    ids = _bonded_pair(canvas)
    # The arrow spans the group, so the pivot stays at the origin.
    canvas.services.scene_decoration_service.add_arrow(
        QPointF(-80, -65), QPointF(80, 65), "arrow"
    )
    note = canvas.services.note_controller.create_text_note(QPointF(-48, 20), "A")
    _select_all(window, canvas)
    _ctrl(canvas, Qt.Key.Key_G)
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    assert before["groups"]
    positions = _positions(canvas, *ids)
    viewport = canvas.viewport()
    start = _knob_screen_pos(canvas, _knob(canvas))
    end = _swept(canvas, start, ORIGIN, 80)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    if preview:
        QTest.mouseMove(viewport, _swept(canvas, start, ORIGIN, 30), 30)
        assert 25 < note.rotation() < 35
    QTest.mouseRelease(
        viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, end
    )
    QApplication.processEvents()

    _assert_rotated(canvas, ids, positions, 75)
    assert note.rotation() == 75
    after = snapshot()
    assert after["groups"] == before["groups"]
    _ctrl(canvas, Qt.Key.Key_Z)
    assert snapshot() == before
    _redo(canvas)
    assert snapshot() == after


def test_escape_cancels_a_rotation_drag(drawing, tmp_path):
    window, canvas = drawing
    set_zoom_percent_for_window(window, 200)
    a, b = _bonded_pair(canvas)
    _select_all(window, canvas)
    document_action = window.services.document_action_service
    assert document_action.save_canvas_to_path(window, str(tmp_path / "turn.cdxml"))
    baseline = canvas.services.canvas_document_session_service.snapshot_state()
    history = history_service_for_window(window)
    count = len(history.state.history)

    before = _positions(canvas, a, b)

    def turned() -> None:
        # The drag really took hold before Escape undid it.
        _assert_rotated(canvas, (a, b), before, 60.0)

    _drag_knob(canvas, 60.0, cancel=True, after_move=turned)

    assert canvas.services.canvas_document_session_service.snapshot_state() == baseline
    assert len(history.state.history) == count
    assert not window.isWindowModified()


def test_a_click_on_the_knob_without_moving_changes_nothing(drawing, tmp_path):
    window, canvas = drawing
    a, b = _bonded_pair(canvas)
    _select_all(window, canvas)
    document_action = window.services.document_action_service
    assert document_action.save_canvas_to_path(window, str(tmp_path / "still.cdxml"))
    before = _positions(canvas, a, b)
    history = history_service_for_window(window)
    count = len(history.state.history)

    _drag_knob(canvas, 0.0)

    assert _positions(canvas, a, b) == before
    assert len(history.state.history) == count
    assert not window.isWindowModified()


@pytest.mark.parametrize("preview_return", [False, True])
def test_a_drag_back_to_its_start_restores_the_positions_exactly(
    drawing, preview_return
):
    window, canvas = drawing
    set_zoom_percent_for_window(window, 200)
    # Coordinates that floating-point rotation by zero does not reproduce.
    a = canvas.services.canvas_atom_mutation_service.add_atom("C", -20.1, 0.3)
    b = canvas.services.canvas_atom_mutation_service.add_atom("C", 19.7, 0.3)
    bond_id = add_bond_for(canvas, a, b)
    canvas.bond_renderer.add_bond_graphics(bond_id)
    _select_all(window, canvas)
    before = _positions(canvas, a, b)
    history = history_service_for_window(window)
    count = len(history.state.history)
    viewport = canvas.viewport()
    start = _knob_screen_pos(canvas, _knob(canvas))
    away = _swept(canvas, start, ORIGIN, 50.0)

    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(viewport, away, 30)
    assert _positions(canvas, a, b) != before
    if preview_return:
        QTest.mouseMove(viewport, start, 30)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=start)
    QApplication.processEvents()

    # Bit-for-bit, not merely close: a zero sweep is the identity.
    assert _positions(canvas, a, b) == before
    assert len(history.state.history) == count


@pytest.mark.parametrize("release_shift_first", [False, True])
def test_shift_snaps_the_sweep_to_fifteen_degree_steps(drawing, release_shift_first):
    window, canvas = drawing
    set_zoom_percent_for_window(window, 200)
    a, b = _bonded_pair(canvas)
    _select_all(window, canvas)
    before = _positions(canvas, a, b)
    viewport = canvas.viewport()
    start = _knob_screen_pos(canvas, _knob(canvas))
    end = _swept(canvas, start, ORIGIN, 80.0)

    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(end),
        QPointF(viewport.mapToGlobal(end)),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ShiftModifier,
    )
    QApplication.sendEvent(viewport, move)
    modifiers = (
        Qt.KeyboardModifier.NoModifier
        if release_shift_first
        else Qt.KeyboardModifier.ShiftModifier
    )
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, modifiers, end)
    QApplication.processEvents()

    _assert_rotated(canvas, (a, b), before, 75.0)


@pytest.mark.parametrize("zoom", [50, 300])
def test_the_knob_is_picked_through_the_view_transform(drawing, zoom):
    window, canvas = drawing
    set_zoom_percent_for_window(window, zoom)
    _bonded_pair(canvas)
    _select_all(window, canvas)
    knob = _knob(canvas)
    hit_testing = canvas.services.hit_testing_service
    knob_screen = _knob_screen_pos(canvas, knob)

    # Six screen pixels off the knob's centre is inside its 14 px hit area
    # (and beside its stem), whatever the zoom.
    for dx in (-6, 6):
        on_knob = canvas.mapToScene(knob_screen + QPoint(dx, 0))
        assert hit_testing.item_at_scene_pos(on_knob) is knob, (zoom, dx)
    # Eight screen pixels to the side is off it; it would still be inside
    # one 14 units wide in the document (42 px at 300 %).
    beside = canvas.mapToScene(knob_screen + QPoint(8, 0))
    assert hit_testing.item_at_scene_pos(beside) is not knob


def test_bonded_carbons_share_one_band_without_atom_bubbles(drawing):
    window, canvas = drawing
    a, b = _bonded_pair(canvas)
    _select_all(window, canvas)

    (component,) = _outlines(canvas, "component")
    bounds = component.path().boundingRect()
    assert bounds.height() < atom_pick_radius_for(canvas) * 2.0
    assert component.brush().style() == Qt.BrushStyle.NoBrush
    assert component.pen().isCosmetic()


def test_a_labelled_atom_and_a_lone_atom_keep_their_own_marks(drawing):
    window, canvas = drawing
    carbon = canvas.services.canvas_atom_mutation_service.add_atom("C", -20.0, 0.0)
    oxygen = canvas.services.canvas_atom_mutation_service.add_atom("O", 20.0, 0.0)
    add_or_update_atom_label(canvas, oxygen, "O", record=False)
    bond_id = add_bond_for(canvas, carbon, oxygen)
    canvas.bond_renderer.add_bond_graphics(bond_id)
    canvas.services.canvas_atom_mutation_service.add_atom("C", 80.0, 0.0)
    _select_all(window, canvas)

    components = sorted(
        _outlines(canvas, "component"),
        key=lambda item: item.path().boundingRect().left(),
    )
    assert len(components) == 2
    labelled, lone = components
    radius = atom_pick_radius_for(canvas)
    # The label end of the band is boxed, so the band is as tall as the box.
    assert labelled.path().boundingRect().height() >= radius * 2.0 - 0.5
    # A lone atom is a ring of the pick radius.
    assert abs(lone.path().boundingRect().height() - radius * 2.0) < 0.5


def test_a_ring_double_bond_band_stays_on_the_atom_axis(drawing):
    window, canvas = drawing
    # A ring drawn atom by atom, as a loaded document is: the renderer puts
    # each double bond's second line inside the ring from the cycle alone,
    # with no ring item to name a centre.
    atom_ids = [
        canvas.services.canvas_atom_mutation_service.add_atom(
            "C", 30.0 * math.cos(k * math.pi / 3.0), 30.0 * math.sin(k * math.pi / 3.0)
        )
        for k in range(6)
    ]
    double_bond_ids = []
    for k in range(6):
        order = 2 if k % 2 == 0 else 1
        bond_id = add_bond_for(canvas, atom_ids[k], atom_ids[(k + 1) % 6], order)
        canvas.bond_renderer.add_bond_graphics(bond_id)
        if order == 2:
            double_bond_ids.append(bond_id)
    controller = canvas.services.selection

    for bond_id in double_bond_ids:
        bond = canvas.model.bonds[bond_id]
        lines = [
            item.line()
            for item in canvas.runtime_state.bond_graphics_state.bond_items.get(
                bond_id, []
            )
        ]
        assert len(lines) == 2
        lengths = sorted(line.length() for line in lines)
        # One line spans the atoms, the other is the shortened inner line.
        assert lengths[0] < lengths[1] - 1.0
        a, b = canvas.model.atom_for_id(bond.a), canvas.model.atom_for_id(bond.b)
        axis_mid = QPointF((a.x + b.x) / 2.0, (a.y + b.y) / 2.0)
        band_mid = (
            controller.outline_service.selection_path_for_bond(bond_id)
            .boundingRect()
            .center()
        )
        # The band follows the line on the atom axis, not the midpoint between
        # the outer and the shortened inner line, so it meets the single
        # bonds' bands at the ring vertices without a step.
        assert (band_mid - axis_mid).manhattanLength() < 0.3, bond_id


@pytest.mark.parametrize("length", [20.0, 40.0, 90.0])
@pytest.mark.parametrize(
    "style, order", [("single", 2), ("double_either", 2), ("single", 3)]
)
def test_multiple_bond_outline_is_one_piece_around_every_line(
    drawing, length, style, order
):
    window, canvas = drawing
    set_bond_length_for_window(window, length)
    add_atom = canvas.services.canvas_atom_mutation_service.add_atom
    bond_id = add_bond_for(
        canvas, add_atom("C", 0.0, 0.0), add_atom("C", length, 0.0), order
    )
    canvas.model.bonds[bond_id].style = style
    canvas.bond_renderer.add_bond_graphics(bond_id)
    path = canvas.services.selection.outline_service.selection_path_for_bond(bond_id)
    assert len(simplified_outline_path(path).toSubpathPolygons()) == 1
    items = canvas.runtime_state.bond_graphics_state.bond_items[bond_id]
    assert len(items) == order
    for item in items:
        line = item.line()
        assert path.contains(line.p1()) and path.contains(line.p2())


def test_showing_handles_leaves_the_item_pen_alone(drawing):
    window, canvas = drawing
    arrow = canvas.services.scene_decoration_service.add_arrow(
        QPointF(-30.0, 0.0), QPointF(30.0, 0.0), "arrow"
    )
    pen_before = arrow.pen()

    canvas.services.handle_overlay_service.show_endpoint_handles(arrow)

    assert arrow.pen().color().name() == pen_before.color().name()
    assert arrow.pen().widthF() == pen_before.widthF()


def test_native_caption_rotation_drag_restores_the_whole_selection(drawing, tmp_path):
    from tests.test_native_caption_fonts import CAPTION
    from tests.test_native_structure_clipboard import _open

    window, canvas = drawing
    raw = CAPTION.format(family="Arial").replace(
        "</page>",
        '<fragment id="40"><n id="41" p="180 100"/><n id="42" p="220 100"/>'
        '<b id="43" B="41" E="42"/></fragment></page>',
    )
    session = _open(canvas, raw.encode())
    errors = []
    canvas.runtime_state.callback_state.error = errors.append
    _select_all(window, canvas)
    before = session.snapshot_state()
    history = history_service_for_window(window).state
    undo, redo = tuple(history.history), tuple(history.redo_stack)
    center = _outlines(canvas, "frame")[0].path().boundingRect().center()
    _drag_knob(canvas, 30.0, center=center)
    assert len(errors) == 1 and "rotation" in errors[0].lower()
    assert session.snapshot_state() == before
    assert (tuple(history.history), tuple(history.redo_stack)) == (undo, redo)
    session.save_to_file(str(tmp_path / "after.cdxml"))


def _frame_rect(canvas):
    (frame,) = _outlines(canvas, "frame")
    return frame.mapRectToScene(frame.path().boundingRect())


def _mixed_drawing(canvas):
    """Two bonded atoms with one of everything else a rotation turns."""
    a, _b = _bonded_pair(canvas)
    services = canvas.services
    return [
        add_mark_for_atom_for(canvas, a, QPointF(-32.0, -12.0), kind="plus"),
        add_mark_for(canvas, QPointF(-50.0, 30.0), kind="minus"),
        add_shape_for(canvas, QRectF(40.0, -40.0, 30.0, 20.0), shape_kind="rect"),
        add_ts_bracket_for(canvas, QRectF(-90.0, -30.0, 20.0, 40.0)),
        services.scene_decoration_service.add_arrow(
            QPointF(40.0, 10.0), QPointF(80.0, 10.0), "arrow"
        ),
        services.note_controller.create_text_note(QPointF(-10.0, 40.0), "A caption"),
    ]


def test_the_frame_encloses_everything_the_knob_turns(drawing):
    window, canvas = drawing
    items = _mixed_drawing(canvas)
    _select_all(window, canvas)

    session = canvas.services.scene_transform_controller.begin_rotation_drag(ORIGIN)
    turned = [item for item, _state in session.item_states]

    assert set(turned) == set(items)
    frame = _frame_rect(canvas)
    for item in turned:
        assert frame.contains(item.sceneBoundingRect()), item.data(0)


def test_the_frame_keeps_the_same_distance_from_labels_on_every_side(drawing):
    window, canvas = drawing
    atoms = canvas.services.canvas_atom_mutation_service
    ids = [
        atoms.add_atom("C", x, y)
        for x, y in ((-40.0, 0.0), (0.0, -40.0), (40.0, 0.0), (0.0, 40.0))
    ]
    for a, b in ((0, 1), (1, 2), (2, 3)):
        bond_id = add_bond_for(canvas, ids[a], ids[b])
        canvas.bond_renderer.add_bond_graphics(bond_id)
    _select_all(window, canvas)
    bare = _frame_rect(canvas)
    for atom_id in ids:
        add_or_update_atom_label(canvas, atom_id, "O")
    _select_all(window, canvas)

    # The atoms' circles already hold a one-letter label; the empty margins of
    # its text box may not push the frame out.
    labelled = _frame_rect(canvas)
    for side in ("left", "top", "right", "bottom"):
        assert getattr(labelled, side)() == pytest.approx(
            getattr(bare, side)(), abs=0.5
        )


def test_the_frame_encloses_a_letter_larger_than_its_atom_circle(drawing):
    window, canvas = drawing
    a, _b = _bonded_pair(canvas)
    add_or_update_atom_label(canvas, a, "O")
    label = canvas.runtime_state.atom_graphics_state.atom_items[a]
    font = label.font()
    font.setPointSizeF(font.pointSizeF() * 4)
    label.setFont(font)
    _select_all(window, canvas)
    ink = label.export_scene_bounding_rect()
    assert ink.width() > 2 * atom_pick_radius_for(canvas)
    assert _frame_rect(canvas).contains(ink)


def test_shapes_and_notes_alone_still_get_no_frame(drawing):
    window, canvas = drawing
    add_shape_for(canvas, QRectF(-40.0, -40.0, 60.0, 40.0), shape_kind="rect")
    _select_all(window, canvas)
    assert _outlines(canvas, "frame") == []
    canvas.services.note_controller.create_text_note(QPointF(0.0, 40.0), "A caption")
    _select_all(window, canvas)
    assert _outlines(canvas, "frame") == []


def test_the_frame_refreshes_when_only_the_selected_notes_change(drawing):
    _window, canvas = drawing
    a, b = _bonded_pair(canvas)
    note = canvas.services.note_controller.create_text_note(
        QPointF(-10.0, 40.0), "Short"
    )
    selection = canvas.services.selection
    selection.restore_ids({a, b}, {0})
    without_note = _frame_rect(canvas)
    assert not without_note.contains(note.sceneBoundingRect())

    selection.select_note(note, additive=True)
    assert _frame_rect(canvas).contains(note.sceneBoundingRect())

    canvas.services.note_controller.begin_note_edit(note)
    note.textCursor().insertText("A caption much longer than it was before")
    assert _frame_rect(canvas).contains(note.sceneBoundingRect())
    canvas.services.note_controller.finish_note_edit()

    selection.clear_note_selection()
    assert _frame_rect(canvas) == without_note


def test_the_whole_frame_follows_a_move_and_a_rotation_drag(drawing):
    window, canvas = drawing
    items = _mixed_drawing(canvas)
    _select_all(window, canvas)
    before = _frame_rect(canvas)
    viewport = canvas.viewport()

    def encloses_all() -> None:
        frame = _frame_rect(canvas)
        for item in items:
            assert frame.contains(item.sceneBoundingRect()), item.data(0)

    start = canvas.mapFromScene(QPointF(20.0, 0.0))
    end = start + QPoint(36, 18)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(viewport, end, 30)
    encloses_all()
    # The window shows the drawing at 180 %.
    moved = _frame_rect(canvas).topLeft() - before.topLeft()
    assert (moved.x(), moved.y()) == pytest.approx((20.0, 10.0), abs=0.6)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    QApplication.processEvents()

    _drag_knob(
        canvas, 40.0, center=_frame_rect(canvas).center(), after_move=encloses_all
    )
    encloses_all()
