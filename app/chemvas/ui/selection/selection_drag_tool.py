"""Selection/direct-item drag transaction mixin for the select and move tools.

A drag mutates the document in place on every pointer frame. The mixin keeps
one gesture contract: nothing is captured for a plain click, a savepoint opens
lazily before the first effective mutation, a failed or cancelled drag
restores that savepoint, and exactly one history command is pushed per moved
gesture. After a successful push the stack top describes the document, so
later finalization failures never revert it (ADR 0002).

Selection moves capture a savepoint scoped to the gesture's mutation
footprint instead of the whole document (ADR 0003): a pure move only touches
the selected atoms, their incident bonds, and a closed set of scene items, so
the O(document) capture cost that froze large documents at drag start is
avoided. Gestures without a closed footprint (handle drags, direct item
drags) keep the whole-document capture.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QPointF

from chemvas.core.model_commands import SetAtomPositionsCommand
from chemvas.domain.transactions import add_recovery_error_note
from chemvas.ui.annotations.state import scene_item_history_state, scene_item_state_for
from chemvas.ui.canvas.canvas_mark_registry import mark_registry_for
from chemvas.ui.canvas.canvas_scene_items_state import require_scene_record_id
from chemvas.ui.history.history_commands import (
    SetSceneGeometryCommand,
    UpdateSceneItemCommand,
)
from chemvas.ui.molecule.bond_renderer_access import update_bond_geometry_for
from chemvas.ui.molecule.native_edit_guard import (
    UnsavableNativeEditError,
    push_savable_native_geometry,
    refuse_unsavable_native_edit,
)
from chemvas.ui.scene.scene_decoration_build_access import show_connect_mark_for
from chemvas.ui.selection.selection_queries import independent_selection_items
from chemvas.ui.tools.endpoint_snap_access import connection_for
from chemvas.ui.tools.handle_overlay_service import refresh_visible_handles_for
from chemvas.ui.tools.tool_overlay_logic import clear_temporary_tool_overlay
from chemvas.ui.transactions.document import DocumentSavepoint, MoveGestureScope

if TYPE_CHECKING:
    from collections.abc import Callable

    from chemvas.core.history import HistoryCommand
    from chemvas.ui.tools.tool_context import ToolContext

_DRAG_DELTA_EPSILON = 1e-6


def atom_ids_with_bonds(canvas, atom_ids: set[int], bond_ids: set[int]) -> set[int]:
    expanded = set(atom_ids)
    # Document savepoints deliberately support lightweight/headless canvases.
    # Such canvases have no model to expand from, so retain the caller's
    # explicit atom scope while still allowing their known bond items to be
    # captured below.
    if getattr(canvas, "model", None) is None:
        return expanded
    for bond_id in bond_ids:
        bond = canvas.model.bond_for_id(bond_id)
        if bond is not None:
            expanded.add(bond.a)
            expanded.add(bond.b)
    return expanded


@dataclass(slots=True)
class _DragTransactionToken:
    """One active drag interaction and its lazily opened savepoint."""

    history_service: Any
    savepoint: Any | None = None
    pushed: bool = False
    before_positions: dict[int, tuple[float, float]] | None = None
    before_coords_3d: dict[int, tuple[float, float, float]] | None = None
    before_item_states: tuple[tuple[Any, dict], ...] | None = None


class SelectionDragMixin:
    # Provided by the host Tool subclass (SelectTool, MoveTool).
    context: ToolContext
    canvas: Any
    _drag_transaction: _DragTransactionToken | None

    def _reset_selection_drag_state(self) -> None:
        self._clear_connect_mark()
        self._connect_offset: QPointF = QPointF(0.0, 0.0)
        self._drag_selection = False
        self._selection_atom_ids: set[int] = set()
        self._selection_items: list = []
        self._drag_bond_ids: set[int] = set()
        self._drag_boundary_bond_ids: set[int] = set()
        self._drag_affected_ring_items: tuple[object, ...] | None = None
        self._suspended_outline = False
        self._selection_outline_was_suspended = False
        self._drag_origin: QPointF | None = None
        self._start_pos: QPointF | None = None
        self._moved: bool = False
        self._total_delta: QPointF = QPointF(0.0, 0.0)

    def _clear_connect_mark(self) -> None:
        clear_temporary_tool_overlay(
            self.canvas, preview_item=getattr(self, "_connect_mark", None)
        )
        self._connect_mark = None

    def _connectable_items(self) -> list:
        """The items whose ends this drag may connect to another's."""
        return list(self._selection_items) if self._drag_selection else []

    def _move_drag_to(self, scene_pos: QPointF) -> None:
        """Apply a drag frame, holding a moved end on the end it can meet.

        Last frame's correction is taken back before the pointer's own
        movement is applied, so the items sit under the cursor plus
        whatever the current connection needs; carrying on past the
        target leaves nothing behind.
        """
        if self._start_pos is None:
            return
        delta = scene_pos - self._start_pos
        if not self._drag_delta_is_effective(delta):
            # Qt delivers a move at the exact press coordinate. A gesture
            # that has not moved must not connect, or clicking an item that
            # happens to sit near another's end would move it.
            return
        returning = scene_pos == self._drag_origin
        self._apply_drag_delta(
            -self._total_delta if returning else delta - self._connect_offset
        )
        self._start_pos = scene_pos
        self._connect_offset = QPointF(0.0, 0.0)
        self._clear_connect_mark()
        if returning:
            # At the press point the original geometry wins over any nearby
            # endpoint. A zero total makes release restore the exact savepoint,
            # including any roundoff too small to move the preview.
            self._total_delta = QPointF()
            return
        connection = connection_for(self.canvas, self._connectable_items())
        if connection is None:
            return
        shift, meeting_point = connection
        self._apply_drag_delta(shift)
        self._connect_offset = shift
        self._connect_mark = show_connect_mark_for(self.canvas, meeting_point)

    def _begin_drag_transaction(self) -> _DragTransactionToken:
        if self._drag_transaction is not None:
            raise RuntimeError("A selection drag transaction is already active")
        token = _DragTransactionToken(history_service=self.context.history_service)
        self._drag_transaction = token
        return token

    def _require_drag_token(self) -> _DragTransactionToken:
        token = self._drag_transaction
        if token is None:
            raise RuntimeError("No selection drag transaction is active")
        return token

    def _ensure_drag_owner(
        self,
        token: _DragTransactionToken,
        *,
        phase: str = "",
    ) -> None:
        if self._drag_transaction is not token:
            raise RuntimeError(
                f"Selection drag owner changed while {phase or 'interacting'}"
            )

    def _prepare_drag_mutation(
        self,
        token: _DragTransactionToken,
        *,
        move_scope_factory: Callable[[], MoveGestureScope] | None = None,
    ) -> None:
        """Open the savepoint before the first mutation.

        Without a scope factory the savepoint captures the whole document.
        Selection moves pass their footprint factory so the capture cost
        scales with the selection, not the document (ADR 0003).
        """

        if token.savepoint is None:
            token.savepoint = DocumentSavepoint.capture(
                self.canvas,
                history_service=token.history_service,
                move_scope=(
                    move_scope_factory() if move_scope_factory is not None else None
                ),
            )

    def _release_drag_transaction(self, token: _DragTransactionToken) -> None:
        savepoint = token.savepoint
        token.savepoint = None
        if self._drag_transaction is token:
            self._drag_transaction = None
        if savepoint is not None:
            savepoint.release()

    def _cancel_drag_transaction(
        self,
        token: _DragTransactionToken,
        original_error: BaseException | None = None,
    ) -> None:
        savepoint = token.savepoint
        token.savepoint = None
        if self._drag_transaction is token:
            self._drag_transaction = None
        if savepoint is None:
            return
        try:
            result = savepoint.restore()
        except Exception as rollback_error:
            if original_error is None:
                raise
            add_recovery_error_note(
                original_error,
                rollback_error,
                phase="restoring the drag savepoint",
            )
            return
        rollback_errors = list(result.errors)
        if original_error is not None:
            for recovered_error in rollback_errors:
                add_recovery_error_note(
                    original_error,
                    recovered_error,
                    phase="restoring the drag savepoint",
                )
        elif rollback_errors and not result.authoritative:
            # A plain cancel only surfaces a rollback error when the restore
            # could not prove the pre-drag state; recovered secondary errors
            # must not corrupt a tool switch or deactivate.
            raise rollback_errors[0]

    def _commit_drag_transaction(self, commit) -> None:
        token = self._require_drag_token()
        try:
            commit(token)
        except Exception as original_error:
            # Fail closed. Before the push commits, restore the savepoint;
            # after a successful push the stack top describes the document,
            # so the document must stay as pushed.
            if token.pushed:
                try:
                    self._release_drag_transaction(token)
                except Exception as cleanup_error:
                    add_recovery_error_note(
                        original_error,
                        cleanup_error,
                        phase="releasing the drag savepoint",
                    )
            else:
                self._cancel_drag_transaction(token, original_error)
                if isinstance(original_error, UnsavableNativeEditError):
                    refuse_unsavable_native_edit(
                        self.canvas, "transform", original_error
                    )
                    return
            raise
        self._release_drag_transaction(token)

    def _commit_drag_and_reset(
        self, commit: Callable[[_DragTransactionToken], None], reset: Callable[[], None]
    ) -> None:
        try:
            self._commit_drag_transaction(commit)
        except Exception:
            if self._drag_transaction is None:
                reset()
            raise
        reset()

    def _push_drag_history(
        self,
        owner: _DragTransactionToken,
        command: HistoryCommand,
    ) -> None:
        self._ensure_drag_owner(owner, phase="pushing its history command")
        # The drag already owns the pre-gesture savepoint. Validate the
        # final frame once, while a refusal can still restore that state.
        push_savable_native_geometry(self.canvas, owner.history_service, command)
        owner.pushed = True

    def _cancel_drag(
        self,
        reset: Callable[[], None],
        original_error: BaseException | None = None,
        *,
        token: _DragTransactionToken | None = None,
    ) -> None:
        # A restore can start another gesture. Never clear its state.
        if token is None:
            token = self._drag_transaction
        try:
            if token is not None:
                self._cancel_drag_transaction(token, original_error)
        finally:
            if self._drag_transaction is None:
                reset()

    def _cancel_selection_drag(
        self,
        original_error: BaseException | None = None,
        *,
        token: _DragTransactionToken | None = None,
    ) -> None:
        self._cancel_drag(self._reset_selection_drag_state, original_error, token=token)

    def _begin_selection_drag(
        self, atom_ids: set[int], selection_items: list, start_pos
    ) -> bool:
        if not atom_ids and not selection_items:
            return False
        if self._drag_transaction is not None or self._drag_selection:
            self._cancel_selection_drag()

        selection_atom_ids = set(atom_ids)
        independent_items = independent_selection_items(
            selection_items,
            selection_atom_ids,
        )
        if selection_atom_ids:
            drag_bond_ids, drag_boundary_bond_ids = self.context.bond_sets_for_atoms(
                selection_atom_ids
            )
        else:
            drag_bond_ids = set()
            drag_boundary_bond_ids = set()
        outline_was_suspended = bool(
            self.canvas.runtime_state.selection_state.suspend_outline
        )

        self._begin_drag_transaction()
        self._drag_selection = True
        self._selection_atom_ids = selection_atom_ids
        self._selection_items = independent_items
        self._drag_bond_ids = drag_bond_ids
        self._drag_boundary_bond_ids = drag_boundary_bond_ids
        # Discover affected rings once per gesture so frame cost scales with
        # the selection, not the document.
        self._drag_affected_ring_items = (
            tuple(self.canvas.runtime_state.ring_items_for_atoms(selection_atom_ids))
            if selection_atom_ids
            else None
        )
        self._selection_outline_was_suspended = outline_was_suspended
        self._drag_origin = start_pos
        self._start_pos = start_pos
        self._last_drag_time = 0.0
        self._total_delta = QPointF(0.0, 0.0)
        return True

    def _selection_move_scope(self) -> MoveGestureScope:
        """Enumerate the selection move's mutation footprint at capture time.

        The footprint mirrors the single move path
        (``CanvasMoveController.move_atoms``/``move_item`` with
        ``update_selection=False`` plus outline shifting): atom labels/dots,
        atom-attached marks, incident bond items, affected ring polygons, the
        independently moved selection items with their children, active
        handles, and the current selection outlines. A failed commit can also
        rebuild outlines; membership restore for items created after capture
        is whole-document by construction.
        """

        canvas = self.canvas
        items: list = []
        seen: set[int] = set()

        def add(item: object) -> None:
            if item is None or id(item) in seen:
                return
            seen.add(id(item))
            items.append(item)
            child_items = getattr(item, "childItems", None)
            if callable(child_items):
                for child in child_items():
                    add(child)

        drag_bond_ids = self._drag_bond_ids | self._drag_boundary_bond_ids
        # Boundary-bond refresh can relayout its stationary endpoint. Include
        # those neighbouring atoms, plus every bond whose endpoint changes
        # when that label moves, in the exact savepoint. The endpoints of that
        # second bond ring are included because its renderer callback evaluates
        # both labels before writing geometry.
        relayout_atom_ids = atom_ids_with_bonds(
            canvas,
            self._selection_atom_ids,
            drag_bond_ids,
        )
        relayout_internal_bond_ids, relayout_boundary_bond_ids = (
            self.context.bond_sets_for_atoms(relayout_atom_ids)
        )
        bond_ids = relayout_internal_bond_ids | relayout_boundary_bond_ids
        affected_atom_ids = atom_ids_with_bonds(
            canvas,
            relayout_atom_ids,
            bond_ids,
        )
        atom_labels = canvas.runtime_state.atom_graphics_state.atom_items
        atom_dots = canvas.runtime_state.atom_graphics_state.atom_dots
        for atom_id in affected_atom_ids:
            add(atom_labels.get(atom_id))
            add(atom_dots.get(atom_id))
        marks = mark_registry_for(canvas)
        for atom_id in self._selection_atom_ids:
            for mark in marks.get_for_atom(atom_id) or ():
                add(mark)
        for bond_id in bond_ids:
            for bond_item in canvas.runtime_state.bond_graphics_state.bond_items.get(
                bond_id, []
            ):
                add(bond_item)
        for ring_item in self._drag_affected_ring_items or ():
            add(ring_item)
        for outline in canvas.runtime_state.selection_state.outlines:
            add(outline)
        for handle in canvas.runtime_state.handle_state.active_handles:
            add(handle)
        for selection_item in self._selection_items:
            add(selection_item)
        return MoveGestureScope(
            atom_ids=frozenset(affected_atom_ids),
            bond_ids=frozenset(bond_ids),
            scene_items=tuple(items),
        )

    @staticmethod
    def _drag_delta_is_effective(delta: QPointF) -> bool:
        return (
            abs(delta.x()) > _DRAG_DELTA_EPSILON or abs(delta.y()) > _DRAG_DELTA_EPSILON
        )

    def _drag_has_net_movement(self) -> bool:
        # The epsilon is only an input-frame filter, before any geometry is
        # changed. Once a frame was applied, every exact accumulated residual
        # must be represented by history; otherwise a sub-epsilon remainder
        # would survive without an undo command while redo stayed intact.
        return self._total_delta.x() != 0.0 or self._total_delta.y() != 0.0

    def _capture_move_geometry(self, token, atom_ids, items, ring_items) -> None:
        """Record the command payload once, before the first effective frame.

        This captures only moved geometry. The existing document savepoint
        remains the sole owner of cancellation and failed-commit recovery.
        """
        if token.before_positions is not None:
            return
        atoms = self.canvas.model.atoms
        coords = self.canvas.runtime_state.atom_coords_3d_state.atom_coords_3d
        token.before_positions = {
            atom_id: (atoms[atom_id].x, atoms[atom_id].y) for atom_id in atom_ids
        }
        token.before_coords_3d = {
            atom_id: coords[atom_id] for atom_id in atom_ids if atom_id in coords
        }
        marks = mark_registry_for(self.canvas)
        dependent_items = [
            mark for atom_id in atom_ids for mark in marks.get_for_atom(atom_id) or ()
        ]
        token.before_item_states = tuple(
            (
                item,
                scene_item_history_state(item, scene_item_state_for(self.canvas, item)),
            )
            for item in dict.fromkeys([*dependent_items, *ring_items, *items])
        )

    def _apply_drag_delta(self, delta: QPointF) -> None:
        if not self._drag_selection:
            return
        # Qt can deliver a move event at the exact press coordinate. Treat it
        # as a true no-op: invoking move/outline callbacks would mark the drag
        # as moved, suppress a handle-toggle click, and later clear redo with a
        # zero-distance history command.
        if not self._drag_delta_is_effective(delta):
            return
        token = self._require_drag_token()
        try:
            self._prepare_drag_mutation(
                token,
                move_scope_factory=self._selection_move_scope,
            )
            self._capture_move_geometry(
                token,
                self._selection_atom_ids,
                self._selection_items,
                self._drag_affected_ring_items or (),
            )
            if not self._suspended_outline:
                self.context.suspend_selection_outline(True)
            self._suspended_outline = True
            if self._selection_atom_ids:
                self.context.move_controller.move_atoms(
                    self._selection_atom_ids,
                    delta.x(),
                    delta.y(),
                    bond_ids=self._drag_bond_ids,
                    redraw_bond_ids=self._drag_boundary_bond_ids,
                    update_selection=False,
                    affected_ring_items=self._drag_affected_ring_items,
                )
            for item in self._selection_items:
                self.context.move_controller.move_item(
                    item,
                    delta.x(),
                    delta.y(),
                    update_selection=False,
                )
            self.context.selection_controller.shift_selection_outlines(
                delta.x(), delta.y()
            )
            self._total_delta += delta
            self._moved = True
        except Exception as original_error:
            self._cancel_selection_drag(original_error, token=token)
            raise

    def _build_move_command(self) -> HistoryCommand | None:
        if not self._drag_has_net_movement():
            return None
        token = self._require_drag_token()
        if token.before_positions is None or token.before_item_states is None:
            raise RuntimeError("The drag has no recorded starting geometry.")
        atoms = self.canvas.model.atoms
        coords = self.canvas.runtime_state.atom_coords_3d_state.atom_coords_3d
        atom_commands = []
        if token.before_positions:
            atom_commands.append(
                SetAtomPositionsCommand(
                    before_positions=token.before_positions,
                    after_positions={
                        atom_id: (atoms[atom_id].x, atoms[atom_id].y)
                        for atom_id in token.before_positions
                    },
                    before_coords_3d=token.before_coords_3d,
                    after_coords_3d={
                        atom_id: coords[atom_id]
                        for atom_id in token.before_positions
                        if atom_id in coords
                    },
                    update_selection=False,
                )
            )
        # Restore atoms before their attached marks/ring fills in both
        # directions, avoiding cumulative floating-point translation drift.
        return SetSceneGeometryCommand(
            atom_commands=atom_commands,
            item_commands=[
                UpdateSceneItemCommand(
                    require_scene_record_id(item),
                    before,
                    scene_item_history_state(
                        item, scene_item_state_for(self.canvas, item)
                    ),
                )
                for item, before in token.before_item_states
            ],
        )

    def _commit_selection_drag(self) -> None:
        self._require_drag_token()
        if self._moved and not self._drag_has_net_movement():
            # Returning to the press point is a no-op, not an unrecorded float
            # residual. Reuse the gesture's existing scoped rollback owner.
            self._cancel_selection_drag()
            return
        boundary_bond_ids = tuple(self._drag_boundary_bond_ids or ())

        def commit(owner: _DragTransactionToken) -> None:
            if self._suspended_outline:
                self.context.suspend_selection_outline(
                    self._selection_outline_was_suspended
                )
                self._suspended_outline = False
            if self._moved and self._drag_has_net_movement():
                self.canvas.services.selection.update_selection_outline()
                refresh_visible_handles_for(self.canvas)
                command = self._build_move_command()
                if command is not None:
                    self._push_drag_history(owner, command)

        try:
            self._commit_drag_transaction(commit)
        except Exception:
            if self._drag_transaction is None:
                self._reset_selection_drag_state()
            raise
        # The gesture is over and the transaction no longer tracks the bond
        # items: a boundary bond whose length change altered its derived
        # hash-mark count may now rebuild instead of keeping the frozen
        # mid-drag count.
        for bond_id in boundary_bond_ids:
            update_bond_geometry_for(self.canvas, bond_id, allow_topology_rebuild=True)
        self._reset_selection_drag_state()


__all__ = ["SelectionDragMixin", "atom_ids_with_bonds", "independent_selection_items"]
