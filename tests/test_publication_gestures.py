"""A publication figure built with real gestures in the real main window.

The single bond tool is chosen from the toolbar, a Shift+drag of real Qt mouse
events draws an alkyl chain, and the Wavy button draws a wavy bond.
"""

from __future__ import annotations

import dataclasses
import os
from collections import defaultdict
from typing import TYPE_CHECKING

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QCursor, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsSimpleTextItem,
    QToolBar,
    QToolButton,
)

from chemvas.bootstrap.main_window import build_main_window
from chemvas.domain.document import Atom
from chemvas.ui.canvas.sheet_setup_access import scene_pos_in_sheet_for
from chemvas.ui.window.main_window_config import BOND_MODIFIERS, BOND_ORDER_SEGMENTS
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    redo_for_window,
    set_zoom_percent_for_window,
    undo_for_window,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from PyQt6.QtWidgets import QWidget

    from chemvas.domain.document import Bond
    from chemvas.ui.canvas.canvas_view import CanvasView

# Far enough for a clear alkyl chain, far enough from it for the wavy bond.
CHAIN_DRAG_BOND_LENGTHS = 4.5
MIN_CHAIN_BONDS = 3
WAVY_DROP_BOND_LENGTHS = 3.0
WAVY_DRAG_BOND_LENGTHS = 2.0

NO_MODIFIER = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier


@pytest.fixture
def window(qt_application):
    main_window = build_main_window()
    main_window.resize(1320, 800)
    main_window.show()
    qt_application.processEvents()
    yield main_window
    document_service = main_window.services.canvas_document_service
    for canvas in main_window.tab_references.all_canvases():
        document_service.mark_clean(canvas)
    main_window.close()
    qt_application.processEvents()


# ── Toolbar and menu ─────────────────────────────────────────────────


def _tooltip(specs: Sequence[tuple[str, str, str]], label: str) -> str:
    return next(tooltip for name, _icon, tooltip in specs if name == label)


def _visible_button(window: QWidget, tooltip: str) -> QToolButton:
    matches = [
        button
        for button in window.findChildren(QToolButton)
        if button.toolTip() == tooltip and button.isVisible()
    ]
    assert len(matches) == 1, f"expected one visible {tooltip!r} button"
    assert matches[0].isEnabled()
    return matches[0]


def _choose_bond_tool(window: QWidget) -> None:
    toolbar = window.findChild(QToolBar, "topRoleToolbar")
    assert toolbar is not None
    button = toolbar.findChild(QToolButton, "toolButton_bond")
    assert button is not None
    button.click()
    QApplication.processEvents()


# ── Real mouse events on the canvas viewport ─────────────────────────


def _send_mouse(
    canvas: CanvasView,
    kind: QEvent.Type,
    scene_pos: QPointF,
    *,
    button: Qt.MouseButton,
    buttons: Qt.MouseButton,
    modifiers: Qt.KeyboardModifier,
) -> None:
    viewport = canvas.viewport()
    local = QPointF(canvas.mapFromScene(scene_pos))
    global_pos = QPointF(viewport.mapToGlobal(local.toPoint()))
    QApplication.sendEvent(
        viewport, QMouseEvent(kind, local, global_pos, button, buttons, modifiers)
    )


def _press(canvas: CanvasView, pos: QPointF, modifiers: Qt.KeyboardModifier) -> None:
    _send_mouse(
        canvas,
        QEvent.Type.MouseButtonPress,
        pos,
        button=Qt.MouseButton.LeftButton,
        buttons=Qt.MouseButton.LeftButton,
        modifiers=modifiers,
    )


def _move(canvas: CanvasView, pos: QPointF, modifiers: Qt.KeyboardModifier) -> None:
    _send_mouse(
        canvas,
        QEvent.Type.MouseMove,
        pos,
        button=Qt.MouseButton.NoButton,
        buttons=Qt.MouseButton.LeftButton,
        modifiers=modifiers,
    )


def _release(canvas: CanvasView, pos: QPointF, modifiers: Qt.KeyboardModifier) -> None:
    _send_mouse(
        canvas,
        QEvent.Type.MouseButtonRelease,
        pos,
        button=Qt.MouseButton.LeftButton,
        buttons=Qt.MouseButton.NoButton,
        modifiers=modifiers,
    )
    QApplication.processEvents()


def _drag_path(start: QPointF, end: QPointF) -> list[QPointF]:
    return [start + (end - start) * fraction for fraction in (1 / 3, 2 / 3, 1.0)]


def _require_on_sheet(canvas: CanvasView, *points: QPointF) -> None:
    for point in points:
        assert scene_pos_in_sheet_for(canvas, point), f"{point} is off the sheet"


# ── Document readers ─────────────────────────────────────────────────


def _live_bonds(canvas: CanvasView) -> list[Bond]:
    return [bond for bond in canvas.model.bonds if bond is not None]


def _bond_item_ids(canvas: CanvasView) -> set[int]:
    return set(canvas.runtime_state.bond_graphics_state.bond_items)


def _bond_length(canvas: CanvasView) -> float:
    return float(canvas.renderer.style.bond_length_px)


def _element(atom: Atom) -> object:
    """The element symbol, the first field of ``Atom("C", x, y)``."""
    return getattr(atom, dataclasses.fields(Atom)[0].name)


def _is_simple_chain(bonds: Sequence[Bond]) -> bool:
    """One connected, unbranched, acyclic path through every bonded atom."""
    neighbours: dict[int, set[int]] = defaultdict(set)
    for bond in bonds:
        neighbours[bond.a].add(bond.b)
        neighbours[bond.b].add(bond.a)
    degrees = sorted(len(others) for others in neighbours.values())
    if degrees != [1, 1, *([2] * (len(degrees) - 2))]:
        return False
    seen: set[int] = set()
    pending = [next(iter(neighbours))]
    while pending:
        atom_id = pending.pop()
        if atom_id not in seen:
            seen.add(atom_id)
            pending.extend(neighbours[atom_id])
    return len(seen) == len(neighbours) and len(bonds) == len(neighbours) - 1


# ── The workflow ─────────────────────────────────────────────────────


def _choose_single_bond(window, canvas: CanvasView) -> None:
    settings = canvas.runtime_state.tool_settings_state
    _choose_bond_tool(window)
    single = _visible_button(window, _tooltip(BOND_ORDER_SEGMENTS, "Single"))
    single.click()
    assert canvas.services.tool_controller.active.name == "bond"
    assert single.isChecked()
    assert (settings.active_bond_style, settings.active_bond_order) == ("single", 1)


def _shift_drag_chain(canvas: CanvasView, start: QPointF) -> None:
    """Shift+drag with the single bond; the document changes only on release."""
    session = canvas.services.canvas_document_session_service
    before = session.snapshot_state()
    end = start + QPointF(CHAIN_DRAG_BOND_LENGTHS * _bond_length(canvas), 0.0)
    _require_on_sheet(canvas, start, end)
    _press(canvas, start, SHIFT)
    for point in _drag_path(start, end):
        _move(canvas, point, SHIFT)
    tool = canvas.services.tool_controller.active
    assert tool.has_active_gesture
    assert tool.angle_guide is not None
    assert session.snapshot_state() == before
    _release(canvas, end, SHIFT)
    assert not tool.has_active_gesture


def _assert_carbon_chain(canvas: CanvasView) -> None:
    bonds = _live_bonds(canvas)
    assert len(bonds) >= MIN_CHAIN_BONDS
    assert len(canvas.model.atoms) == len(bonds) + 1
    assert {_element(atom) for atom in canvas.model.atoms.values()} == {"C"}
    assert {(bond.style, bond.order) for bond in bonds} == {("single", 1)}
    assert _is_simple_chain(bonds)


def _draw_wavy_bond(window, canvas: CanvasView, start: QPointF) -> int:
    """Pick Wavy in the bond options, drag a bond clear of the chain."""
    settings = canvas.runtime_state.tool_settings_state
    known = _bond_item_ids(canvas)
    _choose_bond_tool(window)
    wavy = _visible_button(window, _tooltip(BOND_MODIFIERS, "Wavy"))
    wavy.click()
    assert wavy.isChecked()
    assert canvas.services.tool_controller.active.name == "bond"
    assert (settings.active_bond_style, settings.active_bond_order) == ("wavy", 1)

    length = _bond_length(canvas)
    begin = start + QPointF(0.0, WAVY_DROP_BOND_LENGTHS * length)
    end = begin + QPointF(WAVY_DRAG_BOND_LENGTHS * length, 0.0)
    _require_on_sheet(canvas, begin, end)
    _press(canvas, begin, NO_MODIFIER)
    for point in _drag_path(begin, end):
        _move(canvas, point, NO_MODIFIER)
    _release(canvas, end, NO_MODIFIER)
    (wavy_id,) = _bond_item_ids(canvas) - known
    return wavy_id


def test_chain_and_wavy_bond_through_the_real_window(window) -> None:
    canvas = active_canvas_for_window(window)
    session = canvas.services.canvas_document_session_service
    history = canvas.services.history_service
    empty = session.snapshot_state()

    _choose_single_bond(window, canvas)
    start = canvas.mapToScene(canvas.viewport().rect().center())
    depth = len(history.state.history)
    _shift_drag_chain(canvas, start)

    # The whole chain is one undo step.
    _assert_carbon_chain(canvas)
    assert len(history.state.history) == depth + 1
    chain_state = session.snapshot_state()
    undo_for_window(window)
    assert session.snapshot_state() == empty
    assert _live_bonds(canvas) == []
    redo_for_window(window)
    assert session.snapshot_state() == chain_state
    _assert_carbon_chain(canvas)

    chain_bonds = len(_live_bonds(canvas))
    chain_atoms = len(canvas.model.atoms)
    depth = len(history.state.history)
    wavy_id = _draw_wavy_bond(window, canvas, start)
    wavy_bond = canvas.model.bond_for_id(wavy_id)
    assert wavy_bond is not None
    assert (wavy_bond.style, wavy_bond.order) == ("wavy", 1)
    assert canvas.runtime_state.bond_graphics_state.bond_items[wavy_id]
    assert len(canvas.model.atoms) == chain_atoms + 2
    assert len(_live_bonds(canvas)) == chain_bonds + 1
    assert len(history.state.history) == depth + 1


# ── Shift changes after the last mouse move ──────────────────────────


def _chain_count_labels(canvas: CanvasView) -> list[str]:
    return [
        item.text()
        for item in canvas.scene().items()
        if isinstance(item, QGraphicsSimpleTextItem) and item.text().isdigit()
    ]


@pytest.mark.parametrize("drag", [NO_MODIFIER, SHIFT])
def test_shift_key_during_bond_drag_keeps_only_the_drag_preview(
    window, monkeypatch, drag
) -> None:
    canvas = active_canvas_for_window(window)
    _choose_single_bond(window, canvas)
    start = canvas.mapToScene(canvas.viewport().rect().center())
    end = start + QPointF(CHAIN_DRAG_BOND_LENGTHS * _bond_length(canvas), 0)
    cursor = canvas.viewport().mapToGlobal(canvas.mapFromScene(end))
    monkeypatch.setattr(QCursor, "pos", lambda: cursor)
    _press(canvas, start, drag)
    _move(canvas, end, drag)
    tool = canvas.services.tool_controller.active
    guide = tool.angle_guide
    count = _chain_count_labels(canvas)
    hover = canvas.runtime_state.hover_preview_state
    assert not hover.items
    QTest.keyClick(canvas, Qt.Key.Key_Shift)
    assert not hover.items
    assert tool.angle_guide == guide
    assert _chain_count_labels(canvas) == count
    _release(canvas, end, NO_MODIFIER)
    assert len(_live_bonds(canvas)) == (int(count[0]) if drag == SHIFT else 1)
    assert hover.items


def test_shift_over_atom_during_drag_keeps_hotkey_target_without_an_extra_bond(
    window, monkeypatch
) -> None:
    canvas = active_canvas_for_window(window)
    _choose_single_bond(window, canvas)
    start = canvas.mapToScene(canvas.viewport().rect().center())
    _press(canvas, start, NO_MODIFIER)
    _release(canvas, start, NO_MODIFIER)
    atom_id, atom = next(reversed(canvas.model.atoms.items()))
    end = QPointF(atom.x, atom.y)
    cursor = canvas.viewport().mapToGlobal(canvas.mapFromScene(end))
    monkeypatch.setattr(QCursor, "pos", lambda: cursor)
    _press(canvas, end + QPointF(0, 3 * _bond_length(canvas)), NO_MODIFIER)
    _move(canvas, end, NO_MODIFIER)
    QTest.keyClick(canvas, Qt.Key.Key_Shift)
    hover = canvas.runtime_state.hover_preview_state
    assert hover.atom_id == atom_id
    assert hover.style is None
    QTest.keyClick(canvas, Qt.Key.Key_N)
    _release(canvas, end, NO_MODIFIER)
    assert _element(canvas.model.atoms[atom_id]) == "N"
    assert len(_live_bonds(canvas)) == 1


def _drag_then_release(
    canvas: CanvasView,
    start: QPointF,
    *,
    drag: Qt.KeyboardModifier,
    release: Qt.KeyboardModifier,
) -> bool:
    """Drag with ``drag``, release with ``release`` and no move in between.

    Returns whether the last live preview was a chain.
    """
    end = start + QPointF(CHAIN_DRAG_BOND_LENGTHS * _bond_length(canvas), 0.0)
    _require_on_sheet(canvas, start, end)
    _press(canvas, start, drag)
    for point in _drag_path(start, end):
        _move(canvas, point, drag)
    chain_previewed = bool(_chain_count_labels(canvas))
    _release(canvas, end, release)
    assert not canvas.services.tool_controller.active.has_active_gesture
    assert _chain_count_labels(canvas) == []
    return chain_previewed


@pytest.mark.parametrize("modifiers", [NO_MODIFIER, SHIFT])
@pytest.mark.parametrize("anchored", [False, True])
def test_bond_click_preview_matches_release_despite_jitter(
    window, modifiers, anchored
) -> None:
    canvas = active_canvas_for_window(window)
    _choose_single_bond(window, canvas)
    set_zoom_percent_for_window(window, 285)
    start = canvas.mapToScene(canvas.viewport().rect().center())
    if anchored:
        _press(canvas, start, NO_MODIFIER)
        _release(canvas, start, NO_MODIFIER)
        atom = next(reversed(canvas.model.atoms.values()))
        start = QPointF(atom.x, atom.y)
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    end = canvas.mapToScene(canvas.mapFromScene(start) + QPoint(0, 1))
    _press(canvas, start, modifiers)
    _move(canvas, end, modifiers)
    tool = canvas.services.tool_controller.active
    guide = tool.angle_guide
    count = _chain_count_labels(canvas)
    _release(canvas, end, modifiers)
    assert count == []
    assert guide is not None
    atom = next(reversed(canvas.model.atoms.values()))
    assert guide[1] == pytest.approx((atom.x, atom.y))
    assert tool.angle_guide is None
    undo_for_window(window)
    assert snapshot() == before


def test_shift_released_before_mouse_release_still_commits_the_chain(window) -> None:
    canvas = active_canvas_for_window(window)
    session = canvas.services.canvas_document_session_service
    empty = session.snapshot_state()
    _choose_single_bond(window, canvas)
    start = canvas.mapToScene(canvas.viewport().rect().center())

    assert _drag_then_release(canvas, start, drag=SHIFT, release=NO_MODIFIER)

    _assert_carbon_chain(canvas)
    undo_for_window(window)
    assert session.snapshot_state() == empty


def test_shift_pressed_before_mouse_release_still_commits_one_bond(window) -> None:
    canvas = active_canvas_for_window(window)
    session = canvas.services.canvas_document_session_service
    empty = session.snapshot_state()
    _choose_single_bond(window, canvas)
    start = canvas.mapToScene(canvas.viewport().rect().center())

    assert not _drag_then_release(canvas, start, drag=NO_MODIFIER, release=SHIFT)

    (bond,) = _live_bonds(canvas)
    assert (bond.style, bond.order) == ("single", 1)
    assert len(canvas.model.atoms) == 2
    undo_for_window(window)
    assert session.snapshot_state() == empty


@pytest.mark.parametrize("repeat_move", [False, True])
def test_stationary_chain_survives_zoom_that_moves_sheet_away_from_pointer(
    window, repeat_move
) -> None:
    canvas = active_canvas_for_window(window)
    _choose_single_bond(window, canvas)
    set_zoom_percent_for_window(window, 400)
    canvas.centerOn(0, 0)
    snapshot = canvas.services.canvas_document_session_service.snapshot_state
    before = snapshot()
    start, end = QPointF(0, 0), QPointF(125, 0)
    _require_on_sheet(canvas, start, end)
    pixel = canvas.mapFromScene(end)
    assert canvas.viewport().rect().contains(pixel)
    _press(canvas, start, SHIFT)
    _move(canvas, end, SHIFT)
    (count,) = _chain_count_labels(canvas)

    QTest.keyClick(canvas, Qt.Key.Key_F5)
    under_pointer = canvas.mapToScene(pixel)
    assert not scene_pos_in_sheet_for(canvas, under_pointer)
    if repeat_move:
        _move(canvas, under_pointer, SHIFT)
    assert _chain_count_labels(canvas) == [count]
    _release(canvas, under_pointer, NO_MODIFIER)
    assert len(_live_bonds(canvas)) == int(count)
    _assert_carbon_chain(canvas)
    after = snapshot()
    undo_for_window(window)
    assert snapshot() == before
    redo_for_window(window)
    assert snapshot() == after
