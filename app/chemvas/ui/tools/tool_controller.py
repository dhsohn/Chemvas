from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCursor
from PyQt6.QtWidgets import QApplication

from chemvas.ui.canvas.input_view_access import scene_pos_from_global_pos_for
from chemvas.ui.selection.select_tool import SelectTool
from chemvas.ui.tools.benzene_tool import BenzeneTool
from chemvas.ui.tools.bond_tool import BondTool
from chemvas.ui.tools.edit_tools import ColorTool, DeleteTool, FlipTool
from chemvas.ui.tools.interaction_tools import MarkTool, NoteTool
from chemvas.ui.tools.line_tool import LineTool
from chemvas.ui.tools.move_tool import MoveTool
from chemvas.ui.tools.perspective_tool import PerspectiveTool
from chemvas.ui.tools.preview_tools import (
    ArrowTool,
    OrbitalTool,
    ShapeTool,
    TSBracketTool,
)
from chemvas.ui.tools.text_tool import TextTool
from chemvas.ui.tools.tool_context import ToolContext
from chemvas.ui.tools.tool_cursor import select_cursor_shape, set_canvas_cursor

if TYPE_CHECKING:
    from PyQt6.QtCore import QPointF

    from chemvas.ui.canvas.canvas_move_controller import CanvasMoveController
    from chemvas.ui.tools.tool_base import Tool


class ToolController:
    def __init__(
        self,
        canvas,
        *,
        hit_testing_service,
        move_controller: CanvasMoveController,
        selection_controller,
        note_controller,
        handle_controller,
        selection_rotation_controller,
        scene_delete_controller=None,
        scene_transform_controller=None,
        style_controller=None,
        bond_sets_for_atoms=None,
        color_mutation_service=None,
        selected_scene_items=None,
        atom_symbol_provider=None,
        history_service=None,
        set_drag_mode=None,
        rubber_band_drag_mode=None,
    ) -> None:
        self.canvas = canvas
        self.context = ToolContext(
            canvas,
            hit_testing_service=hit_testing_service,
            move_controller=move_controller,
            selection_controller=selection_controller,
            note_controller=note_controller,
            handle_controller=handle_controller,
            selection_rotation_controller=selection_rotation_controller,
            scene_delete_controller=scene_delete_controller,
            scene_transform_controller=scene_transform_controller,
            style_controller=style_controller,
            bond_sets_for_atoms=bond_sets_for_atoms,
            color_mutation_service=color_mutation_service,
            selected_scene_items=selected_scene_items,
            atom_symbol_provider=atom_symbol_provider,
            history_service=history_service,
            set_drag_mode=set_drag_mode,
            rubber_band_drag_mode=rubber_band_drag_mode,
        )
        self.tools: dict[str, Tool] = {
            "select": SelectTool(canvas, context=self.context),
            "bond": BondTool(canvas, context=self.context),
            "text": TextTool(canvas, context=self.context),
            "mark": MarkTool(canvas, context=self.context),
            "note": NoteTool(canvas, context=self.context),
            "benzene": BenzeneTool(canvas, context=self.context),
            "color": ColorTool(canvas, context=self.context),
            "delete": DeleteTool(canvas, context=self.context),
            "flip": FlipTool(canvas, context=self.context),
            "move": MoveTool(canvas, context=self.context),
            "arrow": ArrowTool(canvas, "auto", context=self.context),
            "equilibrium": ArrowTool(canvas, "equilibrium", context=self.context),
            "ts_bracket": TSBracketTool(canvas, context=self.context),
            "shape": ShapeTool(canvas, context=self.context),
            "line": LineTool(canvas, context=self.context),
            "orbital": OrbitalTool(canvas, context=self.context),
            "perspective": PerspectiveTool(canvas, context=self.context),
        }
        self.active: Tool | None = None

    def hover_tool_name(self) -> str | None:
        # Key events still need the atom or bond under the pointer for
        # shortcuts. During a bond drag the tool already draws its preview.
        active = self.active
        if isinstance(active, BondTool) and active.has_active_gesture:
            return None
        return active.name if active is not None else None

    def cancel_active_gesture(self) -> None:
        # Perspective alone commits on ordinary deactivation. Escape must
        # explicitly cancel it before switching tools; other tools retain
        # their existing deactivation behavior.
        if isinstance(self.active, PerspectiveTool):
            self.active.cancel_active_rotation()

    def prepare_for_document_edit(self) -> None:
        """Cancel a pending pointer edit before another command changes state.

        Each tool retains its existing rollback owner. In particular, cancel
        Perspective explicitly: normal tool switching intentionally commits it.
        Idle tools and focused text editors do not enter this boundary.
        """
        # The edit may move or deselect what the resting pointer is over.
        self.refresh_cursor_later()
        active = self.active
        if active is None or not active.has_active_gesture:
            return
        self.cancel_active_gesture()
        active.deactivate()
        active.activate()

    def set_active(self, name: str) -> None:
        if self.active:
            self.active.deactivate()
        self.active = self.tools.get(name, self.tools["select"])
        self.active.activate()
        self.update_cursor()
        # A key can change the tool while the pointer rests on something.
        self.refresh_cursor_later()

    def update_cursor(self, scene_pos: QPointF | None = None) -> None:
        """Show the active tool's pointer; Select's follows what is at scene_pos."""
        active = self.active
        if active is None:
            return
        shape = active.cursor_shape
        if scene_pos is not None and isinstance(active, SelectTool):
            shape = select_cursor_shape(self.canvas, self.context, scene_pos)
        set_canvas_cursor(self.canvas, shape)

    def refresh_cursor(self) -> None:
        """Update the pointer where it rests, after a change it did not make."""
        active = self.active
        if (
            active is None
            or active.has_active_gesture
            or not self.canvas.isVisible()
            or QApplication.mouseButtons() != Qt.MouseButton.NoButton
        ):
            # A drag keeps its cursor until the release.
            return
        scene_pos = scene_pos_from_global_pos_for(self.canvas, QCursor.pos())
        if scene_pos is not None:
            self.update_cursor(scene_pos)

    def refresh_cursor_later(self) -> None:
        # Wait for the change in progress to finish updating outlines and handles.
        # The view's own timer ends with it, so no closed canvas is asked.
        self.canvas.single_shot(0, self.refresh_cursor)


__all__ = ["ToolController"]
