from __future__ import annotations

import json
import os
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from chemvas import features
from chemvas.core.model_commands import AddBondsCommand
from chemvas.domain.document import Bond
from chemvas.ui.canvas.canvas_document_state import snapshot_canvas_document_state
from chemvas.ui.canvas.canvas_group_state import register_group_for
from tests import test_clipboard_fidelity as fidelity

app, canvas = fidelity.app, fidelity.canvas
_linear_chain_payload, _ring = fidelity._linear_chain_payload, fidelity._ring


class CountingBonds(list):
    visits = 0

    def __iter__(self):
        for entry in super().__iter__():
            self.visits += 1
            yield entry


def _paste(canvas, payload):
    assert canvas.services.scene_clipboard_controller.paste_selection_from_clipboard(
        payload_provider=lambda: (payload, json.dumps(payload))
    )


def _bond_geometry(canvas):
    items = canvas.runtime_state.bond_graphics_state.bond_items
    return {
        bond_id: [item.sceneBoundingRect().getRect() for item in bond_items]
        for bond_id, bond_items in items.items()
        if bond_items
    }


def _assert_index_matches_model(canvas):
    graph = canvas.runtime_state.graph_state
    live = [(i, b) for i, b in enumerate(canvas.model.bonds) if b is not None]
    assert {(i, a) for a, ids in graph.atom_bond_ids.items() for i in ids} == {
        (i, a) for i, b in live for a in (b.a, b.b)
    }
    assert {(a, o) for a, others in graph.atom_neighbors.items() for o in others} == {
        pair for _, b in live for pair in ((b.a, b.b), (b.b, b.a))
    }


def _ring_payload(size: int) -> dict:
    payload = _linear_chain_payload(size)
    payload["bonds"].append({**payload["bonds"][0], "a": size - 1, "b": 0})
    return payload


@contextmanager
def _linear_work(canvas, bonds, count):
    """No per-bond lookup or cycle search, and only a few passes over the slots."""
    graph = features.graph
    bonds.visits = 0
    with (
        patch.object(
            graph, "bond_matches_atoms", wraps=graph.bond_matches_atoms
        ) as matches,
        patch.object(
            graph,
            "edge_has_reachable_alternative_path",
            wraps=graph.edge_has_reachable_alternative_path,
        ) as cycle_searches,
    ):
        yield
    assert canvas.model.bonds is bonds
    assert matches.call_count == cycle_searches.call_count == 0
    assert bonds.visits < 15 * count


def _interrupted(canvas, direction, last_bond_id):
    """Fail once the bond batch has changed topology (on redo, mid-drawing)."""
    if direction == "undo":
        target = canvas.services.canvas_atom_mutation_service
        name = "remove_atom_only"
    else:
        target, name = canvas.bond_renderer, "add_bond_graphics"
    real = getattr(target, name)

    def interrupt(item_id, *args, **kwargs):
        if direction == "undo" or item_id == last_bond_id:
            raise RuntimeError("interrupted replay")
        real(item_id, *args, **kwargs)

    return patch.object(target, name, side_effect=interrupt)


@pytest.mark.parametrize("make_payload", [_linear_chain_payload, _ring_payload])
def test_paste_history_work_is_linear(canvas, make_payload):
    bonds = canvas.model.bonds = CountingBonds()
    payload = make_payload(120)
    _paste(canvas, payload)
    count = len(payload["bonds"])
    pasted = snapshot_canvas_document_state(canvas)
    geometry = _bond_geometry(canvas)
    history = canvas.services.history_service
    renderer = canvas.bond_renderer

    for step, drawn in ((history.undo, 0), (history.redo, count)) * 2:
        with (
            _linear_work(canvas, bonds, count),
            patch.object(
                renderer, "add_bond_graphics", wraps=renderer.add_bond_graphics
            ) as draws,
        ):
            step()
        assert draws.call_count == drawn
        _assert_index_matches_model(canvas)

    assert snapshot_canvas_document_state(canvas) == pasted
    assert _bond_geometry(canvas) == geometry

    for direction in ("undo", "redo"):
        if direction == "redo":
            history.undo()
        before = snapshot_canvas_document_state(canvas)
        with _linear_work(canvas, bonds, count):
            with _interrupted(canvas, direction, count - 1):
                with pytest.raises(RuntimeError, match="interrupted replay"):
                    getattr(history, direction)()
        assert snapshot_canvas_document_state(canvas) == before
        _assert_index_matches_model(canvas)
        # The command stays on its stack, so the same step can be retried.
        getattr(history, direction)()

    assert snapshot_canvas_document_state(canvas) == pasted
    assert _bond_geometry(canvas) == geometry


@pytest.mark.parametrize("direction", ["undo", "redo"])
def test_failed_replay_restores_ring_group_perspective_and_retries(
    canvas,
    direction,
):
    ids, _ = _ring(canvas)
    canvas.runtime_state.atom_coords_3d_state.atom_coords_3d.update(
        {
            atom_id: (canvas.model.atoms[atom_id].x, canvas.model.atoms[atom_id].y, z)
            for z, atom_id in enumerate(ids)
        }
    )
    register_group_for(canvas, set(ids), [])
    # The helper drew these before the fill and depth existed.
    canvas.services.move_controller.redraw_bonds_for_atoms(set(ids))
    canvas.services.selection.select_all()
    payload = (
        canvas.services.scene_clipboard_controller.selection_payload_for_clipboard()
    )
    original = snapshot_canvas_document_state(canvas)
    _paste(canvas, payload)
    pasted = snapshot_canvas_document_state(canvas)
    geometry = _bond_geometry(canvas)
    history = canvas.services.history_service
    if direction == "redo":
        history.undo()
    before = snapshot_canvas_document_state(canvas)

    with _interrupted(canvas, direction, 9):
        with pytest.raises(RuntimeError, match="interrupted replay"):
            getattr(history, direction)()
    assert snapshot_canvas_document_state(canvas) == before
    _assert_index_matches_model(canvas)

    # The failed step stays on its stack and is retryable from the UI.
    getattr(history, direction)()
    if direction == "undo":
        assert snapshot_canvas_document_state(canvas) == original
        history.redo()
    assert snapshot_canvas_document_state(canvas) == pasted
    assert _bond_geometry(canvas) == geometry
    _assert_index_matches_model(canvas)


def test_batch_removal_keeps_adjacency_of_a_surviving_parallel_bond(canvas):
    _paste(canvas, _linear_chain_payload(3))
    # Only a damaged model holds parallel bonds; the survivor must stay indexed.
    canvas.model.bonds.append(Bond(0, 1))
    canvas.services.canvas_bond_mutation_service.remove_appended_bonds(2)
    assert len(canvas.model.bonds) == 2
    _assert_index_matches_model(canvas)


@pytest.mark.parametrize("direction", ["undo", "redo"])
def test_command_without_savepoint_compensates_partial_batch(direction):
    states = {0: {"a": 0, "b": 1}, 1: {"a": 1, "b": 2}}
    bonds = {} if direction == "redo" else dict(states)
    before = dict(bonds)
    calls = []

    def restore(bond_states):
        calls.append("restore")
        bonds.update(bond_states)
        if direction == "redo":
            raise RuntimeError("partial")

    def remove(start):
        calls.append("remove")
        for bond_id in [i for i in bonds if i >= start]:
            del bonds[bond_id]
        if direction == "undo":
            raise RuntimeError("partial")

    operations = SimpleNamespace(
        restore_added_bonds_for_history=restore, remove_added_bonds_for_history=remove
    )
    with pytest.raises(RuntimeError, match="partial"):
        getattr(AddBondsCommand(states, 0), direction)(operations)
    assert bonds == before
    assert len(calls) == 2
