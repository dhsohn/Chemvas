from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import Enum, auto
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast, override

from chemvas.domain.transactions import (
    RestoreOutcome,
    add_recovery_error_note,
    run_rollback_step,
    validate_restore_outcome,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


class HistoryCommand:
    # This command opens/restores its own exact transaction when invoked
    # standalone. History services use this independent protocol to decide
    # whether a failed command can safely retain its stack entry. It is not the
    # same as snapshot coverage: a command can be fully covered by an outer
    # transaction without owning one itself.
    history_transaction_owns_exact_state = False

    # Opt-in coverage protocol for commands whose entire mutable state is part
    # of the UI history transaction snapshot. Unknown commands remain false so
    # an exact sibling cannot make an arbitrary partial failure retryable.
    history_transaction_snapshot_covers_state = False

    def undo(self, operations) -> None:
        raise NotImplementedError

    def redo(self, operations) -> None:
        raise NotImplementedError


class HistoryTransactionOperations[SnapshotT](Protocol):
    """Keep capture, restore and release bound to the same snapshot type.

    Resource-owning providers implement all three methods. Headless ports may
    omit this capability, or omit release for resource-free snapshots. The
    optional-port boundary checks capture and restore together; its bound
    transaction validates restore outcomes at runtime.
    """

    __slots__ = ()

    def capture_history_transaction_for_history(self) -> SnapshotT: ...

    def restore_history_transaction_for_history(
        self, snapshot: SnapshotT
    ) -> RestoreOutcome | None: ...

    def release_history_transaction_for_history(self, snapshot: SnapshotT) -> None: ...


class HistoryPositionOperations(Protocol):
    def restore_projection_state_for_history(
        self,
        projection_center_3d: tuple[float, float, float] | None,
        projection_anchor_2d: tuple[float, float] | None,
    ) -> None: ...

    def set_atom_positions_for_history(
        self,
        positions: dict[int, tuple[float, float]],
        *,
        update_selection: bool = ...,
        coords_3d: dict[int, tuple[float, float, float]] | None = ...,
    ) -> None: ...


class HistoryGeometryOperations(HistoryPositionOperations, Protocol):
    def move_atoms_for_history(
        self,
        atom_ids: set[int],
        dx: float,
        dy: float,
        *,
        bond_ids: set[int] | None = ...,
        redraw_bond_ids: set[int] | None = ...,
        update_selection: bool = ...,
    ) -> None: ...

    def set_ring_polygons_for_history(
        self,
        ring_ids: list[int],
        polygons: list[list[tuple[float, float]]],
    ) -> None: ...

    def set_ring_atom_ids_for_history(
        self, record_id: int, atom_ids: tuple[int, ...]
    ) -> None: ...

    def restore_bond_length_for_history(self, length_px: float) -> None: ...


class HistoryAtomOperations(HistoryPositionOperations, Protocol):
    def set_next_atom_id_for_history(self, atom_id: int) -> None: ...

    def remove_atom_for_history(
        self, atom_id: int, *, remove_marks: bool = ...
    ) -> None: ...

    def restore_atom_from_state_for_history(
        self, atom_id: int, state: dict
    ) -> None: ...

    def restore_mark_from_state_for_history(self, mark_state: dict) -> Any: ...


class HistoryBondOperations(Protocol):
    def restore_bond_from_state_for_history(
        self, bond_id: int, bond_state: dict
    ) -> None: ...

    def remove_bond_for_history(self, bond_id: int) -> None: ...

    def trim_bonds_for_history(self, length: int) -> None: ...

    def restore_added_bonds_for_history(self, bond_states: dict[int, dict]) -> None: ...

    def remove_added_bonds_for_history(self, start: int) -> None: ...


class HistoryColorOperations(Protocol):
    def apply_atom_color_for_history(self, atom_id: int, color: Any) -> None: ...


class _HistoryTransactionScope(Enum):
    UNSUPPORTED = auto()
    OUTER = auto()


@dataclass(frozen=True)
class _CapturedHistoryTransaction:
    restore: Callable[[], RestoreOutcome | None]
    release: Callable[[], None]


type _CommandTransaction = _CapturedHistoryTransaction | _HistoryTransactionScope

_NO_HISTORY_TRANSACTION = _HistoryTransactionScope.UNSUPPORTED
_DEFER_TO_OUTER_HISTORY_TRANSACTION = _HistoryTransactionScope.OUTER
_ACTIVE_HISTORY_TRANSACTION_OPERATIONS: ContextVar[frozenset[int]] = ContextVar(
    "active_history_transaction_operations",
    default=frozenset(),
)


@contextmanager
def history_transaction_scope(operations: object) -> Iterator[None]:
    """Make nested commands defer to one already-captured document savepoint."""

    active = _ACTIVE_HISTORY_TRANSACTION_OPERATIONS.get()
    reset_token = _ACTIVE_HISTORY_TRANSACTION_OPERATIONS.set(active | {id(operations)})
    try:
        yield
    finally:
        _ACTIVE_HISTORY_TRANSACTION_OPERATIONS.reset(reset_token)


def _capture_bound_history_transaction[SnapshotT](
    port: HistoryTransactionOperations[SnapshotT],
) -> _CapturedHistoryTransaction:
    # Resolve both callbacks before capture: even capture itself may replace
    # port attributes. The snapshot must always return to its original owner.
    capture = port.capture_history_transaction_for_history
    restore = port.restore_history_transaction_for_history
    release = cast(
        "Callable[[SnapshotT], None] | None",
        getattr(port, "release_history_transaction_for_history", None),
    )
    snapshot = capture()

    def release_snapshot() -> None:
        if callable(release):
            release(snapshot)

    return _CapturedHistoryTransaction(lambda: restore(snapshot), release_snapshot)


def capture_history_transaction_for_command(operations: object) -> _CommandTransaction:
    """Bind an optional exact snapshot to its capture-time recovery callbacks.

    Headless ports without capture and restore retain inverse compensation.
    Release is optional for snapshots without owned resources.
    """
    if id(operations) in _ACTIVE_HISTORY_TRANSACTION_OPERATIONS.get():
        return _DEFER_TO_OUTER_HISTORY_TRANSACTION
    if not callable(
        getattr(operations, "capture_history_transaction_for_history", None)
    ) or not callable(
        getattr(operations, "restore_history_transaction_for_history", None)
    ):
        return _NO_HISTORY_TRANSACTION
    return _capture_bound_history_transaction(
        cast("HistoryTransactionOperations[object]", operations)
    )


def restore_history_transaction_for_command(
    transaction: _CommandTransaction,
    original_error: BaseException,
) -> RestoreOutcome:
    if transaction is _NO_HISTORY_TRANSACTION:
        return RestoreOutcome(
            authoritative=False,
            fallback_to_inverse=True,
        )
    if transaction is _DEFER_TO_OUTER_HISTORY_TRANSACTION:
        # The owning CompositeCommand restores its single absolute transaction.
        return RestoreOutcome(authoritative=True)
    # Do not re-read the port after command execution: it may have rebound its
    # hooks, while this transaction still owns the original snapshot.
    assert isinstance(transaction, _CapturedHistoryTransaction)
    try:
        result = validate_restore_outcome(transaction.restore())
    except Exception as caught_restore_error:
        # An unstructured exception does not prove that the absolute restore
        # failed before touching state.  It may have restored only part of the
        # snapshot, in which case a relative inverse can corrupt that mixed
        # state further.  Ports that can prove no mutation occurred must opt
        # into the inverse fallback explicitly through a structured result.
        result = RestoreOutcome(
            authoritative=False,
            fallback_to_inverse=False,
            errors=(caught_restore_error,),
        )
    for rollback_error in result.errors:
        add_recovery_error_note(
            original_error,
            rollback_error,
            phase="restoring the exact history transaction",
        )

    return result


def release_history_transaction_for_command(transaction: _CommandTransaction) -> None:
    if isinstance(transaction, _CapturedHistoryTransaction):
        transaction.release()


@contextmanager
def _history_command_transaction(
    operations: object,
    *,
    compensate: Callable[[BaseException], None] | None = None,
) -> Iterator[None]:
    """Own capture, release, exact restore and optional inverse compensation.

    ``compensate`` receives the original error and runs only when restore
    explicitly allows an inverse. Callers keep per-step best-effort order:
    this owner does not wrap the callback in one ``run_rollback_step``, so a
    failed step can be noted and later steps still run. A release failure is
    that same original error. Nested commands still defer to the outer
    transaction through capture and restore.
    """

    transaction = capture_history_transaction_for_command(operations)
    try:
        yield
        release_history_transaction_for_command(transaction)
    except Exception as original_error:
        result = restore_history_transaction_for_command(transaction, original_error)
        if result.fallback_to_inverse and compensate is not None:
            compensate(original_error)
        raise


@contextmanager
def history_command_transaction(
    operations: object,
    *,
    inverse: Callable[[], object] | None = None,
    inverse_phase: str = "restoring the previous command state",
) -> Iterator[None]:
    """Use an exact savepoint, or the command's explicit headless inverse.

    An outer transaction still owns nested rollback. A failed exact restore
    never permits an inverse unless it explicitly reports that as safe.
    """

    def compensate(original_error: BaseException) -> None:
        if inverse is not None:
            run_rollback_step(original_error, inverse_phase, inverse)

    with _history_command_transaction(operations, compensate=compensate):
        yield


def _owns_history_transaction(transaction: _CommandTransaction) -> bool:
    return isinstance(transaction, _CapturedHistoryTransaction)


def _restore_atom_states(
    operations: HistoryAtomOperations,
    atom_states: dict[int, dict],
    atom_coords_3d: dict[int, tuple[float, float, float]] | None,
) -> None:
    for atom_id, state in atom_states.items():
        operations.restore_atom_from_state_for_history(atom_id, state)
    if atom_coords_3d:
        operations.set_atom_positions_for_history(
            {},
            update_selection=False,
            coords_3d=atom_coords_3d,
        )


# Only the atom-state and 3-D coordinate steps are shared between the add and
# delete atom commands. The projection restore that precedes them in the delete
# command and the mark restore that follows stay at their own call sites, so
# each compensation order still reads top to bottom where it is written.
def _restore_atom_states_best_effort(
    operations: HistoryAtomOperations,
    original_error: BaseException,
    atom_states: dict[int, dict],
    atom_coords_3d: dict[int, tuple[float, float, float]] | None,
) -> None:
    port = operations

    # The port attribute is looked up inside this body, not in the ``partial``
    # below, so a missing port method is caught by the rollback step and noted
    # instead of escaping and masking the original error — headless and
    # model-only canvases really do reach these paths. It is a named function
    # rather than a per-iteration lambda because the loop variables then bind
    # through ``partial`` instead of default arguments, which the rollback
    # runner's zero-argument callable type cannot describe.
    def restore_one_atom_state(atom_id: int, state: dict) -> None:
        port.restore_atom_from_state_for_history(atom_id, state)

    for atom_id, state in atom_states.items():
        run_rollback_step(
            original_error,
            "restoring an atom state",
            partial(restore_one_atom_state, atom_id, state),
        )
    if atom_coords_3d:
        run_rollback_step(
            original_error,
            "restoring the 3-D atom coordinates",
            lambda: port.set_atom_positions_for_history(
                {},
                update_selection=False,
                coords_3d=atom_coords_3d,
            ),
        )


@dataclass(frozen=True)
class _CompositeProgress:
    """What one composite invocation executed and has not yet compensated."""

    completed: tuple[_ExecutedChild, ...]
    failed: _ExecutedChild | None = None


@dataclass(frozen=True)
class _ExecutedChild:
    """One child call plus the composite progress that call actually recorded.

    Completed calls keep this record too. A later sibling can append to
    ``CompositeCommand.commands``; rollback must not treat that edit as work
    this call performed.
    """

    command: HistoryCommand
    progress: tuple[_CompositeProgress, ...] = ()


@dataclass(frozen=True)
class _ChildInvocation:
    """Bind progress to one child call, never to the reusable command instance.

    ``direction`` is the direction originally executed. ``progress`` belongs to
    this call alone and collects every ``CompositeCommand`` replay it made,
    including those reached through a subclass override's ``super()`` call.
    ``operations`` is the receiver. The same command and direction on another
    receiver is a different call.
    """

    command: HistoryCommand
    operations: object
    direction: Literal["undo", "redo"]
    progress: list[_CompositeProgress]


@dataclass(frozen=True)
class _ChildReversion(_ChildInvocation):
    original_error: BaseException


_RECORDING_CHILD: ContextVar[_ChildInvocation | None] = ContextVar(
    "recording_composite_child",
    default=None,
)
_REVERTING_CHILD: ContextVar[_ChildReversion | None] = ContextVar(
    "reverting_composite_child",
    default=None,
)


def _child_context_matches(
    invocation: _ChildInvocation | None,
    command: HistoryCommand,
    operations: object,
    direction: Literal["undo", "redo"],
    *,
    inverse: bool,
) -> bool:
    """Whether *invocation* is this command, receiver, and direction."""

    if invocation is None or invocation.command is not command:
        return False
    if invocation.operations is not operations:
        return False
    if inverse:
        return invocation.direction != direction
    return invocation.direction == direction


def _bind_child_call(
    command: HistoryCommand,
    operations: object,
    direction: Literal["undo", "redo"],
    progress: list[_CompositeProgress],
    *,
    original_error: BaseException | None = None,
) -> None:
    """Run one child call with its record bound to this receiver.

    Nothing is written onto the command. Without ``original_error`` the call
    records into ``progress``. With it, the call is the inverse of
    ``direction`` and a composite base replays only ``progress``. The child is
    still entered through its own method, so a subclass override runs; the
    context only narrows what ``CompositeCommand`` replays.
    """

    def call(called: Literal["undo", "redo"]) -> None:
        if called == "undo":
            command.undo(operations)
        else:
            command.redo(operations)

    if original_error is None:
        token = _RECORDING_CHILD.set(
            _ChildInvocation(command, operations, direction, progress)
        )
        try:
            call(direction)
        finally:
            _RECORDING_CHILD.reset(token)
        return

    inverse: Literal["undo", "redo"] = "redo" if direction == "undo" else "undo"
    reversion_token = _REVERTING_CHILD.set(
        _ChildReversion(command, operations, direction, progress, original_error)
    )
    try:
        call(inverse)
    finally:
        _REVERTING_CHILD.reset(reversion_token)


def _invocation_is_fully_covered(child: _ExecutedChild) -> bool:
    """Whether the savepoint covers what this call executed.

    The public coverage predicate reads a composite's current children. Judge
    a recorded call from its progress so a later append cannot change the
    decision.
    """

    if child.command.history_transaction_snapshot_covers_state:
        return True
    if not child.progress:
        return command_is_fully_covered_by_history_transaction(child.command)
    return all(
        item.failed is None
        and bool(item.completed)
        and all(_invocation_is_fully_covered(nested) for nested in item.completed)
        for item in child.progress
    )


def _invert_recorded_child(
    child: _ExecutedChild,
    operations,
    direction: Literal["undo", "redo"],
    original_error: BaseException,
) -> None:
    _bind_child_call(
        child.command,
        operations,
        direction,
        list(child.progress),
        original_error=original_error,
    )


def _compensate_completed_nonexact_commands(
    original_error: BaseException,
    completed: list[_ExecutedChild],
    operations,
    direction: Literal["undo", "redo"],
) -> list[_ExecutedChild]:
    """Undo external effects before the savepoint restore; retain covered calls for fallback."""
    remaining = []
    inverse = "redo" if direction == "undo" else "undo"
    for child in reversed(completed):
        if _invocation_is_fully_covered(child):
            remaining.append(child)
        else:
            run_rollback_step(
                original_error,
                f"inverting a completed child command with {inverse}",
                partial(
                    _invert_recorded_child, child, operations, direction, original_error
                ),
            )
    remaining.reverse()
    return remaining


def _revert_composite_progress(
    progress: _CompositeProgress,
    operations,
    *,
    direction: Literal["undo", "redo"],
    original_error: BaseException,
) -> None:
    """Best-effort inverse of exactly what *progress* says still needs one."""

    if direction == "undo":
        failed_phase = "redoing the child command whose undo failed"
        completed_phase = "redoing a completed child command"
    else:
        failed_phase = "undoing the child command whose redo failed"
        completed_phase = "undoing a completed child command"

    # Method lookup stays inside the rollback step. Overrides still run; a
    # composite base replays only the progress captured for that call.
    if progress.failed is not None:
        run_rollback_step(
            original_error,
            failed_phase,
            partial(
                _invert_recorded_child,
                progress.failed,
                operations,
                direction,
                original_error,
            ),
        )
    for child in reversed(progress.completed):
        run_rollback_step(
            original_error,
            completed_phase,
            partial(
                _invert_recorded_child, child, operations, direction, original_error
            ),
        )


@dataclass
class CompositeCommand(HistoryCommand):
    commands: list[HistoryCommand] = field(default_factory=list)

    def _replay(
        self,
        operations,
        *,
        direction: Literal["undo", "redo"],
    ) -> None:
        # An outer inverse is repairing one invocation of this composite:
        # invert only what that call recorded. A full replay would also invert
        # never-entered commands and commands already precompensated.
        reversion = _REVERTING_CHILD.get()
        if _child_context_matches(reversion, self, operations, direction, inverse=True):
            assert reversion is not None
            while reversion.progress:
                _revert_composite_progress(
                    reversion.progress.pop(),
                    operations,
                    direction=reversion.direction,
                    original_error=reversion.original_error,
                )
            return

        # A composite must apply atomically: if one child fails part-way, roll
        # the already-applied children back so the canvas is not left in a
        # state no command on either stack describes.
        recording = _RECORDING_CHILD.get()
        if not _child_context_matches(
            recording, self, operations, direction, inverse=False
        ):
            recording = None

        transaction = (
            capture_history_transaction_for_command(operations)
            if command_requires_exact_history_transaction(self)
            else _NO_HISTORY_TRANSACTION
        )
        active_token = None
        if _owns_history_transaction(transaction):
            active = _ACTIVE_HISTORY_TRANSACTION_OPERATIONS.get()
            active_token = _ACTIVE_HISTORY_TRANSACTION_OPERATIONS.set(
                active | {id(operations)}
            )
        completed: list[_ExecutedChild] = []
        failed_command: HistoryCommand | None = None
        failed_progress: list[_CompositeProgress] = []
        try:
            for command in (
                reversed(self.commands) if direction == "undo" else self.commands
            ):
                failed_command = command
                failed_progress = []
                _bind_child_call(command, operations, direction, failed_progress)
                # Keep this call's nested progress. The next sibling replaces
                # the list, and a later failure must not reread ``.commands``.
                completed.append(_ExecutedChild(command, tuple(failed_progress)))
                failed_command = None
            release_history_transaction_for_command(transaction)
            if recording is not None:
                recording.progress.append(_CompositeProgress(tuple(completed)))
        except Exception as exc:
            if transaction is not _NO_HISTORY_TRANSACTION:
                completed = _compensate_completed_nonexact_commands(
                    exc,
                    completed,
                    operations,
                    direction,
                )
            restore_result = restore_history_transaction_for_command(transaction, exc)
            # Lifecycle commands suppress their own inverse while an outer
            # exact transaction is active. If that outer restore later proves
            # it never ran and explicitly requests inverse fallback, repair the
            # partially executed current child before replaying children whose
            # step completed. Commands outside this exact lifecycle family
            # already run their own local compensation.
            failed_child: _ExecutedChild | None = None
            if (
                transaction is not _NO_HISTORY_TRANSACTION
                and failed_command is not None
                and command_requires_exact_history_transaction(failed_command)
            ):
                failed_child = _ExecutedChild(failed_command, tuple(failed_progress))
            remaining = _CompositeProgress(
                completed=tuple(completed),
                failed=failed_child,
            )
            if (
                transaction is _DEFER_TO_OUTER_HISTORY_TRANSACTION
                and recording is not None
            ):
                # The owner may still need an inverse; tell it what is left.
                recording.progress.append(remaining)
            if restore_result.fallback_to_inverse:
                if active_token is not None:
                    _ACTIVE_HISTORY_TRANSACTION_OPERATIONS.reset(active_token)
                    active_token = None
                _revert_composite_progress(
                    remaining,
                    operations,
                    direction=direction,
                    original_error=exc,
                )
            raise
        finally:
            if active_token is not None:
                _ACTIVE_HISTORY_TRANSACTION_OPERATIONS.reset(active_token)

    @override
    def undo(self, operations) -> None:
        self._replay(operations, direction="undo")

    @override
    def redo(self, operations) -> None:
        self._replay(operations, direction="redo")


def command_requires_exact_history_transaction(command: HistoryCommand) -> bool:
    """Return whether *command* owns an authoritative canvas savepoint.

    History-stack adapters use this predicate to distinguish commands whose
    failed application is proven to restore the exact pre-operation state
    from relative commands that must retain the conservative pop-first
    failure policy.
    """
    # Command classes opt in by class attribute; ``chemvas.ui.history`` commands
    # sit above core and use the same flag.
    if command.history_transaction_owns_exact_state:
        return True
    if isinstance(command, CompositeCommand):
        return any(
            command_requires_exact_history_transaction(child)
            for child in command.commands
        )
    return False


def command_is_fully_covered_by_history_transaction(
    command: HistoryCommand,
) -> bool:
    """Return whether the UI absolute snapshot fully owns command state.

    Unknown commands can mutate state outside the canvas transaction port and
    therefore still require their ordinary inverse even when a lifecycle
    sibling makes the surrounding composite exact.
    """

    if command.history_transaction_snapshot_covers_state:
        return True
    if isinstance(command, CompositeCommand):
        return bool(command.commands) and all(
            command_is_fully_covered_by_history_transaction(child)
            for child in command.commands
        )
    return False


__all__ = [
    "CompositeCommand",
    "HistoryCommand",
    "capture_history_transaction_for_command",
    "command_is_fully_covered_by_history_transaction",
    "command_requires_exact_history_transaction",
    "history_command_transaction",
    "history_transaction_scope",
    "release_history_transaction_for_command",
    "restore_history_transaction_for_command",
]
