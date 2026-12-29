from __future__ import annotations

from math import log
from typing import TYPE_CHECKING

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QNativeGestureEvent
from PyQt6.QtWidgets import QMenu

from chemvas.domain.document import VALID_ARROW_KINDS
from chemvas.features.rendering import (
    double_position_for_style,
    is_plain_double_bond_style,
    is_positionable_double_bond_style,
    native_double_position,
    style_for_double_position,
)
from chemvas.features.selection import DIRECT_SELECT_OBJECT_KINDS
from chemvas.ui.canvas.canvas_hit_testing_service import arrow_label_side_at
from chemvas.ui.canvas.canvas_window_access import notify_error_for
from chemvas.ui.canvas.graphics_items import AtomLabelItem
from chemvas.ui.canvas.input_view_access import (
    apply_pinch_for,
    reset_view_transform_for,
    scroll_view_by_for,
    set_zoom_for,
    shortcut_modifiers_for,
)
from chemvas.ui.canvas.sheet_setup_access import (
    OFF_SHEET_EDIT_GUIDANCE,
    scene_pos_in_sheet_for,
)
from chemvas.ui.dialogs.mark_reassignment_dialog import reassign_mark_with_dialog
from chemvas.ui.selection.selection_queries import selection_snapshot_for
from chemvas.ui.window.main_window_config import (
    DOUBLE_BOND_CONTEXT_STYLES,
    WHEEL_ANGLE_PER_PIXEL,
    WHEEL_ZOOM_BASE,
    ZOOM_MAX,
    ZOOM_MIN,
)

_DRAWING_TOOL_NAMES = frozenset(
    {
        "bond",
        "text",
        "mark",
        "note",
        "arrow",
        "line",
        "ts_bracket",
        "shape",
        "orbital",
    }
)

if TYPE_CHECKING:
    from chemvas.ui.canvas.canvas_hit_testing_service import CanvasHitTestingService
    from chemvas.ui.canvas.canvas_view import CanvasView
    from chemvas.ui.insert.insert_controller import InsertController
    from chemvas.ui.scene.scene_transform_controller import SceneTransformController
    from chemvas.ui.tools.hover import HoverController
    from chemvas.ui.tools.tool_controller import ToolController


def _direct_context_target(item) -> bool:
    # A visible label has its own commands. An implicit carbon dot still
    # lets a right-click at a double-bond endpoint reach the bond menu.
    return item is not None and (
        isinstance(item, AtomLabelItem)
        or item.data(0) in DIRECT_SELECT_OBJECT_KINDS
        or item.data(0) in VALID_ARROW_KINDS
    )


class CanvasPointerController:
    def __init__(
        self,
        canvas: CanvasView,
        *,
        hit_testing_service: CanvasHitTestingService,
        insert_controller: InsertController,
        hover_controller: HoverController,
        tool_controller: ToolController,
        scene_transform_controller: SceneTransformController,
    ) -> None:
        self.canvas = canvas
        self.insert_state = canvas.runtime_state.insert_state
        self.hit_testing_service = hit_testing_service
        self.insert_controller = insert_controller
        self.hover = hover_controller
        self.tool_controller = tool_controller
        self.scene_transform = scene_transform_controller
        self._offsheet_gesture_notified = False

    @staticmethod
    def _accept_event(event) -> None:
        accept = getattr(event, "accept", None)
        if callable(accept):
            accept()

    @staticmethod
    def _tool_draws_on_sheet(tool) -> bool:
        return getattr(tool, "name", None) in _DRAWING_TOOL_NAMES

    def _update_cursor(self, event, scene_pos=None) -> None:
        """Let the tool's pointer follow a mouse that holds no button."""
        update_cursor = getattr(self.tool_controller, "update_cursor", None)
        if not callable(update_cursor):
            return
        if self.insert_state.template_active:
            # The template preview follows the pointer, not what lies under it.
            update_cursor()
            return
        if scene_pos is None:
            scene_pos = self.hit_testing_service.scene_pos_from_event(event)
        update_cursor(scene_pos)

    def refresh_cursor_later(self) -> None:
        refresh_cursor_later = getattr(
            self.tool_controller, "refresh_cursor_later", None
        )
        if callable(refresh_cursor_later):
            refresh_cursor_later()

    def _clear_insert_preview(self, preview_kind: str) -> None:
        clear_preview = getattr(
            self.insert_controller, f"clear_{preview_kind}_preview", None
        )
        if callable(clear_preview):
            clear_preview()

    def _reset_tool_preview(self, tool) -> None:
        deactivate = getattr(tool, "deactivate", None)
        if callable(deactivate):
            deactivate()
        activate = getattr(tool, "activate", None)
        if callable(activate):
            activate()

    def _outside_sheet(self, scene_pos) -> bool:
        return not scene_pos_in_sheet_for(self.canvas, scene_pos)

    def _drag_scene_pos(self, event) -> QPointF:
        # Check the same target the drawing tool will use. Zoom or scroll
        # can move the sheet away from a stationary pointer during a drag.
        tool = self.tool_controller.active
        if (
            tool is not None
            and self._tool_draws_on_sheet(tool)
            and tool.has_active_gesture
        ):
            target = tool.cached_drag_position(event.position().toPoint())
            if target is not None:
                return target
        return self.hit_testing_service.scene_pos_from_event(event)

    def _notify_offsheet_gesture(self) -> None:
        if not self._offsheet_gesture_notified:
            notify_error_for(self.canvas, OFF_SHEET_EDIT_GUIDANCE)
            self._offsheet_gesture_notified = True

    def _cancel_offsheet_drawing(self, tool, buttons) -> None:
        self._reset_tool_preview(tool)
        if buttons & Qt.MouseButton.LeftButton:
            self._notify_offsheet_gesture()

    def _dispatch_press_event(
        self,
        event,
        *,
        base_event,
        allow_select_tool: bool,
    ) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._offsheet_gesture_notified = False
        if (
            event.button() == Qt.MouseButton.RightButton
            # Qt shows its own text menu for the note being typed into.
            and not self._over_edited_note(event)
            and (
                self._show_mark_context_menu(event)
                or self._show_double_bond_context_menu(event)
                or self._show_edit_context_menu(event)
            )
        ):
            self.hover.clear_hover_highlight()
            return
        if (
            self.insert_state.template_active
            and event.button() == Qt.MouseButton.LeftButton
        ):
            scene_pos = self.hit_testing_service.scene_pos_from_event(event)
            if self._outside_sheet(scene_pos):
                self._clear_insert_preview("template")
                self.hover.clear_hover_highlight()
                self._notify_offsheet_gesture()
                self._accept_event(event)
                return
            self.insert_controller.commit_template_insert(scene_pos)
            self.hover.clear_hover_highlight()
            return
        active_tool = getattr(self.tool_controller, "active", None)
        if (
            active_tool
            and event.button() == Qt.MouseButton.LeftButton
            and self._tool_draws_on_sheet(active_tool)
        ):
            scene_pos = self.hit_testing_service.scene_pos_from_event(event)
            if self._outside_sheet(scene_pos):
                self.hover.clear_hover_highlight()
                self._notify_offsheet_gesture()
                self._accept_event(event)
                return
            if active_tool.name in {"bond", "text"}:
                # These tools use the hovered atom or bond as an edit target.
                # The press can arrive before a move at the new position.
                hover = self.canvas.runtime_state.hover_preview_state
                if hover.atom_id is not None or hover.bond_id is not None:
                    self.hover.update_hover_highlight(scene_pos)
        if active_tool and (allow_select_tool or active_tool.name != "select"):
            clear_before_press = getattr(active_tool, "name", None) == "perspective"
            if clear_before_press:
                # Perspective captures an exact scene snapshot on press.
                # Remove transient hover items before that boundary so their
                # normal cleanup is not treated as an external scene mutation.
                self.hover.clear_hover_highlight()
            handled = active_tool.on_mouse_press(event)
            if not clear_before_press:
                # Other tools still consume hover atom/bond IDs while handling
                # their press, so preserve the established clear-after contract.
                self.hover.clear_hover_highlight()
            if handled:
                return
            base_event(event)
            return
        base_event(event)
        self.hover.clear_hover_highlight()

    def _over_edited_note(self, event) -> bool:
        item = self.hit_testing_service.item_at_event(event)
        return (
            item is not None
            and item.data(0) == "note"
            and bool(item.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable)
        )

    def _offers_edit_commands(self, event) -> bool:
        """Whether a right click may change the selection and list edit commands.

        A drag or a template waiting to be placed keeps the selection it has.
        """
        return (
            self.canvas.runtime_state.callback_state.context_menu is not None
            and not self.insert_state.template_active
            and not event.buttons() & Qt.MouseButton.LeftButton
        )

    def _run_context_menu(self, menu, event):
        # The canvas owns the menu, so a closed one would stay until the canvas
        # goes. Deletion waits for the event loop, after the chosen command.
        try:
            return menu.exec(event.globalPosition().toPoint())
        finally:
            menu.deleteLater()

    def _show_mark_context_menu(self, event, *, menu_factory=QMenu) -> bool:
        item = self.hit_testing_service.item_at_event(event, prefer_marks=True)
        if item is None or item.data(0) != "mark":
            return False
        offers_edit_commands = self._offers_edit_commands(event)
        self.tool_controller.prepare_for_document_edit()
        self.hover.clear_hover_highlight()
        menu = menu_factory(self.canvas)
        action = menu.addAction("Reassign to atom…")
        if offers_edit_commands:
            self._select_for_context_menu(event, item)
            self._add_edit_commands(menu)
        if self._run_context_menu(menu, event) is action:
            reassign_mark_with_dialog(self.canvas, item)
        self._accept_event(event)
        return True

    def _show_double_bond_context_menu(self, event, *, menu_factory=QMenu) -> bool:
        bond_id = self._context_bond_id(event)
        if bond_id is None:
            return False
        bond = self.canvas.model.bond_for_id(bond_id)
        if bond is None or not is_positionable_double_bond_style(
            bond.style, bond.order
        ):
            return False

        offers_edit_commands = self._offers_edit_commands(event)
        self.tool_controller.prepare_for_document_edit()
        self.hover.clear_hover_highlight()
        # Cancellation restores model objects and can remove a preview bond.
        bond = self.canvas.model.bond_for_id(bond_id)
        if bond is None or not is_positionable_double_bond_style(
            bond.style, bond.order
        ):
            return False
        current_position = double_position_for_style(bond.style, bond.order)
        runtime = self.canvas.runtime_state
        graphics = runtime.bond_graphics_state
        native = (
            graphics.metrics_for(bond.a, bond.b, runtime.graph_state.atom_neighbors)
            is not None
        )
        automatic = graphics.automatic_sides.get((bond.a, bond.b))
        menu = menu_factory(self.canvas)
        positions: tuple[tuple[str, str], ...] = DOUBLE_BOND_CONTEXT_STYLES
        has_auto = automatic == "double" and is_plain_double_bond_style(
            bond.style, bond.order
        )
        if has_auto:
            positions = (
                ("Automatic", "double"),
                ("CDXML Left", "double_left"),
                *positions[1:],
            )
        for label, position_style in positions:
            target_style = style_for_double_position(
                bond.style, bond.order, position_style
            )
            if target_style is None:
                continue
            if position_style == "double_left":
                target_style = "double_left"
            if native:
                # Native sides follow B–E and need not face the ring interior.
                side = native_double_position(target_style, bond.order)
                if target_style == automatic:
                    label = "Automatic"
                elif side != "Center":
                    label = f"CDXML {side}"
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(
                target_style == bond.style
                if has_auto
                else position_style == current_position
            )
            if has_auto and target_style == "double":
                action.triggered.connect(
                    lambda _checked=False: self.scene_transform.apply_bond_style(
                        bond_id, "double", 2, automatic=True
                    )
                )
            else:
                action.triggered.connect(
                    lambda _checked=False, target_style=target_style: (
                        self.scene_transform.apply_bond_style(bond_id, target_style, 2)
                    )
                )
        if offers_edit_commands:
            # The bond, even for a click on its end: the choices above change it.
            self._select_for_context_menu(event, graphics.bond_items[bond_id][0])
            self._add_edit_commands(menu)
        self._run_context_menu(menu, event)
        return True

    def _show_edit_context_menu(self, event, *, menu_factory=QMenu) -> bool:
        if not self._offers_edit_commands(event):
            return False
        self.tool_controller.prepare_for_document_edit()
        self.hover.clear_hover_highlight()
        self._select_for_context_menu(
            event, self.hit_testing_service.item_at_event(event)
        )
        menu = menu_factory(self.canvas)
        pos = self.hit_testing_service.scene_pos_from_event(event)
        self._add_edit_commands(
            menu, paste_at=None if self._outside_sheet(pos) else (pos.x(), pos.y())
        )
        self._run_context_menu(menu, event)
        self._accept_event(event)
        return True

    def _add_edit_commands(
        self, menu, *, paste_at: tuple[float, float] | None = None
    ) -> None:
        add_commands = self.canvas.runtime_state.callback_state.context_menu
        assert add_commands is not None
        add_commands(menu, paste_at)

    def _select_for_context_menu(self, event, item) -> None:
        """Point the selection at what was clicked, as a left click would.

        A click inside the current selection keeps all of it, so the menu can
        act on several objects. A click on bare canvas leaves nothing selected.
        """
        # Otherwise Cut and Paste would still go to the text being edited.
        self.canvas.services.note_controller.finish_note_edit()
        selection = self.canvas.services.selection
        kind = item.data(0) if item is not None else None
        if kind == "handle":
            return
        scene_pos = self.hit_testing_service.scene_pos_from_event(event)
        snapshot = selection_snapshot_for(self.canvas)
        if snapshot is not None:
            if kind == "bond":
                # Drag hit testing includes shared endpoints. Menu commands
                # must not act on an adjacent bond just because it shares one.
                selected = item.data(1) in snapshot.selected_bond_ids
            elif _direct_context_target(item):
                selected = item in snapshot.selection_items
            else:
                selected = selection.selection_hit_test(scene_pos, snapshot=snapshot)
            if selected:
                return
        self.canvas.services.handle_overlay_service.clear_handles()
        if kind == "note":
            selection.clear_scene_selection()
            selection.select_note(item)
            return
        if item is None:
            item = selection.preferred_structure_item_at_scene_pos(scene_pos)
        if not selection.select_single_structure_item(item):
            selection.clear()

    def _context_bond_id(self, event) -> int | None:
        if not hasattr(event, "position"):
            return None
        item = self.hit_testing_service.item_at_event(event)
        if item is not None and item.data(0) == "bond":
            bond_id = item.data(1)
            if isinstance(bond_id, int):
                return bond_id
        if _direct_context_target(item):
            # The object under the pointer, not a bond that happens to be near.
            return None
        return self.hit_testing_service.bond_id_from_event(event)

    def mouse_press_event(self, event, *, base_mouse_press_event) -> None:
        self._dispatch_press_event(
            event,
            base_event=base_mouse_press_event,
            allow_select_tool=True,
        )

    def _edit_arrow_labels_at(self, event) -> bool:
        active_tool = getattr(self.tool_controller, "active", None)
        if active_tool is None or active_tool.name not in {"select", "arrow", "line"}:
            return False
        item = self.hit_testing_service.item_at_event(event)
        if item is None or item.data(0) not in VALID_ARROW_KINDS:
            return False
        pos = self.hit_testing_service.scene_pos_from_event(event)
        initial_side = arrow_label_side_at(item, pos) or "above"
        self.canvas.services.scene_decoration_service.edit_arrow_labels(
            item, initial_side=initial_side
        )
        return True

    def mouse_double_click_event(self, event, *, base_mouse_double_click_event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._edit_arrow_labels_at(
            event
        ):
            self.hover.clear_hover_highlight()
            self._accept_event(event)
            return
        self._dispatch_press_event(
            event,
            base_event=base_mouse_double_click_event,
            allow_select_tool=False,
        )

    def mouse_move_event(self, event, *, base_mouse_move_event) -> None:
        if event.buttons() == Qt.MouseButton.NoButton:
            scene_pos = self.hit_testing_service.scene_pos_from_event(event)
            # A held button keeps the cursor its press showed.
            self._update_cursor(event, scene_pos)
        else:
            scene_pos = self._drag_scene_pos(event)
        if self._outside_sheet(scene_pos):
            if self.insert_state.template_active:
                self._clear_insert_preview("template")
                self.hover.clear_hover_highlight()
                return
            active_tool = getattr(self.tool_controller, "active", None)
            if (
                event.buttons() == Qt.MouseButton.NoButton
                or active_tool is None
                or self._tool_draws_on_sheet(active_tool)
            ):
                if event.buttons() != Qt.MouseButton.NoButton and active_tool:
                    self._cancel_offsheet_drawing(active_tool, event.buttons())
                self.hover.clear_hover_highlight()
                return
            # These tools already accept off-sheet press/release. Keep their
            # held-pointer preview on the same normal dispatch path too.
        if self.insert_state.template_active:
            self.insert_controller.render_template_preview(scene_pos)
            return
        if event.buttons() == Qt.MouseButton.NoButton:
            self.hover.update_hover_highlight(scene_pos)
        else:
            self.hover.clear_hover_highlight()
        active_tool = getattr(self.tool_controller, "active", None)
        if active_tool and active_tool.on_mouse_move(event):
            return
        base_mouse_move_event(event)

    def mouse_release_event(self, event, *, base_mouse_release_event) -> None:
        active_tool = getattr(self.tool_controller, "active", None)
        if (
            event.button() != Qt.MouseButton.LeftButton
            and event.buttons() & Qt.MouseButton.LeftButton
            and active_tool
            and active_tool.has_active_gesture
        ):
            # A secondary click must neither finish the left drag nor cancel
            # it as an off-sheet release. Qt still owns the secondary click.
            base_mouse_release_event(event)
            return
        if active_tool and self._tool_draws_on_sheet(active_tool):
            scene_pos = self._drag_scene_pos(event)
            if self._outside_sheet(scene_pos):
                self._cancel_offsheet_drawing(active_tool, event.button())
                self.hover.clear_hover_highlight()
                self.hover.refresh()
                self._accept_event(event)
                return
        if not (active_tool and active_tool.on_mouse_release(event)):
            marquee = (
                event.button() == Qt.MouseButton.LeftButton
                and not self.canvas.rubberBandRect().isEmpty()
            )
            base_mouse_release_event(event)
            if marquee:
                self.canvas.services.selection.finish_note_group_selection()
        self.hover.refresh()
        if event.buttons() == Qt.MouseButton.NoButton:
            self._update_cursor(event)

    def prepare_for_viewport_hide(self) -> None:
        # A hidden viewport can lose the release. Leaving its bounds
        # during a normal drag still keeps the gesture alive.
        active = self.tool_controller.active
        if active is not None and active.has_active_gesture:
            self.tool_controller.prepare_for_document_edit()

    def viewport_event(self, event, *, single_shot, base_viewport_event) -> bool:
        if (
            event.type() == QEvent.Type.NativeGesture
            and isinstance(event, QNativeGestureEvent)
            and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture
        ):
            apply_pinch_for(self.canvas, event, on_viewport=True)
            return True
        if event.type() in {QEvent.Type.Leave, QEvent.Type.Hide}:
            if self.insert_state.template_active:
                self._clear_insert_preview("template")
            self.hover.clear_hover_highlight()
        elif event.type() == QEvent.Type.Enter:
            single_shot(0, self.hover.refresh)
            refresh_cursor = getattr(self.tool_controller, "refresh_cursor", None)
            if callable(refresh_cursor):
                single_shot(0, refresh_cursor)
        return base_viewport_event(event)

    def wheel_event(self, event, *, base_wheel_event) -> None:
        reset_view_transform_for(self.canvas)
        # Only Ctrl on its own zooms. With Shift, Alt or Meta held as well the
        # wheel pans, as it does with those keys alone.
        if (
            shortcut_modifiers_for(event) == Qt.KeyboardModifier.ControlModifier
            and not event.modifiers() & Qt.KeyboardModifier.MetaModifier
        ):
            angle = event.angleDelta().y()
            if not angle:
                angle = event.pixelDelta().y() * WHEEL_ANGLE_PER_PIXEL
            if angle:
                # Limit the exponent before powering, even for batched deltas.
                limit = log(ZOOM_MAX / ZOOM_MIN, WHEEL_ZOOM_BASE) + 1
                angle = max(-limit, min(limit, angle))
                # Smooth, cursor-anchored magnification: ~20% per mouse notch
                # (angle == 120), and proportionally finer for trackpads.
                set_zoom_for(
                    self.canvas,
                    float(self.canvas.runtime_state.input_view_state.zoom)
                    * (WHEEL_ZOOM_BASE**angle),
                    position=event.position(),
                )
            event.accept()
            return
        delta = event.pixelDelta()
        if delta.isNull():
            angle = event.angleDelta()
            dx = -int(angle.x() / WHEEL_ANGLE_PER_PIXEL)
            dy = -int(angle.y() / WHEEL_ANGLE_PER_PIXEL)
        else:
            dx = -delta.x()
            dy = -delta.y()
        if scroll_view_by_for(self.canvas, dx, dy):
            event.accept()
            return
        base_wheel_event(event)

    def scroll_contents_by(self, dx: int, dy: int, *, base_scroll_contents_by) -> None:
        base_scroll_contents_by(dx, dy)
        reset_view_transform_for(self.canvas)
        self.hover.clear_hover_highlight()
