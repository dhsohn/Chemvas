"""Transform transactions that a native CDXML save cannot write are refused atomically.

Rotation, flip, move, alignment, distribution and bond-style edits in
``SceneTransformController`` share ``guarded_native_edit``. An unsavable native
transform rolls back document state, graphics, both history stacks and selection
before commit, while supported native transforms and working documents stay
editable.
"""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QRectF

from chemvas.features.cdxml_native_writer import update_native_document
from chemvas.ui.export.cdxml_native_text import write_native_caption
from tests.test_mixed_working_paste import views as views
from tests.test_native_caption_fonts import CAPTION
from tests.test_native_direct_edits import _nitrogen, _Probe
from tests.test_native_structure_clipboard import _open

OUTLINED_RECT = (
    '<graphic id="40" GraphicType="Rectangle" RectangleType="Plain" '
    'BoundingBox="10 10 50 60"/>'
)

# A native arrow whose superseded legacy fallback is a Rectangle instead of a
# Line opens and saves unchanged, but fails the real writer once the arrow's
# geometry is edited.
NON_LINE_FALLBACK_ARROW = (
    b'<CDXML><page id="1" BoundingBox="0 0 400 200">'
    b'<graphic id="20" GraphicType="Rectangle" RectangleType="Plain" '
    b'BoundingBox="10 10 50 40"/>'
    b'<arrow id="10" Tail3D="60 40 0" Head3D="140 90 0" ArrowheadHead="Full"/>'
    b'<graphic id="11" GraphicType="Rectangle" SupersededBy="10" '
    b'BoundingBox="60 40 140 90"/>'
    b'<graphic id="30" GraphicType="Rectangle" RectangleType="Plain" '
    b'BoundingBox="260 10 300 40"/>'
    b"</page></CDXML>"
)

HYDROXYL = (
    b'<CDXML><page id="1" BoundingBox="0 0 400 200"><fragment id="2">'
    b'<n id="3" p="100 100" Element="8" NumHydrogens="1">'
    b'<t p="100 100"><s>OH</s></t></n>'
    b'<n id="4" p="120 100"/>'
    b'<b id="5" B="3" E="4"/></fragment></page></CDXML>'
)


def _caption_raw(*, with_rect: bool = False) -> bytes:
    raw = CAPTION.format(family="Arial").encode()
    if with_rect:
        raw = raw.replace(b"</page>", OUTLINED_RECT.encode() + b"</page>")
    return raw


def _selection(view):
    return (
        frozenset(view.scene().selectedItems()),
        tuple(view.runtime_state.selection_state.selected_notes),
    )


def _seed_undo_and_redo(view, *, shape_only: bool = False) -> None:
    """Create both an undo entry and a pending redo entry via supported moves."""
    controller = view.services.scene_transform_controller
    if shape_only:
        view.services.selection.clear_note_selection()
        view.services.selection.clear_scene_selection()
        view.runtime_state.shape_items()[0].setSelected(True)
    else:
        view.services.selection.select_all()
    assert controller.translate_selected_items(2.0, 0.0)
    assert controller.translate_selected_items(2.0, 0.0)
    view.services.history_service.undo()
    view.services.selection.select_all()


def _assert_restored(
    probe: _Probe,
    selection,
    view,
    *,
    subject: str,
    reason: str,
    tmp_path,
) -> None:
    """Document, both history stacks, selection and real native save stay intact."""
    assert len(probe.errors) == 1
    assert probe.errors[0].startswith(f"Cannot save this {subject} in CDXML:")
    assert reason in probe.errors[0]
    current = probe.session.snapshot_state()
    assert current == probe.state
    assert tuple(probe.history.state.history) == probe.undo
    assert tuple(probe.history.state.redo_stack) == probe.redo
    assert _selection(view) == selection
    assert update_native_document(current, note_writer=write_native_caption)
    assert not probe.session.save_to_file(str(tmp_path / "after-refusal.cdxml"))


def _assert_committed(probe: _Probe, view, tmp_path, name: str) -> None:
    """Edit committed, is writable by the real native writer, and undoes/redoes."""
    assert not probe.errors
    after = probe.session.snapshot_state()
    assert after != probe.state
    assert len(probe.history.state.history) == len(probe.undo) + 1
    assert update_native_document(after, note_writer=write_native_caption)
    assert not probe.session.save_to_file(str(tmp_path / f"{name}.cdxml"))
    probe.history.undo()
    assert probe.session.snapshot_state() == probe.state
    probe.history.redo()
    assert probe.session.snapshot_state() == after


@pytest.mark.parametrize("with_rect", [False, True], ids=["caption", "caption+rect"])
def test_refused_native_caption_rotation_restores_state_history_and_selection(
    views, tmp_path, with_rect
):
    _source, view = views
    _open(view, _caption_raw(with_rect=with_rect))
    _seed_undo_and_redo(view)

    probe = _Probe(view)
    assert probe.undo and probe.redo
    selection = _selection(view)
    assert selection[1]
    if with_rect:
        assert selection[0]

    controller = view.services.scene_transform_controller
    controller.rotate_selected_items(30)

    _assert_restored(
        probe,
        selection,
        view,
        subject="rotation",
        reason="Rotation of native captions",
        tmp_path=tmp_path,
    )
    (note,) = view.runtime_state.scene_items_state.note_items.values()
    assert note.rotation() == 0.0

    # Refusal does not poison later supported transforms or saves.
    probe.errors.clear()
    probe.mark()
    assert controller.translate_selected_items(12.0, -4.0)
    _assert_committed(probe, view, tmp_path, "after-caption-rotation-refusal")


def test_refused_native_move_exceeding_limits_restores_everything(views, tmp_path):
    _source, view = views
    _open(view, _caption_raw(with_rect=True))
    _seed_undo_and_redo(view)

    probe = _Probe(view)
    assert probe.undo and probe.redo
    selection = _selection(view)

    changed = view.services.scene_transform_controller.translate_selected_items(
        1_000_000.0, 0.0
    )

    assert changed is False
    _assert_restored(
        probe,
        selection,
        view,
        subject="move",
        reason="exceeds limits",
        tmp_path=tmp_path,
    )


@pytest.mark.parametrize(
    ("subject", "expects_false", "invoke"),
    [
        ("rotation", False, lambda c: c.rotate_selected_items(30.0)),
        ("flip", False, lambda c: c.flip_selected_items(True)),
        ("flip", False, lambda c: c.flip_selected_items(False)),
        ("move", True, lambda c: c.translate_selected_items(10.0, 5.0)),
        ("alignment", True, lambda c: c.align_selected_items("top")),
        ("distribution", True, lambda c: c.distribute_selected_items("horizontal")),
    ],
    ids=["rotate", "flip-h", "flip-v", "move", "align", "distribute"],
)
def test_unsavable_native_transforms_are_refused_atomically(
    views, tmp_path, subject, expects_false, invoke
):
    _source, view = views
    _open(view, NON_LINE_FALLBACK_ARROW)
    _seed_undo_and_redo(view, shape_only=True)

    probe = _Probe(view)
    assert probe.undo and probe.redo
    selection = _selection(view)
    assert selection[0]

    result = invoke(view.services.scene_transform_controller)

    if expects_false:
        assert result is False
    _assert_restored(
        probe,
        selection,
        view,
        subject=subject,
        reason="Native arrow fallback is not a line",
        tmp_path=tmp_path,
    )


@pytest.mark.parametrize(
    "invoke",
    [
        lambda c: c.apply_bond_style(0, "double", 2),
        lambda c: c.cycle_bond_style(0),
    ],
    ids=["apply-bond-style", "cycle-bond-style"],
)
def test_refused_native_bond_style_transform_restores_everything(
    views, tmp_path, invoke
):
    _source, view = views
    _open(view, HYDROXYL)
    _seed_undo_and_redo(view)

    probe = _Probe(view)
    assert probe.undo and probe.redo
    selection = _selection(view)

    invoke(view.services.scene_transform_controller)

    _assert_restored(
        probe,
        selection,
        view,
        subject="bond style",
        reason="hydrogen label",
        tmp_path=tmp_path,
    )


def test_supported_native_transforms_commit_and_save(views, tmp_path):
    source, view = views
    _open(view, _caption_raw(with_rect=True))
    controller = view.services.scene_transform_controller

    probe = _Probe(view)
    assert controller.translate_selected_items(15.0, -10.0)
    _assert_committed(probe, view, tmp_path, "caption-move")

    probe.mark()
    assert controller.align_selected_items("top")
    _assert_committed(probe, view, tmp_path, "caption-align-top")

    probe.mark()
    controller.flip_selected_items(True)
    _assert_committed(probe, view, tmp_path, "caption-flip-h")

    probe.mark()
    controller.flip_selected_items(False)
    _assert_committed(probe, view, tmp_path, "caption-flip-v")

    # Supported native structure rotation also commits and writes cleanly.
    _open(source, _nitrogen(""))
    molecule_probe = _Probe(source)
    source.services.scene_transform_controller.rotate_selected_items(30.0)
    _assert_committed(molecule_probe, source, tmp_path, "molecule-rotate")


def test_working_document_transforms_still_work(views):
    view, _other = views
    decorations = view.services.scene_decoration_service
    decorations.add_shape(QRectF(10.0, 10.0, 40.0, 30.0), shape_kind="rect")
    decorations.add_shape(QRectF(260.0, 10.0, 40.0, 30.0), shape_kind="rect")
    note = view.services.scene_item_controller.create_scene_item_from_state(
        {"kind": "note", "text": "Working note", "x": 65.0, "y": 60.0}
    )
    view.services.selection.select_all()

    probe = _Probe(view)
    controller = view.services.scene_transform_controller
    assert controller.distribute_selected_items("horizontal")
    assert controller.align_selected_items("top")
    assert controller.translate_selected_items(10.0, -5.0)
    controller.flip_selected_items(True)
    controller.rotate_selected_items(30.0)

    assert not probe.errors
    assert note.rotation() == pytest.approx(30.0)
    assert len(probe.history.state.history) == len(probe.undo) + 5
