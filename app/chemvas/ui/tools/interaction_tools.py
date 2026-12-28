from __future__ import annotations

from typing import override

from PyQt6.QtCore import Qt

from chemvas.ui.canvas.canvas_hit_testing_service import is_caption_at
from chemvas.ui.scene.mark_item_access import find_atom_for_mark_for
from chemvas.ui.scene.scene_decoration_access import add_mark_for, add_mark_for_atom_for
from chemvas.ui.tools.tool_base import Tool
from chemvas.ui.tools.tool_overlay_logic import activate_tool_no_drag


class MarkTool(Tool):
    cursor_shape = Qt.CursorShape.CrossCursor

    def __init__(self, canvas, *, context=None) -> None:
        super().__init__("mark", canvas, context=context)

    @override
    def activate(self) -> None:
        activate_tool_no_drag(self.canvas)

    @override
    def on_mouse_press(self, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        pos = self.context.scene_pos_from_event(event)
        item = self.context.item_at_event(event)
        if is_caption_at(item, pos):
            return True
        atom_id = find_atom_for_mark_for(self.canvas, pos)
        if atom_id is not None:
            add_mark_for_atom_for(self.canvas, atom_id, pos)
        else:
            add_mark_for(self.canvas, pos)
        return True


class NoteTool(Tool):
    cursor_shape = Qt.CursorShape.IBeamCursor

    def __init__(self, canvas, *, context=None) -> None:
        super().__init__("note", canvas, context=context)
        self._active_handle = None

    @override
    def activate(self) -> None:
        activate_tool_no_drag(self.canvas)

    @override
    def deactivate(self) -> None:
        self.context.finish_note_edit()

    @override
    def on_mouse_press(self, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        item = self.context.item_at_event(event)
        if item is not None and item.data(0) == "note":
            if item.hasFocus():
                # Let Qt receive the whole gesture, including the press that
                # starts a drag selection, shift-click or double-click.
                return False
            modifiers = event.modifiers()
            if modifiers & Qt.KeyboardModifier.ControlModifier:
                self.canvas.services.selection.toggle_note_selection(item)
                return True
            if modifiers & Qt.KeyboardModifier.ShiftModifier:
                self.canvas.services.selection.select_note(item, additive=True)
                return True
            self.canvas.services.selection.select_note(item, additive=False)
            self.context.begin_note_edit(item)
            return True
        pos = self.context.scene_pos_from_event(event)
        self.canvas.services.selection.clear_note_selection()
        item = self.context.create_text_note(pos, "")
        self.context.begin_note_edit(item)
        return True

    @override
    def on_mouse_move(self, event) -> bool:
        return False

    @override
    def on_mouse_release(self, event) -> bool:
        self._active_handle = None
        return False


__all__ = ["MarkTool", "NoteTool"]
