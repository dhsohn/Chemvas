"""Finished 3D and 2D gestures refuse geometry the CDXML save cannot write."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPointF

from tests.test_mixed_working_paste import views as views
from tests.test_native_direct_edits import _Probe
from tests.test_native_structure_clipboard import _open

REASON = "Native coordinate transform exceeds limits."


def _bond_document(first: str, second: str) -> bytes:
    return (
        '<CDXML><page id="1" BoundingBox="0 0 400 200"><fragment id="2">'
        f'<n id="3" p="{first}"/><n id="4" p="{second}"/>'
        '<b id="5" B="3" E="4"/></fragment></page></CDXML>'
    ).encode()


AT_LIMIT = _bond_document("999800 100", "999999 100")
INSIDE = _bond_document("100 100", "299 100")


def _rotate_3d(view):
    controller = view.services.selection_rotation_controller
    assert controller.begin_selection_3d_rotation()
    controller.update_selection_3d_rotation(-40, 0)
    controller.end_selection_3d_rotation()


def _drag_2d(view):
    view.services.tool_mode_controller.set_tool("move")
    tool = view.services.tool_controller.active
    assert tool._begin_selection_drag(set(view.model.atoms), [], QPointF())
    tool._apply_drag_delta(QPointF(100, 0))
    tool._commit_selection_drag()
    assert not tool.has_active_gesture


def _menu_move(view):
    transforms = view.services.scene_transform_controller
    assert not transforms.translate_selected_items(100, 0)


@pytest.mark.parametrize("edit", [_rotate_3d, _drag_2d, _menu_move])
def test_unsavable_transform_restores_document_and_history(views, edit):
    view = views[0]
    _open(view, AT_LIMIT)
    # Leave a redo entry behind: a refusal must not clear it.
    assert view.services.scene_transform_controller.translate_selected_items(-10, 0)
    view.services.history_service.undo()
    assert view.services.history_service.state.redo_stack
    view.services.selection.select_all()
    probe = _Probe(view)

    edit(view)

    probe.refused(REASON)


def test_refused_3d_rotation_closes_the_gesture(views, tmp_path):
    view = views[0]
    session = _open(view, AT_LIMIT)
    probe = _Probe(view)

    _rotate_3d(view)

    probe.refused(REASON)
    rotation = view.runtime_state.rotation_state
    assert not rotation.atom_ids
    assert rotation.selection_ids is None
    assert not session.save_to_file(str(tmp_path / "restored.cdxml"))
    # A leftover preview transaction would make this begin raise.
    controller = view.services.selection_rotation_controller
    assert controller.begin_selection_3d_rotation()
    controller.cancel_selection_3d_rotation()


def test_savable_3d_rotation_commits_one_reversible_entry(views):
    view = views[0]
    _open(view, INSIDE)
    probe = _Probe(view)

    _rotate_3d(view)

    probe.committed()
