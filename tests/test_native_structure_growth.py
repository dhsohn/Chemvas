"""A structural edit after native paste must still permit Save."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from PyQt6.QtCore import QPointF

from chemvas.features.insertion import TemplateInsertRequest, plan_template_commit
from chemvas.ui.export.cdxml_document_writer import prepare_native_page
from chemvas.ui.insert.insert_template_commit_service import (
    apply_template_commit_resolution,
)
from chemvas.ui.insert.template_geometry_resolver_service import (
    TemplateGeometryResolverService,
)
from tests.test_cdxml_stereo_descriptors import NATIVE
from tests.test_mixed_working_paste import views as views
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_structure_clipboard import OMe, _open, _paste


@pytest.mark.parametrize("paste", [False, True], ids=["open", "paste"])
def test_native_sprout_saves_after_undo_and_redo(views, tmp_path, paste):
    source, target = views
    if paste:
        _open(source, NATIVE)
        assert _paste(target, _copy(source))
    else:
        _open(target, NATIVE)
    session = target.services.canvas_document_session_service
    history = target.services.history_service
    path = str(tmp_path / "sprout.cdxml")
    before = session.snapshot_state()
    assert _grow(target, 2, "sprout") is not None
    after = session.snapshot_state()
    assert len(after["model"]["bonds"]) == len(before["model"]["bonds"]) + 1
    assert not session.save_to_file(path)
    history.undo()
    assert session.snapshot_state() == before
    assert not session.save_to_file(path)
    history.redo()
    assert session.snapshot_state() == after
    assert not session.save_to_file(path)


def _grow(view, atom_id, tool):
    builder = view.services.structure_build_service
    start = builder.atom_point(atom_id)
    if tool == "draw":
        return builder.add_bond_between_points(
            start, start + QPointF(40, 0), "single", 1
        )
    if tool == "sprout":
        return builder.sprout_bond_from_atom(atom_id, style="single", order=1)
    if tool == "acetyl":
        return builder.sprout_acetyl_from_atom(atom_id)
    if tool == "benzene":
        return builder.sprout_benzene_from_atom(atom_id)
    if tool == "ring":
        return builder.sprout_regular_ring_from_atom(atom_id, 6)
    request = TemplateInsertRequest(6, (start.x(), start.y()), atom_id=atom_id)
    plan = plan_template_commit(request)
    resolution = TemplateGeometryResolverService(view).resolve_insert(request, plan)
    return apply_template_commit_resolution(view, request, plan, resolution)


@pytest.mark.parametrize(
    "tool", ["draw", "sprout", "acetyl", "benzene", "ring", "template"]
)
@pytest.mark.parametrize("raw", [OMe, _carbon_bond("O", "8", "1")], ids=["OMe", "OH"])
def test_growth_after_paste_checks_completed_edit_once(views, tmp_path, tool, raw):
    source, target = views
    _open(source, raw)
    assert _paste(target, _copy(source))
    atom_id = max(target.model.atoms, key=lambda i: target.model.atoms[i].x)
    session = target.services.canvas_document_session_service
    history = target.services.history_service
    before = session.snapshot_state()
    commands = tuple(history.state.history)
    errors = []
    target.runtime_state.callback_state.error = errors.append

    with patch(
        "chemvas.ui.export.cdxml_document_writer.prepare_native_page",
        wraps=prepare_native_page,
    ) as check:
        result = _grow(target, atom_id, tool)
    check.assert_called_once()
    after = session.snapshot_state()
    if raw == OMe or errors:
        # Paint overlap at the hydroxyl depends on the host font metrics.
        assert not result
        assert len(errors) == 1
        assert "Cannot save this" in errors[0]
        if raw == OMe:
            assert "edit was cancelled" in errors[0]
            assert "undo" not in errors[0]
        else:
            assert "paint order" in errors[0]
        assert after == before
        assert tuple(history.state.history) == commands
    else:
        assert len(target.model.atoms) > 2
        assert len(history.state.history) == len(commands) + 1
    assert not session.save_to_file(str(tmp_path / "growth.cdxml"))
    history.undo()
    if errors:
        assert not target.model.atoms
    else:
        assert session.snapshot_state() == before
    history.redo()
    assert session.snapshot_state() == after
    assert not session.save_to_file(str(tmp_path / "growth.cdxml"))


@pytest.mark.parametrize(
    "tool", ["draw", "sprout", "acetyl", "benzene", "ring", "template"]
)
def test_ordinary_growth_is_one_undoable_edit(views, tmp_path, tool):
    _, target = views
    builder = target.services.structure_build_service
    first = builder.add_bond_between_points(
        QPointF(50, 50), QPointF(90, 50), "single", 1
    )
    assert first is not None
    session = target.services.canvas_document_session_service
    before = session.snapshot_state()
    _grow(target, first[1], tool)
    assert len(target.model.atoms) > 2
    after = session.snapshot_state()
    assert not session.save_to_file(str(tmp_path / "ordinary.cdxml"))
    history = target.services.history_service
    history.undo()
    assert session.snapshot_state() == before
    history.redo()
    assert session.snapshot_state() == after
