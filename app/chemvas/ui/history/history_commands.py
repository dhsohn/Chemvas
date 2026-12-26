from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Protocol, override

from PyQt6.QtWidgets import QGraphicsItem

from chemvas.core.history import (
    HistoryCommand,
    capture_history_transaction_for_command,
    history_command_transaction,
    history_transaction_scope,
    release_history_transaction_for_command,
    restore_history_transaction_for_command,
)
from chemvas.domain.transactions import run_rollback_step
from chemvas.ui.annotations.state import scene_item_history_state

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractContextManager
    from typing import Self

    from chemvas.core.model_commands import (
        SetAtomPositionsCommand,
        UpdateBondLengthCommand,
    )
    from chemvas.ui.canvas.canvas_group_state import CanvasGroupState
    from chemvas.ui.canvas.canvas_style_controller import TextStyleChange
    from chemvas.ui.history.history_operations import CanvasHistoryOperations
    from chemvas.ui.scene.note_item_access import NoteTextState
    from chemvas.ui.transactions.scene_runtime import SceneRuntimeSnapshot

from chemvas.core.history import HistoryPositionOperations
from chemvas.domain.document.groups import SceneGroup
from chemvas.ui.canvas.canvas_scene_items_state import require_scene_record_id
from chemvas.ui.transactions.scene_rect import (
    capture_scene_rect_snapshot,
    release_scene_rect_snapshot,
)
from chemvas.ui.transactions.scene_runtime_restore import restore_absolute_snapshots


class HistorySceneItemOperations(Protocol):
    def apply_scene_item_state(self, item_id: int, state: dict) -> None: ...
    def clear_handles_for_target(self, item_id: int) -> None: ...
    def refresh_selection_outline(self) -> None: ...
    def capture_scene_runtime(self) -> SceneRuntimeSnapshot: ...


class HistorySelectionGeometryOperations(
    HistorySceneItemOperations, HistoryPositionOperations, Protocol
):
    def blocked_scene_signals(self) -> AbstractContextManager[None]: ...
    def pop_atom_coords_3d(self, atom_id: int) -> object: ...


class HistorySceneCollectionOperations(Protocol):
    def create_scene_items(self, states: list[dict]) -> list[int]: ...
    def restore_scene_items(
        self,
        item_ids: list[int],
        states: list[dict],
        *,
        after_mutation: Callable[[], None] | None = None,
    ) -> None: ...
    def remove_scene_items(
        self, item_ids: list[int], states: list[dict], *, capture_selection: bool
    ) -> None: ...


class HistoryGroupOperations(Protocol):
    def group_state(self) -> CanvasGroupState: ...
    def remove_group(self, group_id: int) -> SceneGroup | None: ...
    def register_group(self, atom_ids: set[int], items: list) -> int: ...
    def restore_group(self, group_id: int, group: SceneGroup) -> None: ...
    def route_scene_selection_group_changed(self) -> None: ...
    def refresh_selection_outline(self) -> None: ...
    def capture_scene_runtime(self) -> SceneRuntimeSnapshot: ...


class HistoryMarkOperations(HistorySceneItemOperations, Protocol):
    def restore_mark_ownership(
        self,
        marks: dict[int, tuple[int, ...]],
        annotations: dict[int, dict[str, int]],
    ) -> None: ...


class HistoryAtomAnnotationOperations(Protocol):
    def restore_atom_annotation(
        self, atom_id: int, annotation: dict[str, int] | None
    ) -> None: ...


class HistoryAtomLabelOperations(Protocol):
    def restore_atom_label(
        self, atom_id: int, element: str, explicit_label: bool
    ) -> None: ...


@dataclass(slots=True)
class _GroupStateSnapshot:
    state: CanvasGroupState
    groups_object: dict[int, SceneGroup]
    groups: dict[int, SceneGroup]
    next_group_id: int
    expanding: bool


def _group_state_snapshot(operations: HistoryGroupOperations) -> _GroupStateSnapshot:
    state = operations.group_state()
    return _GroupStateSnapshot(
        state=state,
        groups_object=state.groups,
        groups=dict(state.groups),
        next_group_id=state.next_group_id,
        expanding=state.expanding,
    )


def _restore_group_state(snapshot: _GroupStateSnapshot) -> None:
    snapshot.groups_object.clear()
    snapshot.groups_object.update(snapshot.groups)
    snapshot.state.groups = snapshot.groups_object
    snapshot.state.next_group_id = snapshot.next_group_id
    snapshot.state.expanding = snapshot.expanding


@dataclass
class SetNoteTextCommand(HistoryCommand):
    history_transaction_snapshot_covers_state = True
    history_transaction_owns_exact_state = True

    before_state: NoteTextState
    after_state: NoteTextState
    item_id: int

    def _apply(
        self,
        operations: CanvasHistoryOperations,
        state: NoteTextState,
        rollback_state: NoteTextState,
    ) -> None:
        with history_command_transaction(
            operations,
            inverse=lambda: operations.restore_note_text(self.item_id, rollback_state),
            inverse_phase="restoring annotation settings",
        ):
            operations.restore_note_text(self.item_id, state)

    @override
    def undo(self, operations: CanvasHistoryOperations) -> None:
        self._apply(operations, self.before_state, self.after_state)

    @override
    def redo(self, operations: CanvasHistoryOperations) -> None:
        self._apply(operations, self.after_state, self.before_state)


@dataclass
class SetTextStyleCommand(HistoryCommand):
    history_transaction_snapshot_covers_state = True
    history_transaction_owns_exact_state = True

    before_state: TextStyleChange
    after_state: TextStyleChange

    def _apply(
        self,
        operations: CanvasHistoryOperations,
        state: TextStyleChange,
        rollback_state: TextStyleChange,
    ) -> None:
        with history_command_transaction(
            operations,
            inverse=lambda: operations.restore_text_style(rollback_state),
            inverse_phase="restoring annotation settings",
        ):
            operations.restore_text_style(state)

    @override
    def undo(self, operations: CanvasHistoryOperations) -> None:
        self._apply(operations, self.before_state, self.after_state)

    @override
    def redo(self, operations: CanvasHistoryOperations) -> None:
        self._apply(operations, self.after_state, self.before_state)


@dataclass
class SetAnnotationSettingsCommand(HistoryCommand):
    history_transaction_snapshot_covers_state = True
    history_transaction_owns_exact_state = True

    before_state: dict[str, float | bool]
    after_state: dict[str, float | bool]

    def _apply(
        self,
        operations: CanvasHistoryOperations,
        state: dict[str, float | bool],
        rollback_state: dict[str, float | bool],
    ) -> None:
        with history_command_transaction(
            operations,
            inverse=lambda: operations.restore_annotation_settings(rollback_state),
            inverse_phase="restoring annotation settings",
        ):
            operations.restore_annotation_settings(state)

    @override
    def undo(self, operations: CanvasHistoryOperations) -> None:
        self._apply(operations, self.before_state, self.after_state)

    @override
    def redo(self, operations: CanvasHistoryOperations) -> None:
        self._apply(operations, self.after_state, self.before_state)


@dataclass
class SetSheetSetupCommand(HistoryCommand):
    history_transaction_snapshot_covers_state = True
    history_transaction_owns_exact_state = True

    before: tuple[str, str, tuple[float, float] | None]
    after: tuple[str, str, tuple[float, float] | None]

    def _apply(self, operations, state) -> None:
        with history_command_transaction(operations):
            operations.apply_sheet_setup(*state)

    @override
    def undo(self, operations) -> None:
        self._apply(operations, self.before)

    @override
    def redo(self, operations) -> None:
        self._apply(operations, self.after)


@dataclass
class RebindMarkCommand(HistoryCommand):
    """One explicit transfer; geometry and both electronic owners replay together."""

    history_transaction_snapshot_covers_state = True
    history_transaction_owns_exact_state = True

    item_id: int
    before_state: dict
    after_state: dict
    before_marks: dict[int, tuple[int, ...]]
    after_marks: dict[int, tuple[int, ...]]
    before_annotations: dict[int, dict[str, int]]
    after_annotations: dict[int, dict[str, int]]

    def _apply(self, operations: HistoryMarkOperations, *, undo: bool) -> None:
        with history_command_transaction(operations):
            state = self.before_state if undo else self.after_state
            marks = self.before_marks if undo else self.after_marks
            annotations = self.before_annotations if undo else self.after_annotations
            operations.apply_scene_item_state(self.item_id, state)
            operations.restore_mark_ownership(marks, annotations)
            operations.refresh_selection_outline()

    @override
    def undo(self, operations: HistoryMarkOperations) -> None:
        self._apply(operations, undo=True)

    @override
    def redo(self, operations: HistoryMarkOperations) -> None:
        self._apply(operations, undo=False)


@dataclass
class SetAtomAnnotationCommand(HistoryCommand):
    """Exact annotation of one atom across a user mark edit.

    Mark add/remove replay rebuilds the annotation from the marks alone, which
    loses a loaded value that no mark represents. A charge edit lists this
    command first so Undo applies the exact prior value after that rebuild.
    """

    history_transaction_snapshot_covers_state = True
    history_transaction_owns_exact_state = True

    atom_id: int
    before: dict[str, int] | None
    after: dict[str, int] | None

    def _apply(
        self,
        operations: HistoryAtomAnnotationOperations,
        state: dict[str, int] | None,
        rollback_state: dict[str, int] | None,
    ) -> None:
        with history_command_transaction(
            operations,
            inverse=lambda: operations.restore_atom_annotation(
                self.atom_id, rollback_state
            ),
            inverse_phase="restoring the prior atom annotation",
        ):
            operations.restore_atom_annotation(self.atom_id, state)

    @override
    def undo(self, operations: HistoryAtomAnnotationOperations) -> None:
        self._apply(operations, self.before, self.after)

    @override
    def redo(self, operations: HistoryAtomAnnotationOperations) -> None:
        self._apply(operations, self.after, self.before)


@dataclass
class UpdateSceneItemCommand(HistoryCommand):
    history_transaction_snapshot_covers_state = True

    item_id: int
    before_state: dict
    after_state: dict

    def _apply(
        self, operations: HistorySceneItemOperations, state: dict, rollback_state: dict
    ) -> None:
        runtime_snapshot = operations.capture_scene_runtime()
        scene_rect_snapshot = capture_scene_rect_snapshot(runtime_snapshot.scene)
        try:
            operations.apply_scene_item_state(self.item_id, state)
            operations.clear_handles_for_target(self.item_id)
            operations.refresh_selection_outline()
            release_scene_rect_snapshot(scene_rect_snapshot)
        except Exception as original_error:
            run_rollback_step(
                original_error,
                "restoring a scene item's prior state",
                lambda: operations.apply_scene_item_state(self.item_id, rollback_state),
            )
            run_rollback_step(
                original_error,
                "refreshing the selection outline after a scene-item update",
                lambda: operations.refresh_selection_outline(),
            )
            # Outline refresh clears the old scene items before rebuilding. If
            # that rebuild raises, applying the item state back is insufficient:
            # restore the exact pre-command outline membership/list identity and
            # other selection runtime state as well.
            restore_absolute_snapshots(
                runtime_snapshot, scene_rect_snapshot, original_error
            )
            raise

    @override
    def undo(self, operations: HistorySceneItemOperations) -> None:
        self._apply(operations, self.before_state, self.after_state)

    @override
    def redo(self, operations: HistorySceneItemOperations) -> None:
        self._apply(operations, self.after_state, self.before_state)


@dataclass
class SetSceneGeometryCommand(HistoryCommand):
    """Exact geometry payload; dependent items follow atoms in both directions.

    This is a selected-geometry command, not a savepoint. Failure recovery and
    stack policy still belong to the shared document/history transaction owner.
    """

    history_transaction_snapshot_covers_state = True
    history_transaction_owns_exact_state = True

    atom_commands: list[SetAtomPositionsCommand]
    item_commands: list[UpdateSceneItemCommand]

    def _apply_geometry(
        self, operations: HistorySelectionGeometryOperations, *, undo: bool
    ) -> None:
        with history_transaction_scope(operations), operations.blocked_scene_signals():
            atom_commands = reversed(self.atom_commands) if undo else self.atom_commands
            for command in atom_commands:
                positions = (
                    command.before_positions if undo else command.after_positions
                )
                coords = command.before_coords_3d if undo else command.after_coords_3d
                # Our command records the full inventory for its positioned atoms,
                # unlike the general setter's optional partial coordinate update.
                if coords is not None:
                    for atom_id in positions.keys() - coords.keys():
                        operations.pop_atom_coords_3d(atom_id)
                if undo:
                    command.undo(operations)
                else:
                    command.redo(operations)
            item_commands = reversed(self.item_commands) if undo else self.item_commands
            for item_command in item_commands:
                state = item_command.before_state if undo else item_command.after_state
                operations.apply_scene_item_state(item_command.item_id, state)
                operations.clear_handles_for_target(item_command.item_id)
        operations.refresh_selection_outline()

    def _apply(
        self, operations: HistorySelectionGeometryOperations, *, undo: bool
    ) -> None:
        with history_command_transaction(
            operations,
            inverse=lambda: self._apply_geometry(operations, undo=not undo),
            inverse_phase="restoring the previous selection geometry",
        ):
            self._apply_geometry(operations, undo=undo)

    @override
    def undo(self, operations: HistorySelectionGeometryOperations) -> None:
        self._apply(operations, undo=True)

    @override
    def redo(self, operations: HistorySelectionGeometryOperations) -> None:
        self._apply(operations, undo=False)


@dataclass
class SetBondLengthGeometryCommand(SetSceneGeometryCommand):
    """Restore style before atom and exact dependent-mark geometry both ways."""

    length_command: UpdateBondLengthCommand

    @override
    def _apply_geometry(self, operations, *, undo: bool) -> None:
        if undo:
            self.length_command.undo(operations)
        else:
            self.length_command.redo(operations)
        super()._apply_geometry(operations, undo=undo)


@dataclass
class _SceneItemsCommand(HistoryCommand):
    history_transaction_snapshot_covers_state = True
    history_transaction_owns_exact_state = True

    item_states: list[dict]
    item_ids: list[int] = field(default_factory=list)

    @classmethod
    def from_items(cls, item_states: list[dict], items: list) -> Self:
        return cls(
            [
                dict(
                    scene_item_history_state(item, state),
                    _z_value=item.zValue(),
                    _selected=item.isSelected(),
                )
                if isinstance(item, QGraphicsItem)
                else dict(state)
                for state, item in zip(item_states, items, strict=True)
            ],
            [require_scene_record_id(item) for item in items],
        )

    def _apply(
        self,
        operations,
        *,
        restore: bool,
        after_mutation=None,
        capture_selection: bool = False,
    ) -> None:
        transaction = capture_history_transaction_for_command(operations)
        previous_ids = list(self.item_ids)
        try:
            if restore:
                if not self.item_ids:
                    self.item_ids[:] = operations.create_scene_items(self.item_states)
                else:
                    operations.restore_scene_items(
                        self.item_ids, self.item_states, after_mutation=after_mutation
                    )
            else:
                operations.remove_scene_items(
                    self.item_ids, self.item_states, capture_selection=capture_selection
                )
            release_history_transaction_for_command(transaction)
        except Exception as original_error:
            self.item_ids[:] = previous_ids
            restore_history_transaction_for_command(transaction, original_error)
            raise


class AddSceneItemsCommand(_SceneItemsCommand):
    @override
    def redo(self, operations: HistorySceneCollectionOperations) -> None:
        self._apply(operations, restore=True)

    @override
    def undo(self, operations: HistorySceneCollectionOperations) -> None:
        # Paste selects the new items after recording them. Capture that selection
        # here. A Delete command already knows the original selection at capture.
        self._apply(operations, restore=False, capture_selection=True)


@dataclass
class DeletedSceneItemOrder:
    """Document order and same-z content references, with no scene ownership."""

    collections: dict[str, list[tuple[int, int]]]
    siblings: list[list[tuple[str, int, int]]]
    mark_bindings: dict[int, list[tuple[int, int]]] = field(default_factory=dict)
    selected_note_ids: list[int] = field(default_factory=list)

    def restore(self, operations) -> None:
        operations.restore_scene_item_order(self)


class ClearSelectionOnDeleteUndoCommand(HistoryCommand):
    """Discard selections made after Delete before restoring the deleted items."""

    history_transaction_snapshot_covers_state = True

    @override
    def undo(self, operations: CanvasHistoryOperations) -> None:
        operations.clear_selection_for_delete_undo()

    @override
    def redo(self, operations: CanvasHistoryOperations) -> None:
        pass


@dataclass
class RestoreDeletedStructureSelectionCommand(HistoryCommand):
    """Restore the user's selection before deletion expanded to orphaned atoms."""

    history_transaction_snapshot_covers_state = True
    atom_ids: set[int]
    bond_ids: set[int]

    @override
    def undo(self, operations: CanvasHistoryOperations) -> None:
        operations.restore_structure_selection(self.atom_ids, self.bond_ids)

    @override
    def redo(self, operations: CanvasHistoryOperations) -> None:
        # The following deletion removes the selected graphics.
        pass


@dataclass
class RestorePastedSelectionCommand(HistoryCommand):
    """Keep the selected part of a paste across undo without retaining views."""

    history_transaction_snapshot_covers_state = True
    atom_ids: set[int]
    bond_ids: set[int]
    item_ids: list[int]
    _selection: tuple[set[int], set[int], list[int]] | None = field(
        default=None, init=False
    )

    @override
    def undo(self, operations: CanvasHistoryOperations) -> None:
        self._selection = operations.capture_pasted_selection(
            self.atom_ids, self.bond_ids, self.item_ids
        )

    @override
    def redo(self, operations: CanvasHistoryOperations) -> None:
        if self._selection is not None:
            operations.restore_pasted_selection(*self._selection)


@dataclass
class RestoreAddedBondStackingCommand(HistoryCommand):
    """Replay the forward draw order after all new projections exist."""

    history_transaction_snapshot_covers_state = True
    siblings: list[list[tuple[str, int, int]]]

    @override
    def undo(self, operations: CanvasHistoryOperations) -> None:
        # The preceding addition commands remove their own projections.
        pass

    @override
    def redo(self, operations: CanvasHistoryOperations) -> None:
        operations.restore_stacking(self.siblings)


@dataclass
class DeleteSceneItemsCommand(_SceneItemsCommand):
    _order: DeletedSceneItemOrder | None = field(default=None, repr=False)

    @classmethod
    def capture(cls, operations, item_states: list[dict], items: list):
        command = cls.from_items(item_states, items)
        command._order = operations.capture_scene_item_order(command.item_ids)
        return command

    @override
    def redo(self, operations: HistorySceneCollectionOperations) -> None:
        self._apply(operations, restore=False)

    @override
    def undo(self, operations: HistorySceneCollectionOperations) -> None:
        self._apply(
            operations,
            restore=True,
            after_mutation=partial(self._order.restore, operations)
            if self._order
            else None,
        )


def _run_group_state_transaction(
    operations: HistoryGroupOperations,
    apply_change,
    *,
    outline_rollback_note: str,
    on_rollback=None,
) -> None:
    """The capture / apply / roll-back scaffold every group command shares.

    The rollback order is the contract, and it is the reason this exists once
    rather than four times: group state first, then the command's own
    compensation, then the selection outline, then the absolute scene/runtime
    snapshot, and the scene rect last. Failures inside those steps are
    recorded as notes on the original error in that same order.
    """

    snapshot = _group_state_snapshot(operations)
    runtime_snapshot = operations.capture_scene_runtime()
    scene_rect_snapshot = capture_scene_rect_snapshot(runtime_snapshot.scene)
    try:
        apply_change()
        # Pasted scene items regain selection before their group is restored.
        # Membership changes emit no Qt selectionChanged signal; reconcile now
        # so the next drag cannot move a ring while leaving its sidechain behind.
        operations.route_scene_selection_group_changed()
        # The dashed group box is part of the selection outline; without a
        # refresh, undo/redo would leave a stale box (and its hit-test area).
        operations.refresh_selection_outline()
        release_scene_rect_snapshot(scene_rect_snapshot)
    except Exception as original_error:
        run_rollback_step(
            original_error,
            "restoring group state",
            lambda: _restore_group_state(snapshot),
        )
        if on_rollback is not None:
            on_rollback()
        run_rollback_step(
            original_error,
            outline_rollback_note,
            lambda: operations.refresh_selection_outline(),
        )
        restore_absolute_snapshots(
            runtime_snapshot, scene_rect_snapshot, original_error
        )
        raise


@dataclass
class GroupSceneItemsCommand(HistoryCommand):
    atom_ids: set[int]
    item_ids: list[int]
    absorbed: list[tuple[int, SceneGroup]] = field(default_factory=list)
    group_id: int | None = None

    def __post_init__(self) -> None:
        # Pasted groups already have an ID. Their replay only changes canvas
        # state, so an authoritative rollback also makes the step retryable.
        self.history_transaction_snapshot_covers_state = self.group_id is not None

    @override
    def redo(self, operations: HistoryGroupOperations) -> None:
        previous_group_id = self.group_id

        def apply_change() -> None:
            for absorbed_id, _ in self.absorbed:
                operations.remove_group(absorbed_id)
            if self.group_id is None:
                self.group_id = operations.register_group(self.atom_ids, self.item_ids)
            else:
                operations.restore_group(
                    self.group_id,
                    SceneGroup(set(self.atom_ids), list(self.item_ids)),
                )

        def restore_group_id() -> None:
            # Only this command mints an id, so only this command has one to
            # give back when the mint half-succeeded.
            self.group_id = previous_group_id

        _run_group_state_transaction(
            operations,
            apply_change,
            outline_rollback_note="refreshing the selection outline after grouping",
            on_rollback=restore_group_id,
        )

    @override
    def undo(self, operations: HistoryGroupOperations) -> None:
        def apply_change() -> None:
            if self.group_id is not None:
                operations.remove_group(self.group_id)
            for absorbed_id, group in self.absorbed:
                operations.restore_group(absorbed_id, group)

        _run_group_state_transaction(
            operations,
            apply_change,
            outline_rollback_note="refreshing the selection outline after ungrouping",
        )


@dataclass
class UngroupSceneItemsCommand(HistoryCommand):
    removed: list[tuple[int, SceneGroup]]

    @override
    def redo(self, operations: HistoryGroupOperations) -> None:
        def apply_change() -> None:
            for group_id, _ in self.removed:
                operations.remove_group(group_id)

        _run_group_state_transaction(
            operations,
            apply_change,
            outline_rollback_note="refreshing the selection outline after ungrouping",
        )

    @override
    def undo(self, operations: HistoryGroupOperations) -> None:
        def apply_change() -> None:
            for group_id, group in self.removed:
                operations.restore_group(group_id, group)

        _run_group_state_transaction(
            operations,
            apply_change,
            outline_rollback_note="refreshing the selection outline after grouping",
        )


@dataclass(kw_only=True)
class ChangeAtomLabelCommand(HistoryCommand):
    history_transaction_snapshot_covers_state = True
    history_transaction_owns_exact_state = True

    atom_id: int
    before_element: str
    after_element: str
    before_explicit_label: bool
    after_explicit_label: bool

    def _apply(
        self,
        operations: HistoryAtomLabelOperations,
        element: str,
        explicit_label: bool,
        rollback_element: str,
        rollback_explicit_label: bool,
    ) -> None:
        with history_command_transaction(
            operations,
            inverse=lambda: operations.restore_atom_label(
                self.atom_id, rollback_element, rollback_explicit_label
            ),
            inverse_phase="restoring the prior atom label",
        ):
            operations.restore_atom_label(self.atom_id, element, explicit_label)

    @override
    def undo(self, operations: HistoryAtomLabelOperations) -> None:
        self._apply(
            operations,
            self.before_element,
            self.before_explicit_label,
            self.after_element,
            self.after_explicit_label,
        )

    @override
    def redo(self, operations: HistoryAtomLabelOperations) -> None:
        self._apply(
            operations,
            self.after_element,
            self.after_explicit_label,
            self.before_element,
            self.before_explicit_label,
        )


__all__ = [
    "AddSceneItemsCommand",
    "ChangeAtomLabelCommand",
    "ClearSelectionOnDeleteUndoCommand",
    "DeleteSceneItemsCommand",
    "GroupSceneItemsCommand",
    "HistoryAtomAnnotationOperations",
    "HistoryAtomLabelOperations",
    "HistoryGroupOperations",
    "HistoryMarkOperations",
    "HistorySceneCollectionOperations",
    "HistorySceneItemOperations",
    "HistorySelectionGeometryOperations",
    "RestoreAddedBondStackingCommand",
    "RestoreDeletedStructureSelectionCommand",
    "RestorePastedSelectionCommand",
    "SetAnnotationSettingsCommand",
    "SetAtomAnnotationCommand",
    "SetNoteTextCommand",
    "SetSceneGeometryCommand",
    "SetSheetSetupCommand",
    "SetTextStyleCommand",
    "UngroupSceneItemsCommand",
    "UpdateSceneItemCommand",
]
