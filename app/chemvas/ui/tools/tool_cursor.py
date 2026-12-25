"""The pointer shape the canvas shows for the active tool."""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, Qt

from chemvas.domain.document import VALID_ARROW_KINDS
from chemvas.features.selection import DIRECT_SELECT_OBJECT_KINDS
from chemvas.ui.selection.selection_queries import scene_selected_items_for
from chemvas.ui.window.main_window_config import ROTATION_HANDLE_TYPE

# The side of its shape each resize handle drags, in the shape's own axes.
_RESIZE_HANDLE_DIRECTIONS = {
    "shape_n": (0.0, -1.0),
    "shape_ne": (1.0, -1.0),
    "shape_e": (1.0, 0.0),
    "shape_se": (1.0, 1.0),
    "shape_s": (0.0, 1.0),
    "shape_sw": (-1.0, 1.0),
    "shape_w": (-1.0, 0.0),
    "shape_nw": (-1.0, -1.0),
}
# Resize cursors by on-screen drag direction, in 45 degree steps from the
# horizontal, turning clockwise because screen y points down.
_RESIZE_CURSORS = (
    Qt.CursorShape.SizeHorCursor,
    Qt.CursorShape.SizeFDiagCursor,
    Qt.CursorShape.SizeVerCursor,
    Qt.CursorShape.SizeBDiagCursor,
)


def set_canvas_cursor(canvas, shape: Qt.CursorShape) -> None:
    # Called on every mouse move, so only touch the viewport on a change.
    viewport = canvas.viewport()
    if viewport.cursor().shape() != shape:
        viewport.setCursor(shape)


def handle_cursor_shape(handle, view_transform) -> Qt.CursorShape:
    handle_type = handle.data(1)
    if handle_type == ROTATION_HANDLE_TYPE:
        return Qt.CursorShape.PointingHandCursor
    direction = _RESIZE_HANDLE_DIRECTIONS.get(handle_type)
    if direction is None:
        # Arrow ends, curve controls and orbital grips go any way.
        return Qt.CursorShape.SizeAllCursor
    # Map the side as drawn, so a turned or mirrored shape still gets the
    # arrows that match the way its handle drags.
    target = handle.data(2)
    transform = (
        view_transform if target is None else target.sceneTransform() * view_transform
    )
    delta = transform.map(QPointF(*direction)) - transform.map(QPointF(0.0, 0.0))
    angle = math.degrees(math.atan2(delta.y(), delta.x()))
    return _RESIZE_CURSORS[round(angle / 45.0) % 4]


def select_cursor_shape(canvas, context, scene_pos: QPointF) -> Qt.CursorShape:
    """What a Select press at ``scene_pos`` would grab, as a pointer shape."""
    state = canvas.runtime_state
    if not (
        state.handle_state.active_handles
        or state.selection_state.selected_notes
        or scene_selected_items_for(canvas)
    ):
        # Handles, the rotation knob and moving all need a selection first,
        # so the common case costs no hit test.
        return Qt.CursorShape.ArrowCursor
    item = context.item_at_scene_pos(scene_pos)
    kind = item.data(0) if item is not None else None
    if kind == "handle":
        return handle_cursor_shape(item, canvas.viewportTransform())
    if kind == "note" and (
        item.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable
    ):
        return Qt.CursorShape.IBeamCursor
    # The same order as a press: an object picks itself, anything else asks
    # whether the press lands on the current selection.
    if item is not None and (
        item.isSelected() or item in state.selection_state.selected_notes
    ):
        moves = True
    elif kind in DIRECT_SELECT_OBJECT_KINDS or kind in VALID_ARROW_KINDS:
        moves = False
    else:
        moves = context.selection_hit_test(scene_pos)
    return Qt.CursorShape.SizeAllCursor if moves else Qt.CursorShape.ArrowCursor


__all__ = ["handle_cursor_shape", "select_cursor_shape", "set_canvas_cursor"]
