"""Shift+drag zig-zag chains with the single bond tool."""

from __future__ import annotations

import itertools
import math
from types import SimpleNamespace
from unittest import mock

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
)

from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.shell.palette import PALETTE
from chemvas.ui.tools import bond_tool as bond_tool_module
from chemvas.ui.tools.bond_tool import BondTool
from chemvas.ui.tools.bond_tool_logic import (
    CHAIN_MAX_BONDS,
    chain_anchor_neighbor,
    is_chain_bond_style,
    zigzag_chain,
)
from tests.canvas_factory import build_canvas_view

BOND = 20.0


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def _length(a, b) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _angle_at(prev, mid, nxt) -> float:
    ax, ay = prev[0] - mid[0], prev[1] - mid[1]
    bx, by = nxt[0] - mid[0], nxt[1] - mid[1]
    cos = (ax * bx + ay * by) / (math.hypot(ax, ay) * math.hypot(bx, by))
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


# -- geometry ---------------------------------------------------------------


def test_zigzag_chain_uses_standard_bond_length_and_120_degree_angles() -> None:
    chain = zigzag_chain((0.0, 0.0), (100.0, 0.0), bond_length=BOND, snap_angle_step=30)

    assert chain is not None
    assert chain.bond_count == 6
    assert chain.points[0] == (0.0, 0.0)
    for a, b in zip(chain.points, chain.points[1:], strict=False):
        assert _length(a, b) == pytest.approx(BOND)
    for prev, mid, nxt in zip(
        chain.points, chain.points[1:], chain.points[2:], strict=False
    ):
        assert _angle_at(prev, mid, nxt) == pytest.approx(120.0)
    assert chain.axis_end == pytest.approx((6 * BOND * math.cos(math.radians(30)), 0))


def test_zigzag_chain_count_follows_drag_distance_within_bounds() -> None:
    short = zigzag_chain((0.0, 0.0), (1.0, 0.0), bond_length=BOND, snap_angle_step=30)
    far = zigzag_chain((0.0, 0.0), (1e5, 0.0), bond_length=BOND, snap_angle_step=30)

    assert short is not None and short.bond_count == 1
    assert far is not None and far.bond_count == CHAIN_MAX_BONDS
    assert (
        zigzag_chain((5.0, 5.0), (5.0, 5.0), bond_length=BOND, snap_angle_step=30)
        is None
    )


def test_zigzag_chain_snaps_its_axis_like_a_single_bond() -> None:
    chain = zigzag_chain((0.0, 0.0), (50.0, 30.0), bond_length=BOND, snap_angle_step=0)

    assert chain is not None
    axis = math.degrees(math.atan2(chain.axis_end[1], chain.axis_end[0]))
    assert axis == pytest.approx(30.0)


def test_zigzag_chain_first_bond_leans_toward_the_pointer_side() -> None:
    up = zigzag_chain((0.0, 0.0), (100.0, -8.0), bond_length=BOND, snap_angle_step=30)
    down = zigzag_chain((0.0, 0.0), (100.0, 8.0), bond_length=BOND, snap_angle_step=30)
    level = zigzag_chain((0.0, 0.0), (100.0, 0), bond_length=BOND, snap_angle_step=30)

    assert up is not None and up.points[1][1] == pytest.approx(-BOND / 2)
    assert down is not None and down.points[1][1] == pytest.approx(BOND / 2)
    assert level is not None and level.points[1][1] == pytest.approx(-BOND / 2)


def test_zigzag_chain_continues_a_terminal_anchor_unless_pointer_overrides() -> None:
    neighbour = (-BOND * math.cos(math.radians(30)), BOND / 2)

    continued = zigzag_chain(
        (0.0, 0.0),
        (100.0, 0.0),
        bond_length=BOND,
        snap_angle_step=30,
        anchor_neighbor=neighbour,
    )
    overridden = zigzag_chain(
        (0.0, 0.0),
        (100.0, -8.0),
        bond_length=BOND,
        snap_angle_step=30,
        anchor_neighbor=neighbour,
    )

    assert continued is not None
    bend = _angle_at(neighbour, continued.points[0], continued.points[1])
    assert bend == pytest.approx(120.0)
    assert overridden is not None
    assert overridden.points[1][1] == pytest.approx(-BOND / 2)


def test_chain_anchor_neighbor_only_reports_terminal_atoms() -> None:
    model = MoleculeModel(
        atoms={0: Atom("C", 0.0, 0.0), 1: Atom("C", 3.0, 4.0), 2: Atom("C", 9, 9)},
        bonds=[Bond(0, 1, 1), None],
    )

    assert chain_anchor_neighbor(model, 0) == (3.0, 4.0)
    assert chain_anchor_neighbor(model, 2) is None
    assert chain_anchor_neighbor(model, None) is None
    assert chain_anchor_neighbor(model, 7) is None
    model.bonds.append(Bond(1, 2, 1))
    assert chain_anchor_neighbor(model, 1) is None


def test_only_the_plain_single_bond_draws_chains() -> None:
    assert is_chain_bond_style("single", 1)
    assert not is_chain_bond_style("wedge", 1)
    assert not is_chain_bond_style("double", 2)


# -- recorded build on a real canvas ------------------------------------------


@pytest.fixture
def canvas(app):
    view = build_canvas_view()
    yield view
    view.services.canvas_scene_reset_service.clear_scene()
    view.close()


def _document(canvas):
    return canvas.services.canvas_document_session_service.snapshot_state()


def _chain_points(canvas, start, end):
    chain = zigzag_chain(
        start,
        end,
        bond_length=canvas.renderer.style.bond_length_px,
        snap_angle_step=30,
    )
    assert chain is not None
    return [QPointF(x, y) for x, y in chain.points]


def test_bond_chain_commits_as_one_undo_step_and_round_trips(canvas) -> None:
    history = canvas.services.history_service
    before = _document(canvas)
    points = _chain_points(canvas, (0.0, 0.0), (200.0, 0.0))

    atom_ids = canvas.services.structure_build_service.add_bond_chain(
        points, "single", 1
    )

    assert atom_ids is not None and len(atom_ids) == len(points)
    assert len(canvas.model.atoms) == len(points)
    live = [bond for bond in canvas.model.bonds if bond is not None]
    assert [(bond.a, bond.b, bond.order, bond.style) for bond in live] == [
        (a, b, 1, "single") for a, b in itertools.pairwise(atom_ids)
    ]
    assert len(history.state.history) == 1
    after = _document(canvas)
    history.undo()
    assert _document(canvas) == before
    history.redo()
    assert _document(canvas) == after


def test_bond_chain_anchors_on_an_existing_atom(canvas) -> None:
    anchor = canvas.model.add_atom("C", 0.0, 0.0)
    canvas.services.structure_build_service.render_model()
    points = _chain_points(canvas, (0.0, 0.0), (120.0, 0.0))

    atom_ids = canvas.services.structure_build_service.add_bond_chain(
        points, "single", 1
    )

    assert atom_ids is not None and atom_ids[0] == anchor
    assert len(canvas.model.atoms) == len(points)


def test_bond_chain_refuses_to_retrace_an_existing_bond(canvas) -> None:
    length = canvas.renderer.style.bond_length_px
    canvas.model.add_atom("C", 0.0, 0.0)
    canvas.model.add_atom("C", length, 0.0)
    canvas.model.add_bond(0, 1, 1)
    canvas.services.structure_build_service.render_model()
    before = _document(canvas)
    history_before = tuple(canvas.services.history_service.state.history)

    with mock.patch(
        "chemvas.ui.molecule.structure_bond_build_service.notify_error_for"
    ) as notify:
        result = canvas.services.structure_build_service.add_bond_chain(
            [QPointF(0.0, 0.0), QPointF(length, 0.0)], "single", 1
        )

    assert result is None
    notify.assert_called_once()
    assert _document(canvas) == before
    assert tuple(canvas.services.history_service.state.history) == history_before


# -- the bond tool gesture ----------------------------------------------------


class _Event:
    def __init__(
        self,
        x: float,
        y: float,
        *,
        shift: bool,
        button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    ) -> None:
        self.pos = QPointF(x, y)
        self._button = button
        self._modifiers = (
            Qt.KeyboardModifier.ShiftModifier
            if shift
            else Qt.KeyboardModifier.NoModifier
        )

    def button(self):
        return self._button

    def position(self):
        return self.pos

    def modifiers(self):
        return self._modifiers


def _tool(style: str = "single", order: int = 1):
    scene = QGraphicsScene()
    settings = SimpleNamespace(
        active_bond_style=style, active_bond_order=order, snap_angle_step=30
    )
    canvas = SimpleNamespace(
        model=MoleculeModel(),
        renderer=SimpleNamespace(style=SimpleNamespace(bond_length_px=BOND)),
        runtime_state=SimpleNamespace(
            tool_settings_state=settings,
            selection_state=SimpleNamespace(selected_notes=[]),
            hover_preview_state=SimpleNamespace(bond_id=None),
        ),
        scene=lambda: scene,
        viewport=lambda: SimpleNamespace(update=lambda: None),
    )
    context = SimpleNamespace(
        scene_pos_from_event=lambda event: QPointF(event.pos),
        find_atom_near=lambda *_args: None,
        find_bond_near=lambda *_args: None,
        item_at_scene_pos=lambda _pos: None,
        preferred_structure_item_at_scene_pos=lambda _pos: None,
    )
    return BondTool(canvas, context=context), scene


def _segment_items(_canvas, start, end, *_ids):
    return [QGraphicsLineItem(start.x(), start.y(), end.x(), end.y())]


def _add_items(canvas, items):
    for item in items:
        canvas.scene().addItem(item)
    return items


@pytest.fixture
def patched_tool(app):
    with (
        mock.patch.object(
            bond_tool_module, "scene_selected_items_for", return_value=[]
        ),
        mock.patch.object(
            bond_tool_module,
            "build_bond_preview_items_for",
            side_effect=_segment_items,
        ),
        mock.patch.object(
            bond_tool_module, "add_bond_preview_items_for", side_effect=_add_items
        ),
        mock.patch.object(
            bond_tool_module, "update_bond_preview_items_for", return_value=True
        ),
        mock.patch.object(bond_tool_module, "add_bond_chain_for") as add_chain,
        mock.patch.object(bond_tool_module, "add_bond_between_points_for") as add_one,
    ):
        yield SimpleNamespace(add_chain=add_chain, add_one=add_one)


def _labels(scene) -> list[str]:
    return [
        item.text()
        for item in scene.items()
        if isinstance(item, QGraphicsSimpleTextItem)
    ]


def test_shift_drag_previews_live_count_and_commits_one_chain(patched_tool) -> None:
    tool, scene = _tool()

    tool.on_mouse_press(_Event(0.0, 0.0, shift=True))
    tool.on_mouse_move(_Event(60.0, 0.0, shift=True))
    assert _labels(scene) == ["3"]
    assert tool.angle_guide is not None
    tool.on_mouse_move(_Event(100.0, 0.0, shift=True))
    assert _labels(scene) == ["6"]
    assert sum(isinstance(i, QGraphicsLineItem) for i in scene.items()) == 6

    tool.on_mouse_release(_Event(100.0, 0.0, shift=True))

    patched_tool.add_one.assert_not_called()
    patched_tool.add_chain.assert_called_once()
    _canvas, points, style, order = patched_tool.add_chain.call_args.args
    assert (len(points), style, order) == (7, "single", 1)
    assert scene.items() == []
    assert tool.angle_guide is None
    assert not tool.has_active_gesture


def test_chain_count_is_a_badge_styled_like_the_angle_badge(patched_tool) -> None:
    tool, scene = _tool()

    tool.on_mouse_press(_Event(0.0, 0.0, shift=True))
    tool.on_mouse_move(_Event(60.0, 0.0, shift=True))
    (text,) = [i for i in scene.items() if isinstance(i, QGraphicsSimpleTextItem)]
    assert text.brush().color().name() == PALETTE["checked_text"]
    assert text.font().pixelSize() == 10
    badge = text.parentItem()
    assert isinstance(badge, QGraphicsPathItem)
    assert badge.brush().color().name() == PALETTE["checked_bg"]
    assert badge.pen().color().name() == PALETTE["checked_border"]
    assert badge.flags() & QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations
    assert badge.boundingRect().contains(text.mapToParent(text.boundingRect().center()))

    tool.on_mouse_release(_Event(60.0, 0.0, shift=True))
    assert scene.items() == []


def test_cancelled_chain_leaves_no_preview_or_document_change(patched_tool) -> None:
    tool, scene = _tool()

    tool.on_mouse_press(_Event(0.0, 0.0, shift=True))
    tool.on_mouse_move(_Event(100.0, 0.0, shift=True))
    assert scene.items()
    tool.deactivate()

    assert scene.items() == []
    assert tool.angle_guide is None
    assert not tool.has_active_gesture
    patched_tool.add_chain.assert_not_called()
    patched_tool.add_one.assert_not_called()


@pytest.mark.parametrize("shift", [True, False])
def test_other_button_release_mid_drag_does_not_commit_the_gesture(
    patched_tool, shift
) -> None:
    tool, scene = _tool()

    tool.on_mouse_press(_Event(0.0, 0.0, shift=shift))
    tool.on_mouse_move(_Event(100.0, 0.0, shift=shift))
    preview = scene.items()
    assert preview

    for button in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
        handled = tool.on_mouse_release(_Event(100.0, 0.0, shift=shift, button=button))
        assert handled is False

    patched_tool.add_chain.assert_not_called()
    patched_tool.add_one.assert_not_called()
    assert tool.has_active_gesture
    assert scene.items()

    # The left release that began the gesture still finishes it.
    assert tool.on_mouse_release(_Event(100.0, 0.0, shift=shift))
    assert not tool.has_active_gesture
    assert patched_tool.add_chain.call_count == (1 if shift else 0)
    assert patched_tool.add_one.call_count == (0 if shift else 1)


def test_releasing_shift_mid_drag_returns_to_a_single_bond(patched_tool) -> None:
    tool, scene = _tool()

    tool.on_mouse_press(_Event(0.0, 0.0, shift=True))
    tool.on_mouse_move(_Event(100.0, 0.0, shift=True))
    tool.on_mouse_move(_Event(100.0, 0.0, shift=False))
    assert _labels(scene) == []
    tool.on_mouse_release(_Event(100.0, 0.0, shift=False))

    patched_tool.add_chain.assert_not_called()
    patched_tool.add_one.assert_called_once()


def test_shift_drag_can_finish_after_only_a_click_sized_move(patched_tool) -> None:
    tool, scene = _tool()
    tool.on_mouse_press(_Event(0.0, 0.0, shift=True))
    tool.on_mouse_move(_Event(0.0, 0.5, shift=True))
    assert _labels(scene) == []
    tool.on_mouse_release(_Event(100.0, 0.0, shift=True))
    patched_tool.add_chain.assert_called_once()
    patched_tool.add_one.assert_not_called()
    assert scene.items() == []


def test_shift_click_and_non_single_styles_keep_the_bond_behaviour(
    patched_tool,
) -> None:
    tool, _scene = _tool()
    with mock.patch.object(
        bond_tool_module,
        "default_bond_endpoint_for",
        return_value=QPointF(BOND, 0.0),
    ):
        tool.on_mouse_press(_Event(0.0, 0.0, shift=True))
        tool.on_mouse_release(_Event(0.0, 0.0, shift=True))
    wedge, wedge_scene = _tool("wedge", 1)
    wedge.on_mouse_press(_Event(0.0, 0.0, shift=True))
    wedge.on_mouse_move(_Event(100.0, 0.0, shift=True))
    assert _labels(wedge_scene) == []
    wedge.on_mouse_release(_Event(100.0, 0.0, shift=True))

    patched_tool.add_chain.assert_not_called()
    assert patched_tool.add_one.call_count == 2


def test_chain_reuses_scene_items_until_snapped_geometry_changes(patched_tool):
    tool, scene = _tool()
    tool.on_mouse_press(_Event(0.0, 0.0, shift=True))
    tool.on_mouse_move(_Event(100.0, 0.0, shift=True))
    original = scene.items()
    guide = tool.angle_guide
    assert original and guide is not None
    tool.on_mouse_move(_Event(101.0, 0.0, shift=True))
    assert scene.items() == original
    assert tool.angle_guide == guide
    tool.on_mouse_move(_Event(0.0, 100.0, shift=True))
    assert scene.items() != original
    assert tool.angle_guide != guide
    tool.deactivate()
    assert not scene.items()
