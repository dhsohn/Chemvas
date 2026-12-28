from __future__ import annotations

from typing import cast, override

from PyQt6.QtCore import QPointF, Qt

from chemvas.domain.document import atom_shows_itself
from chemvas.ui.canvas.canvas_hit_testing_service import is_caption_at
from chemvas.ui.canvas.canvas_window_access import notify_error_for
from chemvas.ui.canvas.pick_radius_access import (
    STRUCTURE_BOND_PICK_RADIUS_RATIO,
    atom_pick_radius_for,
)
from chemvas.ui.dialogs.atom_label_prompt import prompt_atom_symbol
from chemvas.ui.molecule.atom_label_access import (
    add_labelled_atom_for,
    add_or_update_atom_label,
)
from chemvas.ui.tools.text_tool_logic import (
    apply_text_input,
    normalize_text_symbol,
    plan_text_input,
    resolve_text_tool_target,
)
from chemvas.ui.tools.tool_base import Tool
from chemvas.ui.tools.tool_overlay_logic import activate_tool_no_drag


class TextTool(Tool):
    cursor_shape = Qt.CursorShape.CrossCursor

    def __init__(self, canvas, *, context=None) -> None:
        super().__init__("text", canvas, context=context)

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
            # Do not search through a foreground caption for a hidden atom.
            return True
        item_atom_id = None
        if item is not None and item.data(0) == "atom":
            data_id = item.data(1)
            if isinstance(data_id, int):
                item_atom_id = data_id
        nearby_bond_id = None
        nearby_atom_id = None
        hover_state = self.canvas.runtime_state.hover_preview_state
        if hover_state.atom_id is None and item_atom_id is None:
            # A press can arrive without a preceding mouse move. Use the
            # hover distances so blank space cannot relabel a nearby atom.
            nearby_bond_id = self.context.find_bond_near(
                pos,
                self.canvas.renderer.style.bond_length_px
                * STRUCTURE_BOND_PICK_RADIUS_RATIO,
            )
            nearby_atom_id = self.context.find_atom_near(
                pos.x(), pos.y(), atom_pick_radius_for(self.canvas)
            )
        target = resolve_text_tool_target(
            self.canvas.model,
            pos=(pos.x(), pos.y()),
            hover_atom_id=hover_state.atom_id,
            item_atom_id=item_atom_id,
            hover_bond_id=hover_state.bond_id,
            nearby_bond_id=nearby_bond_id,
            nearby_atom_id=nearby_atom_id,
        )
        atom_id = target.atom_id
        pos = QPointF(*target.pos)
        atom = self.canvas.model.atom_for_id(atom_id)
        existing_element = atom.element if atom is not None else ""
        # Match the Enter prompt. Accepting an unchanged implicit carbon
        # must not turn it into an explicit C and discard Redo.
        initial = atom.element if atom is not None and atom_shows_itself(atom) else ""
        input_plan = plan_text_input(
            self.context.current_atom_symbol(),
            existing_element=initial,
        )
        text = input_plan.text
        if input_plan.needs_prompt:
            typed = prompt_atom_symbol(self.canvas, input_plan.initial)
            if typed is None:
                return True
            text = normalize_text_symbol(typed)
        apply_text_input(
            target,
            cast("str", text),
            existing_element,
            add_atom=lambda text, x, y: add_labelled_atom_for(self.canvas, text, x, y),
            update_label=lambda atom_id, text, **kwargs: add_or_update_atom_label(
                self.canvas, atom_id, text, **kwargs
            ),
            notify_error=lambda message: notify_error_for(self.canvas, message),
        )
        return True


__all__ = ["TextTool"]
