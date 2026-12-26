"""Core history executes bound operations without discovering a UI or canvas."""

from __future__ import annotations

import json
import subprocess
import sys
from copy import deepcopy
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

from chemvas.core import history, model_commands
from chemvas.domain.transactions import RestoreOutcome
from tests.subprocess_support import CHILD_TIMEOUT, source_subprocess_env

FAMILIES = (
    "move",
    "positions",
    "rings",
    "length",
    "add-atoms",
    "delete-atoms",
    "atom-color",
    "add-bond",
    "delete-bond",
    "update-bond",
)
ATOMS = {
    4: {"element": "N", "x": 3.0, "y": 7.0},
    2: {"element": "C", "x": 8.0, "y": 5.0},
}
COORDS = {4: (3.0, 7.0, 1.25), 2: (8.0, 5.0, -2.5)}
FRAME = ((1.0, 2.0, 3.0), (4.0, 5.0))
BEFORE_BOND = {"a": 4, "b": 2, "order": 1, "style": "single", "color": "#123456"}
AFTER_BOND = {**BEFORE_BOND, "order": 2, "style": "double"}


def _call(name, *args, **kwargs):
    return name + "_for_history", args, kwargs


def _family_case(kind):
    """Literal payloads and expected calls, independent of command execution."""
    if kind == "move":
        command = model_commands.MoveAtomsCommand(
            atom_ids={4, 2}, dx=1.25, dy=-2.5, bond_ids={3}, redraw_bond_ids={8}
        )
        kwargs = dict(bond_ids={3}, redraw_bond_ids={8}, update_selection=True)
        return (
            command,
            [_call("move_atoms", {4, 2}, 1.25, -2.5, **kwargs)],
            [_call("move_atoms", {4, 2}, -1.25, 2.5, **kwargs)],
        )
    if kind == "positions":
        before, after = {4: (3.0, 7.0)}, {4: (10.0, 11.0)}
        target_coords = {4: (10.0, 11.0, 1.25)}
        command = model_commands.SetAtomPositionsCommand(
            before_positions=before,
            after_positions=after,
            before_coords_3d={4: COORDS[4]},
            after_coords_3d=target_coords,
            update_selection=False,
            restore_projection_state=True,
            before_projection_center_3d=FRAME[0],
            before_projection_anchor_2d=FRAME[1],
            after_projection_center_3d=None,
            after_projection_anchor_2d=None,
        )
        return (
            command,
            [
                _call("restore_projection_state", None, None),
                _call(
                    "set_atom_positions",
                    after,
                    update_selection=False,
                    coords_3d=target_coords,
                ),
            ],
            [
                _call("restore_projection_state", *FRAME),
                _call(
                    "set_atom_positions",
                    before,
                    update_selection=False,
                    coords_3d={4: COORDS[4]},
                ),
            ],
        )
    if kind == "rings":
        handles, before, after = (
            ["opaque-ring"],
            [[(1.0, 2.0), (3.0, 4.0)]],
            [[(5.0, 6.0), (7.0, 8.0)]],
        )
        return (
            model_commands.SetRingPolygonsCommand(handles, before, after),
            [_call("set_ring_polygons", handles, after)],
            [_call("set_ring_polygons", handles, before)],
        )
    if kind == "length":
        return (
            model_commands.UpdateBondLengthCommand(18.0, 36.0),
            [_call("restore_bond_length", 36.0)],
            [_call("restore_bond_length", 18.0)],
        )
    if kind in {"add-atoms", "delete-atoms"}:
        restore = [
            _call("restore_atom_from_state", atom_id, state)
            for atom_id, state in ATOMS.items()
        ]
        restore.append(
            _call("set_atom_positions", {}, update_selection=False, coords_3d=COORDS)
        )
        remove = [_call("remove_atom", atom_id) for atom_id in ATOMS]
        present = [_call("set_next_atom_id", 8)]
        absent = [_call("set_next_atom_id", 1)]
        common = dict(atom_states=deepcopy(ATOMS), atom_coords_3d=deepcopy(COORDS))
        if kind == "add-atoms":
            command = model_commands.AddAtomsCommand(
                **common,
                before_next_atom_id=1,
                after_next_atom_id=8,
            )
            return command, [*restore, *present], [*remove, *absent]
        mark = {"kind": "plus", "atom_id": 4, "color": "#234567"}
        command = model_commands.DeleteAtomsCommand(
            **common,
            mark_states=[mark],
            before_next_atom_id=8,
            after_next_atom_id=1,
            restore_projection_state=True,
            before_projection_center_3d=FRAME[0],
            before_projection_anchor_2d=FRAME[1],
        )
        return (
            command,
            [
                *[
                    _call("remove_atom", atom_id, remove_marks=True)
                    for atom_id in ATOMS
                ],
                _call("restore_projection_state", None, None),
                *absent,
            ],
            [
                _call("restore_projection_state", *FRAME),
                *restore,
                _call("restore_mark_from_state", mark),
                *present,
            ],
        )
    if kind == "atom-color":
        return (
            model_commands.UpdateAtomColorCommand(4, "#123456", "#654321"),
            [_call("apply_atom_color", 4, "#654321")],
            [_call("apply_atom_color", 4, "#123456")],
        )
    if kind == "add-bond":
        return (
            model_commands.AddBondCommand(3, BEFORE_BOND, 3),
            [_call("restore_bond_from_state", 3, BEFORE_BOND)],
            [_call("remove_bond", 3), _call("trim_bonds", 3)],
        )
    if kind == "delete-bond":
        return (
            model_commands.DeleteBondCommand(3, BEFORE_BOND),
            [_call("remove_bond", 3)],
            [_call("restore_bond_from_state", 3, BEFORE_BOND)],
        )
    assert kind == "update-bond"
    return (
        model_commands.UpdateBondCommand(3, BEFORE_BOND, AFTER_BOND),
        [_call("restore_bond_from_state", 3, AFTER_BOND)],
        [_call("restore_bond_from_state", 3, BEFORE_BOND)],
    )


def _recording_operations(expected):
    calls = []

    def record(name, *args, **kwargs):
        calls.append((name, deepcopy(args), deepcopy(kwargs)))

    # Expose only the operations this family actually invokes. There is no
    # catch-all lookup, canvas/model attribute, runtime bundle, or UI resolver.
    operations = SimpleNamespace(
        **{name: partial(record, name) for name, _args, _kwargs in expected}
    )
    return operations, calls


def _run_family(kind, direction):
    command, redo, undo = _family_case(kind)
    expected = redo if direction == "redo" else undo
    operations, calls = _recording_operations(expected)
    payload = deepcopy(vars(command))
    getattr(command, direction)(operations)
    assert calls == expected
    assert vars(command) == payload
    return calls


@pytest.mark.parametrize("kind", FAMILIES)
@pytest.mark.parametrize("direction", ["undo", "redo"])
def test_each_core_family_uses_only_its_bound_operations(kind, direction):
    _run_family(kind, direction)


def test_every_core_family_executes_with_ui_and_qt_imports_blocked():
    script = """
import importlib.abc
import json
import runpy
import sys
class BlockUI(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(('chemvas.ui', 'chemvas.bootstrap', 'PyQt6', 'rdkit')):
            raise AssertionError('forbidden dependency: ' + fullname)
sys.meta_path.insert(0, BlockUI())
namespace = runpy.run_path(sys.argv[1])
for kind in namespace['FAMILIES']:
    for direction in ('undo', 'redo'):
        namespace['_run_family'](kind, direction)
assert not any(name.startswith(('chemvas.ui', 'PyQt6', 'rdkit')) for name in sys.modules)
print(json.dumps({'cases': len(namespace['FAMILIES']) * 2, 'source': namespace['history'].__file__}))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(Path(__file__).resolve())],
        env=source_subprocess_env({"PYTHONDONTWRITEBYTECODE": "1"}),
        capture_output=True,
        text=True,
        check=False,
        timeout=CHILD_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == {
        "cases": 20,
        "source": str(Path(history.__file__).resolve()),
    }


def _exact_operations():
    state = {"bond": deepcopy(BEFORE_BOND)}
    events = []

    def capture():
        events.append("capture")
        return deepcopy(state)

    def restore(snapshot):
        events.append("restore")
        state.clear()
        state.update(deepcopy(snapshot))
        return RestoreOutcome(authoritative=True)

    def release(snapshot):
        assert snapshot == {"bond": BEFORE_BOND} or snapshot == {
            "bond": AFTER_BOND,
        }
        events.append("release")

    def bond_state(bond_id, value):
        assert bond_id == 3
        events.append("bond")
        state["bond"] = deepcopy(value)

    operations = SimpleNamespace(
        capture_history_transaction_for_history=capture,
        restore_history_transaction_for_history=restore,
        release_history_transaction_for_history=release,
        restore_bond_from_state_for_history=bond_state,
    )
    return operations, state, events


def test_nested_composite_captures_once_per_bound_receiver():
    operations, state, events = _exact_operations()
    command, _redo, _undo = _family_case("update-bond")
    composite = history.CompositeCommand([history.CompositeCommand([command])])
    composite.redo(operations)
    assert state == {"bond": AFTER_BOND}
    assert events == ["capture", "bond", "release"]
    events.clear()
    composite.undo(operations)
    assert state == {"bond": BEFORE_BOND}
    assert events == ["capture", "bond", "release"]


def test_transaction_scope_is_receiver_local_and_resets_after_exception():
    first, first_state, first_events = _exact_operations()
    second, second_state, second_events = _exact_operations()
    command, _redo, _undo = _family_case("update-bond")
    with pytest.raises(RuntimeError, match="end scope"):
        with history.history_transaction_scope(first):
            command.redo(first)
            command.redo(second)
            raise RuntimeError("end scope")
    assert first_state == second_state == {"bond": AFTER_BOND}
    assert first_events == ["bond"]
    assert second_events == ["capture", "bond", "release"]
    first_events.clear()
    command.undo(first)
    assert first_state == {"bond": BEFORE_BOND}
    assert first_events == ["capture", "bond", "release"]


def test_mixed_composite_compensates_external_state_before_exact_restore():
    operations, state, events = _exact_operations()
    outside = []
    primary = RuntimeError("Bond operation failed after mutation")

    class ExternalCommand(history.HistoryCommand):
        def redo(self, receiver):
            assert receiver is operations
            outside.append("external")
            events.append("external-redo")

        def undo(self, receiver):
            assert receiver is operations
            outside.pop()
            events.append("external-undo")

    original_bond = operations.restore_bond_from_state_for_history

    def fail_bond(bond_id, value):
        original_bond(bond_id, value)
        raise primary

    operations.restore_bond_from_state_for_history = fail_bond
    child, _redo, _undo = _family_case("update-bond")
    composite = history.CompositeCommand([ExternalCommand(), child])
    with pytest.raises(RuntimeError) as caught:
        composite.redo(operations)
    assert caught.value is primary
    assert outside == []
    assert state == {"bond": BEFORE_BOND}
    assert events == [
        "capture",
        "external-redo",
        "bond",
        "external-undo",
        "restore",
    ]
    assert not getattr(primary, "__notes__", [])


class _Journal:
    """Net applications per leaf: +1 forward, -1 inverse, whatever the direction."""

    def __init__(self, direction, *, restore_outcome=None):
        self.direction = direction
        self.events = []
        self.net = {}
        self.restore_error = RuntimeError("exact restore never ran")
        outcome = restore_outcome or RestoreOutcome(
            authoritative=False,
            fallback_to_inverse=True,
            errors=(self.restore_error,),
        )

        def restore(_snapshot):
            self.events.append("restore")
            return outcome

        self.operations = SimpleNamespace(
            capture_history_transaction_for_history=object,
            restore_history_transaction_for_history=restore,
        )

    def apply(self, name, direction):
        forward = direction == self.direction
        self.events.append(name if forward else "~" + name)
        self.net[name] = self.net.get(name, 0) + (1 if forward else -1)

    def composite(self, *in_execution_order, cls=history.CompositeCommand):
        commands = list(in_execution_order)
        if self.direction == "undo":
            commands.reverse()
        return cls(commands)

    def run(self, command):
        getattr(command, self.direction)(self.operations)


class _Leaf(history.HistoryCommand):
    def __init__(self, journal, name, *, exact=True, fail_on=None, inverse_error=None):
        self.journal = journal
        self.name = name
        self.history_transaction_owns_exact_state = exact
        self.history_transaction_snapshot_covers_state = exact
        # 1-based forward invocation that raises after mutating.
        self.fail_on = fail_on
        self.inverse_error = inverse_error
        self.error = RuntimeError(f"{name} failed after mutation")

    def _run(self, direction):
        self.journal.apply(self.name, direction)
        if direction != self.journal.direction:
            if self.inverse_error is not None:
                raise self.inverse_error
        elif self.journal.events.count(self.name) == self.fail_on:
            raise self.error

    def undo(self, _operations):
        self._run("undo")

    def redo(self, _operations):
        self._run("redo")


def _three_level_failure(journal, *, inverse_error=None):
    exact = partial(_Leaf, journal)
    external = partial(_Leaf, journal, exact=False)
    failing = exact("fail", fail_on=1, inverse_error=inverse_error)
    level3 = journal.composite(
        exact("e3"), external("n3"), failing, exact("never3"), external("never-n3")
    )
    level2 = journal.composite(exact("e2"), external("n2"), level3, external("never2"))
    level1 = journal.composite(external("n1"), exact("e1"), level2, exact("never1"))
    outer = journal.composite(exact("e0"), external("n0"), level1, exact("never0"))
    return outer, failing.error


_THREE_LEVEL_FORWARD = ["e0", "n0", "n1", "e1", "e2", "n2", "e3", "n3", "fail"]


@pytest.mark.parametrize("direction", ["undo", "redo"])
def test_nested_inverse_fallback_reverts_each_executed_leaf_exactly_once(direction):
    journal = _Journal(direction)
    outer, primary = _three_level_failure(journal)
    with pytest.raises(RuntimeError) as caught:
        journal.run(outer)
    assert caught.value is primary
    assert journal.events == [
        *_THREE_LEVEL_FORWARD,
        # Non-exact leaves are compensated innermost-first, before the restore.
        "~n3",
        "~n2",
        "~n1",
        "~n0",
        "restore",
        "~fail",
        "~e3",
        "~e2",
        "~e1",
        "~e0",
    ]
    assert journal.net == dict.fromkeys(_THREE_LEVEL_FORWARD, 0)
    [note] = primary.__notes__
    assert "exact restore never ran" in note


@pytest.mark.parametrize("direction", ["undo", "redo"])
def test_nested_authoritative_restore_runs_no_inverse_fallback(direction):
    journal = _Journal(direction, restore_outcome=RestoreOutcome(authoritative=True))
    outer, primary = _three_level_failure(journal)
    with pytest.raises(RuntimeError) as caught:
        journal.run(outer)
    assert caught.value is primary
    assert journal.events == [
        *_THREE_LEVEL_FORWARD,
        "~n3",
        "~n2",
        "~n1",
        "~n0",
        "restore",
    ]


@pytest.mark.parametrize("direction", ["undo", "redo"])
def test_nested_inverse_failure_is_noted_and_does_not_stop_recovery(direction):
    journal = _Journal(direction)
    outer, primary = _three_level_failure(
        journal, inverse_error=ValueError("cannot invert the failed leaf")
    )
    with pytest.raises(RuntimeError) as caught:
        journal.run(outer)
    assert caught.value is primary
    assert journal.net == dict.fromkeys(_THREE_LEVEL_FORWARD, 0)
    assert journal.events[-5:] == ["~fail", "~e3", "~e2", "~e1", "~e0"]
    assert any("cannot invert the failed leaf" in note for note in primary.__notes__)


@pytest.mark.parametrize("direction", ["undo", "redo"])
def test_reused_composite_instance_keeps_progress_per_invocation(direction):
    journal = _Journal(direction)
    shared = journal.composite(
        _Leaf(journal, "a"),
        _Leaf(journal, "flaky", fail_on=2),
        _Leaf(journal, "b"),
    )
    nested = journal.composite(shared, shared)
    outer = journal.composite(nested)
    before = dict(vars(shared))
    with pytest.raises(RuntimeError, match="flaky failed"):
        journal.run(outer)
    assert journal.events == [
        *["a", "flaky", "b", "a", "flaky", "restore"],
        # The partial second invocation, then the complete first one.
        *["~flaky", "~a", "~b", "~flaky", "~a"],
    ]
    assert journal.net == {"a": 0, "flaky": 0, "b": 0}
    assert vars(shared) == before


@pytest.mark.parametrize("direction", ["undo", "redo"])
@pytest.mark.parametrize("failure", ["before", "inside", "after"])
def test_nested_fallback_dispatches_through_composite_overrides(direction, failure):
    journal = _Journal(direction)
    primary = RuntimeError("override failed")

    class Override(history.CompositeCommand):
        def _run(self, called, operations):
            forward = called == direction
            journal.events.append("enter" if forward else "~enter")
            if forward and failure == "before":
                raise primary
            getattr(super(), called)(operations)
            if forward and failure == "after":
                raise primary
            journal.events.append("exit" if forward else "~exit")

        def undo(self, operations):
            self._run("undo", operations)

        def redo(self, operations):
            self._run("redo", operations)

    last = _Leaf(journal, "b", fail_on=1 if failure == "inside" else None)
    if failure == "inside":
        primary = last.error
    override = journal.composite(_Leaf(journal, "a"), last, cls=Override)
    outer = journal.composite(journal.composite(override, _Leaf(journal, "never")))
    with pytest.raises(RuntimeError) as caught:
        journal.run(outer)
    assert caught.value is primary
    forward, inverse = {
        "before": ([], []),
        "inside": (["a", "b"], ["~b", "~a"]),
        "after": (["a", "b"], ["~b", "~a"]),
    }[failure]
    assert journal.events == [
        "enter",
        *forward,
        "restore",
        "~enter",
        *inverse,
        "~exit",
    ]


@pytest.mark.parametrize("direction", ["undo", "redo"])
def test_composite_preserves_live_iterator_semantics(direction):
    seen = []

    class _RecordingChild(history.HistoryCommand):
        def __init__(self, name: str) -> None:
            self.name = name

        def undo(self, _operations) -> None:
            seen.append(self.name)

        def redo(self, _operations) -> None:
            seen.append(self.name)

    composite = history.CompositeCommand()

    class _MutatingChild(history.HistoryCommand):
        def undo(self, _operations) -> None:
            seen.append("mutator")
            composite.commands[0] = _RecordingChild("replacement")

        def redo(self, _operations) -> None:
            seen.append("mutator")
            composite.commands.append(_RecordingChild("appended"))

    if direction == "undo":
        composite.commands = [_RecordingChild("original"), _MutatingChild()]
        composite.undo(SimpleNamespace())
        assert seen == ["mutator", "replacement"]
    else:
        composite.commands = [_MutatingChild(), _RecordingChild("second")]
        composite.redo(SimpleNamespace())
        assert seen == ["mutator", "second", "appended"]


@pytest.mark.parametrize("direction", ["undo", "redo"])
@pytest.mark.parametrize("authoritative", [False, True])
def test_completed_composite_rollback_uses_its_recorded_invocation(
    direction, authoritative
):
    """A finished child keeps the progress from that call.

    A later failure may append commands that call never ran. Rollback inverts
    the record at every nested level. A mixed child is precompensated before
    restore; an authoritative restore does not invert covered exact calls.
    """

    journal = _Journal(
        direction,
        restore_outcome=RestoreOutcome(authoritative=True) if authoritative else None,
    )

    class _Mark(history.CompositeCommand):
        def _run(self, called, operations):
            journal.apply("mark", called)
            getattr(super(), called)(operations)

        def undo(self, operations):
            self._run("undo", operations)

        def redo(self, operations):
            self._run("redo", operations)

    inner_exact = journal.composite(_Leaf(journal, "did"), cls=_Mark)
    outer_exact = journal.composite(inner_exact)
    inner_mixed = journal.composite(
        _Leaf(journal, "ex"),
        _Leaf(journal, "nx", exact=False),
    )
    outer_mixed = journal.composite(inner_mixed)
    never_exact = _Leaf(journal, "never-exact")
    never_open = _Leaf(journal, "never-open", exact=False)
    never_mixed = _Leaf(journal, "never-mixed")

    class _AppendNever(_Leaf):
        def _run(self, called):
            if called == direction:
                inner_exact.commands.append(never_exact)
                inner_exact.commands.append(never_open)
                inner_mixed.commands.append(never_mixed)
            super()._run(called)

    failing = _AppendNever(journal, "fails", fail_on=1)
    outer = journal.composite(outer_exact, outer_mixed, failing)
    with pytest.raises(RuntimeError) as caught:
        journal.run(outer)
    assert caught.value is failing.error
    assert never_exact in inner_exact.commands
    assert never_open in inner_exact.commands
    assert never_mixed in inner_mixed.commands
    assert not any("never" in event for event in journal.events)
    fallback = [] if authoritative else ["~fails", "~mark", "~did"]
    assert journal.events == [
        "mark",
        "did",
        "ex",
        "nx",
        "fails",
        "~nx",
        "~ex",
        "restore",
        *fallback,
    ]
    kept = 1 if authoritative else 0
    assert journal.net == {
        "mark": kept,
        "did": kept,
        "ex": 0,
        "nx": 0,
        "fails": kept,
    }
    for command in (inner_exact, outer_exact, inner_mixed, outer_mixed):
        assert set(vars(command)) == {"commands"}


@pytest.mark.parametrize("direction", ["undo", "redo"])
def test_composite_invocation_context_is_scoped_to_its_receiver(direction):
    home = _Journal(direction)
    away = _Journal(direction)

    class _ReceiverLeaf(history.HistoryCommand):
        def __init__(self, name):
            self.name = name
            self.history_transaction_owns_exact_state = True
            self.history_transaction_snapshot_covers_state = True

        def _apply(self, operations, called):
            journal = home if operations is home.operations else away
            assert operations is journal.operations
            journal.apply(self.name, called)

        def undo(self, operations):
            self._apply(operations, "undo")

        def redo(self, operations):
            self._apply(operations, "redo")

    class _Bridge(history.CompositeCommand):
        def _run(self, called, operations):
            getattr(super(), called)(operations)
            if called == direction and operations is home.operations:
                getattr(super(), called)(away.operations)

        def undo(self, operations):
            self._run("undo", operations)

        def redo(self, operations):
            self._run("redo", operations)

    bridge = home.composite(_ReceiverLeaf("item"), cls=_Bridge)
    failing = _Leaf(home, "fails", fail_on=1)
    outer = home.composite(bridge, failing)
    with pytest.raises(RuntimeError) as caught:
        home.run(outer)
    assert caught.value is failing.error
    assert home.events == ["item", "fails", "restore", "~fails", "~item"]
    assert away.events == ["item"]
    assert home.net == {"item": 0, "fails": 0}
    assert away.net == {"item": 1}
    assert set(vars(bridge)) == {"commands"}
