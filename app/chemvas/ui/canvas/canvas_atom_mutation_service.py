from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtGui import QColor

from chemvas.domain.document import Atom, is_hex_color
from chemvas.ui.canvas.canvas_atom_graphics_state import (
    pop_atom_dot_for,
    pop_atom_item_for,
)
from chemvas.ui.molecule.atom_coords_access import pop_atom_coords_3d_for
from chemvas.ui.molecule.atom_label_access import add_or_update_atom_label
from chemvas.ui.scene.scene_item_access import remove_item_from_canvas_scene

if TYPE_CHECKING:
    from chemvas.ui.canvas.canvas_graph_service import CanvasGraphService
    from chemvas.ui.canvas.canvas_hit_testing_service import CanvasHitTestingService
    from chemvas.ui.canvas.canvas_view import CanvasView


class CanvasAtomMutationService:
    def __init__(
        self,
        canvas: CanvasView,
        *,
        hit_testing_service: CanvasHitTestingService,
        graph_service: CanvasGraphService,
    ) -> None:
        self.canvas = canvas
        self.graph = canvas.runtime_state.graph_state
        self.graph_service = graph_service
        self.hit_testing_service = hit_testing_service

    def add_atom(self, element: str, x: float, y: float) -> int:
        atom_id = self.canvas.model.add_atom(element, x, y)
        self.graph_service.ensure_atom_neighbors(atom_id)
        self.graph_service.ensure_atom_bond_ids(atom_id)
        if element.upper() == "C":
            self.canvas.services.atom_label_service.ensure_carbon_dot(atom_id)
        else:
            add_or_update_atom_label(
                self.canvas,
                atom_id,
                element,
                include_default_kwargs=False,
                record=False,
                allow_merge=False,
            )
        self.hit_testing_service.mark_spatial_index_dirty()
        return atom_id

    def remove_atom_only(self, atom_id: int, remove_marks: bool = True) -> None:
        self._clear_atom_graphics(atom_id)
        if remove_marks:
            self.canvas.services.canvas_mark_scene_service.remove_marks_for_atom(
                atom_id
            )
        self.canvas.model.pop_atom(atom_id)
        pop_atom_coords_3d_for(self.canvas, atom_id)
        neighbors = self.graph.atom_neighbors.pop(atom_id, None)
        if neighbors:
            for neighbor in neighbors:
                neighbor_set = self.graph.atom_neighbors.get(neighbor)
                if neighbor_set is not None and atom_id in neighbor_set:
                    neighbor_set.remove(atom_id)
            self.graph.bump_version()
        bond_ids = self.graph.atom_bond_ids.pop(atom_id, None)
        if bond_ids:
            for bond_id in list(bond_ids):
                bond = self.canvas.model.bond_for_id(bond_id)
                if bond is None:
                    continue
                other_id = bond.b if bond.a == atom_id else bond.a
                other_set = self.graph.atom_bond_ids.get(other_id)
                if other_set is not None and bond_id in other_set:
                    other_set.remove(bond_id)
        self.hit_testing_service.mark_spatial_index_dirty()

    def restore_atom_from_state(self, atom_id: int, state: dict) -> None:
        if not state:
            return
        atom = Atom(
            element=state.get("element", "C"),
            x=state.get("x", 0.0),
            y=state.get("y", 0.0),
            color=state.get("color", "#000000"),
            explicit_label=bool(state.get("explicit_label", False)),
        )
        self.canvas.model.set_atom(atom_id, atom)
        self.canvas.model.set_atom_annotation(atom_id, state.get("annotation"))
        self.graph_service.ensure_atom_neighbors(atom_id)
        self.graph_service.ensure_atom_bond_ids(atom_id)
        self.canvas.model.ensure_next_atom_id_after(atom_id)
        self._clear_atom_graphics(atom_id)
        if atom.element.upper() == "C":
            if atom.explicit_label:
                add_or_update_atom_label(
                    self.canvas,
                    atom_id,
                    atom.element,
                    include_default_kwargs=False,
                    record=False,
                    allow_merge=False,
                    show_carbon=True,
                )
            else:
                self.canvas.services.atom_label_service.ensure_carbon_dot(atom_id)
        else:
            add_or_update_atom_label(
                self.canvas,
                atom_id,
                atom.element,
                include_default_kwargs=False,
                record=False,
                allow_merge=False,
            )
        self.apply_atom_color(atom_id, atom.color)
        self.hit_testing_service.mark_spatial_index_dirty()

    def apply_atom_color(self, atom_id: int, color: str | QColor) -> None:
        atom = self.canvas.model.atom_for_id(atom_id)
        if atom is None:
            return
        color_value = color if isinstance(color, QColor) else QColor(color)
        if not color_value.isValid():
            return
        # Undo must restore the exact saved hex string, including case and #rgb.
        atom.color = (
            color
            if isinstance(color, str) and is_hex_color(color)
            else color_value.name()
        )
        label_item = self.canvas.runtime_state.atom_graphics_state.atom_items.get(
            atom_id
        )
        if label_item is not None:
            label_item.setDefaultTextColor(color_value)
        dot_item = self.canvas.runtime_state.atom_graphics_state.atom_dots.get(atom_id)
        if dot_item is not None:
            dot_item.setBrush(
                self.canvas.services.atom_label_service.implicit_carbon_dot_brush()
            )

    def _clear_atom_graphics(self, atom_id: int) -> None:
        label = pop_atom_item_for(self.canvas, atom_id)
        if label is not None:
            remove_item_from_canvas_scene(self.canvas, label)
        dot = pop_atom_dot_for(self.canvas, atom_id)
        if dot is not None:
            remove_item_from_canvas_scene(self.canvas, dot)


__all__ = ["CanvasAtomMutationService"]
