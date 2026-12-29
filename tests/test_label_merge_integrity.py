"""Real-canvas atom-label merges: stereo, undo endpoints, and ring fills."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QApplication

from chemvas.domain.document import CANVAS_FILE_VERSION
from chemvas.domain.document.state import (
    build_document_payload,
    extract_document_state,
)
from chemvas.ui.canvas.canvas_group_state import register_group_for
from chemvas.ui.canvas.canvas_scene_items_state import require_scene_record_id
from chemvas.ui.molecule.structure_mutation_access import add_bond_for
from chemvas.ui.scene.scene_decoration_access import add_mark_for_atom_for
from tests.canvas_factory import build_canvas_view
from tests.test_clipboard_fidelity import _ring
from tests.test_group_connection_preflight import _populate


@pytest.fixture
def canvas():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    view = build_canvas_view()
    yield view
    view.close()
    view.deleteLater()
    application.processEvents()


def _snapshot(canvas):
    return canvas.services.canvas_document_session_service.snapshot_state()


def _bond(canvas, a: int, b: int, style: str) -> int:
    bond_id = add_bond_for(canvas, a, b)
    canvas.model.bonds[bond_id].style = style
    canvas.bond_renderer.add_bond_graphics(bond_id)
    return bond_id


def _live_endpoints(canvas) -> None:
    atoms = set(canvas.model.atoms)
    for bond in canvas.model.bonds:
        if bond is not None:
            assert bond.a in atoms
            assert bond.b in atoms


def _save(state) -> None:
    extract_document_state(build_document_payload(state, CANVAS_FILE_VERSION))


@pytest.mark.parametrize(
    ("stereo", "bold_first", "forward"),
    [
        ("wedge", True, True),
        ("wedge", False, False),
        ("hash", True, False),
        ("hash", False, True),
    ],
)
def test_merge_keeps_stereo_over_bold_and_its_direction(
    canvas, stereo, bold_first, forward
):
    atoms = canvas.services.canvas_atom_mutation_service
    sulfur = atoms.add_atom("S", 0, 0)
    terminal = atoms.add_atom("T", 30, 0)
    methyl = atoms.add_atom("M", 0.1, 0)
    assert (sulfur, terminal, methyl) == (0, 1, 2)
    bold = (sulfur, terminal, "bold_in")
    stereo_ends = (methyl, terminal) if forward else (terminal, methyl)
    stereo_bond = (*stereo_ends, stereo)
    specs = (bold, stereo_bond) if bold_first else (stereo_bond, bold)
    bond_ids = [_bond(canvas, a, b, style) for a, b, style in specs]
    stereo_id = bond_ids[0] if not bold_first else bond_ids[1]
    before = _snapshot(canvas)
    canvas.services.atom_label_service.add_or_update_atom_label(sulfur, "N")
    assert methyl not in canvas.model.atoms
    assert canvas.model.atoms[sulfur].element == "N"
    kept = canvas.model.bond_for_id(stereo_id)
    assert kept is not None
    assert kept.style == stereo
    assert (kept.a, kept.b) == ((sulfur, terminal) if forward else (terminal, sulfur))
    assert all(
        canvas.model.bond_for_id(bond_id) is None
        for bond_id in bond_ids
        if bond_id != stereo_id
    )
    after = _snapshot(canvas)
    _save(after)
    history = canvas.services.history_service
    history.undo()
    assert _snapshot(canvas) == before
    history.redo()
    assert _snapshot(canvas) == after
    _live_endpoints(canvas)


@pytest.mark.parametrize("kind", ["style", "direction"])
def test_conflicting_stereo_is_refused_before_mutation(canvas, kind):
    atoms = canvas.services.canvas_atom_mutation_service
    sulfur = atoms.add_atom("S", 0, 0)
    terminal = atoms.add_atom("T", 30, 0)
    methyl = atoms.add_atom("M", 0.1, 0)
    if kind == "style":
        _bond(canvas, sulfur, terminal, "wedge")
        _bond(canvas, methyl, terminal, "hash")
    else:
        _bond(canvas, sulfur, terminal, "wedge")
        _bond(canvas, terminal, methyl, "wedge")
    before = _snapshot(canvas)
    items = set(canvas.scene().items())
    canvas.services.atom_label_service.add_or_update_atom_label(sulfur, "N")
    assert canvas.model.atoms[sulfur].element == "S"
    assert methyl in canvas.model.atoms
    assert _snapshot(canvas) == before
    assert set(canvas.scene().items()) == items
    assert not canvas.services.history_service.state.history


def test_add_over_conflicting_stereo_does_not_mutate(canvas):
    atoms = canvas.services.canvas_atom_mutation_service
    atoms.add_atom("S", 0, 0)
    terminal = atoms.add_atom("T", 30, 0)
    methyl = atoms.add_atom("M", 0.1, 0)
    _bond(canvas, 0, terminal, "wedge")
    _bond(canvas, methyl, terminal, "hash")
    before = _snapshot(canvas)
    assert canvas.services.atom_label_service.add_labelled_atom("N", 0.05, 0) is None
    assert _snapshot(canvas) == before


def test_two_group_overlap_refuses_add_and_relabel_before_id_or_history(canvas):
    ids = _populate(canvas, overlap=True)
    service = canvas.services.atom_label_service
    history = canvas.services.history_service
    assert service.add_labelled_atom("O", 400, 400) is not None
    history.undo()
    before = _snapshot(canvas)
    next_id = canvas.model.next_atom_id
    stacks = (list(history.state.history), list(history.state.redo_stack))
    assert stacks[1]
    assert service.add_labelled_atom("N", 0.1, 0) is None
    assert service.add_labelled_atom("N", 0.1, 0, record=False) is None
    service.add_or_update_atom_label(ids[0], "N", record=False)
    service.add_or_update_atom_label(ids[0], "N")
    assert canvas.model.atoms[ids[0]].element == "C"
    assert canvas.model.next_atom_id == next_id
    assert set(canvas.model.atoms) == set(ids)
    assert _snapshot(canvas) == before
    assert (list(history.state.history), list(history.state.redo_stack)) == stacks


def test_add_labelled_atom_undo_does_not_leave_a_dangling_endpoint(canvas):
    atoms = canvas.services.canvas_atom_mutation_service
    carbon = atoms.add_atom("C", 40, 0)
    oxygen = atoms.add_atom("O", 80, 0)
    bond_id = add_bond_for(canvas, carbon, oxygen)
    canvas.bond_renderer.add_bond_graphics(bond_id)
    register_group_for(canvas, {carbon, oxygen}, [])
    before = _snapshot(canvas)
    nitrogen = canvas.services.atom_label_service.add_labelled_atom("N", 40.1, 0)
    bond = canvas.model.bond_for_id(bond_id)
    assert bond is not None
    assert {bond.a, bond.b} == {nitrogen, oxygen}
    assert carbon not in canvas.model.atoms
    group = next(iter(canvas.runtime_state.group_state.groups.values()))
    assert group.atom_ids == {nitrogen, oxygen}
    after = _snapshot(canvas)
    _save(after)
    history = canvas.services.history_service
    history.undo()
    assert _snapshot(canvas) == before
    _live_endpoints(canvas)
    assert carbon in canvas.model.atoms
    history.redo()
    assert _snapshot(canvas) == after
    _live_endpoints(canvas)


def _ring_ids(canvas) -> tuple[list[tuple[int, ...]], list[tuple[int, ...]]]:
    document = canvas.runtime_state.ring_state
    model_ids = [tuple(document.records[i].atom_ids) for i in document.order]
    scene_ids = [tuple(item.data(2)) for item in canvas.runtime_state.ring_items()]
    return model_ids, scene_ids


def test_merge_outside_ring_keeps_fill_through_undo_and_redo(canvas):
    _ring(canvas)
    atoms = canvas.services.canvas_atom_mutation_service
    survivor = atoms.add_atom("C", 400, 400)
    removed = atoms.add_atom("O", 400.1, 400)
    before = _snapshot(canvas)
    fills = _ring_ids(canvas)
    canvas.services.atom_label_service.add_or_update_atom_label(survivor, "N")
    assert removed not in canvas.model.atoms
    assert _ring_ids(canvas) == fills
    after = _snapshot(canvas)
    history = canvas.services.history_service
    history.undo()
    assert _snapshot(canvas) == before
    history.redo()
    assert _snapshot(canvas) == after
    assert _ring_ids(canvas) == fills


def test_ring_merge_remaps_fill_and_round_trips_group_history(canvas):
    ids, fill = _ring(canvas)
    extra = canvas.services.canvas_atom_mutation_service.add_atom("C", 40.1, 0)
    mark = add_mark_for_atom_for(canvas, ids[0], QPointF(48, -12), kind="minus")
    assert mark is not None
    register_group_for(
        canvas,
        set(ids),
        [require_scene_record_id(fill), require_scene_record_id(mark)],
    )
    before = _snapshot(canvas)
    canvas.services.atom_label_service.add_or_update_atom_label(extra, "N")
    assert ids[0] not in canvas.model.atoms
    assert canvas.model.atoms[extra].element == "N"
    model_ids, scene_ids = _ring_ids(canvas)
    assert model_ids == scene_ids == [tuple([extra, *ids[1:]])]
    record_id = canvas.runtime_state.ring_state.order[0]
    point = canvas.runtime_state.scene_items_state.ring_items[record_id].polygon().at(0)
    atom = canvas.model.atoms[extra]
    assert point.x() == pytest.approx(atom.x)
    assert point.y() == pytest.approx(atom.y)
    assert point.x() == pytest.approx(40.1)
    group = next(iter(canvas.runtime_state.group_state.groups.values()))
    assert group.atom_ids == set(ids[1:]) | {extra}
    assert require_scene_record_id(mark) in group.item_ids
    after = _snapshot(canvas)
    assert after["ring_fills"][0]["atom_ids"][0] == extra
    assert after["ring_fills"][0]["points"][0][0] == pytest.approx(40.1)
    assert after["marks"][0]["atom_id"] is None
    assert not canvas.model.atom_annotations.get(extra)
    _save(after)
    history = canvas.services.history_service
    history.undo()
    assert _snapshot(canvas) == before
    assert _ring_ids(canvas)[0] == _ring_ids(canvas)[1]
    history.redo()
    assert _snapshot(canvas) == after
    assert _ring_ids(canvas) == (model_ids, scene_ids)
    _live_endpoints(canvas)


def test_invalid_ring_fill_is_removed_from_scene_and_model(canvas):
    atoms = canvas.services.canvas_atom_mutation_service
    points = [(0.0, 0.0), (0.05, 0.0), (40.0, 0.0)]
    ids = [atoms.add_atom("C", x, y) for x, y in points]
    for index in range(3):
        bond_id = add_bond_for(canvas, ids[index], ids[(index + 1) % 3])
        canvas.bond_renderer.add_bond_graphics(bond_id)
    canvas.services.scene_item_controller.create_scene_item_from_state(
        {
            "points": points,
            "atom_ids": ids,
            "color": "#aaccff",
            "alpha": 0.3,
            "kind": "ring",
        }
    )
    before = _snapshot(canvas)
    canvas.services.atom_label_service.add_or_update_atom_label(ids[0], "N")
    assert ids[1] not in canvas.model.atoms
    assert _ring_ids(canvas) == ([], [])
    assert _snapshot(canvas)["ring_fills"] == []
    _save(_snapshot(canvas))
    _live_endpoints(canvas)
    history = canvas.services.history_service
    history.undo()
    assert _snapshot(canvas) == before
    assert _ring_ids(canvas)[0] == _ring_ids(canvas)[1] == [tuple(ids)]
    history.redo()
    assert _ring_ids(canvas) == ([], [])
    _live_endpoints(canvas)
