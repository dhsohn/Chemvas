"""Auto-placement uses the scene's painted geometry when opening a Molfile."""

import math
from itertools import combinations

import pytest
from PyQt6.QtGui import QPainterPath

from chemvas.core.molfile import write_molfile
from chemvas.domain.document import MoleculeModel
from chemvas.ui.export.layout_qa_service import check_canvas_layout
from chemvas.ui.molecule.structure_payload_access import build_mol_export_payload_for
from tests.document_file_helpers import read_document
from tests.gui_workflow_support import app as app
from tests.gui_workflow_support import drawing as drawing


def _open_mol(drawing, tmp_path, model, annotations):
    window, canvas = drawing
    path = tmp_path / "ions.mol"
    path.write_text(
        write_molfile(model, atom_annotations=annotations), encoding="utf-8"
    )
    assert window.services.document_action_service.load_canvas_from_path(
        window, str(path)
    )
    assert not window.services.canvas_document_service.is_dirty(canvas)
    assert canvas.model.atom_annotations == annotations
    assert build_mol_export_payload_for(canvas)[1] == annotations
    return canvas


def test_paste_here_replays_charge_positions_exactly(drawing, tmp_path):
    model = MoleculeModel()
    for index, element in enumerate(("O", "C", "C", "N", "C")):
        model.add_atom(element, index * 20, 0)
        if index:
            model.add_bond(index - 1, index)
    annotations = {
        0: {"formal_charge": -1},
        3: {"formal_charge": 1, "radical_electrons": 1},
    }
    canvas = _open_mol(drawing, tmp_path, model, annotations)
    canvas.services.selection.select_all()
    controller = canvas.services.scene_clipboard_controller
    payload = controller.selection_payload_for_clipboard()
    session = canvas.services.canvas_document_session_service
    before = session.snapshot_state()
    assert controller.paste_selection_from_clipboard(
        payload_provider=lambda: (payload, "ions"), center=(-116, 69)
    )
    pasted = session.snapshot_state()
    assert len(pasted["marks"]) == 6
    canvas.services.history_service.undo()
    assert session.snapshot_state() == before
    canvas.services.history_service.redo()
    assert session.snapshot_state() == pasted


def test_imported_charge_clears_outer_strokes_of_triple_bond(drawing, tmp_path):
    model = MoleculeModel()
    oxygen = model.add_atom("O", 0, 0)
    carbon = model.add_atom("C", 10, 17.32)
    model.add_bond(oxygen, carbon, 3)
    annotations = {oxygen: {"formal_charge": 1}, carbon: {"formal_charge": -1}}

    canvas = _open_mol(drawing, tmp_path, model, annotations)
    report = check_canvas_layout(canvas)
    assert report["counts"]["charge-bond-overlap"] == 0, report


@pytest.mark.parametrize("x,y,ox,oy", [(-14, 0, 14, -14), (-15, 12, 20, 0)])
def test_imported_radical_ion_pair_keeps_sign_dot_and_labels_separate(
    drawing, tmp_path, x, y, ox, oy
):
    model = MoleculeModel()
    sodium = model.add_atom("Na", x, y)
    first = model.add_atom("O", 0, 0)
    second = model.add_atom("O", ox, oy)
    model.add_bond(first, second)
    annotations = {
        sodium: {"formal_charge": 1},
        first: {"radical_electrons": 1},
        second: {"formal_charge": -1},
    }

    canvas = _open_mol(drawing, tmp_path, model, annotations)
    plus, radical, minus = canvas.runtime_state.mark_items()
    dot = QPainterPath()
    dot.addEllipse(radical.rect())
    inks = [
        plus.mapToScene(plus.glyph_path()),
        radical.mapToScene(dot),
        minus.mapToScene(minus.glyph_path()),
    ]
    for a, b in combinations(inks, 2):
        assert not a.intersects(b)
    for label in canvas.runtime_state.atom_graphics_state.atom_items.values():
        path = label.mapToScene(label.glyph_path())
        assert all(not ink.intersects(path) for ink in inks)


def test_ninth_imported_charge_is_visible_and_its_position_is_saved(drawing, tmp_path):
    model = MoleculeModel()
    atom = model.add_atom("U", 0, 0)
    canvas = _open_mol(drawing, tmp_path, model, {atom: {"formal_charge": 9}})
    marks = canvas.runtime_state.mark_items()
    assert len(marks) == 9
    paths = [mark.mapToScene(mark.glyph_path()) for mark in marks]
    for a, b in combinations(paths, 2):
        assert not a.intersects(b)

    # The overflow sign still belongs next to this atom, even when every
    # preferred direction was already occupied.
    reach = 2 * canvas.renderer.style.bond_length_px
    for path in paths:
        center = path.boundingRect().center()
        assert math.hypot(center.x(), center.y()) <= reach

    session = canvas.services.canvas_document_session_service
    before = session.snapshot_state()["marks"]
    window, _ = drawing
    path = tmp_path / "ions.cdxml"
    assert window.services.document_action_service.save_canvas_to_path(
        window, str(path)
    )
    session.apply_state(read_document(path).state)
    assert session.snapshot_state()["marks"] == before

    # Existing CDXML coordinates are authoritative, even if the author
    # placed two signs on top of each other.
    state = read_document(path).state
    state["marks"][-1] = dict(state["marks"][0])
    session.apply_state(state)
    assert session.snapshot_state()["marks"] == state["marks"]
