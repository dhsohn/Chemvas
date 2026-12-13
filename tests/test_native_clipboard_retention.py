"""Native clipboard ownership follows surviving atoms across saves and history."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from chemvas.features.cdxml_document import parse_cdxml_document
from tests.canvas_factory import build_canvas_view
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_structure_clipboard import _open, _paste


@pytest.fixture
def views(qt_application):
    pair = build_canvas_view(), build_canvas_view()
    yield pair
    for view in pair:
        view.close()
        view.deleteLater()
    qt_application.processEvents()


def test_delete_native_paste_restores_working_export(views, tmp_path):
    source, target = views
    raw = _carbon_bond("O", "8", "1")
    _open(source, raw)
    session = target.services.canvas_document_session_service
    working = parse_cdxml_document(raw).state
    del working["cdxml_source"]
    for atom in working["model"]["atoms"].values():
        atom.update(element="C", x=atom["x"] + 130)
    session.apply_state(working)
    mol = tmp_path / "working.mol"
    session.export_mol(str(mol))
    assert _paste(target, _copy(source))
    for selected in (False, True):
        with pytest.raises(ValueError, match="native CDXML"):
            session.export_mol(str(mol), selected_only=selected)

    assert target.services.scene_delete_controller.delete_selected_items()
    assert len(target.model.atoms) == 2
    assert "cdxml_source" not in session.snapshot_state()
    session.export_mol(str(mol))
    path = tmp_path / "working.cdxml"
    session.save_to_file(str(path))
    reopened = parse_cdxml_document(path.read_bytes())
    assert reopened.has_snapshot
    assert "cdxml_source" not in reopened.state

    history = target.services.history_service
    history.undo()
    with pytest.raises(ValueError, match="native CDXML"):
        session.export_mol(str(mol))
    restored = tmp_path / "restored.cdxml"
    session.save_to_file(str(restored))
    assert ET.parse(restored).find('.//n[@Element="8"][@NumHydrogens="1"]') is not None
    history.redo()
    session.export_mol(str(mol))
    session.apply_state(reopened.state)
    target.services.selection.select_all()
    session.export_mol(str(mol))
    session.export_mol(str(mol), selected_only=True)


def test_remaining_paste_still_requires_native_save(views, tmp_path):
    source, target = views
    _open(source, _carbon_bond("O", "8", "1"))
    payload = _copy(source)
    session = target.services.canvas_document_session_service
    assert _paste(target, payload)
    assert _paste(target, payload)
    assert target.services.scene_delete_controller.delete_selected_items()
    assert len(target.model.atoms) == 2
    with pytest.raises(ValueError, match="native CDXML"):
        session.export_mol(str(tmp_path / "blocked.mol"))
    path = tmp_path / "remaining.cdxml"
    session.save_to_file(str(path))
    assert len(ET.parse(path).findall('.//n[@Element="8"][@NumHydrogens="1"]')) == 1


def test_empty_import_keeps_real_source(views, tmp_path):
    source, _ = views
    session = _open(source, _carbon_bond("O", "8", "1"))
    assert source.services.scene_delete_controller.delete_selected_items()
    assert not source.model.atoms
    assert "cdxml_source" in session.snapshot_state()
    with pytest.raises(ValueError, match="native CDXML"):
        session.export_mol(str(tmp_path / "blocked.mol"))
