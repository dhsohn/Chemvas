"""Equilibrium flips preserve the drawn harpoons and readable label pairing."""

import json
import os
from copy import deepcopy
from unittest.mock import Mock

from tests.document_file_helpers import read_payload

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QImage, QTransform
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chemvas.bootstrap.main_window import build_main_window
from chemvas.domain.document import (
    CANVAS_FILE_VERSION,
    build_document_payload,
    extract_document_state,
    validate_clipboard_selection_payload,
)
from chemvas.ui.annotations.state import scene_item_state_for
from chemvas.ui.canvas.canvas_document_metadata_state import (
    document_is_dirty_for,
    mark_document_clean_for,
)
from chemvas.ui.scene.scene_flip_geometry import flip_center_for_selection
from chemvas.ui.window.main_window_ports import active_canvas_for_window
from tests.canvas_factory import build_canvas_view
from tests.document_file_helpers import read_document, write_document

KINDS = ("equilibrium", "equilibrium_forward", "equilibrium_reverse")


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


@pytest.fixture
def canvases(app):
    opened = []

    def create():
        view = build_canvas_view()
        view.services.tool_mode_controller.set_tool("select")
        opened.append(view)
        return view

    yield create
    for view in reversed(opened):
        view.services.canvas_scene_reset_service.clear_scene()
        view.close()
        view.deleteLater()
    app.processEvents()


@pytest.fixture
def canvas(canvases):
    return canvases()


def _segments(path):
    """Independent undirected shaft/barb line oracle, ignoring path ordering."""
    result = []
    last = None
    for index in range(path.elementCount()):
        element = path.elementAt(index)
        point = (round(element.x, 8), round(element.y, 8))
        if element.isLineTo():
            result.append(tuple(sorted((last, point))))
        last = point
    return sorted(result)


def _labels(item):
    return {
        child.toPlainText(): child.sceneBoundingRect().center()
        for child in item.childItems()
        if child.data(0) == "arrow_label"
    }


def _arrow(canvas, kind, end=(60, 0)):
    item = canvas.services.scene_decoration_service.add_arrow(
        QPointF(-end[0], -end[1]), QPointF(*end), kind
    )
    state = scene_item_state_for(canvas, item)
    state["labels"] = {"above": "k_1", "below": "k_-1"}
    state["color"] = "#Ab2374"
    canvas.services.scene_item_controller.apply_scene_item_state(item, state)
    canvas.services.move_controller.move_item(item, 23.75, 41.5)
    item.setSelected(True)
    canvas.services.history_service.clear()
    return item


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("end", [(60, 0), (0, 60), (52, 30)])
@pytest.mark.parametrize("horizontal", [True, False])
def test_flip_matches_path_mirror_and_readable_label_centres(
    canvas, kind, end, horizontal
):
    item = _arrow(canvas, kind, end)
    controller = canvas.services.scene_transform_controller
    center = flip_center_for_selection(
        set(), [item], atoms={}, flip_bounds_getter=controller._flip_bounds_for_item
    )
    transform = QTransform()
    transform.translate(center.x(), center.y())
    transform.scale(-1 if horizontal else 1, 1 if horizontal else -1)
    transform.translate(-center.x(), -center.y())
    before = canvas.services.canvas_document_session_service.snapshot_state()
    original_path = item.mapToScene(item.path())
    original_labels = _labels(item)
    controller.flip_selected_items(horizontal)
    assert _segments(item.mapToScene(item.path())) == _segments(
        transform.map(original_path)
    )
    assert scene_item_state_for(canvas, item)["mirrored"] is True
    assert item.pen().color().name() == "#ab2374"
    for text, position in _labels(item).items():
        expected = transform.map(original_labels[text])
        assert (position.x(), position.y()) == pytest.approx(
            (expected.x(), expected.y()), abs=1e-10
        )
    for child in item.childItems():
        if child.data(0) == "arrow_label":
            assert child.rotation() == 0
            assert child.transform().isIdentity()
    after = canvas.services.canvas_document_session_service.snapshot_state()
    assert len(canvas.services.history_service.state.history) == 1
    canvas.services.history_service.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    canvas.services.history_service.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after
    controller.flip_selected_items(horizontal)
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


@pytest.mark.parametrize("kind", KINDS)
def test_mirror_survives_native_and_clipboard_roundtrip_with_same_ink(
    canvases, kind, tmp_path
):
    canvas = canvases()
    item = _arrow(canvas, kind)
    canvas.services.scene_transform_controller.flip_selected_items(False)
    state = canvas.services.canvas_document_session_service.snapshot_state()
    document = tmp_path / "equilibrium.cdxml"
    write_document(document, state, version=CANVAS_FILE_VERSION)
    serialized = read_payload(document.read_text())
    assert serialized["version"] == CANVAS_FILE_VERSION
    assert serialized["state"]["arrows"][0]["mirrored"] is True
    before_bytes = document.read_bytes()
    restored = canvases()
    restored.services.canvas_document_session_service.restore_state(
        read_document(document).state
    )
    assert restored.services.canvas_document_session_service.snapshot_state() == state
    rebuilt = restored.runtime_state.arrow_items()[0]
    assert _segments(rebuilt.mapToScene(rebuilt.path())) == _segments(
        item.mapToScene(item.path())
    )
    assert _labels(rebuilt) == _labels(item)
    for view, name in ((canvas, "live"), (restored, "restored")):
        view.services.canvas_document_session_service.export_figure(
            str(tmp_path / f"{name}.png"), fmt="png"
        )
    assert QImage(str(tmp_path / "live.png")) == QImage(str(tmp_path / "restored.png"))
    assert not QImage(str(tmp_path / "live.png")).isNull()
    payload = (
        canvas.services.scene_clipboard_controller.selection_payload_for_clipboard()
    )
    assert validate_clipboard_selection_payload(payload)
    assert payload["version"] == 3
    assert payload["scene_items"][0]["mirrored"] is True
    target = canvases()
    clip = target.services.scene_clipboard_controller
    assert clip.paste_selection_from_clipboard(
        payload_provider=lambda: (payload, json.dumps(payload))
    )
    pasted = target.runtime_state.arrow_items()[0]
    pasted_state = scene_item_state_for(target, pasted)
    for key in ("kind", "mirrored", "labels", "color"):
        assert pasted_state[key] == state["arrows"][0][key]
    pasted_after = target.services.canvas_document_session_service.snapshot_state()
    target.services.history_service.undo()
    assert not target.runtime_state.arrow_items()
    target.services.history_service.redo()
    assert (
        target.services.canvas_document_session_service.snapshot_state() == pasted_after
    )
    assert document.read_bytes() == before_bytes
    assert canvas.services.canvas_document_session_service.snapshot_state() == state


@pytest.mark.parametrize("kind", KINDS)
def test_half_turn_keeps_rate_labels_with_the_same_harpoons(canvas, kind):
    item = _arrow(canvas, kind)
    services = canvas.services
    snapshot = services.canvas_document_session_service.snapshot_state
    before = snapshot()
    services.scene_transform_controller.rotate_selected_items(180)

    # With the forward shaft now pointing left below the reverse shaft,
    # k1 must be below the arrow, still upright.
    path = item.mapToScene(item.path())
    assert path.elementAt(0).x > path.elementAt(1).x
    labels = _labels(item)
    assert (
        labels["k1"].y() > path.elementAt(0).y > path.elementAt(4).y > labels["k-1"].y()
    )
    assert all(child.rotation() == 0 for child in item.childItems())
    after = snapshot()
    copied = services.scene_clipboard_controller.selection_payload_for_clipboard()
    assert copied["scene_items"][0]["labels"] == {"below": "k_1", "above": "k_-1"}
    services.history_service.undo()
    assert snapshot() == before
    services.history_service.redo()
    assert snapshot() == after


@pytest.mark.parametrize("kind", KINDS)
def test_dragging_an_endpoint_across_vertical_keeps_rate_labels_paired(canvas, kind):
    item = _arrow(canvas, kind)
    canvas.services.scene_transform_controller.flip_selected_items(True)
    pressed = canvas.render_context.arrows.record(item)
    original = dict(pressed.labels)
    moved = {"below": "k_1", "above": "k_-1"}
    # Starting from a reflected arrow pointing left, drag past the start
    # and continue moving on the right before returning to the press point.
    for end, expected in [
        ((135, 80), moved),
        ((160, 70), moved),
        (pressed.end, original),
    ]:
        canvas.services.handle_mutation_service.update_arrow_endpoint(
            item, QPointF(*end), "end", pressed=pressed
        )
        assert scene_item_state_for(canvas, item)["labels"] == expected


@pytest.mark.parametrize("kind", KINDS)
def test_endpoint_and_rotation_rebuilds_keep_mirrored_ink(canvas, kind):
    item = _arrow(canvas, kind)
    controller = canvas.services.scene_transform_controller
    controller.flip_selected_items(True)
    canvas.services.handle_mutation_service.update_arrow_endpoint(
        item, QPointF(90, 80), "end", pressed=canvas.render_context.arrows.record(item)
    )
    state = scene_item_state_for(canvas, item)
    assert state["mirrored"] is True
    # Compare against an independently reflected unmirrored chord: the builder
    # must not merely retain metadata while repainting its original handedness.
    start, end = QPointF(*state["start"]), QPointF(*state["end"])
    plain = canvas.services.arrow_build_service.build_arrow_item(
        QPointF(start.x(), -start.y()), QPointF(end.x(), -end.y()), kind
    )
    expected = QTransform().scale(1, -1).map(plain.path())
    assert _segments(item.mapToScene(item.path())) == _segments(expected)
    before = canvas.services.canvas_document_session_service.snapshot_state()
    controller.rotate_selected_items(30)
    assert scene_item_state_for(canvas, item)["mirrored"] is True
    after = canvas.services.canvas_document_session_service.snapshot_state()
    canvas.services.history_service.undo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    canvas.services.history_service.redo()
    assert canvas.services.canvas_document_session_service.snapshot_state() == after


@pytest.mark.parametrize("value", [None, 0, 1, "true", [], {}])
def test_mirrored_requires_real_boolean_at_native_and_clipboard_boundaries(
    canvas, value
):
    _arrow(canvas, "equilibrium")
    state = canvas.services.canvas_document_session_service.snapshot_state()
    state["arrows"][0]["mirrored"] = value
    with pytest.raises(ValueError, match="mirrored"):
        extract_document_state(build_document_payload(state, CANVAS_FILE_VERSION))
    payload = (
        canvas.services.scene_clipboard_controller.selection_payload_for_clipboard()
    )
    payload["scene_items"][0]["mirrored"] = value
    assert not validate_clipboard_selection_payload(payload)


@pytest.mark.parametrize("kind", ["arrow", "resonance", "arc_90_left", "line"])
@pytest.mark.parametrize("value", [False, True])
def test_mirrored_is_not_a_generic_arrow_transform(canvas, kind, value):
    _arrow(canvas, kind)
    state = canvas.services.canvas_document_session_service.snapshot_state()
    state["arrows"][0]["mirrored"] = value
    with pytest.raises(ValueError, match="mirrored"):
        extract_document_state(build_document_payload(state, CANVAS_FILE_VERSION))


def test_old_default_is_unchanged_and_explicit_false_writes_canonically(canvas):
    item = _arrow(canvas, "equilibrium")
    before = canvas.services.canvas_document_session_service.snapshot_state()
    assert "mirrored" not in before["arrows"][0]
    with_false = deepcopy(before)
    with_false["arrows"][0]["mirrored"] = False
    extract_document_state(build_document_payload(with_false, CANVAS_FILE_VERSION))
    canvas.services.scene_item_controller.apply_scene_item_state(
        item, with_false["arrows"][0]
    )
    assert canvas.services.canvas_document_session_service.snapshot_state() == before


@pytest.mark.parametrize("phase", ["flip", "undo", "redo"])
def test_failed_second_arrow_rebuild_rolls_back_same_history_owner(
    canvas, monkeypatch, phase
):
    first = _arrow(canvas, "equilibrium_forward")
    second = _arrow(canvas, "equilibrium_reverse", (0, 60))
    first.setSelected(True)
    second.setSelected(True)
    controller = canvas.services.scene_transform_controller
    history = canvas.services.history_service
    if phase != "flip":
        controller.flip_selected_items(True)
    if phase == "redo":
        history.undo()
    before = canvas.services.canvas_document_session_service.snapshot_state()
    stacks = (tuple(history.state.history), tuple(history.state.redo_stack))
    paths = [_segments(item.mapToScene(item.path())) for item in (first, second)]
    builder = canvas.services.arrow_build_service
    original = builder.render_record
    calls = 0

    def fail_once(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("second equilibrium rebuild failed")
        return original(*args, **kwargs)

    monkeypatch.setattr(builder, "render_record", fail_once)
    action = (
        (lambda: controller.flip_selected_items(True))
        if phase == "flip"
        else getattr(history, phase)
    )
    with pytest.raises(RuntimeError, match="second equilibrium"):
        action()
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert (tuple(history.state.history), tuple(history.state.redo_stack)) == stacks
    assert [
        _segments(item.mapToScene(item.path())) for item in (first, second)
    ] == paths
    action()
    assert canvas.services.canvas_document_session_service.snapshot_state() != before


@pytest.mark.parametrize(
    ("kind", "horizontal"),
    [("equilibrium", True), ("equilibrium_reverse", False)],
)
def test_shown_window_flip_menu_undo_save_reopen(app, kind, horizontal, tmp_path):
    window = build_main_window()
    window.resize(1050, 720)
    window.show()
    assert QTest.qWaitForWindowExposed(window, 5000)
    canvas = active_canvas_for_window(window)
    services = window.services
    try:
        canvas.services.tool_mode_controller.set_tool("select")
        item = _arrow(canvas, kind, (52, 30))
        before = canvas.services.canvas_document_session_service.snapshot_state()
        edit = next(
            action
            for action in window.menuBar().actions()
            if action.text().replace("&", "") == "Edit"
        )
        QTest.mouseClick(
            window.menuBar(),
            Qt.MouseButton.LeftButton,
            pos=window.menuBar().actionGeometry(edit).center(),
        )
        menu = edit.menu()
        action = next(
            action
            for action in menu.actions()
            if action.text().split("\t")[0]
            == ("Flip Horizontal" if horizontal else "Flip Vertical")
        )
        assert action.isEnabled()
        QTest.mouseClick(
            menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center()
        )
        app.processEvents()
        assert scene_item_state_for(canvas, item)["mirrored"] is True
        after = canvas.services.canvas_document_session_service.snapshot_state()
        assert len(canvas.services.history_service.state.history) == 1
        QTest.keyClick(
            canvas.viewport(), Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier
        )
        assert (
            canvas.services.canvas_document_session_service.snapshot_state() == before
        )
        canvas.services.history_service.redo()
        assert canvas.services.canvas_document_session_service.snapshot_state() == after
        session = canvas.services.canvas_document_session_service
        path = tmp_path / "menu-mirrored.cdxml"
        session.save_to_file(str(path))
        session.apply_state(read_document(path).state)
        assert canvas.services.canvas_document_session_service.snapshot_state() == after
        assert (
            scene_item_state_for(canvas, canvas.runtime_state.arrow_items()[0])[
                "mirrored"
            ]
            is True
        )
    finally:
        services.canvas_document_service.mark_clean(canvas)
        window.close()
        app.processEvents()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("horizontal", [True, False])
def test_zero_chord_refuses_whole_flip_without_repairing_native_input(
    canvas, kind, horizontal
):
    item = _arrow(canvas, "equilibrium_forward")
    point_arrow = canvas.services.scene_item_controller.create_scene_item_from_state(
        {"kind": kind, "start": (10, 20), "end": (10, 20)}
    )
    point_arrow.setSelected(True)
    item.setSelected(True)
    canvas.services.history_service.clear()
    before = canvas.services.canvas_document_session_service.snapshot_state()
    extract_document_state(build_document_payload(before, CANVAS_FILE_VERSION))
    mark_document_clean_for(canvas, before)
    assert not document_is_dirty_for(canvas, before)
    notice = Mock()
    canvas.runtime_state.callback_state.error = notice
    canvas.services.scene_transform_controller.flip_selected_items(horizontal)
    assert canvas.services.canvas_document_session_service.snapshot_state() == before
    assert not document_is_dirty_for(
        canvas, canvas.services.canvas_document_session_service.snapshot_state()
    )
    assert canvas.services.history_service.state.history == []
    assert canvas.services.history_service.state.redo_stack == []
    notice.assert_called_once()
    assert "zero-length equilibrium" in notice.call_args.args[0]
    assert "endpoint" in notice.call_args.args[0]
