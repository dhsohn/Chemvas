from __future__ import annotations

import time
from typing import override

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QGraphicsItem, QGraphicsView

from chemvas.domain.document import VALID_ARROW_KINDS, VALID_CURVED_ARROW_KINDS
from chemvas.features.selection import (
    DIRECT_SELECT_OBJECT_KINDS,
    ROTATION_SNAP_STEP_DEGREES,
    SelectionPressContext,
    plan_selection_press,
)
from chemvas.ui.annotations.state import scene_item_state_for
from chemvas.ui.canvas.canvas_scene_items_state import require_scene_record_id
from chemvas.ui.history.history_commands import UpdateSceneItemCommand
from chemvas.ui.selection.selection_drag_tool import SelectionDragMixin
from chemvas.ui.selection.selection_lasso import SelectionLasso
from chemvas.ui.selection.selection_queries import selection_snapshot_for
from chemvas.ui.tools.tool_base import Tool
from chemvas.ui.window.main_window_config import ROTATION_HANDLE_TYPE


class SelectTool(SelectionDragMixin, Tool):
    def __init__(self, canvas, *, context=None) -> None:
        super().__init__("select", canvas, context=context)
        self._drag_transaction = None
        self._active_handle: QGraphicsItem | None = None
        self._handle_target = None
        self._handle_before_state: dict | None = None
        self._rotation_session = None
        self._pending_arrow_handle_item = None
        self._pending_arrow_handle_action: str | None = None
        self._pending_object_handle_item = None
        self._pending_object_handle_action: str | None = None
        self._lasso: SelectionLasso | None = None
        self._reset_selection_drag_state()
        self._drag_interval = 1.0 / 60.0
        self._last_drag_time = 0.0

    @property
    @override
    def has_active_gesture(self) -> bool:
        return self._drag_transaction is not None

    @override
    def activate(self) -> None:
        self.context.set_rubber_band_drag_mode()

    @override
    def deactivate(self) -> None:
        self._cancel_active_interaction()
        # Qt owns marquee dragging separately from our item transactions.
        # Changing mode stops it even if the mouse button is still held.
        self.context.set_drag_mode(QGraphicsView.DragMode.NoDrag)
        self.canvas.services.handle_overlay_service.clear_handles()

    def _selection_drag_context(self, snapshot=None) -> tuple[set[int], list]:
        if snapshot is None:
            snapshot = selection_snapshot_for(self.canvas)
        if snapshot is None:
            return set(), []
        return set(snapshot.selected_atom_ids), list(snapshot.selection_items)

    def _select_structure_item(self, item) -> bool:
        if item is None:
            return False
        return self.context.select_single_structure_item(item)

    def _clear_pending_handle_toggle(self) -> None:
        self._pending_arrow_handle_item = None
        self._pending_arrow_handle_action = None
        self._pending_object_handle_item = None
        self._pending_object_handle_action = None

    def _clear_handle_drag_state(self) -> None:
        self._active_handle = None
        self._handle_target = None
        self._handle_before_state = None

    def _cancel_handle_drag(
        self,
        original_error: BaseException | None = None,
        *,
        token=None,
    ) -> None:
        if token is None:
            if self._drag_transaction is None:
                self._clear_handle_drag_state()
                self._clear_pending_handle_toggle()
                self._reset_selection_drag_state()
                return
            token = self._require_drag_token()
        try:
            self._cancel_drag_transaction(token, original_error)
        finally:
            if self._drag_transaction is None:
                self._clear_handle_drag_state()
                self._clear_pending_handle_toggle()
                self._reset_selection_drag_state()

    def _cancel_rotation_drag(
        self,
        original_error: BaseException | None = None,
        *,
        token=None,
    ) -> None:
        if token is None:
            if self._drag_transaction is None:
                self._rotation_session = None
                return
            token = self._require_drag_token()
        try:
            self._cancel_drag_transaction(token, original_error)
        finally:
            if self._drag_transaction is None:
                self._rotation_session = None

    def _commit_rotation_drag(self) -> None:
        session = self._rotation_session
        self._require_drag_token()

        def commit(owner) -> None:
            command = self.context.rotation_drag_command(session)
            self._ensure_drag_owner(owner, phase="reading its rotation result")
            if command is not None:
                self._push_drag_history(owner, command)

        try:
            self._commit_drag_transaction(commit)
        finally:
            if self._drag_transaction is None:
                self._rotation_session = None

    def _begin_lasso(self, press_pos, *, additive: bool) -> None:
        self._lasso = SelectionLasso(
            self.canvas,
            press_pos,
            additive=additive,
            color=self.canvas.runtime_state.selection_state.color,
        )

    def _cancel_lasso(self) -> None:
        # A lasso changes nothing until release, so cancelling only has to
        # remove its preview.
        lasso = self._lasso
        self._lasso = None
        if lasso is not None:
            lasso.dispose()

    def _finish_lasso(self, scene_pos) -> None:
        lasso = self._lasso
        if lasso is None:
            return
        self._lasso = None
        try:
            lasso.extend(scene_pos, force=True)
            path = lasso.path()
        finally:
            # The preview must leave the scene before membership is resolved.
            lasso.dispose()
        self.context.select_scene_path(path, additive=lasso.additive)

    def _press_empty_canvas(self, event, press_pos, *, clear_notes: bool) -> bool:
        """Start a lasso, or leave the press to Qt's marquee by returning False.

        Alt/Option+drag from empty canvas draws a freehand lasso; with Shift or
        Ctrl/Cmd as well it adds to the current selection instead of replacing it.
        """
        modifiers = event.modifiers()
        additive = bool(
            modifiers
            & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        )
        if modifiers & Qt.KeyboardModifier.AltModifier:
            self._begin_lasso(press_pos, additive=additive)
            return True
        if clear_notes and not additive:
            self.canvas.services.selection.clear_note_selection()
        return False

    def _cancel_active_interaction(self) -> None:
        if self._lasso is not None:
            self._cancel_lasso()
            return
        if self._rotation_session is not None:
            self._cancel_rotation_drag()
            return
        if self._active_handle is not None:
            self._cancel_handle_drag()
            return
        if self._drag_transaction is not None or self._drag_selection:
            try:
                self._cancel_selection_drag()
            finally:
                if self._drag_transaction is None:
                    self._clear_pending_handle_toggle()
            return
        self._clear_handle_drag_state()
        self._clear_pending_handle_toggle()
        self._reset_selection_drag_state()

    def _commit_handle_drag(self) -> None:
        target = self._handle_target
        before_state = self._handle_before_state
        self._require_drag_token()

        def commit(owner) -> None:
            after_state = scene_item_state_for(self.canvas, target)
            self._ensure_drag_owner(
                owner,
                phase="reading its handle-drag result",
            )
            if before_state and after_state and before_state != after_state:
                self._push_drag_history(
                    owner,
                    UpdateSceneItemCommand(
                        require_scene_record_id(target), before_state, after_state
                    ),
                )

        try:
            self._commit_drag_transaction(commit)
        except Exception:
            if self._drag_transaction is None:
                self._clear_handle_drag_state()
                self._clear_pending_handle_toggle()
                self._reset_selection_drag_state()
            raise
        self._clear_handle_drag_state()
        self._clear_pending_handle_toggle()
        self._reset_selection_drag_state()

    def _commit_pending_handle_toggle(self, operation) -> None:
        self._require_drag_token()

        def commit(owner) -> None:
            operation()
            self._ensure_drag_owner(
                owner,
                phase="applying its pending handle toggle",
            )

        try:
            self._commit_drag_transaction(commit)
        except Exception:
            if self._drag_transaction is None:
                self._clear_pending_handle_toggle()
                self._reset_selection_drag_state()
            raise
        self._clear_pending_handle_toggle()
        self._reset_selection_drag_state()

    def _handle_toggle_action_for_item(self, item) -> str:
        if self.canvas.runtime_state.handle_state.target is item and bool(
            self.canvas.runtime_state.handle_state.active_handles
        ):
            return "hide"
        return "show"

    def _begin_object_handle_toggle_or_drag(
        self,
        item,
        press_pos,
        *,
        snapshot=None,
    ) -> bool:
        if snapshot is None:
            snapshot = selection_snapshot_for(self.canvas)
        atom_ids, selection_items = self._selection_drag_context(snapshot)
        if not atom_ids and not selection_items:
            return False
        handle_target = self.canvas.runtime_state.handle_state.target
        action = self._handle_toggle_action_for_item(item)
        if not self._begin_selection_drag(atom_ids, selection_items, press_pos):
            return False
        try:
            if handle_target is not None and handle_target is not item:
                self.canvas.services.handle_overlay_service.clear_handles()
            self._pending_object_handle_item = item
            self._pending_object_handle_action = action
        except Exception as original_error:
            self._cancel_selection_drag(original_error)
            raise
        return True

    def _begin_arrow_handle_toggle_or_drag(
        self,
        item,
        press_pos,
        *,
        snapshot=None,
    ) -> bool:
        if snapshot is None:
            snapshot = selection_snapshot_for(self.canvas)
        atom_ids, selection_items = self._selection_drag_context(snapshot)
        if not atom_ids and not selection_items:
            return False
        handle_target = self.canvas.runtime_state.handle_state.target
        action = self._handle_toggle_action_for_item(item)
        if not self._begin_selection_drag(atom_ids, selection_items, press_pos):
            return False
        try:
            if handle_target is not None and handle_target is not item:
                self.canvas.services.handle_overlay_service.clear_handles()
            self._pending_arrow_handle_item = item
            self._pending_arrow_handle_action = action
        except Exception as original_error:
            self._cancel_selection_drag(original_error)
            raise
        return True

    def _selected_arrow_item_for_handle_toggle(self, snapshot) -> object | None:
        if snapshot is None:
            return None
        if len(snapshot.selection_items) != 1:
            return None
        item = snapshot.selection_items[0]
        if item is None or item.data(0) not in VALID_ARROW_KINDS:
            return None
        return item

    @staticmethod
    def _show_arrow_handles_for_item(canvas, item) -> None:
        # A curved arrow also gets its control handle; every other arrow and
        # line is defined by its two ends alone.
        if item.data(0) in VALID_CURVED_ARROW_KINDS:
            canvas.services.handle_overlay_service.show_curved_handles(item)
        else:
            canvas.services.handle_overlay_service.show_endpoint_handles(item)

    @override
    def on_mouse_press(self, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        # A failed release or an interrupted tool switch must not let this press
        # overwrite the only savepoint for the prior interaction.
        self._cancel_active_interaction()
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            item = self.context.item_at_event(event)
            if self.context.toggle_item_selection(item):
                return True
        item = self.context.item_at_event(event)
        if item is not None and item.data(1) == ROTATION_HANDLE_TYPE:
            session = self.context.begin_rotation_drag(
                self.context.scene_pos_from_event(event)
            )
            if session is None:
                return False
            self._begin_drag_transaction()
            self._rotation_session = session
            return True
        if item is not None and item.data(0) == "handle":
            handle_target = item.data(2)
            handle_before_state = scene_item_state_for(
                self.canvas,
                handle_target,
            )
            self._begin_drag_transaction()
            self._active_handle = item
            self._handle_target = handle_target
            self._handle_before_state = handle_before_state
            return True
        press_pos = self.context.scene_pos_from_event(event)
        snapshot = selection_snapshot_for(self.canvas)
        if (
            item is not None
            and item.data(0) in DIRECT_SELECT_OBJECT_KINDS
            and (snapshot is None or item not in snapshot.selection_items)
        ):
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                return self.context.toggle_item_selection(item)
            self.canvas.services.handle_overlay_service.clear_handles()
            if item.data(0) == "note":
                self.canvas.services.selection.clear_scene_selection()
                # Notes own selection outside Qt; their service expands
                # notes-only groups before the drag snapshot is collected.
                self.canvas.services.selection.select_note(item)
            elif not self._select_structure_item(item):
                return False
            if item.data(0) == "shape":
                return self._begin_object_handle_toggle_or_drag(item, press_pos)
            atom_ids, selection_items = self._selection_drag_context()
            return self._begin_selection_drag(atom_ids, selection_items, press_pos)
        if item is not None and item.data(0) in VALID_ARROW_KINDS:
            if snapshot is not None and item in snapshot.selection_items:
                return self._begin_arrow_handle_toggle_or_drag(
                    item, press_pos, snapshot=snapshot
                )
            self.canvas.services.handle_overlay_service.clear_handles()
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                return self.context.toggle_item_selection(item)
            if not self._select_structure_item(item):
                return False
            atom_ids, selection_items = self._selection_drag_context()
            return self._begin_selection_drag(atom_ids, selection_items, press_pos)
        selected_arrow = self._selected_arrow_item_for_handle_toggle(snapshot)
        if (
            item is None
            and selected_arrow is not None
            and self.context.selection_hit_test(press_pos, snapshot=snapshot)
        ):
            return self._begin_arrow_handle_toggle_or_drag(
                selected_arrow,
                press_pos,
                snapshot=snapshot,
            )
        if (
            item is not None
            and item.data(0) in {"shape", "orbital"}
            and snapshot is not None
            and item in snapshot.selection_items
        ):
            return self._begin_object_handle_toggle_or_drag(
                item,
                press_pos,
                snapshot=snapshot,
            )
        self._clear_pending_handle_toggle()
        self.canvas.services.handle_overlay_service.clear_handles()
        if snapshot is None:
            preferred = self.context.preferred_structure_item_at_scene_pos(press_pos)
            if preferred is None or preferred.data(0) not in {"atom", "bond", "ring"}:
                return self._press_empty_canvas(event, press_pos, clear_notes=False)
            if not self._select_structure_item(preferred):
                return False
            item = preferred
            snapshot = selection_snapshot_for(self.canvas)
        atom_ids, selection_items = self._selection_drag_context(snapshot)
        preferred = self.context.preferred_structure_item_at_scene_pos(press_pos)
        decision = plan_selection_press(
            SelectionPressContext(
                has_selection_target=bool(atom_ids or selection_items),
                hits_current_selection=self.context.selection_hit_test(
                    press_pos, snapshot=snapshot
                ),
                has_preferred_structure=bool(
                    preferred is not None
                    and preferred.data(0) in {"atom", "bond", "ring"}
                ),
            )
        )
        if decision.action == "ignore":
            return self._press_empty_canvas(event, press_pos, clear_notes=True)
        if decision.action == "reselect_preferred_and_drag":
            if preferred is None or preferred.data(0) not in {"atom", "bond", "ring"}:
                return False
            if not self._select_structure_item(preferred):
                return False
            item = preferred
            snapshot = selection_snapshot_for(self.canvas)
            atom_ids, selection_items = self._selection_drag_context(snapshot)
            if not atom_ids and not selection_items:
                return False
        return self._begin_selection_drag(atom_ids, selection_items, press_pos)

    @override
    def on_mouse_move(self, event) -> bool:
        if self._lasso is not None:
            self._lasso.extend(self.context.scene_pos_from_event(event))
            return True
        if self._rotation_session is not None:
            scene_pos = self.context.scene_pos_from_event(event)
            token = self._require_drag_token()
            snap_step = (
                ROTATION_SNAP_STEP_DEGREES
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                else None
            )
            try:
                self._prepare_drag_mutation(token)
                self.context.update_rotation_drag(
                    self._rotation_session, scene_pos, snap_step=snap_step
                )
                self._ensure_drag_owner(token, phase="turning its selection")
            except Exception as original_error:
                self._cancel_rotation_drag(original_error, token=token)
                raise
            return True
        if self._active_handle is not None:
            # The press captures the target's state together with the handle.
            pressed_state = self._handle_before_state
            assert pressed_state is not None
            scene_pos = self.context.scene_pos_from_event(event)
            token = self._require_drag_token()
            try:
                self._prepare_drag_mutation(token)
                self.context.update_handle_drag(
                    self._active_handle, scene_pos, pressed_state
                )
                self._ensure_drag_owner(
                    token,
                    phase="updating its active handle",
                )
            except Exception as original_error:
                self._cancel_handle_drag(
                    original_error,
                    token=token,
                )
                raise
            return True
        if self._start_pos is None:
            return False
        if self._drag_selection:
            now = time.monotonic()
            if now - self._last_drag_time < self._drag_interval:
                return True
            self._last_drag_time = now
        self._move_selection_to(self.context.scene_pos_from_event(event))
        return True

    def _move_selection_to(self, scene_pos) -> None:
        if self._start_pos is None or not self._drag_selection:
            return
        delta = scene_pos - self._start_pos
        if not self._drag_delta_is_effective(delta):
            return
        if not self._moved and any(
            item.data(0) in VALID_ARROW_KINDS for item in self._selection_items
        ):
            transform = self.canvas.transform()
            screen_delta = transform.map(scene_pos) - transform.map(self._start_pos)
            if screen_delta.manhattanLength() < QApplication.startDragDistance():
                # Keep the press position until the gesture starts: several
                # small frames must accumulate, while click jitter stays inert.
                return
        self._clear_pending_handle_toggle()
        try:
            self._apply_drag_delta_with_connect(delta)
        except Exception:
            if self._drag_transaction is None:
                self._clear_pending_handle_toggle()
            raise
        self._start_pos = scene_pos

    @override
    def on_mouse_release(self, event) -> bool:
        if self._lasso is not None:
            # Other buttons pressed mid-lasso were never ours; only the left
            # release that began it closes the polygon.
            if event.button() == Qt.MouseButton.LeftButton:
                self._finish_lasso(self.context.scene_pos_from_event(event))
            return True
        if self._rotation_session is not None:
            self._commit_rotation_drag()
            return True
        if self._active_handle is not None:
            self._commit_handle_drag()
            return True
        # The final pointer position matters even when Qt coalesces every move
        # frame. Resolve it before deciding whether this was a handle click.
        self._move_selection_to(self.context.scene_pos_from_event(event))
        if self._pending_arrow_handle_item is not None and not self._moved:
            item = self._pending_arrow_handle_item
            action = self._pending_arrow_handle_action

            def apply_toggle() -> None:
                if action == "show":
                    self._show_arrow_handles_for_item(self.canvas, item)
                elif action == "hide":
                    self.canvas.services.handle_overlay_service.clear_handles()

            self._commit_pending_handle_toggle(apply_toggle)
            return True
        if self._pending_object_handle_item is not None and not self._moved:
            item = self._pending_object_handle_item
            action = self._pending_object_handle_action

            def apply_toggle() -> None:
                if action == "show":
                    if item.data(0) == "orbital":
                        self.canvas.services.handle_overlay_service.show_orbital_handles(
                            item
                        )
                    else:
                        self.canvas.services.handle_overlay_service.show_shape_handles(
                            item
                        )
                elif action == "hide":
                    self.canvas.services.handle_overlay_service.clear_handles()

            self._commit_pending_handle_toggle(apply_toggle)
            return True
        if self._start_pos is None and not self._drag_selection:
            self._clear_pending_handle_toggle()
            return False
        try:
            self._commit_selection_drag()
        except Exception:
            if self._drag_transaction is None:
                self._clear_pending_handle_toggle()
            raise
        self._clear_pending_handle_toggle()
        return True


__all__ = ["SelectTool"]
