from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QCursor, QKeyEvent, QKeySequence, QNativeGestureEvent
from PyQt6.QtWidgets import QGraphicsTextItem, QGraphicsView, QWidget

from chemvas.ui.canvas.canvas_window_access import notify_error_for
from chemvas.ui.canvas.input_view_access import (
    apply_pinch_for,
    fit_canvas_to_view_for,
    focused_scene_item_for,
    follow_history_for,
    holds_whole_sheet_for,
    reset_view_transform_for,
    reset_zoom_for,
    scene_pos_from_global_pos_for,
    shortcut_modifiers_for,
    should_override_chemdraw_shortcut_for,
    structure_edit_shortcut_matches,
    zoom_in_for,
    zoom_out_for,
)
from chemvas.ui.canvas.sheet_setup_access import (
    OFF_SHEET_EDIT_GUIDANCE,
    scene_pos_in_sheet_for,
)
from chemvas.ui.molecule.atom_label_access import atom_has_visible_label_for
from chemvas.ui.scene.scene_delete_plan import hover_delete_target
from chemvas.ui.scene.scene_group_operations import (
    group_selection_for,
    ungroup_selection_for,
)
from chemvas.ui.selection.selection_queries import selected_scene_items_for
from chemvas.ui.window.main_window_config import (
    VIEW_FUNCTION_KEY_ACTIONS,
    ZOOM_KEY_ACTIONS,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from chemvas.ui.canvas.canvas_chemdraw_shortcut_service import (
        CanvasChemdrawShortcutService,
    )
    from chemvas.ui.canvas.canvas_history_service import CanvasHistoryService
    from chemvas.ui.canvas.canvas_tool_mode_controller import CanvasToolModeController
    from chemvas.ui.canvas.canvas_view import CanvasView
    from chemvas.ui.scene.scene_clipboard_controller import SceneClipboardController
    from chemvas.ui.scene.scene_delete_controller import SceneDeleteController
    from chemvas.ui.tools.hover import HoverController

# Keys that QGraphicsView scrolls with.
_SCROLL_KEYS = frozenset(
    {
        Qt.Key.Key_Left,
        Qt.Key.Key_Right,
        Qt.Key.Key_Up,
        Qt.Key.Key_Down,
        Qt.Key.Key_PageUp,
        Qt.Key.Key_PageDown,
    }
)
_DELETE_KEYS = (Qt.Key.Key_Backspace, Qt.Key.Key_Delete)


def _modified_delete(event: QKeyEvent) -> bool:
    return event.key() in _DELETE_KEYS and bool(
        event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
    )


class CanvasInputController:
    def __init__(
        self,
        canvas: CanvasView,
        *,
        scene_delete_controller: SceneDeleteController,
        scene_clipboard_controller: SceneClipboardController,
        history_service: CanvasHistoryService | None = None,
        hover_controller: HoverController,
        chemdraw_shortcut_service: CanvasChemdrawShortcutService | None = None,
        tool_mode_controller: CanvasToolModeController,
        prepare_for_document_edit: Callable[[], None],
        cancel_active_gesture: Callable[[], None] | None = None,
    ) -> None:
        self.canvas = canvas
        self.insert_state = canvas.runtime_state.insert_state
        self._history = history_service
        self.scene_delete = scene_delete_controller
        self.scene_clipboard = scene_clipboard_controller
        self.hover = hover_controller
        self.chemdraw_shortcut_service = chemdraw_shortcut_service
        self.tool_mode_controller = tool_mode_controller
        self._prepare_for_document_edit = prepare_for_document_edit
        self._cancel_active_gesture = cancel_active_gesture

    @property
    def history(self):
        if self._history is not None:
            return self._history
        raise AttributeError(
            "CanvasInputController requires an injected history_service"
        )

    @property
    def atom_labels(self):
        return self.canvas.services.atom_label_service

    def handle_shift_preview(self, event: QKeyEvent, *, pressed: bool) -> bool:
        if event.key() != Qt.Key.Key_Shift or event.isAutoRepeat():
            return False
        tool = self.canvas.services.tool_controller.active
        if (
            tool is None
            or not tool.has_active_gesture
            or not tool.on_shift_changed(pressed)
        ):
            return False
        event.accept()
        return True

    def key_press_event(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._cancel_interaction()
            event.accept()
            return
        focus_item = focused_scene_item_for(self.canvas)
        if isinstance(focus_item, QGraphicsTextItem) and (
            focus_item.textInteractionFlags()
            & Qt.TextInteractionFlag.TextEditorInteraction
        ):
            if focus_item.data(0) == "note" and (
                focus_item.textInteractionFlags() & Qt.TextInteractionFlag.TextEditable
            ):
                if event.matches(QKeySequence.StandardKey.Bold):
                    self.canvas.services.note_controller.toggle_text_bold()
                    event.accept()
                    return
                if event.matches(QKeySequence.StandardKey.Italic):
                    self.canvas.services.note_controller.toggle_text_italic()
                    event.accept()
                    return
            QGraphicsView.keyPressEvent(self.canvas, event)
            return
        if self.handle_shift_preview(event, pressed=True):
            return
        self.hover.refresh()
        if event.matches(QKeySequence.StandardKey.Undo):
            self._prepare_for_document_edit()
            follow_history_for(self.canvas, self.history.undo)
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Redo):
            self._prepare_for_document_edit()
            follow_history_for(self.canvas, self.history.redo)
            event.accept()
            return
        if self.handle_view_key(event):
            event.accept()
            return
        if (
            event.matches(QKeySequence.StandardKey.Copy)
            and self.scene_clipboard.copy_selection_to_clipboard()
        ):
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Cut):
            self._prepare_for_document_edit()
            if self.scene_clipboard.copy_selection_to_clipboard(cutting=True):
                self.scene_delete.delete_selected_items()
                event.accept()
                return
            # A refused Shift+Delete cut must never become a plain deletion.
            if event.key() in _DELETE_KEYS:
                event.accept()
                return
        if event.matches(QKeySequence.StandardKey.Paste):
            self._prepare_for_document_edit()
            if self.scene_clipboard.paste_selection_from_clipboard():
                event.accept()
                return
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.tool_mode_controller.set_tool("select")
            self.canvas.services.selection.select_all()
            event.accept()
            return
        if (
            event.key() == Qt.Key.Key_G
            and shortcut_modifiers_for(event)
            in (
                Qt.KeyboardModifier.ControlModifier,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            )
            and not event.modifiers() & Qt.KeyboardModifier.MetaModifier
        ):
            self._prepare_for_document_edit()
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                ungroup_selection_for(self.canvas)
            else:
                group_selection_for(self.canvas)
            event.accept()
            return
        if _modified_delete(event):
            QGraphicsView.keyPressEvent(self.canvas, event)
            return
        if event.key() in _DELETE_KEYS:
            self._prepare_for_document_edit()
            # Cancellation restored the pre-drag geometry; resolve any hover
            # deletion against that state, never the discarded preview.
            self.hover.refresh()
            if selected_scene_items_for(
                self.canvas, excluded_kinds={"handle", "note_box", "note_select"}
            ):
                self.scene_delete.delete_selected_items()
                event.accept()
                return
            self._delete_hover_target(event)
            event.accept()
            return
        if self.handle_chemdraw_shortcut(event):
            event.accept()
            return
        if event.key() in _SCROLL_KEYS and holds_whole_sheet_for(self.canvas):
            event.accept()
            return
        QGraphicsView.keyPressEvent(self.canvas, event)

    def handle_view_key(self, event: QKeyEvent) -> bool:
        """Apply a zoom or fit key to the view; report whether it was one."""
        actions = {
            "zoom_in": zoom_in_for,
            "zoom_out": zoom_out_for,
            "actual_size": reset_zoom_for,
            "fit": fit_canvas_to_view_for,
        }
        key = event.key()
        # Keep Meta (physical Control on macOS) distinct from a bare key.
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        control = Qt.KeyboardModifier.ControlModifier
        action: str | None
        if event.matches(QKeySequence.StandardKey.ZoomIn):
            action = "zoom_in"
        elif event.matches(QKeySequence.StandardKey.ZoomOut):
            action = "zoom_out"
        elif modifiers == control or (
            modifiers == (control | Qt.KeyboardModifier.ShiftModifier)
            and key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Underscore)
        ):
            action = ZOOM_KEY_ACTIONS.get(chr(key)) if 0 <= key < 128 else None
        elif modifiers == Qt.KeyboardModifier.NoModifier:
            action = next(
                (
                    name
                    for label, name in VIEW_FUNCTION_KEY_ACTIONS.items()
                    if key == getattr(Qt.Key, f"Key_{label}")
                ),
                None,
            )
        else:
            action = None
        if action is None:
            return False
        actions[action](self.canvas)
        return True

    def _delete_hover_target(self, event) -> None:
        if self._is_offsheet_structure_edit(event):
            notify_error_for(self.canvas, OFF_SHEET_EDIT_GUIDANCE)
            return
        hover = self.canvas.runtime_state.hover_preview_state
        target = hover_delete_target(
            hover.atom_id,
            hover.bond_id,
            bonds=self.canvas.model.bonds,
            atom_has_visible_label=lambda atom_id: atom_has_visible_label_for(
                self.canvas, atom_id
            ),
        )
        if target is None:
            return
        kind, item_id = target
        if kind == "label":
            self.atom_labels.add_or_update_atom_label(item_id, "C", show_carbon=False)
        else:
            self.hover.clear_hover_highlight()
            if kind == "atom":
                self.scene_delete.delete_atom(item_id, record=True)
            else:
                self.scene_delete.delete_bond(item_id, record=True)

    def _cancel_interaction(self) -> None:
        if not self.insert_state.template_active:
            if self._cancel_active_gesture is not None:
                self._cancel_active_gesture()
        # Tool deactivation owns gesture rollback and note commits.
        # Re-enter Select even when already active to cancel its drag.
        self.tool_mode_controller.set_tool("select")

    def handle_chemdraw_shortcut(self, event) -> bool:
        # Qt calls the Mac's Control key Meta. No tool, atom, bond or object
        # key uses it, so such a combination must not act as the bare key.
        if event.modifiers() & Qt.KeyboardModifier.MetaModifier:
            return False
        if self._is_offsheet_structure_edit(event):
            notify_error_for(self.canvas, OFF_SHEET_EDIT_GUIDANCE)
            return True
        modifiers = shortcut_modifiers_for(event)
        object_edit = (
            modifiers
            == (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
            and event.key() in (Qt.Key.Key_H, Qt.Key.Key_V)
        ) or (
            modifiers
            in (Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.AltModifier)
            and event.key()
            in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down)
        )
        if object_edit or should_override_chemdraw_shortcut_for(self.canvas, event):
            # Do not cancel on modifier presses alone: Shift is also the live
            # gesture's snapping modifier. Only an editing shortcut cancels.
            self._prepare_for_document_edit()
            self.hover.refresh()
        handle_shortcut = getattr(
            self.chemdraw_shortcut_service, "handle_shortcut", None
        )
        if callable(handle_shortcut):
            handled = bool(handle_shortcut(event))
            if handled and object_edit:
                self.hover.refresh_after_geometry_change()
            return handled
        return False

    def _is_offsheet_structure_edit(self, event) -> bool:
        if _modified_delete(event):
            return False
        if shortcut_modifiers_for(event) not in (
            Qt.KeyboardModifier.NoModifier,
            Qt.KeyboardModifier.ShiftModifier,
        ):
            return False
        focus_item = focused_scene_item_for(self.canvas)
        if isinstance(focus_item, QGraphicsTextItem) and (
            focus_item.textInteractionFlags()
            & Qt.TextInteractionFlag.TextEditorInteraction
        ):
            return False
        position = scene_pos_from_global_pos_for(self.canvas, QCursor.pos())
        if position is None or scene_pos_in_sheet_for(self.canvas, position):
            return False
        # Resolve only on an attempted key edit. The normal off-sheet hover
        # remains empty, so no highlight or per-move warning is introduced.
        hit = self.canvas.services.selection.preferred_structure_hit_at_scene_pos(
            position
        )
        if hit is None or hit.kind not in {"atom", "bond"}:
            return False
        return event.key() in _DELETE_KEYS or structure_edit_shortcut_matches(
            event, atom=hit.kind == "atom", bond=hit.kind == "bond"
        )

    def should_override_chemdraw_shortcut(self, event) -> bool:
        self.hover.refresh()
        return should_override_chemdraw_shortcut_for(
            self.canvas, event
        ) or self._is_offsheet_structure_edit(event)

    def event(self, event, *, native_gesture_event_type=QNativeGestureEvent) -> bool:
        if (
            event.type() == QEvent.Type.KeyPress
            and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
            and event.modifiers()
            in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier)
        ):
            focus_item = focused_scene_item_for(self.canvas)
            editing_text = isinstance(focus_item, QGraphicsTextItem) and bool(
                focus_item.textInteractionFlags()
                & Qt.TextInteractionFlag.TextEditorInteraction
            )
            # A committed note can remain the scene's remembered focus item.
            # The scene then consumes Tab without moving focus. Outside a live
            # text editor, traversal belongs to the containing widget chain.
            if not editing_text:
                forward = event.key() != Qt.Key.Key_Backtab and not (
                    event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                )
                if QWidget.focusNextPrevChild(self.canvas, forward):
                    event.accept()
                    return True
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and self.should_override_chemdraw_shortcut(event)
        ):
            event.accept()
            return True
        if event.type() == QEvent.Type.NativeGesture and isinstance(
            event, native_gesture_event_type
        ):
            if event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                apply_pinch_for(self.canvas, event, on_viewport=False)
                return True
            if event.gestureType() in {
                Qt.NativeGestureType.PanNativeGesture,
                Qt.NativeGestureType.RotateNativeGesture,
                Qt.NativeGestureType.SmartZoomNativeGesture,
            }:
                reset_view_transform_for(self.canvas)
                event.accept()
                return True
        return QGraphicsView.event(self.canvas, event)
