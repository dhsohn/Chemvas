from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, cast

from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QCursor

from chemvas.features.hover import (
    ATOM_HOVER_RADIUS_RATIO,
    BOND_HOVER_RADIUS_RATIO,
    HoverState,
    HoverUpdatePlan,
    plan_structure_hover_update,
)
from chemvas.ui.canvas.canvas_atom_graphics_state import visible_atom_item_for
from chemvas.ui.canvas.canvas_feedback_renderer import refresh_start_hint_for
from chemvas.ui.canvas.canvas_hit_testing_service import is_caption_at
from chemvas.ui.canvas.graphics_items import AtomLabelItem
from chemvas.ui.canvas.input_view_access import scene_pos_from_global_pos_for
from chemvas.ui.canvas.sheet_setup_access import scene_pos_in_sheet_for
from chemvas.ui.molecule.bond_preview_access import (
    bond_hover_endpoint_for,
    build_bond_preview_items_for,
)
from chemvas.ui.selection.selection_style_access import (
    selection_indicator_rect_for_atom_for,
)
from chemvas.ui.tools.delete_tool_logic import DELETE_SCENE_ITEM_KINDS
from chemvas.ui.tools.hover_rendering import (
    add_hover_preview_items as add_hover_preview_items_to_scene,
)
from chemvas.ui.tools.hover_rendering import (
    build_atom_hover_indicator as build_atom_hover_indicator_item,
)
from chemvas.ui.tools.hover_rendering import (
    build_bond_hover_indicator as build_bond_hover_indicator_item,
)
from chemvas.ui.tools.hover_rendering import (
    build_delete_hover_indicator,
    build_label_hover_indicator,
    clear_hover_items,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from PyQt6.QtWidgets import QGraphicsItem, QGraphicsScene

    from chemvas.domain.document import Atom, Bond, MoleculeModel
    from chemvas.features.selection import StructureHit


class _HoverCanvas(Protocol):
    model: Any
    renderer: Any
    runtime_state: Any

    def scene(self) -> QGraphicsScene | None: ...


class _SelectionController(Protocol):
    def preferred_structure_hit_at_scene_pos(
        self, pos: QPointF
    ) -> StructureHit | None: ...


class _HitTestingService(Protocol):
    def item_at_scene_pos(self, pos: QPointF) -> QGraphicsItem | None: ...
    def find_atom_near(self, x: float, y: float, max_dist: float) -> int | None: ...


class _InsertController(Protocol):
    def render_template_preview(self, pos: QPointF) -> None: ...


class _SceneDecorationBuildService(Protocol):
    def build_mark_item(self, kind: str) -> QGraphicsItem | None: ...

    def set_mark_center(self, item: QGraphicsItem, center: QPointF) -> None: ...


class _MarkSceneService(Protocol):
    def find_atom_for_mark(
        self, pos: QPointF, *, kind: str | None = None
    ) -> int | None: ...

    def mark_center_for_pointer(
        self,
        pos: QPointF,
        atom_id: int | None = None,
        *,
        kind: str | None = None,
    ) -> QPointF: ...


class HoverController:
    def __init__(
        self,
        canvas: _HoverCanvas,
        *,
        selection_controller: _SelectionController,
        hit_testing_service: _HitTestingService,
        insert_controller: _InsertController,
        scene_decoration_build_service: _SceneDecorationBuildService,
        mark_scene_service: _MarkSceneService,
        active_tool_name_provider: Callable[[], str | None],
    ) -> None:
        self.canvas = canvas
        self.selection_controller = selection_controller
        self.hit_testing_service = hit_testing_service
        self.insert_controller = insert_controller
        self.scene_decoration_build_service = scene_decoration_build_service
        self.mark_scene_service = mark_scene_service
        self._active_tool_name = active_tool_name_provider
        self._suspended = False
        self._marked_label_rect: QRectF | None = None

    def suspend(self) -> None:
        """Clear drawing hover and keep it off while another mode owns the pointer.

        Structure hotkeys act on the hovered atom or bond, so while suspended no
        pointer, key or viewport refresh re-arms a drawing target.
        """
        self.clear_hover_highlight()
        self._suspended = True

    def resume(self) -> None:
        self._suspended = False

    def update_hover_highlight(self, pos: QPointF) -> None:
        if self._suspended:
            return
        if not scene_pos_in_sheet_for(self.canvas, pos):
            self.clear_hover_highlight()
            return

        tool = self._active_tool_name()
        if tool == "delete":
            self._update_delete_hover(pos)
            return
        if tool == "mark":
            self.add_mark_hover_preview(pos)
            return

        has_atoms = bool(self._model().atoms)
        preferred_hit = (
            self.selection_controller.preferred_structure_hit_at_scene_pos(pos)
            if has_atoms
            else None
        )
        free_preview_key = self._free_preview_key(pos)
        if free_preview_key is not None and (
            not has_atoms
            or (preferred_hit is not None and preferred_hit.kind == "other")
        ):
            item = self.hit_testing_service.item_at_scene_pos(pos)
            if is_caption_at(item, pos):
                free_preview_key = None
        atom_preview_signature, atom_preview_key = self._atom_preview(
            pos, preferred_hit
        )
        bond_preview_key = self._bond_preview_key(preferred_hit)
        state = self._state()
        if (
            state.atom_id is not None
            and self._label_mark_rect(state.atom_id) != self._marked_label_rect
        ):
            # The label under a resting pointer changed, and the mark's shape
            # with it.
            self.clear_hover_highlight()

        plan = plan_structure_hover_update(
            has_atoms=has_atoms,
            current_hover_atom_id=state.atom_id,
            current_hover_bond_id=state.bond_id,
            current_preview_key=state.style,
            preferred_hit=preferred_hit,
            free_preview_key=free_preview_key,
            atom_preview_signature=atom_preview_signature,
            atom_preview_key=atom_preview_key,
            bond_preview_key=bond_preview_key,
        )
        self._apply_plan(plan, pos)

    def _update_delete_hover(self, pos: QPointF) -> None:
        # Match DeleteTool's ordinary press, including caption and mark priority.
        item = self.hit_testing_service.item_at_scene_pos(pos)
        self.clear_hover_highlight()
        if item is None or item.scene() is not self._scene():
            return
        kind = item.data(0)
        state = self._state()
        parts = [item]
        if kind in {"atom", "bond"}:
            target_id = item.data(1)
            if not isinstance(target_id, int):
                return
            if kind == "atom":
                state.atom_id = target_id
            else:
                state.bond_id = target_id
                graphics = self.canvas.runtime_state.bond_graphics_state
                parts = graphics.bond_items.get(target_id) or parts
        elif kind != "ring" and kind not in DELETE_SCENE_ITEM_KINDS:
            return

        indicator = build_delete_hover_indicator(parts)
        self._scene().addItem(indicator)
        state.items.append(indicator)
        state.style = "delete"

    def clear_hover_highlight(self) -> None:
        state = self._state()
        items = [cast("QGraphicsItem", item) for item in state.items]
        clear_hover_items(self._scene(), items)
        state.items.clear()
        state.atom_id = None
        state.bond_id = None
        state.style = None
        # Every press and release passes here, and a press that starts drawing
        # need not change any item that would repaint the page.
        refresh_start_hint_for(self.canvas)

    def add_hover_preview_items(self, items: Sequence[QGraphicsItem]) -> None:
        if not items:
            return
        state = self._state()
        state.items.extend(add_hover_preview_items_to_scene(self._scene(), items))

    def add_atom_hover_indicator(self, atom_id: int) -> None:
        atom = self._atom_for_id(atom_id)
        if atom is None:
            return
        indicator: QGraphicsItem
        self._marked_label_rect = self._label_mark_rect(atom_id)
        if self._marked_label_rect is not None:
            # A circle would cut through a label such as "OH".
            indicator = build_label_hover_indicator(self._marked_label_rect)
        else:
            radius = self.canvas.renderer.style.bond_length_px * ATOM_HOVER_RADIUS_RATIO
            indicator = build_atom_hover_indicator_item(QPointF(atom.x, atom.y), radius)
        self._scene().addItem(indicator)
        self._state().items.append(indicator)

    def _label_mark_rect(self, atom_id: int) -> QRectF | None:
        if not isinstance(visible_atom_item_for(self.canvas, atom_id), AtomLabelItem):
            return None
        return selection_indicator_rect_for_atom_for(self.canvas, atom_id)

    def add_bond_hover_indicator(self, bond_id: int | None) -> None:
        bond = self._bond_for_id(bond_id)
        if bond is None:
            return
        start_atom = self._atom_for_id(bond.a)
        end_atom = self._atom_for_id(bond.b)
        if start_atom is None or end_atom is None:
            return
        radius = self.canvas.renderer.style.bond_length_px * BOND_HOVER_RADIUS_RATIO
        indicator = build_bond_hover_indicator_item(
            QPointF(start_atom.x, start_atom.y),
            QPointF(end_atom.x, end_atom.y),
            radius,
        )
        self._scene().addItem(indicator)
        self._state().items.append(indicator)

    def add_bond_style_hover_preview(self, bond: Bond) -> None:
        if self._active_tool_name() != "bond":
            return
        style = self.canvas.runtime_state.tool_settings_state.active_bond_style
        if style not in {"wedge", "hash"}:
            return
        atom_a = self._atom_for_id(bond.a)
        atom_b = self._atom_for_id(bond.b)
        if atom_a is None or atom_b is None:
            return
        self._state().style = style
        self.add_hover_preview_items(
            build_bond_preview_items_for(
                self.canvas,
                QPointF(atom_a.x, atom_a.y),
                QPointF(atom_b.x, atom_b.y),
                bond.a,
                bond.b,
            )
        )

    def add_bond_tool_hover_preview(self, atom_id: int, pos: QPointF) -> None:
        if self._active_tool_name() != "bond":
            return
        atom = self._atom_for_id(atom_id)
        if atom is None:
            return
        start = QPointF(atom.x, atom.y)
        end = bond_hover_endpoint_for(self.canvas, start, pos, atom_id)
        self.add_hover_preview_items(
            build_bond_preview_items_for(self.canvas, start, end, atom_id, None)
        )

    def add_free_bond_hover_preview(self, pos: QPointF) -> None:
        start = QPointF(pos)
        end = QPointF(pos.x() + self.canvas.renderer.style.bond_length_px, pos.y())
        self.add_hover_preview_items(
            build_bond_preview_items_for(self.canvas, start, end)
        )

    def add_mark_hover_preview(self, pos: QPointF) -> None:
        item = self.hit_testing_service.item_at_scene_pos(pos)
        if is_caption_at(item, pos):
            self.clear_hover_highlight()
            return
        kind = self.canvas.runtime_state.tool_settings_state.mark_kind
        atom_id = self.mark_scene_service.find_atom_for_mark(pos, kind=kind)
        center = self.mark_scene_service.mark_center_for_pointer(
            pos, atom_id, kind=kind
        )
        scope = f"atom:{atom_id}" if atom_id is not None else "free"
        preview_key = (
            f"mark:{kind}:{scope}:{round(center.x(), 1)}:{round(center.y(), 1)}"
        )
        state = self._state()
        if atom_id == state.atom_id and preview_key == state.style:
            return
        self.clear_hover_highlight()
        if atom_id is not None:
            state.atom_id = atom_id
            self.add_atom_hover_indicator(atom_id)
        item = self.scene_decoration_build_service.build_mark_item(kind)
        if item is None:
            return
        self.scene_decoration_build_service.set_mark_center(item, center)
        state.style = preview_key
        self.add_hover_preview_items([item])

    def refresh_after_geometry_change(self) -> None:
        """Recheck the target when the drawing changes under a still pointer."""
        if self.canvas.runtime_state.insert_state.template_active:
            # Undo or Redo can remove, restore or occupy the fusion edge.
            self.refresh(render_insert_preview=True)
            return
        if self._suspended or self._active_tool_name() not in {"select", "delete"}:
            return
        # The same atom or bond can still be under the pointer at a new
        # position. A normal refresh would reuse its old indicator.
        self.clear_hover_highlight()
        self.refresh()

    def refresh(self, *, render_insert_preview: bool = False) -> None:
        if self._suspended:
            return
        scene_pos = scene_pos_from_global_pos_for(self.canvas, QCursor.pos())
        if self.canvas.runtime_state.insert_state.template_active:
            self.clear_hover_highlight()
            if scene_pos is not None and render_insert_preview:
                self.insert_controller.render_template_preview(scene_pos)
            return
        if scene_pos is not None:
            self.update_hover_highlight(scene_pos)
            return
        self.clear_hover_highlight()

    def _scene(self) -> QGraphicsScene:
        scene = self.canvas.scene()
        if scene is None:
            raise RuntimeError("HoverController requires an attached QGraphicsScene")
        return scene

    def _model(self) -> MoleculeModel:
        return cast("MoleculeModel", self.canvas.model)

    def _state(self) -> HoverState:
        return cast("HoverState", self.canvas.runtime_state.hover_preview_state)

    def _atom_for_id(self, atom_id: int | None) -> Atom | None:
        if atom_id is None:
            return None
        return self._model().atoms.get(atom_id)

    def _bond_for_id(self, bond_id: int | None) -> Bond | None:
        if bond_id is None or bond_id < 0:
            return None
        try:
            return self._model().bonds[bond_id]
        except IndexError:
            return None

    def _bond_preview_signature(self) -> str | None:
        if self._active_tool_name() != "bond":
            return None
        settings = self.canvas.runtime_state.tool_settings_state
        return f"{settings.active_bond_style}:{settings.active_bond_order}"

    def _free_preview_key(self, pos: QPointF) -> str | None:
        preview_signature = self._bond_preview_signature()
        if preview_signature is None:
            return None
        return f"{preview_signature}:{round(pos.x(), 1)}:{round(pos.y(), 1)}"

    def _atom_preview(
        self, pos: QPointF, preferred_hit: StructureHit | None
    ) -> tuple[str | None, str | None]:
        if (
            preferred_hit is None
            or preferred_hit.kind != "atom"
            or not isinstance(preferred_hit.id, int)
        ):
            return None, None
        preview_signature = self._bond_preview_signature()
        if preview_signature is None:
            return None, None
        atom = self._atom_for_id(preferred_hit.id)
        if atom is None:
            return preview_signature, None
        end = bond_hover_endpoint_for(
            self.canvas,
            QPointF(atom.x, atom.y),
            pos,
            preferred_hit.id,
        )
        return (
            preview_signature,
            f"{preview_signature}:{round(end.x(), 1)}:{round(end.y(), 1)}",
        )

    def _bond_preview_key(self, preferred_hit: StructureHit | None) -> str | None:
        if (
            preferred_hit is None
            or preferred_hit.kind != "bond"
            or not isinstance(preferred_hit.id, int)
            or self._active_tool_name() != "bond"
        ):
            return None
        active_bond_style = (
            self.canvas.runtime_state.tool_settings_state.active_bond_style
        )
        if active_bond_style not in {"wedge", "hash"}:
            return None
        return active_bond_style

    def _apply_plan(self, plan: HoverUpdatePlan, pos: QPointF) -> None:
        if plan.action == "noop":
            return
        if plan.action == "clear":
            self.clear_hover_highlight()
            return
        if plan.action == "free_bond_preview":
            self.clear_hover_highlight()
            self._state().style = plan.preview_key
            self.add_free_bond_hover_preview(pos)
            return
        if plan.action == "atom_hit":
            atom_id = plan.hover_atom_id
            if atom_id is None:
                self.clear_hover_highlight()
                return
            self.clear_hover_highlight()
            self._state().atom_id = atom_id
            self.add_atom_hover_indicator(atom_id)
            if plan.preview_key is not None:
                self._state().style = plan.preview_key
                self.add_bond_tool_hover_preview(atom_id, pos)
            return

        self.clear_hover_highlight()
        bond_id = plan.hover_bond_id
        if bond_id is None:
            return
        self._state().bond_id = bond_id
        bond = self._bond_for_id(bond_id)
        if bond is None:
            return
        self.add_bond_hover_indicator(bond_id)
        if plan.preview_key is not None:
            self.add_bond_style_hover_preview(bond)


def build_hover_controller(
    canvas: _HoverCanvas,
    *,
    selection_controller: _SelectionController,
    hit_testing_service: _HitTestingService,
    insert_controller: _InsertController,
    scene_decoration_build_service: _SceneDecorationBuildService,
    mark_scene_service: _MarkSceneService,
    active_tool_name_provider: Callable[[], str | None],
) -> HoverController:
    return HoverController(
        canvas,
        selection_controller=selection_controller,
        hit_testing_service=hit_testing_service,
        insert_controller=insert_controller,
        scene_decoration_build_service=scene_decoration_build_service,
        mark_scene_service=mark_scene_service,
        active_tool_name_provider=active_tool_name_provider,
    )


__all__ = [
    "HoverController",
    "build_hover_controller",
]
