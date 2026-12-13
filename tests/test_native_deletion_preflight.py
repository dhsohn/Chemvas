"""Cut, Delete and the eraser share one native ordering preflight.

Ordinary elemental BondOrdering may still be cleaned up by the writer. A
surviving fragment BondOrdering, circular order or crossing reference is
refused for the whole selection before any object or the clipboard changes.
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from copy import deepcopy
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chemvas.features.cdxml_document import parse_cdxml_document
from chemvas.features.cdxml_native_writer import update_native_document
from chemvas.ui.canvas.canvas_atom_graphics_state import visible_atom_item_for
from chemvas.ui.canvas.input_view_access import set_zoom_for
from chemvas.ui.scene.scene_clipboard_controller import SceneClipboardController
from chemvas.ui.selection.selection_queries import selected_ids_for
from tests.canvas_factory import build_canvas_view
from tests.test_cdxml_stereo_descriptors import NATIVE
from tests.test_native_bond_clipboard import RAW
from tests.test_native_structure_clipboard import OMe

_WARNING = "chemvas.ui.scene.scene_clipboard_controller.QMessageBox.warning"
UNGROUPED_OME = (
    OMe.replace(b'<group id="2">', b"")
    .replace(b"</group>", b"")
    .replace(
        b'<n id="5" p="70 60" NodeType="Fragment">',
        b'<n id="5" p="70 60" NodeType="Fragment" BondOrdering="12">',
    )
    .replace(b'<fragment id="6">', b'<fragment id="6" ConnectionOrder="9">')
)
CROSSING = RAW.replace(b'BondCircularOrdering="20 22 23"', b'CrossingBonds="20"')


@pytest.fixture
def canvas():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    view = build_canvas_view()
    view.resize(800, 600)
    view.show()
    app.processEvents()
    yield view
    view.close()
    view.deleteLater()
    app.processEvents()


def _open(view, raw: bytes):
    service = view.services.canvas_document_session_service
    service.apply_state(parse_cdxml_document(raw).state)
    view.services.selection.clear()
    return service


def _native_atom(view, native: str) -> int:
    mapping = view.runtime_state.document_metadata_state.cdxml_source["atoms"]
    return next(int(key) for key, value in mapping.items() if value == native)


def _native_bond(view, native: str) -> int:
    mapping = view.runtime_state.document_metadata_state.cdxml_source["bonds"]
    pair = next(key for key, value in mapping.items() if value == native)
    ends = {int(part) for part in pair.split(":")}
    return next(
        index
        for index, bond in enumerate(view.model.bonds)
        if bond is not None and {bond.a, bond.b} == ends
    )


def _depth(view) -> tuple[int, int]:
    state = view.services.history_service.state
    return len(state.history), len(state.redo_stack)


def _select(view, atoms=(), bonds=()):
    view.services.selection.restore_ids(set(atoms), set(bonds))
    QApplication.processEvents()


def _press_delete(view) -> None:
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Delete)
    QApplication.processEvents()


def _erase_atom(view, atom_id: int) -> None:
    item = visible_atom_item_for(view, atom_id)
    assert item is not None and item.data(0) == "atom"
    center = item.sceneBoundingRect().center()
    view.services.selection.clear()
    set_zoom_for(view, 8)
    view.centerOn(center)
    QApplication.processEvents()
    # Cocoa may draw a hover indicator above the centred target.
    view.services.hover.clear_hover_highlight()
    pos = view.mapFromScene(center)
    hit = view.itemAt(pos)
    owner = hit
    while owner is not None and owner.data(0) != "atom":
        owner = owner.parentItem()
    assert owner is not None and owner.data(1) == atom_id
    view.services.tool_mode_controller.set_tool("delete")
    QTest.mouseClick(
        view.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        pos,
    )
    QApplication.processEvents()


def _watch(view) -> list[str]:
    messages: list[str] = []
    view.runtime_state.callback_state.error = messages.append
    return messages


def _save(session, tmp_path, name: str) -> ET.Element:
    path = tmp_path / name
    assert not session.save_to_file(str(path))
    return ET.fromstring(path.read_bytes())


def test_writer_rejects_ungrouped_ome_atom_0_removal():
    assert b"<group" not in UNGROUPED_OME
    assert b'BondOrdering="12"' in UNGROUPED_OME
    assert b'ConnectionOrder="9"' in UNGROUPED_OME
    state = parse_cdxml_document(UNGROUPED_OME).state
    assert 0 in state["model"]["atoms"]
    state["model"]["bonds"] = [
        bond for bond in state["model"]["bonds"] if 0 not in (bond["a"], bond["b"])
    ]
    del state["model"]["atoms"][0]
    with pytest.raises(ValueError, match=r"n\.BondOrdering"):
        update_native_document(state)


@pytest.mark.parametrize("route", ["cut", "delete", "atom", "eraser"])
def test_ungrouped_ome_atom_0_is_refused_intact(canvas, tmp_path, route):
    session = _open(canvas, UNGROUPED_OME)
    assert "groups" not in session.snapshot_state()
    assert _native_atom(canvas, "4") == 0
    before = session.snapshot_state()
    depth = _depth(canvas)
    messages = _watch(canvas)
    _select(canvas, {0})
    assert selected_ids_for(canvas) == ({0}, set())
    if route == "cut":
        assert (
            canvas.services.scene_clipboard_controller.selection_payload_for_clipboard()
        )
    board = Mock()
    with (
        patch.object(SceneClipboardController, "_clipboard", lambda _self: board),
        patch(_WARNING) as warning,
    ):
        if route == "cut":
            QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Cut))
        elif route == "delete":
            _press_delete(canvas)
        elif route == "atom":
            assert canvas.services.scene_delete_controller.delete_atom(0) is None
        else:
            _erase_atom(canvas, 0)
        QApplication.processEvents()
    assert session.snapshot_state() == before
    assert _depth(canvas) == depth
    root = _save(session, tmp_path, "kept.cdxml")
    assert root.find(".//n[@BondOrdering]").get("BondOrdering") == "12"
    assert root.find(".//fragment[@ConnectionOrder]").get("ConnectionOrder") == "9"
    if route == "cut":
        warning.assert_called_once()
        assert "n.BondOrdering" in warning.call_args.args[2]
        board.setMimeData.assert_not_called()
    else:
        warning.assert_not_called()
        board.setMimeData.assert_not_called()
        assert messages and "n.BondOrdering" in messages[-1]


def test_unsupported_attachment_order_cut_keeps_definition(canvas):
    session = _open(canvas, UNGROUPED_OME)
    before = session.snapshot_state()
    canvas.services.selection.select_all()
    board = Mock()
    with (
        patch.object(SceneClipboardController, "_clipboard", lambda _self: board),
        patch(_WARNING) as warning,
    ):
        QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Cut))
    assert "contracted atom" in warning.call_args.args[2]
    board.setMimeData.assert_not_called()
    assert session.snapshot_state() == before


def test_ungrouped_ome_whole_delete_and_undo(canvas, tmp_path):
    session = _open(canvas, UNGROUPED_OME)
    original = session.snapshot_state()
    canvas.services.selection.select_all()
    assert canvas.services.scene_delete_controller.delete_selected_items()
    assert not canvas.model.atoms
    root = _save(session, tmp_path, "cut.cdxml")
    assert root.find(".//n[@BondOrdering]") is None
    canvas.services.history_service.undo()
    assert session.snapshot_state() == original
    restored = _save(session, tmp_path, "restored.cdxml")
    assert restored.find(".//n[@BondOrdering]").get("BondOrdering") == "12"
    assert restored.find(".//fragment[@ConnectionOrder]").get("ConnectionOrder") == "9"


def test_ungrouped_ome_fragment_delete_drops_ordering_and_saves(canvas, tmp_path):
    session = _open(canvas, UNGROUPED_OME)
    fragment = _native_atom(canvas, "5")
    before = session.snapshot_state()
    assert canvas.services.scene_delete_controller.delete_atom(fragment) is not None
    assert fragment not in canvas.model.atoms
    root = _save(session, tmp_path, "fragment.cdxml")
    assert root.find(".//n[@BondOrdering]") is None
    assert root.find(".//fragment[@ConnectionOrder]") is None
    canvas.services.history_service.undo()
    assert session.snapshot_state() == before


@pytest.mark.parametrize(
    ("raw", "label"),
    [(RAW, "b.BondCircularOrdering"), (CROSSING, "b.CrossingBonds")],
)
@pytest.mark.parametrize("route", ["delete", "atom", "eraser", "bond"])
def test_raw_endpoint_1_deletion_refuses(canvas, raw, label, route):
    session = _open(canvas, raw)
    assert _native_atom(canvas, "11") == 1
    before = session.snapshot_state()
    depth = _depth(canvas)
    messages = _watch(canvas)
    referenced = _native_bond(canvas, "20")
    if route == "bond":
        _select(canvas, bonds={referenced})
        assert selected_ids_for(canvas)[1] == {referenced}
        _press_delete(canvas)
    elif route == "delete":
        _select(canvas, {1})
        assert selected_ids_for(canvas)[0] == {1}
        _press_delete(canvas)
    elif route == "atom":
        assert canvas.services.scene_delete_controller.delete_atom(1) is None
    else:
        _erase_atom(canvas, 1)
    assert session.snapshot_state() == before
    assert _depth(canvas) == depth
    assert messages and label in messages[-1]
    assert len(canvas.model.atoms) == len(before["model"]["atoms"])


def test_raw_partial_selection_keeps_every_atom(canvas):
    session = _open(canvas, RAW)
    other = _native_atom(canvas, "30")
    before = session.snapshot_state()
    depth = _depth(canvas)
    _select(canvas, {1, other})
    assert selected_ids_for(canvas)[0] == {1, other}
    assert canvas.services.scene_delete_controller.delete_selected_items() is False
    assert session.snapshot_state() == before
    assert _depth(canvas) == depth
    assert {1, other} <= set(canvas.model.atoms)


def test_raw_owner_with_endpoint_deletes_as_one_selection(canvas, tmp_path):
    session = _open(canvas, RAW)
    owner_atoms = {
        _native_atom(canvas, "10"),
        _native_atom(canvas, "11"),
        _native_atom(canvas, "12"),
    }
    before = session.snapshot_state()
    _select(canvas, owner_atoms)
    assert canvas.services.scene_delete_controller.delete_selected_items() is True
    assert owner_atoms.isdisjoint(canvas.model.atoms)
    root = _save(session, tmp_path, "together.cdxml")
    assert root.find(".//b[@BondCircularOrdering]") is None
    canvas.services.history_service.undo()
    assert session.snapshot_state() == before


def test_raw_owner_bond_deletion_is_saved(canvas, tmp_path):
    session = _open(canvas, RAW)
    owner = _native_bond(canvas, "21")
    ends = {_native_atom(canvas, "10"), _native_atom(canvas, "12")}
    _select(canvas, bonds={owner})
    assert selected_ids_for(canvas)[1] == {owner}
    _press_delete(canvas)
    assert all(bond is None or {bond.a, bond.b} != ends for bond in canvas.model.bonds)
    root = _save(session, tmp_path, "owner.cdxml")
    assert root.find(".//b[@BondCircularOrdering]") is None


def test_elemental_endpoint_delete_lets_the_writer_drop_coordination(canvas, tmp_path):
    session = _open(canvas, NATIVE)
    assert _native_atom(canvas, "11") == 1
    before = deepcopy(session.snapshot_state())
    _select(canvas, {1})
    _press_delete(canvas)
    assert 1 not in canvas.model.atoms
    root = _save(session, tmp_path, "element.cdxml")
    center = root.find('.//n[@id="10"]')
    neighbor = root.find('.//n[@id="12"]')
    assert center is not None and "BondOrdering" not in center.attrib
    assert neighbor is not None and neighbor.get("BondOrdering") == "21 23 0 0"
    canvas.services.history_service.undo()
    assert session.snapshot_state() == before
