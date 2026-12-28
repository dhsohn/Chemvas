"""Live structure presentation during paste and history replay."""

from unittest.mock import patch

import pytest
from PyQt6.QtWidgets import QApplication

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.ui.canvas.sheet_setup_access import set_sheet_setup_for, sheet_rect_for
from chemvas.ui.molecule.native_atom_labels import NativeAtomLabelItem
from tests.test_native_clipboard_attributes import _carbon_bond, _copy
from tests.test_native_clipboard_attributes import views as views
from tests.test_native_structure_clipboard import OMe, _open, _paste

RAW = (
    _carbon_bond("O", "8", "0")
    .replace(b"<t><s>", b'<t p="120 100"><s size="14" face="96">')
    .replace(b'<b id="5"', b'<b id="5" Display="Bold" BoldWidth="4"')
)


@pytest.mark.parametrize(
    "raw",
    [
        RAW,
        RAW.replace(b' BoldWidth="4"', b"").replace(
            b"<CDXML>", b'<CDXML BoldWidth="4">'
        ),
    ],
)
def test_native_paste_draws_labels_and_bonds_through_history(views, raw):
    source, target = views
    _open(source, raw)
    history = target.services.history_service
    atoms = target.runtime_state.atom_graphics_state
    bonds = target.runtime_state.bond_graphics_state

    def check_live():
        (key,) = atoms.native_labels
        assert atoms.native_labels[key].runs[0][2] == 14
        item = atoms.atom_items[key]
        assert isinstance(item, NativeAtomLabelItem)
        assert item.scene() is target.scene()
        (metrics,) = bonds.native_metrics.values()
        assert metrics["bold_bond_width"] == 4
        (strip,) = bonds.bond_items[0]
        assert strip.polygon().boundingRect().height() == pytest.approx(4)
        return item

    assert _paste(target, _copy(source))
    assert check_live().isSelected()
    history.undo()
    assert not history.can_undo()
    assert not atoms.native_labels and not atoms.atom_items
    assert not bonds.native_metrics and not bonds.bond_items
    history.redo()
    check_live()
    assert not history.can_redo()


def test_paste_here_measures_the_final_native_label(views, tmp_path):
    source, target = views
    _open(source, OMe)
    payload = _copy(source)
    session = target.services.canvas_document_session_service
    before = session.snapshot_state()
    center = (100.5, 52.5)
    assert target.services.scene_clipboard_controller.paste_selection_from_clipboard(
        payload_provider=lambda: (payload, "native"), center=center
    )
    outline = target.services.selection.outline_service

    def check_position():
        point = outline.current_selection_frame_rect().center()
        assert (point.x(), point.y()) == pytest.approx(center)

    check_position()
    pasted = session.snapshot_state()
    history = target.services.history_service
    history.undo()
    assert session.snapshot_state() == before
    history.redo()
    assert session.snapshot_state() == pasted
    check_position()
    path = tmp_path / "native-here.cdxml"
    assert not session.save_to_file(str(path))
    _open(target, path.read_bytes())
    check_position()


def test_failed_native_paste_restores_existing_projections(views):
    source, target = views
    _open(source, RAW)
    session = _open(target, RAW)
    before = session.snapshot_state()
    atoms = target.runtime_state.atom_graphics_state
    bonds = target.runtime_state.bond_graphics_state
    labels, metrics = dict(atoms.native_labels), dict(bonds.native_metrics)
    (original,) = atoms.atom_items.values()
    payload = _copy(source)
    with (
        patch(
            "chemvas.ui.scene.scene_native_paste.serialize_cdxml_document",
            side_effect=RuntimeError("late failure"),
        ),
        pytest.raises(RuntimeError, match="late failure"),
    ):
        _paste(target, payload)
    assert session.snapshot_state() == before
    assert atoms.native_labels == labels and bonds.native_metrics == metrics
    assert list(atoms.atom_items.values()) == [original]
    assert original.isSelected()
    assert not target.services.history_service.can_undo()


def test_ordinary_paste_keeps_working_graphics(views):
    source, target = views
    state = parse_cdxml_document(RAW).state
    del state["cdxml_source"]
    source.services.canvas_document_session_service.apply_state(state)
    payload = _copy(source)
    assert "native_structure" not in payload
    assert _paste(target, payload)
    atoms = target.runtime_state.atom_graphics_state
    (item,) = atoms.atom_items.values()
    assert item.isSelected() and not isinstance(item, NativeAtomLabelItem)
    assert not atoms.native_labels
    assert not target.runtime_state.bond_graphics_state.native_metrics


def test_keyboard_paste_native_label_at_sheet_corner(views, tmp_path):
    source, target = views
    _open(source, OMe)
    payload = _copy(source)
    sheet = sheet_rect_for(target)
    clip = target.services.scene_clipboard_controller
    assert clip.paste_selection_from_clipboard(
        payload_provider=lambda: (payload, "native"),
        center=(sheet.right(), sheet.bottom()),
    )
    session = target.services.canvas_document_session_service
    history = target.services.history_service
    original = session.snapshot_state()
    try:
        assert clip.copy_selection_to_clipboard()
        assert clip.paste_selection_from_clipboard()
        frame = target.services.selection.outline_service.current_selection_frame_rect()
        assert sheet.contains(frame)
        positions = sorted((atom.x, atom.y) for atom in target.model.atoms.values())
        after = session.snapshot_state()
        history.undo()
        assert session.snapshot_state() == original
        history.redo()
        assert session.snapshot_state() == after
        path = tmp_path / "edge.cdxml"
        assert not session.save_to_file(str(path))
        _open(target, path.read_bytes())
        assert len(target.model.atoms) == 2 * len(source.model.atoms)
        reopened = sorted((atom.x, atom.y) for atom in target.model.atoms.values())
        for actual, expected in zip(reopened, positions, strict=True):
            assert actual == pytest.approx(expected, abs=0.01)
    finally:
        QApplication.clipboard().clear()


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("x,y", [(500, 350), (300, 225)])
def test_repeat_paste_from_larger_sheet_keeps_copies_distinct(
    views, tmp_path, side, x, y
):
    source, target = views
    set_sheet_setup_for(source, "A3", "landscape")
    set_sheet_setup_for(target, "A5", "landscape")
    sheet = sheet_rect_for(target)
    atoms = source.services.canvas_atom_mutation_service
    first = atoms.add_atom("C", side * x, side * y)
    second = atoms.add_atom("O", side * (x + 30), side * y)
    source.services.canvas_bond_mutation_service.add_bond(first, second)
    source.services.selection.select_all()
    documents = target.services.canvas_document_session_service
    history = target.services.history_service
    previous = None
    try:
        assert source.services.scene_clipboard_controller.copy_selection_to_clipboard()
        for _ in range(3):
            before = documents.snapshot_state()
            assert target.services.scene_clipboard_controller.paste_selection_from_clipboard()
            frame = (
                target.services.selection.outline_service.current_selection_frame_rect()
            )
            assert sheet.adjusted(-0.01, -0.01, 0.01, 0.01).contains(frame)
            if previous is not None:
                delta = frame.center() - previous
                assert delta.x() == pytest.approx(-18 * side)
                assert delta.y() == pytest.approx(-18 * side)
            previous = frame.center()
            pasted = documents.snapshot_state()
            history.undo()
            assert documents.snapshot_state() == before
            history.redo()
            assert documents.snapshot_state() == pasted
    finally:
        QApplication.clipboard().clear()
    positions = sorted((atom.x, atom.y) for atom in target.model.atoms.values())
    path = tmp_path / "small-sheet.cdxml"
    assert not documents.save_to_file(str(path))
    _open(target, path.read_bytes())
    assert len(target.model.atoms) == 6
    assert len(target.model.bonds) == 3
    assert sheet_rect_for(target) == sheet
    reopened = sorted((atom.x, atom.y) for atom in target.model.atoms.values())
    for actual, expected in zip(reopened, positions, strict=True):
        assert actual == pytest.approx(expected, abs=0.01)
