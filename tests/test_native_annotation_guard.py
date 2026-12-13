"""Annotation edits a native document cannot save are refused atomically.

Image inserts (file and clipboard), non-native payload pastes, arrow labels,
shape stroke, color fills, image properties and stacking order share ``guarded_native_edit``. Ordinary documents
remain editable without a native writer.
"""

from __future__ import annotations

from io import BytesIO
from unittest.mock import patch

import pytest
from PIL import Image
from PyQt6.QtCore import QMimeData, QPointF, QRectF
from PyQt6.QtGui import QColor

from chemvas.ui.scene.image_actions import insert_image_bytes, update_image_properties
from chemvas.ui.scene.stacking_actions import stack_selection
from tests.test_mixed_working_paste import views as views
from tests.test_native_clipboard_attributes import _copy
from tests.test_native_direct_edits import (
    _atom_at_right,
    _document,
    _nitrogen,
    _Probe,
    _relabel,
)
from tests.test_native_structure_clipboard import _open, _paste


def _png() -> bytes:
    output = BytesIO()
    Image.new("RGBA", (80, 40), (20, 80, 160, 128)).save(output, format="PNG")
    return output.getvalue()


def _selection(view):
    return set(view.scene().selectedItems())


def _assert_restored(probe, selection, view):
    """Document, both history stacks and the selection are exactly as before."""
    assert len(probe.errors) == 1
    assert "Cannot save this" in probe.errors[0]
    assert probe.session.snapshot_state() == probe.state
    assert tuple(probe.history.state.history) == probe.undo
    assert tuple(probe.history.state.redo_stack) == probe.redo
    assert _selection(view) == selection


def _native_with_redo(views):
    """A native document with something to undo and a pending redo entry."""
    view = _document(views, _nitrogen(""), False)
    _relabel(view, _atom_at_right(view), "O")
    view.services.history_service.undo()
    return view


def _ellipse(view):
    return view.services.scene_decoration_service.add_shape(
        QRectF(10, 10, 40, 40), shape_kind="ellipse"
    )


def _arrow(view):
    return view.services.scene_decoration_service.add_arrow(
        QPointF(10, 10), QPointF(80, 10), "arrow"
    )


def test_refused_image_insert_restores_everything(views):
    view = _native_with_redo(views)
    probe = _Probe(view)
    assert probe.redo
    selection = _selection(view)
    assert insert_image_bytes(view, _png()) is None
    _assert_restored(probe, selection, view)


def test_refused_clipboard_image_paste_reports_failure(views):
    view = _native_with_redo(views)
    probe = _Probe(view)
    selection = _selection(view)
    controller = view.services.scene_clipboard_controller
    mime = QMimeData()
    mime.setData("image/png", _png())
    with patch.object(controller, "_clipboard") as clipboard:
        clipboard.return_value.mimeData.return_value = mime
        assert controller.paste_selection_from_clipboard() is False
    _assert_restored(probe, selection, view)


def test_refused_image_does_not_poison_later_edits(views):
    view = _native_with_redo(views)
    assert insert_image_bytes(view, _png()) is None
    probe = _Probe(view)
    _relabel(view, _atom_at_right(view), "O")
    probe.committed()


def _plain_payload(source, add):
    assert add(source) is not None
    return _copy(source)


def _bracket(view):
    return view.services.scene_decoration_service.add_ts_bracket(
        QRectF(10, 10, 40, 40), bracket_kind="square"
    )


def _orbital(view):
    return view.services.scene_decoration_service.add_orbital(QPointF(30, 30))


@pytest.mark.parametrize("add", [_ellipse, _bracket, _orbital])
def test_plain_payload_paste_into_native_is_refused(views, add):
    source, _target = views
    payload = _plain_payload(source, add)
    assert "native_structure" not in payload
    view = _native_with_redo(views)
    probe = _Probe(view)
    selection = _selection(view)
    clipboard = view.runtime_state.scene_clipboard_state
    count = clipboard.paste_count
    assert _paste(view, payload) is False
    _assert_restored(probe, selection, view)
    # The refused paste did not advance the cascade offset bookkeeping.
    assert clipboard.paste_count == count


def test_refused_arrow_labels_restore_everything(views):
    view = _document(views, _nitrogen(""), False)
    arrow = _arrow(view)
    arrow.setSelected(True)
    probe = _Probe(view)
    selection = _selection(view)
    changed = view.services.scene_decoration_service.set_arrow_labels(
        arrow, {"above": "k_1"}
    )
    assert changed is False
    _assert_restored(probe, selection, view)


def test_refused_stroke_keeps_state_tool_and_default(views):
    view = _document(views, _nitrogen(""), False)
    shapes = [
        view.services.scene_decoration_service.add_shape(
            QRectF(x, 10, 40, 40), shape_kind="rect"
        )
        for x in (10, 70)
    ]
    for shape in shapes:
        shape.setSelected(True)
    controller = view.services.tool_mode_controller
    default = view.runtime_state.tool_settings_state.active_shape_stroke
    probe = _Probe(view)
    selection = _selection(view)
    stroke = "dotted" if default != "dotted" else "dashed"
    controller.set_shape_stroke(stroke)
    _assert_restored(probe, selection, view)
    assert view.runtime_state.tool_settings_state.active_shape_stroke == default


def test_refused_color_fill_restores_everything(views):
    raw = _nitrogen("").replace(
        b"</page>",
        b'<graphic id="40" GraphicType="Rectangle" RectangleType="Plain" '
        b'BoundingBox="10 10 50 60"/></page>',
    )
    view = _document(views, raw, False)
    shape = view.runtime_state.shape_items()[0]
    shape.setSelected(True)
    probe = _Probe(view)
    selection = _selection(view)
    view.services.canvas_color_mutation_service.apply_color_to_items(
        [shape], QColor("#135ace")
    )
    _assert_restored(probe, selection, view)


def test_ordinary_document_edits_still_work(views):
    view, _other = views
    shape = _ellipse(view)
    arrow = _arrow(view)
    shape.setSelected(True)
    undo = len(view.services.history_service.state.history)
    view.services.canvas_color_mutation_service.apply_color_to_items(
        [shape], QColor("#135ace")
    )
    view.services.tool_mode_controller.set_shape_stroke("dashed")
    assert view.services.scene_decoration_service.set_arrow_labels(
        arrow, {"above": "k_1"}
    )
    assert insert_image_bytes(view, _png()) is not None
    assert _paste(view, _copy(view))
    assert len(view.services.history_service.state.history) > undo


def test_working_page_with_pasted_chemistry_can_still_save_annotations(views, tmp_path):
    source, view = views
    _document(views, _nitrogen(""), True)
    arrow = _arrow(view)
    assert view.services.scene_decoration_service.set_arrow_labels(
        arrow, {"above": "THF"}
    )
    assert insert_image_bytes(view, _png()) is not None
    assert _ellipse(view) is not None
    session = view.services.canvas_document_session_service
    path = tmp_path / "mixed.cdxml"
    session.save_to_file(str(path))

    reopened = _open(source, path.read_bytes()).snapshot_state()
    for key in ("arrows", "images", "shapes"):
        assert reopened[key] == session.snapshot_state()[key]


def _embedded_png() -> str:
    output = BytesIO()
    Image.new("RGBA", (3, 2), "red").save(output, format="PNG")
    return output.getvalue().hex()


def _native_graphics(*, image=False, shapes=1) -> bytes:
    """A native drawing with a vector rectangle (or two) and optional raster."""
    extra = b""
    for index in range(shapes):
        left = 10 + 60 * index
        extra += (
            f'<graphic id="{40 + index}" GraphicType="Rectangle" '
            f'RectangleType="Plain" BoundingBox="{left} 10 {left + 40} 60"/>'
        ).encode()
    if image:
        extra += (
            f'<embeddedobject id="30" BoundingBox="10 80 40 100" '
            f'PNG="{_embedded_png()}"/>'
        ).encode()
    return _nitrogen("").replace(b"</page>", extra + b"</page>")


def _native_image(view):
    (item,) = view.runtime_state.image_items()
    return item


def test_refused_native_image_opacity_restores_everything(views):
    view = _document(views, _native_graphics(image=True, shapes=0), False)
    _relabel(view, _atom_at_right(view), "O")
    view.services.history_service.undo()
    item = _native_image(view)
    item.setSelected(True)
    probe = _Probe(view)
    assert probe.redo
    selection = _selection(view)
    state = item.image_state()
    assert not update_image_properties(
        view, item, {**state, "opacity": state["opacity"] / 2}
    )
    _assert_restored(probe, selection, view)
    assert item.image_state() == state


def test_native_image_move_keeps_supported_edit(views):
    view = _document(views, _native_graphics(image=True, shapes=0), False)
    item = _native_image(view)
    probe = _Probe(view)
    state = item.image_state()
    assert update_image_properties(view, item, {**state, "x": state["x"] + 5})
    probe.committed()


def test_ordinary_image_properties_still_work(views):
    view, _other = views
    item = insert_image_bytes(view, _png())
    state = item.image_state()
    assert update_image_properties(view, item, {**state, "opacity": 0.5})
    assert item.image_state()["opacity"] == 0.5
    assert not update_image_properties(view, item, item.image_state())


def _stack_native_shapes(view, *, front):
    first, second = view.runtime_state.shape_items()
    (first if front else second).setSelected(True)
    (second if front else first).setSelected(False)


@pytest.mark.parametrize("front", [True, False], ids=["front", "back"])
def test_unreplayable_stacking_is_refused_and_rolled_back(views, front):
    view = _document(views, _native_graphics(shapes=2), False)
    _relabel(view, _atom_at_right(view), "O")
    view.services.history_service.undo()
    _stack_native_shapes(view, front=front)
    probe = _Probe(view)
    assert probe.redo
    selection = _selection(view)
    zs = [item.zValue() for item in view.runtime_state.shape_items()]
    with patch(
        "chemvas.ui.export.cdxml_document_writer.prepare_native_page",
        side_effect=ValueError("unrepresentable paint order"),
    ) as check:
        assert stack_selection(view, front=front) is False
    check.assert_called_once()
    _assert_restored(probe, selection, view)
    assert "unrepresentable paint order" in probe.errors[0]
    assert [item.zValue() for item in view.runtime_state.shape_items()] == zs


@pytest.mark.parametrize("front", [True, False], ids=["front", "back"])
def test_native_shape_stacking_keeps_supported_edit(views, front):
    view = _document(views, _native_graphics(shapes=2), False)
    _stack_native_shapes(view, front=front)
    probe = _Probe(view)
    assert stack_selection(view, front=front) is True
    probe.committed()


def test_native_image_and_shape_stacking_replays(views):
    view = _document(views, _native_graphics(image=True, shapes=1), False)
    _native_image(view).setSelected(True)
    probe = _Probe(view)
    assert stack_selection(view, front=True)
    probe.committed()


def test_ordinary_stacking_still_works(views):
    view, _other = views
    first, second = _ellipse(view), _ellipse(view)
    first.setSelected(True)
    undo = len(view.services.history_service.state.history)
    assert stack_selection(view, front=True)
    assert len(view.services.history_service.state.history) == undo + 1
    assert first.zValue() > second.zValue()
    assert not stack_selection(view, front=True)
