import os
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

from chemvas.ui.transactions.document import DocumentSavepoint
from tests.ring_support import seed_ring_items
from tests.runtime_services import canvas_runtime_services
from tests.runtime_state import canvas_runtime_state

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QPolygonF
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsPolygonItem,
    QGraphicsScene,
    QWidget,
)

import chemvas.ui.selection.select_tool as select_tool_module
import chemvas.ui.tools.bond_tool as bond_tool_module
import chemvas.ui.tools.move_tool as move_tool_module
from chemvas.core.model_commands import SetAtomPositionsCommand
from chemvas.domain.document import AnnotationCollection, Atom, Bond, MoleculeModel
from chemvas.features.hover import HoverState
from chemvas.ui.annotations.items import NoteItem
from chemvas.ui.annotations.state import scene_item_state_for
from chemvas.ui.canvas.canvas_atom_graphics_state import (
    CanvasAtomGraphicsState,
    set_atom_dots_for,
    set_atom_items_for,
)
from chemvas.ui.canvas.canvas_bond_graphics_state import (
    CanvasBondGraphicsState,
    set_bond_items_for,
)
from chemvas.ui.canvas.canvas_mark_registry import CanvasMarkRegistry
from chemvas.ui.canvas.canvas_scene_items_state import (
    CanvasSceneItemsState,
)
from chemvas.ui.canvas.canvas_tool_settings_state import (
    CanvasToolSettingsState,
    set_tool_setting_for,
)
from chemvas.ui.history.history_commands import (
    SetSceneGeometryCommand,
    UpdateSceneItemCommand,
)
from chemvas.ui.molecule.atom_coords_access import CanvasAtomCoords3DState
from chemvas.ui.selection.select_tool import SelectTool
from chemvas.ui.selection.selection_controller import SelectionController
from chemvas.ui.selection.selection_drag_tool import independent_selection_items
from chemvas.ui.selection.selection_state import SelectionState
from chemvas.ui.tools.bond_tool import BondTool
from chemvas.ui.tools.handle_state import CanvasHandleState
from chemvas.ui.tools.move_tool import MoveTool
from chemvas.ui.tools.perspective_tool import PerspectiveTool
from chemvas.ui.tools.preview_tools import ArrowTool, PreviewDragTool, TSBracketTool
from chemvas.ui.tools.tool_base import Tool
from chemvas.ui.tools.tool_context import ToolContext
from chemvas.ui.tools.tool_controller import ToolController
from tests.canvas_factory import build_canvas_view


def _tool_context_for(canvas):
    services = getattr(canvas, "services", None)
    graph_service = getattr(services, "graph_service", None)
    color_mutation_service = getattr(services, "canvas_color_mutation_service", None)
    tool_mode_controller = getattr(services, "tool_mode_controller", None)

    def selected_items(*, excluded_kinds):
        scene = getattr(canvas, "scene", None)
        if not callable(scene):
            return []
        return [
            item
            for item in scene().selectedItems()
            if item.data(0) not in excluded_kinds
        ]

    return ToolContext(
        canvas,
        move_controller=getattr(services, "move_controller", None),
        hit_testing_service=getattr(services, "hit_testing_service", None),
        selection_controller=getattr(services, "selection", None),
        note_controller=getattr(
            services,
            "note_controller",
            SimpleNamespace(create_text_note=mock.Mock(), begin_note_edit=mock.Mock()),
        ),
        handle_controller=getattr(
            services,
            "handle_controller",
            SimpleNamespace(update_handle_drag=mock.Mock()),
        ),
        selection_rotation_controller=getattr(
            services,
            "selection_rotation_controller",
            SimpleNamespace(
                begin_selection_3d_rotation=mock.Mock(return_value=False),
                update_selection_3d_rotation=mock.Mock(),
                end_selection_3d_rotation=mock.Mock(),
            ),
        ),
        scene_delete_controller=getattr(
            services,
            "scene_delete_controller",
            SimpleNamespace(
                delete_atom=mock.Mock(),
                delete_bond=mock.Mock(),
                delete_ring=mock.Mock(),
            ),
        ),
        scene_transform_controller=getattr(
            services,
            "scene_transform_controller",
            SimpleNamespace(
                apply_bond_style=mock.Mock(),
                cycle_bond_style=mock.Mock(),
                flip_bond_direction=mock.Mock(),
            ),
        ),
        style_controller=getattr(
            services,
            "style_controller",
            SimpleNamespace(suspend_selection_outline=mock.Mock()),
        ),
        bond_sets_for_atoms=getattr(graph_service, "bond_sets_for_atoms", None),
        color_mutation_service=color_mutation_service,
        selected_scene_items=selected_items,
        atom_symbol_provider=getattr(tool_mode_controller, "get_atom_symbol", None),
        history_service=getattr(services, "history_service", None),
        set_drag_mode=getattr(canvas, "setDragMode", None),
        rubber_band_drag_mode=getattr(
            getattr(canvas, "DragMode", None), "RubberBandDrag", None
        ),
    )


class _FakeItem:
    def __init__(self, kind=None, item_id=None, extra=None) -> None:
        self._data = {0: kind, 1: item_id}
        if extra is not None:
            self._data[2] = extra
        self.selected = False

    def data(self, key):
        if key == 3:
            return id(self)
        return self._data.get(key)

    def setData(self, key, value) -> None:
        self._data[key] = value

    def setSelected(self, selected: bool) -> None:
        self.selected = selected


class _FakeScene:
    def __init__(self) -> None:
        self.clear_selection_calls = 0
        self.selected_items = []

    def clearSelection(self) -> None:
        self.clear_selection_calls += 1
        for item in self.selected_items:
            item.setSelected(False)
        self.selected_items = []

    def selectedItems(self):
        return list(self.selected_items)


class _FakeHistoryService:
    def __init__(self, *, history=None, redo_stack=None) -> None:
        self.state = SimpleNamespace(
            history=list(history or ()),
            redo_stack=list(redo_stack or ()),
            enabled=True,
            limit=100,
            change_callback=None,
        )
        self.push_calls = []

    def push(self, command) -> None:
        self.push_calls.append(command)
        if not self.state.enabled:
            return
        self.state.history.append(command)
        if len(self.state.history) > self.state.limit:
            self.state.history.pop(0)
        self.state.redo_stack.clear()

    def notify_change(self) -> None:
        return


class _FakeEvent:
    def __init__(
        self,
        pos: QPointF | None = None,
        *,
        button=Qt.MouseButton.LeftButton,
        modifiers=Qt.KeyboardModifier.NoModifier,
    ) -> None:
        self._pos = QPointF(pos or QPointF())
        self._button = button
        self._modifiers = modifiers

    def button(self):
        return self._button

    def modifiers(self):
        return self._modifiers

    def position(self):
        return QPointF(self._pos)


class _FakeSelectCanvas:
    DragMode = SimpleNamespace(RubberBandDrag="rubber", NoDrag="none")

    def __init__(self) -> None:
        self.drag_mode = None
        self.scene_obj = _FakeScene()
        self.handle_state = CanvasHandleState()
        self.model = MoleculeModel(
            atoms={atom_id: Atom("C", float(atom_id), 0.0) for atom_id in range(1, 5)},
            bonds=[],
        )
        self.runtime_state = canvas_runtime_state(
            atom_coords_3d_state=CanvasAtomCoords3DState(),
            atom_graphics_state=CanvasAtomGraphicsState(),
            bond_graphics_state=CanvasBondGraphicsState(),
            handle_state=self.handle_state,
            mark_registry=CanvasMarkRegistry(),
            scene_items_state=CanvasSceneItemsState(),
            selection_state=SelectionState(),
        )
        set_atom_items_for(self, {})
        set_atom_dots_for(self, {})
        set_bond_items_for(self, {})
        self.snapshot = None
        self.bond_sets = ({1}, {2})
        self.item = None
        self.toggle_result = False
        self.curved_handles_shown = []
        self.clear_handles_calls = 0
        self.preferred_item = None
        self.selection_hit = False
        self.suspend_calls = []
        self.moved_atoms = []
        self.moved_items = []
        self.shift_calls = []
        self.pushed_commands = []
        self.bond_renderer = SimpleNamespace(update_bond_geometry=mock.Mock())
        self.history_service = SimpleNamespace(
            state=SimpleNamespace(
                history=[],
                redo_stack=[],
                enabled=True,
                limit=100,
                change_callback=None,
            ),
            push=self.push_command,
            notify_change=lambda: None,
        )
        self.handle_drags = []
        self.updated_outline = 0
        self.services = canvas_runtime_services(
            history_service=self.history_service,
            graph_service=SimpleNamespace(bond_sets_for_atoms=self.bond_sets_for_atoms),
            hit_testing_service=SimpleNamespace(
                scene_pos_from_event=self.scene_pos_from_event,
                item_at_event=self.item_at_event,
            ),
            selection=SimpleNamespace(
                toggle_item_selection=self.toggle_item_selection,
                clear_note_selection=mock.Mock(),
                preferred_structure_item_at_scene_pos=self.preferred_structure_item_at_scene_pos,
                selection_hit_test=self.selection_hit_test,
                select_single_structure_item=self.select_structure_for_item,
                update_selection_outline=self.refresh_selection_outline,
                shift_selection_outlines=self.shift_selection_outlines,
            ),
            move_controller=SimpleNamespace(
                move_atoms=self.move_atoms,
                move_item=self.move_item,
            ),
            style_controller=SimpleNamespace(
                suspend_selection_outline=self.suspend_selection_outline
            ),
            handle_overlay_service=SimpleNamespace(
                clear_handles=self.clear_handles,
                show_curved_handles=self.show_curved_handles,
            ),
            handle_controller=SimpleNamespace(
                update_handle_drag=self.update_handle_drag
            ),
        )

    def setDragMode(self, mode) -> None:
        self.drag_mode = mode

    def scene(self):
        return self.scene_obj

    def single_shot(self, _delay, _callback) -> None:
        # The view's timer; these tests run no event loop.
        pass

    def viewport(self):
        # The tool controller shows the active tool's cursor on the viewport.
        if not hasattr(self, "_viewport"):
            self._viewport = QWidget()
        return self._viewport

    @property
    def atom_items(self):
        return self.runtime_state.atom_graphics_state.atom_items

    @atom_items.setter
    def atom_items(self, value) -> None:
        set_atom_items_for(self, value)

    @property
    def atom_dots(self):
        return self.runtime_state.atom_graphics_state.atom_dots

    @atom_dots.setter
    def atom_dots(self, value) -> None:
        set_atom_dots_for(self, value)

    @property
    def bond_items(self):
        return self.runtime_state.bond_graphics_state.bond_items

    @bond_items.setter
    def bond_items(self, value) -> None:
        set_bond_items_for(self, value)

    def bond_sets_for_atoms(self, atom_ids):
        return self.bond_sets

    def item_at_event(self, event):
        return self.item

    def toggle_item_selection(self, item):
        return self.toggle_result

    def select_structure_for_item(self, item) -> bool:
        kind = item.data(0)
        item_id = item.data(1)
        self.scene_obj.clearSelection()
        if kind == "atom" and isinstance(item_id, int):
            atom_item = self.atom_items.get(item_id)
            if atom_item is None:
                return False
            atom_item.setSelected(True)
            self.scene_obj.selected_items = [atom_item]
            return True
        if kind == "bond" and isinstance(item_id, int):
            bond_items = self.bond_items.get(item_id, [])
            if not bond_items:
                return False
            for bond_item in bond_items:
                bond_item.setSelected(True)
            self.scene_obj.selected_items = list(bond_items)
            return True
        if kind == "ring":
            item.setSelected(True)
            self.scene_obj.selected_items = [item]
            return True
        return False

    def show_curved_handles(self, item) -> None:
        self.curved_handles_shown.append(item)

    def clear_handles(self) -> None:
        self.clear_handles_calls += 1
        self.handle_state.active_handles = []
        self.handle_state.target = None

    def scene_pos_from_event(self, event):
        return event.position()

    def preferred_structure_item_at_scene_pos(self, pos):
        return self.preferred_item

    def selection_hit_test(self, pos, snapshot=None):
        return self.selection_hit

    def suspend_selection_outline(self, suspended: bool) -> None:
        self.suspend_calls.append(suspended)

    def move_atoms(
        self,
        atom_ids,
        dx,
        dy,
        bond_ids=None,
        redraw_bond_ids=None,
        update_selection=True,
        affected_ring_items=None,
        rebuild_stale_bond_topology=False,
    ) -> None:
        del affected_ring_items, rebuild_stale_bond_topology
        self.moved_atoms.append(
            (set(atom_ids), dx, dy, bond_ids, redraw_bond_ids, update_selection)
        )
        for atom_id in atom_ids:
            self.model.atoms[atom_id].x += dx
            self.model.atoms[atom_id].y += dy

    def move_item(self, item, dx, dy, update_selection=True) -> None:
        self.moved_items.append((item, dx, dy, update_selection))
        if item.data(0) == "arrow":
            arrows = self.render_context.arrows
            record = arrows.record(item)
            arrows.set_record(
                item,
                replace(
                    record,
                    start=(record.start[0] + dx, record.start[1] + dy),
                    end=(record.end[0] + dx, record.end[1] + dy),
                ),
            )
        else:
            item.moveBy(dx, dy)

    def shift_selection_outlines(self, dx, dy) -> None:
        self.shift_calls.append((dx, dy))

    def push_command(self, command) -> None:
        if not self.history_service.state.enabled:
            return
        self.history_service.state.history.append(command)
        if len(self.history_service.state.history) > self.history_service.state.limit:
            self.history_service.state.history.pop(0)
        self.history_service.state.redo_stack.clear()
        self.pushed_commands.append(command)

    def update_handle_drag(self, handle, pos, pressed_state, *, press_pos) -> None:
        self.handle_drags.append((handle, pos, pressed_state, press_pos))

    def refresh_selection_outline(self) -> None:
        self.updated_outline += 1


class _FakeBondCanvas:
    DragMode = SimpleNamespace(NoDrag="none")

    def __init__(self) -> None:
        self.viewport = mock.Mock(return_value=mock.Mock())
        self.drag_mode = None
        self.scene_obj = _FakeScene()
        self.renderer = SimpleNamespace(style=SimpleNamespace(bond_length_px=20.0))
        self.runtime_state = canvas_runtime_state(
            hover_preview_state=HoverState(),
            tool_settings_state=CanvasToolSettingsState(
                active_bond_style="single",
                active_bond_order=1,
                snap_angle_step=30,
            ),
            scene_items_state=CanvasSceneItemsState(),
        )
        self.preview_build_items = ["new-preview"]
        self.atom_near = None
        self.item = None
        self.preferred_item = None
        self.model = MoleculeModel(
            atoms={
                1: Atom("C", 10.0, 0.0),
                2: Atom("C", 0.0, 10.0),
            },
            bonds=[Bond(1, 2, 2, style="bold_in")],
        )
        self.bond_style_calls = []
        self.cycle_calls = []
        self.services = canvas_runtime_services(
            scene_transform_controller=SimpleNamespace(
                apply_bond_style=self.apply_bond_style,
                cycle_bond_style=self.cycle_bond_style,
            ),
            hit_testing_service=SimpleNamespace(
                scene_pos_from_event=self.scene_pos_from_event,
                item_at_scene_pos=self.item_at_scene_pos,
                find_atom_near=self.find_atom_near,
                find_bond_near=self.find_bond_near,
            ),
            selection=SimpleNamespace(
                preferred_structure_item_at_scene_pos=self.preferred_structure_item_at_scene_pos,
                clear_note_selection=self.clear_note_selection,
            ),
            structure_build_service=SimpleNamespace(
                add_bond_between_points=self.add_bond_between_points
            ),
        )
        selection_owner = SelectionController(
            self, graph_service=None, hit_testing_service=None
        )
        self.services.selection.clear_scene_selection = (
            selection_owner.clear_scene_selection
        )
        self.preview_build_calls = []
        self.bond_near = None
        self.default_endpoint = QPointF(15.0, 0.0)
        self.added_bonds = []
        self.scene_positions = []
        self.runtime_state.selection_state.selected_notes = []
        self.clear_note_selection_calls = 0

    def setDragMode(self, mode) -> None:
        self.drag_mode = mode

    def scene(self):
        return self.scene_obj

    def clear_note_selection(self) -> None:
        self.clear_note_selection_calls += 1
        self.runtime_state.selection_state.selected_notes = []

    def _build_bond_preview_items(self, start, end, a_id, b_id):
        self.preview_build_calls.append((QPointF(start), QPointF(end), a_id, b_id))
        return list(self.preview_build_items)

    def scene_pos_from_event(self, event):
        pos = event.position()
        self.scene_positions.append(pos)
        return pos

    def find_atom_near(self, x, y, radius):
        return self.atom_near

    def item_at_scene_pos(self, pos):
        return self.item

    def preferred_structure_item_at_scene_pos(self, pos):
        return self.preferred_item

    def apply_bond_style(self, bond_id, style, order) -> None:
        self.bond_style_calls.append((bond_id, style, order))

    def cycle_bond_style(self, bond_id) -> None:
        self.cycle_calls.append(bond_id)

    def find_bond_near(self, pos, radius):
        return self.bond_near

    def add_bond_between_points(self, start, end, style, order) -> None:
        self.added_bonds.append((QPointF(start), QPointF(end)))

    def add_bond_from_points(self, start, end) -> None:
        self.added_bonds.append((QPointF(start), QPointF(end)))


class _FakeMoveCanvas(_FakeSelectCanvas):
    DragMode = SimpleNamespace(NoDrag="none")

    def __init__(self) -> None:
        super().__init__()
        self.selected_items_for_transform = []
        self.selected_atom_ids = set()
        self.selected_bond_ids = set()
        self.model = MoleculeModel(
            atoms=self.model.atoms,
            bonds=[
                Bond(1, 2, 1),
                Bond(2, 3, 1),
            ],
        )

    def _selected_items_for_transform(self):
        return list(self.selected_items_for_transform)


class _FakePreviewItem:
    def __init__(self, scene_obj) -> None:
        self._scene = scene_obj

    def scene(self):
        return self._scene


class _FakePreviewScene:
    def __init__(self) -> None:
        self.removed_items = []

    def removeItem(self, item) -> None:
        self.removed_items.append(item)


class _FakePreviewCanvas:
    DragMode = SimpleNamespace(NoDrag="none")

    def __init__(self) -> None:
        self.drag_mode = None
        self.scene_obj = _FakePreviewScene()
        self.runtime_state = canvas_runtime_state(
            tool_settings_state=CanvasToolSettingsState(active_arrow_type="reaction"),
            scene_items_state=CanvasSceneItemsState(),
        )
        self.preview_arrow_calls = []
        self.preview_ts_bracket_calls = []
        self.add_arrow_calls = []
        self.add_ts_bracket_calls = []
        self.services = canvas_runtime_services(
            hit_testing_service=SimpleNamespace(
                scene_pos_from_event=self.scene_pos_from_event
            ),
            scene_decoration_service=SimpleNamespace(
                add_arrow=self.add_arrow,
                add_ts_bracket=lambda rect, *, bracket_kind: (
                    self.add_ts_bracket_from_points(
                        rect.topLeft(), rect.bottomRight(), bracket_kind
                    )
                ),
            ),
            arrow_build_service=SimpleNamespace(
                preview_arrow=self.preview_arrow,
                mark_snapped_points=lambda item, points: None,
            ),
            scene_decoration_build_service=SimpleNamespace(
                preview_ts_bracket=self.preview_ts_bracket,
                ts_bracket_rect_from_points=lambda start, end: QRectF(
                    start, end
                ).normalized(),
            ),
        )

    def setDragMode(self, mode) -> None:
        self.drag_mode = mode

    def scene(self):
        return self.scene_obj

    def scene_pos_from_event(self, event):
        return event.position()

    def preview_arrow(self, start, end, arrow_type):
        self.preview_arrow_calls.append((QPointF(start), QPointF(end), arrow_type))
        return _FakePreviewItem(self.scene_obj)

    def add_arrow(self, start, end, arrow_type) -> None:
        self.add_arrow_calls.append((QPointF(start), QPointF(end), arrow_type))

    def preview_ts_bracket(self, start, end, bracket_kind):
        self.preview_ts_bracket_calls.append(
            (QPointF(start), QPointF(end), bracket_kind)
        )
        return _FakePreviewItem(self.scene_obj)

    def add_ts_bracket_from_points(self, start, end, bracket_kind) -> None:
        self.add_ts_bracket_calls.append((QPointF(start), QPointF(end), bracket_kind))


class ToolsUnitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_independent_selection_items_filters_duplicates_structures_and_attached_marks(
        self,
    ) -> None:
        mark_attached = _FakeItem("mark")
        mark_attached.setData(1, {"atom_id": 3})
        mark_free = _FakeItem("mark")
        mark_free.setData(1, {"atom_id": 9})
        kept = NoteItem(AnnotationCollection())
        items = [
            None,
            _FakeItem("atom"),
            _FakeItem("bond"),
            _FakeItem("ring"),
            mark_attached,
            mark_free,
            kept,
            kept,
        ]

        filtered = independent_selection_items(items, {3})

        self.assertEqual(filtered, [mark_free, kept])

    def test_base_tool_and_selection_drag_helpers_cover_item_only_and_noop_paths(
        self,
    ) -> None:
        base_tool = Tool("base")
        base_tool.activate()
        base_tool.deactivate()
        self.assertFalse(base_tool.on_mouse_press(_FakeEvent()))
        self.assertFalse(base_tool.on_mouse_move(_FakeEvent()))
        self.assertFalse(base_tool.on_mouse_release(_FakeEvent()))

        canvas = _FakeSelectCanvas()
        tool = SelectTool(canvas, context=_tool_context_for(canvas))
        tool._apply_drag_delta(QPointF(1.0, 2.0))
        self.assertEqual(canvas.moved_atoms, [])
        self.assertEqual(canvas.moved_items, [])

        selection_item = NoteItem(AnnotationCollection())
        initial_note = selection_item.note_state()
        self.assertTrue(
            tool._begin_selection_drag(set(), [selection_item], QPointF(0.0, 0.0))
        )
        self.assertEqual(tool._drag_bond_ids, set())
        self.assertEqual(tool._drag_boundary_bond_ids, set())
        self.assertIsNone(tool._build_move_command())
        tool._apply_drag_delta(QPointF(1.0, 0.0))
        item_only_command = tool._build_move_command()
        self.assertIsInstance(item_only_command, SetSceneGeometryCommand)
        self.assertEqual(item_only_command.atom_commands, [])
        self.assertEqual(
            item_only_command.item_commands[0].before_state,
            initial_note,
        )
        self.assertEqual(
            item_only_command.item_commands[0].after_state,
            {**initial_note, "x": 1.0, "y": 0.0},
        )
        tool._cancel_selection_drag()
        self.assertFalse(tool._begin_selection_drag(set(), [], QPointF()))
        self.assertTrue(tool._begin_selection_drag(set(), [selection_item], QPointF()))
        self.assertIsNone(tool._build_move_command())
        tool._commit_selection_drag()
        self.assertEqual(canvas.updated_outline, 0)
        self.assertEqual(canvas.pushed_commands, [])

    def test_switching_away_from_select_clears_handle_hit_targets(self) -> None:
        canvas = _FakeSelectCanvas()
        select_tool = SelectTool(canvas, context=_tool_context_for(canvas))
        next_tool = Tool("color", canvas)
        controller = object.__new__(ToolController)
        controller.canvas = canvas
        controller.tools = {"select": select_tool, "color": next_tool}
        controller.active = select_tool
        stale_handle = object()
        canvas.handle_state.active_handles = [stale_handle]
        canvas.handle_state.target = object()

        controller.set_active("color")

        self.assertIs(controller.active, next_tool)
        self.assertEqual(canvas.handle_state.active_handles, [])
        self.assertIsNone(canvas.handle_state.target)
        self.assertEqual(canvas.clear_handles_calls, 1)

    def test_select_tool_begin_and_structure_selection_helpers(self) -> None:
        canvas = _FakeSelectCanvas()
        tool = SelectTool(canvas, context=_tool_context_for(canvas))
        tool.activate()

        self.assertEqual(canvas.drag_mode, canvas.DragMode.RubberBandDrag)
        self.assertEqual(tool._selection_drag_context(None), (set(), []))

        snapshot = SimpleNamespace(
            selected_atom_ids={1, 2}, selection_items=[NoteItem(AnnotationCollection())]
        )
        atom_item = _FakeItem("atom", 5)
        bond_item_a = _FakeItem("bond", 7)
        bond_item_b = _FakeItem("bond", 7)
        ring_item = _FakeItem("ring")
        canvas.atom_items[5] = atom_item
        canvas.bond_items[7] = [bond_item_a, bond_item_b]

        self.assertEqual(
            tool._selection_drag_context(snapshot),
            ({1, 2}, list(snapshot.selection_items)),
        )
        self.assertTrue(tool._select_structure_item(atom_item))
        self.assertTrue(atom_item.selected)
        self.assertTrue(tool._select_structure_item(_FakeItem("bond", 7)))
        self.assertTrue(bond_item_a.selected and bond_item_b.selected)
        self.assertTrue(tool._select_structure_item(ring_item))
        self.assertTrue(ring_item.selected)
        self.assertFalse(tool._select_structure_item(_FakeItem("atom", "bad")))
        self.assertFalse(tool._begin_selection_drag(set(), [], QPointF()))

        selection_items = [NoteItem(AnnotationCollection()), _FakeItem("mark")]
        selection_items[1].setData(1, {"atom_id": 1})
        self.assertTrue(
            tool._begin_selection_drag({1}, selection_items, QPointF(3.0, 4.0))
        )
        self.assertEqual(tool._selection_atom_ids, {1})
        self.assertEqual(len(tool._selection_items), 1)
        self.assertEqual(tool._drag_bond_ids, {1})
        self.assertEqual(tool._drag_boundary_bond_ids, {2})

    def test_select_tool_additional_guard_paths_cover_invalid_targets_and_decisions(
        self,
    ) -> None:
        canvas = _FakeSelectCanvas()
        tool = SelectTool(canvas, context=_tool_context_for(canvas))

        self.assertFalse(tool._select_structure_item(None))
        self.assertFalse(tool._select_structure_item(_FakeItem("atom", 4)))
        self.assertFalse(tool._select_structure_item(_FakeItem("bond", "bad")))
        self.assertFalse(tool._select_structure_item(_FakeItem("bond", 8)))
        self.assertFalse(tool._select_structure_item(_FakeItem("other", 1)))
        self.assertFalse(
            tool.on_mouse_press(_FakeEvent(button=Qt.MouseButton.RightButton))
        )

        # An unsupported shape target exercises the structure-selection guard;
        # notes now route through their own selection service.
        canvas.item = _FakeItem("shape")
        canvas.toggle_result = False
        canvas.preferred_item = None
        self.assertFalse(
            tool.on_mouse_press(
                _FakeEvent(
                    QPointF(1.0, 2.0), modifiers=Qt.KeyboardModifier.ShiftModifier
                )
            )
        )

        canvas.scene_obj.selected_items = [NoteItem(AnnotationCollection())]
        canvas.snapshot = SimpleNamespace(
            selected_atom_ids={1}, selection_items=[NoteItem(AnnotationCollection())]
        )
        canvas.atom_items[1] = _FakeItem("atom", 1)
        canvas.preferred_item = _FakeItem("atom", 1)
        canvas.item = None
        with mock.patch.object(
            select_tool_module,
            "plan_selection_press",
            return_value=SimpleNamespace(action="ignore"),
        ):
            self.assertFalse(tool.on_mouse_press(_FakeEvent(QPointF(2.0, 3.0))))

        with mock.patch.object(
            select_tool_module,
            "plan_selection_press",
            return_value=SimpleNamespace(action="reselect_preferred_and_drag"),
        ):
            canvas.preferred_item = None
            self.assertFalse(tool.on_mouse_press(_FakeEvent(QPointF(2.0, 3.0))))

        with mock.patch.object(
            select_tool_module,
            "plan_selection_press",
            return_value=SimpleNamespace(action="reselect_preferred_and_drag"),
        ):
            canvas.preferred_item = _FakeItem("atom", 4)
            self.assertFalse(tool.on_mouse_press(_FakeEvent(QPointF(2.0, 3.0))))

        with mock.patch.object(
            select_tool_module,
            "plan_selection_press",
            return_value=SimpleNamespace(action="reselect_preferred_and_drag"),
        ):
            canvas.preferred_item = _FakeItem("atom", 5)
            canvas.atom_items[5] = _FakeItem("atom", 5)
            canvas.snapshot = SimpleNamespace(
                selected_atom_ids=set(), selection_items=[]
            )
            self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(2.0, 3.0))))

        tool._reset_selection_drag_state()
        tool._start_pos = None
        self.assertFalse(tool.on_mouse_move(_FakeEvent(QPointF(9.0, 9.0))))

    def test_select_tool_mouse_press_handles_shift_handle_curve_and_drag_paths(
        self,
    ) -> None:
        canvas = _FakeSelectCanvas()
        tool = SelectTool(canvas, context=_tool_context_for(canvas))
        event = _FakeEvent(
            QPointF(1.0, 2.0), modifiers=Qt.KeyboardModifier.ShiftModifier
        )
        canvas.item = NoteItem(AnnotationCollection())
        canvas.toggle_result = True

        self.assertTrue(tool.on_mouse_press(event))

        handle_target = object()
        handle = _FakeItem("handle", extra=handle_target)
        canvas.item = handle
        canvas.toggle_result = False
        handle_event = _FakeEvent(QPointF(3.0, 4.0))
        self.assertTrue(tool.on_mouse_press(handle_event))
        self.assertIs(tool._active_handle, handle)
        self.assertIs(tool._handle_target, handle_target)

        curved = _FakeItem("curved_double")
        canvas.item = curved
        tool._active_handle = None
        canvas.scene_obj.selected_items = []
        self.assertFalse(tool.on_mouse_press(_FakeEvent(QPointF(4.0, 5.0))))
        self.assertEqual(canvas.curved_handles_shown, [])

        canvas.scene_obj.selected_items = [curved]
        canvas.snapshot = SimpleNamespace(
            selected_atom_ids=set(), selection_items=[curved]
        )
        second_click = _FakeEvent(QPointF(4.0, 5.0))
        self.assertTrue(tool.on_mouse_press(second_click))
        self.assertTrue(tool.on_mouse_release(second_click))
        self.assertEqual(canvas.curved_handles_shown, [curved])
        self.assertIsNone(tool._pending_arrow_handle_item)

        canvas.item = None
        canvas.selection_hit = True
        overlay_click = _FakeEvent(QPointF(4.0, 5.0))
        self.assertTrue(tool.on_mouse_press(overlay_click))
        self.assertTrue(tool.on_mouse_release(overlay_click))
        self.assertEqual(canvas.curved_handles_shown, [curved, curved])
        canvas.selection_hit = False

        canvas.handle_state.target = curved
        canvas.handle_state.active_handles = [object()]
        canvas.item = None
        canvas.selection_hit = True
        third_click = _FakeEvent(QPointF(4.0, 5.0))
        self.assertTrue(tool.on_mouse_press(third_click))
        self.assertTrue(tool.on_mouse_release(third_click))
        self.assertEqual(canvas.clear_handles_calls, 2)
        canvas.selection_hit = False

        preferred = _FakeItem("atom", 4)
        atom_item = _FakeItem("atom", 4)
        canvas.preferred_item = preferred
        canvas.atom_items[4] = atom_item
        canvas.item = None
        canvas.scene_obj.selected_items = [atom_item]
        canvas.selection_hit = True
        drag_event = _FakeEvent(QPointF(8.0, 9.0))
        self.assertTrue(tool.on_mouse_press(drag_event))
        self.assertTrue(tool._drag_selection)
        self.assertEqual(tool._start_pos, drag_event.position())

    def test_select_tool_drag_move_and_release_build_commands(self) -> None:
        canvas = _FakeSelectCanvas()
        tool = SelectTool(canvas, context=_tool_context_for(canvas))
        moved_item = NoteItem(canvas.runtime_state.note_state)
        initial_note = moved_item.note_state()
        canvas.bond_sets = ({8}, {9})
        self.assertTrue(
            tool._begin_selection_drag(
                {1, 2},
                [moved_item],
                QPointF(1.0, 1.0),
            )
        )

        tool._apply_drag_delta(QPointF(2.0, -1.0))
        self.assertEqual(canvas.suspend_calls, [True])
        self.assertEqual(canvas.moved_atoms[0][:3], ({1, 2}, 2.0, -1.0))
        self.assertEqual(canvas.moved_items[0][1:3], (2.0, -1.0))
        self.assertEqual(tool._total_delta, QPointF(2.0, -1.0))

        move_command = tool._build_move_command()
        self.assertIsInstance(move_command, SetSceneGeometryCommand)
        self.assertIsInstance(move_command.atom_commands[0], SetAtomPositionsCommand)
        self.assertEqual(
            move_command.atom_commands[0].before_positions,
            {1: (1.0, 0.0), 2: (2.0, 0.0)},
        )
        self.assertEqual(
            move_command.atom_commands[0].after_positions,
            {1: (3.0, -1.0), 2: (4.0, -1.0)},
        )
        self.assertEqual(
            move_command.item_commands[0].before_state,
            initial_note,
        )
        self.assertEqual(
            move_command.item_commands[0].after_state,
            {**initial_note, "x": 2.0, "y": -1.0},
        )
        tool._cancel_selection_drag()

        handle = _FakeItem("handle")
        arrow_canvas = build_canvas_view()
        canvas.render_context = arrow_canvas.render_context
        target = arrow_canvas.services.scene_decoration_service.add_arrow(
            QPointF(0, 0), QPointF(30, 0), "curved_single"
        )
        before_state = scene_item_state_for(canvas, target)
        tool._begin_drag_transaction()
        tool._active_handle = handle
        tool._handle_target = target
        tool._handle_before_state = before_state
        tool._handle_press_pos = QPointF(30.0, 0.0)
        arrows = canvas.render_context.arrows
        arrows.set_record(target, replace(arrows.record(target), end=(40.0, 10.0)))
        self.assertTrue(tool.on_mouse_release(_FakeEvent(QPointF(0.0, 0.0))))
        self.assertIsInstance(canvas.pushed_commands[-1], UpdateSceneItemCommand)

        self.assertTrue(
            tool._begin_selection_drag(
                {1},
                [],
                QPointF(1.0, 1.0),
            )
        )
        tool._moved = True
        tool._suspended_outline = True
        tool._total_delta = QPointF(3.0, 4.0)
        self.assertTrue(tool.on_mouse_release(_FakeEvent(QPointF(2.0, 3.0))))
        self.assertEqual(canvas.suspend_calls[-1], False)
        self.assertGreaterEqual(canvas.updated_outline, 1)
        self.assertFalse(tool._drag_selection)
        self.assertIsNone(tool._start_pos)

    def test_select_tool_mouse_move_handles_active_handle_and_drag_throttling(
        self,
    ) -> None:
        canvas = _FakeSelectCanvas()
        tool = SelectTool(canvas, context=_tool_context_for(canvas))
        handle = _FakeItem("handle")
        tool._begin_drag_transaction()
        tool._active_handle = handle
        tool._handle_before_state = {"state": 1}
        tool._handle_press_pos = QPointF(1.0, 2.0)
        event = _FakeEvent(QPointF(5.0, 6.0))
        self.assertTrue(tool.on_mouse_move(event))
        # Every frame gets the press-time state, not the previous frame's.
        self.assertTrue(tool.on_mouse_move(_FakeEvent(QPointF(7.0, 8.0))))
        self.assertEqual(
            [(drag[0], drag[2], drag[3]) for drag in canvas.handle_drags],
            [(handle, {"state": 1}, QPointF(1.0, 2.0))] * 2,
        )

        tool._cancel_handle_drag()
        self.assertTrue(
            tool._begin_selection_drag(
                set(),
                [NoteItem(AnnotationCollection())],
                QPointF(1.0, 1.0),
            )
        )
        tool._last_drag_time = 100.0
        tool._pending_arrow_handle_item = object()
        tool._pending_arrow_handle_action = "show"
        with mock.patch.object(
            select_tool_module.time,
            "monotonic",
            return_value=100.0 + tool._drag_interval / 2.0,
        ):
            self.assertTrue(tool.on_mouse_move(_FakeEvent(QPointF(3.0, 4.0))))
        self.assertEqual(canvas.shift_calls, [])
        self.assertIsNotNone(tool._pending_arrow_handle_item)

        with mock.patch.object(
            select_tool_module.time,
            "monotonic",
            return_value=100.0 + tool._drag_interval * 2.0,
        ):
            position = QPointF(1.0 + QApplication.startDragDistance(), 5.0)
            self.assertTrue(tool.on_mouse_move(_FakeEvent(position)))
        self.assertTrue(canvas.shift_calls)
        self.assertIsNone(tool._pending_arrow_handle_item)

    def test_move_tool_selection_drag_builds_exact_geometry_command(self) -> None:
        canvas = _FakeMoveCanvas()
        tool = MoveTool(canvas, context=_tool_context_for(canvas))
        tool.activate()

        selected_note = NoteItem(AnnotationCollection())
        initial_note = selected_note.note_state()
        canvas.selected_items_for_transform = [selected_note]
        canvas.scene_obj.selected_items = [
            selected_note,
            _FakeItem("atom", 1),
            _FakeItem("bond", 1),
        ]
        canvas.selected_atom_ids = {1}
        canvas.selected_bond_ids = {1}

        press_event = _FakeEvent(QPointF(10.0, 20.0))
        self.assertTrue(tool.on_mouse_press(press_event))
        self.assertEqual(canvas.drag_mode, canvas.DragMode.NoDrag)
        self.assertTrue(tool._drag_selection)
        self.assertEqual(tool._selection_atom_ids, {1, 2, 3})

        tool._apply_drag_delta(QPointF(6.0, -4.0))
        self.assertEqual(canvas.suspend_calls, [True])
        self.assertEqual(canvas.moved_atoms[0][:3], ({1, 2, 3}, 6.0, -4.0))
        self.assertEqual(canvas.moved_items[0][1:3], (6.0, -4.0))

        self.assertTrue(tool.on_mouse_release(_FakeEvent(QPointF(16.0, 16.0))))
        self.assertEqual(canvas.suspend_calls[-1], False)
        command = canvas.pushed_commands[-1]
        self.assertIsInstance(command, SetSceneGeometryCommand)
        self.assertEqual(
            command.atom_commands[0].before_positions,
            {1: (1.0, 0.0), 2: (2.0, 0.0), 3: (3.0, 0.0)},
        )
        self.assertEqual(
            command.atom_commands[0].after_positions,
            {1: (13.0, -8.0), 2: (14.0, -8.0), 3: (15.0, -8.0)},
        )
        self.assertEqual(
            command.item_commands[0].before_state, {**initial_note, "x": 0.0, "y": 0.0}
        )
        self.assertEqual(
            command.item_commands[0].after_state, {**initial_note, "x": 12.0, "y": -8.0}
        )
        self.assertFalse(tool._drag_selection)
        self.assertIsNone(tool._drag_item)

    def test_move_tool_item_drag_pushes_exact_geometry_command(self) -> None:
        canvas = _FakeMoveCanvas()
        tool = MoveTool(canvas, context=_tool_context_for(canvas))
        arrow_canvas = build_canvas_view()
        canvas.render_context = arrow_canvas.render_context
        moved_item = arrow_canvas.services.scene_decoration_service.add_arrow(
            QPointF(0, 0), QPointF(30, 0), "arrow"
        )
        initial_arrow = scene_item_state_for(canvas, moved_item)
        canvas.item = moved_item

        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(1.0, 1.0))))
        self.assertIs(tool._drag_item, moved_item)

        tool._apply_drag_delta(QPointF(5.0, 3.0))
        self.assertEqual(canvas.moved_items[0], (moved_item, 5.0, 3.0, True))

        self.assertTrue(tool.on_mouse_release(_FakeEvent(QPointF(6.0, 4.0))))
        command = canvas.pushed_commands[-1]
        self.assertIsInstance(command, SetSceneGeometryCommand)
        self.assertEqual(command.atom_commands, [])
        self.assertEqual(command.item_commands[0].before_state, initial_arrow)
        self.assertEqual(
            command.item_commands[0].after_state,
            {**initial_arrow, "start": (10.0, 6.0), "end": (40.0, 6.0)},
        )
        self.assertEqual(canvas.updated_outline, 1)
        self.assertIsNone(tool._drag_item)

    def test_move_tool_covers_noop_invalid_and_throttled_wrapper_paths(self) -> None:
        canvas = _FakeMoveCanvas()
        tool = MoveTool(canvas, context=_tool_context_for(canvas))

        self.assertFalse(
            tool.on_mouse_press(_FakeEvent(button=Qt.MouseButton.RightButton))
        )
        self.assertFalse(tool.on_mouse_move(_FakeEvent(QPointF(1.0, 1.0))))
        tool._apply_drag_delta(QPointF(2.0, 3.0))
        self.assertEqual(canvas.moved_items, [])

        selected_note = NoteItem(AnnotationCollection())
        canvas.selected_items_for_transform = [selected_note]
        canvas.scene_obj.selected_items = [
            selected_note,
            _FakeItem("bond", 1),
            _FakeItem("bond", 99),
        ]
        canvas.selected_atom_ids = set()
        canvas.selected_bond_ids = {1, 99}
        canvas.model.bonds[1] = None
        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(2.0, 2.0))))
        self.assertTrue(tool._drag_selection)
        self.assertEqual(tool._selection_atom_ids, set())

        standalone_canvas = _FakeMoveCanvas()
        tool = MoveTool(standalone_canvas, context=_tool_context_for(standalone_canvas))
        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(1.0, 1.0))))
        self.assertIsNone(tool._drag_item)

        canvas = _FakeMoveCanvas()
        tool = MoveTool(canvas, context=_tool_context_for(canvas))
        canvas.item = NoteItem(AnnotationCollection())
        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(1.0, 1.0))))
        self.assertIsNone(tool._drag_item)

        arrow_canvas = build_canvas_view()
        canvas.render_context = arrow_canvas.render_context
        moved_item = arrow_canvas.services.scene_decoration_service.add_arrow(
            QPointF(0, 0), QPointF(30, 0), "arrow"
        )
        canvas.item = moved_item
        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(1.0, 1.0))))
        tool._last_drag_time = 100.0
        with mock.patch.object(
            move_tool_module.time,
            "monotonic",
            return_value=100.0 + tool._drag_interval / 2.0,
        ):
            self.assertTrue(tool.on_mouse_move(_FakeEvent(QPointF(4.0, 5.0))))
        self.assertEqual(canvas.moved_items, [])

        with mock.patch.object(
            move_tool_module.time,
            "monotonic",
            return_value=100.0 + tool._drag_interval * 2.0,
        ):
            self.assertTrue(tool.on_mouse_move(_FakeEvent(QPointF(4.0, 5.0))))
        self.assertEqual(canvas.moved_items[-1][1:3], (3.0, 4.0))

        tool._start_pos = QPointF(4.0, 5.0)
        tool._moved = False
        self.assertTrue(tool.on_mouse_release(_FakeEvent(QPointF(4.0, 5.0))))
        self.assertEqual(len(canvas.pushed_commands), 0)

    def _canvas_with_shapes(self, count: int = 2):
        canvas = build_canvas_view()
        shapes = [
            canvas.services.scene_decoration_service.add_shape(
                QRectF(float(index * 30), 0.0, 20.0, 16.0),
                shape_kind="rectangle",
                stroke_style="solid",
            )
            for index in range(count)
        ]
        self.assertTrue(all(shape is not None for shape in shapes))
        canvas.services.history_service.clear()
        return canvas, shapes

    def _dispose_canvas(self, canvas) -> None:
        canvas.close()
        canvas.deleteLater()
        self.app.processEvents()

    def test_drag_begin_and_click_are_capture_free_for_large_actual_scenes(
        self,
    ) -> None:
        for unrelated_count in (100, 1000, 5000):
            with self.subTest(unrelated_count=unrelated_count):
                canvas, shapes = self._canvas_with_shapes(count=1)
                shape = shapes[0]
                shape.setSelected(True)
                scene = canvas.scene()
                for index in range(unrelated_count):
                    scene.addRect(
                        QRectF(
                            float(index % 100),
                            float(index // 100),
                            1.0,
                            1.0,
                        )
                    )
                tool = MoveTool(canvas, context=canvas.services.tool_controller.context)
                try:
                    with (
                        mock.patch.object(
                            DocumentSavepoint,
                            "capture",
                            side_effect=AssertionError(
                                "drag begin captured the full canvas"
                            ),
                        ) as full_capture,
                        mock.patch.object(
                            QGraphicsScene,
                            "items",
                            side_effect=AssertionError(
                                "drag begin enumerated the full scene"
                            ),
                        ) as scene_items_port,
                    ):
                        self.assertTrue(
                            tool._begin_selection_drag(
                                set(),
                                [shape],
                                QPointF(),
                            )
                        )
                        tool.deactivate()

                    full_capture.assert_not_called()
                    scene_items_port.assert_not_called()
                    self.assertIsNone(tool._drag_transaction)
                finally:
                    self._dispose_canvas(canvas)

    def test_actual_true_zero_click_and_net_zero_drag_capture_lazily(self) -> None:
        canvas, shapes = self._canvas_with_shapes(count=200)
        shape = shapes[0]
        shape.setSelected(True)
        tool = MoveTool(canvas, context=canvas.services.tool_controller.context)
        history = canvas.services.history_service
        before_state = scene_item_state_for(canvas, shape)
        original_capture = DocumentSavepoint.capture
        try:
            with mock.patch.object(
                DocumentSavepoint,
                "capture",
                wraps=original_capture,
            ) as full_capture:
                self.assertTrue(tool._begin_selection_drag(set(), [shape], QPointF()))
                tool._commit_selection_drag()

                full_capture.assert_not_called()

            self.assertEqual(scene_item_state_for(canvas, shape), before_state)
            self.assertEqual(history.state.history, [])
            self.assertEqual(history.state.redo_stack, [])
            self.assertIsNone(tool._drag_transaction)

            with mock.patch.object(
                DocumentSavepoint,
                "capture",
                wraps=original_capture,
            ) as full_capture:
                self.assertTrue(tool._begin_selection_drag(set(), [shape], QPointF()))
                tool._apply_drag_delta(QPointF(6.0, 2.0))
                tool._apply_drag_delta(QPointF(-6.0, -2.0))
                tool._commit_selection_drag()

                full_capture.assert_called_once()

            self.assertEqual(scene_item_state_for(canvas, shape), before_state)
            self.assertEqual(history.state.history, [])
            self.assertEqual(history.state.redo_stack, [])
            self.assertIsNone(tool._drag_transaction)
        finally:
            self._dispose_canvas(canvas)

    def test_actual_sub_epsilon_net_drag_publishes_exact_history(self) -> None:
        canvas, shapes = self._canvas_with_shapes(count=1)
        shape = shapes[0]
        shape.setSelected(True)
        tool = MoveTool(canvas, context=canvas.services.tool_controller.context)
        history = canvas.services.history_service
        redo_entry = object()
        history.state.redo_stack[:] = [redo_entry]
        before_state = scene_item_state_for(canvas, shape)
        expected_dx = 1.0 - 0.9999995
        try:
            self.assertTrue(tool._begin_selection_drag(set(), [shape], QPointF()))
            tool._apply_drag_delta(QPointF(1.0, 0.0))
            tool._apply_drag_delta(QPointF(-0.9999995, 0.0))

            self.assertEqual(tool._total_delta, QPointF(expected_dx, 0.0))
            moved_state = scene_item_state_for(canvas, shape)
            self.assertNotEqual(moved_state, before_state)

            tool._commit_selection_drag()

            self.assertEqual(scene_item_state_for(canvas, shape), moved_state)
            self.assertEqual(len(history.state.history), 1)
            command = history.state.history[0]
            self.assertIsInstance(command, SetSceneGeometryCommand)
            self.assertEqual(command.atom_commands, [])
            self.assertEqual(command.item_commands[0].before_state, before_state)
            self.assertEqual(command.item_commands[0].after_state, moved_state)
            self.assertEqual(moved_state["left"] - before_state["left"], expected_dx)
            self.assertEqual(moved_state["top"], before_state["top"])
            self.assertEqual(history.state.redo_stack, [])
            self.assertIsNone(tool._drag_transaction)

            history.undo()
            self.assertEqual(scene_item_state_for(canvas, shape), before_state)
            history.redo()
            self.assertEqual(scene_item_state_for(canvas, shape), moved_state)
        finally:
            self._dispose_canvas(canvas)

    def test_atom_drag_reuses_begin_bound_rings_across_actual_frames(self) -> None:
        canvas = build_canvas_view()
        atom_ids = [
            canvas.model.add_atom("C", 0.0, 0.0),
            canvas.model.add_atom("C", 2.0, 0.0),
            canvas.model.add_atom("C", 1.0, 2.0),
        ]
        scene = canvas.scene()
        polygon = QPolygonF([QPointF(0.0, 0.0), QPointF(2.0, 0.0), QPointF(1.0, 2.0)])
        matching_ring = QGraphicsPolygonItem(polygon)
        matching_ring.setData(0, "ring")
        matching_ring.setData(2, list(atom_ids))
        scene.addItem(matching_ring)
        unrelated_rings = []
        for index in range(256):
            ring = QGraphicsPolygonItem(polygon)
            ring.setData(0, "ring")
            base = 10_000 + index * 3
            ring.setData(2, [base, base + 1, base + 2])
            scene.addItem(ring)
            unrelated_rings.append(ring)
        seed_ring_items(canvas, [matching_ring, *unrelated_rings])
        tool = MoveTool(canvas, context=canvas.services.tool_controller.context)
        selected_atom = canvas.model.atoms[atom_ids[0]]
        before_atom_pos = (selected_atom.x, selected_atom.y)
        before_polygon = QPolygonF(matching_ring.polygon())
        original_capture = DocumentSavepoint.capture
        try:
            with mock.patch.object(
                DocumentSavepoint,
                "capture",
                wraps=original_capture,
            ) as full_capture:
                self.assertTrue(
                    tool._begin_selection_drag(
                        {atom_ids[0]},
                        [],
                        QPointF(),
                    )
                )
                self.assertEqual(
                    tool._drag_affected_ring_items,
                    (matching_ring,),
                )
                full_capture.assert_not_called()

                with mock.patch.object(
                    type(canvas.runtime_state),
                    "ring_items",
                    side_effect=AssertionError(
                        "drag frame rescanned the ring registry"
                    ),
                ) as ring_registry_port:
                    for _ in range(5):
                        tool._apply_drag_delta(QPointF(1.0, 0.5))
                    tool.deactivate()

                ring_registry_port.assert_not_called()
                full_capture.assert_called_once()

            self.assertEqual(
                (selected_atom.x, selected_atom.y),
                before_atom_pos,
            )
            self.assertEqual(matching_ring.polygon(), before_polygon)
            self.assertIsNone(tool._drag_transaction)
        finally:
            self._dispose_canvas(canvas)

    def test_selection_drag_deactivate_and_new_press_cancel_to_exact_start(
        self,
    ) -> None:
        for cancel_mode in ("deactivate", "new_press"):
            with self.subTest(cancel_mode=cancel_mode):
                canvas, shapes = self._canvas_with_shapes(count=1)
                shape = shapes[0]
                shape.setSelected(True)
                tool = MoveTool(canvas, context=canvas.services.tool_controller.context)
                before_state = scene_item_state_for(canvas, shape)
                try:
                    self.assertTrue(
                        tool._begin_selection_drag(
                            set(),
                            [shape],
                            QPointF(0.0, 0.0),
                        )
                    )
                    tool._apply_drag_delta(QPointF(9.0, 4.0))
                    self.assertNotEqual(
                        scene_item_state_for(canvas, shape), before_state
                    )
                    self.assertTrue(
                        canvas.runtime_state.selection_state.suspend_outline
                    )

                    if cancel_mode == "deactivate":
                        tool.deactivate()
                    else:
                        with (
                            mock.patch.object(
                                move_tool_module,
                                "selection_snapshot_for",
                                return_value=None,
                            ),
                            mock.patch.object(
                                tool.context,
                                "item_at_event",
                                return_value=None,
                            ),
                        ):
                            self.assertTrue(
                                tool.on_mouse_press(_FakeEvent(QPointF(3.0, 3.0)))
                            )

                    self.assertEqual(scene_item_state_for(canvas, shape), before_state)
                    self.assertTrue(shape.isSelected())
                    self.assertFalse(
                        canvas.runtime_state.selection_state.suspend_outline
                    )
                    self.assertEqual(canvas.services.history_service.state.history, [])
                    self.assertIsNone(tool._drag_transaction)
                    self.assertFalse(tool._drag_selection)
                finally:
                    self._dispose_canvas(canvas)

    def test_selection_drag_append_then_raise_restores_history_and_geometry(
        self,
    ) -> None:
        canvas, shapes = self._canvas_with_shapes(count=1)
        shape = shapes[0]
        shape.setSelected(True)
        tool = MoveTool(canvas, context=canvas.services.tool_controller.context)
        history = canvas.services.history_service
        baseline = object()
        redo_entry = object()
        history.state.history[:] = [baseline]
        history.state.redo_stack[:] = [redo_entry]
        history_list = history.state.history
        redo_list = history.state.redo_stack
        before_state = scene_item_state_for(canvas, shape)
        primary = RuntimeError("history append then raise")
        original_push = history.push

        def append_then_raise(command) -> None:
            original_push(command)
            raise primary

        history.push = append_then_raise
        try:
            self.assertTrue(
                tool._begin_selection_drag(
                    set(),
                    [shape],
                    QPointF(0.0, 0.0),
                )
            )
            tool._apply_drag_delta(QPointF(14.0, 2.0))
            try:
                tool._commit_selection_drag()
            except RuntimeError as error:
                self.assertIs(error, primary)
            else:
                self.fail("append-then-raise history failure was not propagated")

            self.assertEqual(scene_item_state_for(canvas, shape), before_state)
            self.assertTrue(shape.isSelected())
            self.assertFalse(canvas.runtime_state.selection_state.suspend_outline)
            self.assertIs(history.state.history, history_list)
            self.assertIs(history.state.redo_stack, redo_list)
            self.assertEqual(history_list, [baseline])
            self.assertEqual(redo_list, [redo_entry])
            self.assertIsNone(tool._drag_transaction)
            self.assertFalse(tool._drag_selection)
        finally:
            history.push = original_push
            self._dispose_canvas(canvas)

    def test_actual_drag_is_refused_while_history_is_disabled(self) -> None:
        canvas, shapes = self._canvas_with_shapes(count=1)
        shape = shapes[0]
        shape.setSelected(True)
        tool = MoveTool(canvas, context=canvas.services.tool_controller.context)
        history = canvas.services.history_service
        baseline = object()
        redo_entry = object()
        history.state.history[:] = [baseline]
        history.state.redo_stack[:] = [redo_entry]
        history.state.enabled = False
        history_list = history.state.history
        redo_list = history.state.redo_stack
        before_state = scene_item_state_for(canvas, shape)
        try:
            self.assertTrue(tool._begin_selection_drag(set(), [shape], QPointF()))
            tool._apply_drag_delta(QPointF(7.0, 3.0))
            with self.assertRaisesRegex(RuntimeError, "History is disabled"):
                tool._commit_selection_drag()

            self.assertEqual(scene_item_state_for(canvas, shape), before_state)
            self.assertIs(history.state.history, history_list)
            self.assertIs(history.state.redo_stack, redo_list)
            self.assertEqual(history_list, [baseline])
            self.assertEqual(redo_list, [redo_entry])
            self.assertFalse(history.state.enabled)
            self.assertIsNone(tool._drag_transaction)
        finally:
            self._dispose_canvas(canvas)

    def test_none_returning_history_push_commits_exact_limit_eviction(self) -> None:
        baseline = object()
        redo_entry = object()
        history = _FakeHistoryService(
            history=[baseline],
            redo_stack=[redo_entry],
        )
        history.state.limit = 1
        history_list = history.state.history
        redo_list = history.state.redo_stack
        canvas = _FakeMoveCanvas()
        canvas.services.history_service = history
        tool = MoveTool(canvas, context=_tool_context_for(canvas))
        item = NoteItem(AnnotationCollection())
        initial_note = item.note_state()

        self.assertTrue(tool._begin_selection_drag(set(), [item], QPointF()))
        tool._apply_drag_delta(QPointF(4.0, -2.0))
        tool._commit_selection_drag()

        self.assertIs(history.state.history, history_list)
        self.assertIs(history.state.redo_stack, redo_list)
        self.assertEqual(len(history_list), 1)
        self.assertIsInstance(history_list[0], SetSceneGeometryCommand)
        self.assertEqual(history_list[0].atom_commands, [])
        self.assertEqual(
            history_list[0].item_commands[0].before_state,
            initial_note,
        )
        self.assertEqual(
            history_list[0].item_commands[0].after_state,
            {**initial_note, "x": 4.0, "y": -2.0},
        )
        self.assertEqual(redo_list, [])
        self.assertEqual(history.push_calls, history_list)
        self.assertIsNone(tool._drag_transaction)

    def test_actual_drag_failure_restores_parent_topology_and_z_value(self) -> None:
        # ADR 0003: a selection move's savepoint is scoped to the gesture's
        # footprint. The dragged item's own topology damage is repaired
        # exactly; the real move path cannot touch other items' parents or
        # z-values, so out-of-footprint repair is no longer part of the
        # contract (it remains covered for unscoped captures by the delete
        # and document-session transaction suites).
        canvas, shapes = self._canvas_with_shapes(count=3)
        parent, child, peer = shapes
        child.setParentItem(parent)
        parent.setZValue(2.0)
        child.setZValue(3.0)
        peer.setZValue(2.0)
        expected_order = list(canvas.scene().items())
        tool = MoveTool(canvas, context=canvas.services.tool_controller.context)

        def corrupt_topology_then_fail(*_args, **_kwargs) -> None:
            child.setParentItem(peer)
            child.setZValue(-4.0)
            raise RuntimeError("drag damaged scene topology")

        try:
            self.assertTrue(
                tool._begin_selection_drag(
                    set(),
                    [child],
                    QPointF(),
                )
            )
            with (
                mock.patch.object(
                    tool.context.move_controller,
                    "move_item",
                    side_effect=corrupt_topology_then_fail,
                ),
                self.assertRaisesRegex(RuntimeError, "drag damaged scene topology"),
            ):
                tool._apply_drag_delta(QPointF(4.0, 5.0))

            self.assertIs(child.parentItem(), parent)
            self.assertEqual(child.zValue(), 3.0)
            self.assertEqual(parent.zValue(), 2.0)
            self.assertEqual(peer.zValue(), 2.0)
            self.assertEqual(list(canvas.scene().items()), expected_order)
            self.assertIsNone(tool._drag_transaction)
            self.assertFalse(tool._drag_selection)
        finally:
            self._dispose_canvas(canvas)

    def test_selection_drag_normal_release_preserves_prior_outline_suspension(
        self,
    ) -> None:
        canvas, shapes = self._canvas_with_shapes(count=1)
        shape = shapes[0]
        shape.setSelected(True)
        canvas.runtime_state.selection_state.suspend_outline = True
        tool = MoveTool(canvas, context=canvas.services.tool_controller.context)
        try:
            self.assertTrue(
                tool._begin_selection_drag(
                    set(),
                    [shape],
                    QPointF(0.0, 0.0),
                )
            )
            tool._apply_drag_delta(QPointF(3.0, 2.0))
            tool._commit_selection_drag()

            self.assertTrue(canvas.runtime_state.selection_state.suspend_outline)
            self.assertEqual(len(canvas.services.history_service.state.history), 1)
            self.assertIsNone(tool._drag_transaction)
        finally:
            self._dispose_canvas(canvas)

    def test_zero_and_net_zero_drags_preserve_redo_without_move_or_history_callbacks(
        self,
    ) -> None:
        redo_entry = object()
        history = _FakeHistoryService(redo_stack=[redo_entry])
        canvas = _FakeMoveCanvas()
        canvas.services.history_service = history
        tool = MoveTool(canvas, context=_tool_context_for(canvas))
        item = NoteItem(AnnotationCollection())

        self.assertTrue(tool._begin_selection_drag(set(), [item], QPointF(4.0, 5.0)))
        tool._apply_drag_delta(QPointF())
        tool._commit_selection_drag()

        self.assertEqual(canvas.moved_items, [])
        self.assertEqual(history.state.history, [])
        self.assertEqual(history.state.redo_stack, [redo_entry])
        self.assertEqual(history.push_calls, [])

        self.assertTrue(tool._begin_selection_drag(set(), [item], QPointF(4.0, 5.0)))
        tool._apply_drag_delta(QPointF(8.0, -3.0))
        tool._apply_drag_delta(QPointF(-8.0, 3.0))
        tool._commit_selection_drag()

        self.assertEqual(
            [(call[1], call[2]) for call in canvas.moved_items],
            [(8.0, -3.0), (-8.0, 3.0)],
        )
        self.assertEqual(history.state.history, [])
        self.assertEqual(history.state.redo_stack, [redo_entry])
        self.assertEqual(history.push_calls, [])

    def test_move_press_uses_one_immutable_selection_generation(self) -> None:
        canvas = _FakeMoveCanvas()
        canvas.services.history_service = _FakeHistoryService()
        note = NoteItem(AnnotationCollection())
        atom = _FakeItem("atom", 1)
        unrelated = _FakeItem("atom", 99)
        selection_reads = 0

        def selected_items():
            nonlocal selection_reads
            selection_reads += 1
            if selection_reads == 1:
                return [note, atom]
            return [unrelated]

        canvas.scene_obj.selectedItems = selected_items
        tool = MoveTool(canvas, context=_tool_context_for(canvas))

        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(2.0, 3.0))))

        self.assertEqual(selection_reads, 1)
        self.assertEqual(tool._selection_atom_ids, {1})
        self.assertEqual(tool._selection_items, [note])
        tool.deactivate()

        select_canvas = _FakeSelectCanvas()
        select_canvas.services.history_service = _FakeHistoryService()
        selected_note = NoteItem(AnnotationCollection())
        select_reads = 0

        def select_items():
            nonlocal select_reads
            select_reads += 1
            return [selected_note]

        select_canvas.scene_obj.selectedItems = select_items
        select_canvas.selection_hit = True
        select_tool = SelectTool(
            select_canvas,
            context=_tool_context_for(select_canvas),
        )

        self.assertTrue(select_tool.on_mouse_press(_FakeEvent(QPointF(6.0, 7.0))))

        self.assertEqual(select_reads, 1)
        self.assertEqual(select_tool._selection_items, [selected_note])
        select_tool.deactivate()

    def test_bond_tool_preview_management_and_snap_helpers(self) -> None:
        canvas = _FakeBondCanvas()
        tool = BondTool(canvas, context=_tool_context_for(canvas))

        with mock.patch.object(
            bond_tool_module, "clear_scene_items", return_value=[]
        ) as clear_helper:
            tool._preview_items = ["old"]
            tool._preview_signature = "single:1"
            tool._clear_preview_items()
            clear_helper.assert_called_once_with(canvas.scene(), ["old"])
            self.assertEqual(tool._preview_items, [])
            self.assertIsNone(tool._preview_signature)

        tool.activate()
        self.assertEqual(canvas.drag_mode, canvas.DragMode.NoDrag)

        tool._preview_items = ["existing"]
        tool._preview_signature = "single:1"
        tool._start_atom_id = 5
        with mock.patch.object(
            bond_tool_module, "update_bond_preview_items_for", return_value=True
        ) as update_helper:
            tool._set_preview_items(QPointF(0.0, 0.0), QPointF(10.0, 0.0))
        update_helper.assert_called_once_with(
            canvas,
            ["existing"],
            QPointF(0.0, 0.0),
            QPointF(10.0, 0.0),
            a_id=5,
            b_id=None,
            style="single",
            order=1,
        )

        with (
            mock.patch.object(
                bond_tool_module, "update_bond_preview_items_for", return_value=False
            ),
            mock.patch.object(
                bond_tool_module, "add_bond_preview_items_for", return_value=["added"]
            ) as add_helper,
            mock.patch.object(bond_tool_module, "clear_scene_items", return_value=[]),
            mock.patch.object(
                bond_tool_module,
                "build_bond_preview_items_for",
                return_value=["preview"],
            ),
        ):
            tool._set_preview_items(QPointF(0.0, 0.0), QPointF(10.0, 0.0))
            add_helper.assert_called_once()
        self.assertEqual(tool._preview_items, ["added"])
        self.assertEqual(tool._preview_signature, "single:1")

        canvas.atom_near = 1
        pos = QPointF(2.0, 3.0)
        _, atom_id = tool._pointer_target(pos)
        snapped = tool._snap_to_atom(pos, atom_id)
        self.assertEqual((snapped.x(), snapped.y()), (10.0, 0.0))
        self.assertEqual(tool._start_atom_id, 1)

        unsnapped = tool._snap_to_atom(pos, atom_id, ignore_start=True)
        self.assertEqual((unsnapped.x(), unsnapped.y()), (2.0, 3.0))

        canvas.atom_near = None
        canvas.bond_near = 0
        pos = QPointF(8.0, 1.0)
        _, atom_id = tool._pointer_target(pos)
        bond_snap = tool._snap_to_atom(pos, atom_id)
        self.assertEqual((bond_snap.x(), bond_snap.y()), (10.0, 0.0))
        endpoint = tool._snap_endpoint(QPointF(0.0, 0.0), QPointF(8.0, 4.0))
        self.assertAlmostEqual(endpoint.x(), 17.320508075688775)
        self.assertAlmostEqual(endpoint.y(), 10.0)

    def test_bond_tool_additional_guard_and_deactivate_paths(self) -> None:
        canvas = _FakeBondCanvas()
        tool = BondTool(canvas, context=_tool_context_for(canvas))
        tool._preview_signature = "single:1"
        tool.deactivate()
        self.assertIsNone(tool._start_pos)
        self.assertIsNone(tool._start_atom_id)
        self.assertIsNone(tool._press_scene_pos)
        self.assertIsNone(tool._preview_signature)

        tool._clear_preview_items()
        self.assertIsNone(tool._preview_signature)

        with mock.patch.object(
            bond_tool_module, "build_bond_preview_items_for", return_value=[]
        ):
            with mock.patch.object(
                bond_tool_module, "add_bond_preview_items_for"
            ) as add_helper:
                tool._set_preview_items(QPointF(0.0, 0.0), QPointF(2.0, 0.0))
        add_helper.assert_not_called()

        self.assertFalse(tool._apply_active_style_to_bond(99))
        canvas.model.bonds[0] = None
        self.assertFalse(tool._apply_active_style_to_bond(0))

        canvas.model.bonds[0] = Bond(1, 2, 2, style="bold_out")
        set_tool_setting_for(canvas, "active_bond_style", "bold_in")
        self.assertTrue(tool._apply_active_style_to_bond(0))
        self.assertEqual(canvas.bond_style_calls[-1], (0, "bold_out", 2))

        canvas.model.bonds[0] = Bond(1, 2, 2, style="single")
        self.assertTrue(tool._apply_active_style_to_bond(0))
        self.assertEqual(canvas.bond_style_calls[-1], (0, "bold_in", 2))

        for plain_style, bold_style in (
            ("double", "bold_in"),
            ("double_center", "bold_center"),
            ("double_outer", "bold_out"),
        ):
            canvas.model.bonds[0] = Bond(1, 2, 2, style=plain_style)
            self.assertTrue(tool._apply_active_style_to_bond(0))
            self.assertEqual(canvas.bond_style_calls[-1], (0, bold_style, 2))
        self.assertFalse(
            tool.on_mouse_press(_FakeEvent(button=Qt.MouseButton.RightButton))
        )

        with (
            mock.patch.object(tool, "_clear_preview_items") as clear_preview,
            mock.patch.object(tool, "_snap_to_atom", return_value=QPointF(8.0, 8.0)),
            mock.patch.object(tool, "_snap_endpoint", return_value=QPointF(9.0, 9.0)),
            mock.patch.object(
                bond_tool_module,
                "default_bond_endpoint_for",
                return_value=QPointF(canvas.default_endpoint),
            ),
        ):
            tool._start_pos = QPointF(1.0, 1.0)
            tool._start_atom_id = 1
            tool._press_scene_pos = None
            self.assertTrue(tool.on_mouse_release(_FakeEvent(QPointF(4.0, 4.0))))
            clear_preview.assert_called_once()
        self.assertEqual(canvas.added_bonds[-1][1], QPointF(canvas.default_endpoint))

        canvas.added_bonds.clear()
        with (
            mock.patch.object(tool, "_clear_preview_items"),
            mock.patch.object(tool, "_snap_to_atom", return_value=QPointF(6.0, 6.0)),
            mock.patch.object(tool, "_snap_endpoint", return_value=QPointF(7.0, 7.0)),
        ):
            tool._start_pos = QPointF(1.0, 1.0)
            tool._start_atom_id = 1
            tool._press_scene_pos = QPointF(0.0, 0.0)
            self.assertTrue(tool.on_mouse_release(_FakeEvent(QPointF(20.0, 0.0))))
        self.assertEqual(canvas.added_bonds[-1][1], QPointF(7.0, 7.0))

    def test_bond_tool_mouse_press_move_release_and_style_dispatch(self) -> None:
        canvas = _FakeBondCanvas()
        tool = BondTool(canvas, context=_tool_context_for(canvas))

        selected_item = _FakeItem("atom", 99)
        selected_item.setSelected(True)
        canvas.scene_obj.selected_items = [selected_item]
        canvas.runtime_state.selection_state.selected_notes = ["note"]
        canvas.atom_near = 1
        with mock.patch.object(tool, "_set_preview_items"):
            self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(2.0, 2.0))))
        self.assertEqual(canvas.scene_obj.clear_selection_calls, 1)
        self.assertEqual(canvas.scene_obj.selectedItems(), [])
        self.assertEqual(canvas.runtime_state.selection_state.selected_notes, [])
        self.assertEqual(canvas.clear_note_selection_calls, 1)
        canvas.atom_near = None

        canvas.item = _FakeItem("bond", 0)
        set_tool_setting_for(canvas, "active_bond_style", "wedge")
        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(1.0, 1.0))))
        self.assertEqual(canvas.bond_style_calls[-1], (0, "wedge", 1))

        set_tool_setting_for(canvas, "active_bond_style", "bold_in")
        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(1.0, 1.0))))
        self.assertEqual(canvas.bond_style_calls[-1], (0, "bold_in", 2))

        set_tool_setting_for(canvas, "active_bond_style", "single")
        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(1.0, 1.0))))
        self.assertEqual(canvas.bond_style_calls[-1], (0, "single", 1))
        self.assertEqual(canvas.cycle_calls, [])

        canvas.model.bonds[0] = Bond(1, 2, 2, style="double")
        set_tool_setting_for(canvas, "active_bond_style", "dotted")
        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(1.0, 1.0))))
        self.assertEqual(canvas.bond_style_calls[-1], (0, "dotted_double", 2))

        canvas.model.bonds[0] = Bond(1, 2, 2, style="bold_in")
        canvas.item = None
        canvas.runtime_state.hover_preview_state.bond_id = 0
        set_tool_setting_for(canvas, "active_bond_style", "bold_in")
        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(1.0, 1.0))))
        self.assertEqual(canvas.bond_style_calls[-1], (0, "bold_in", 2))

        canvas.runtime_state.hover_preview_state.bond_id = None
        canvas.atom_near = 1
        with mock.patch.object(tool, "_set_preview_items") as preview:
            self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(2.0, 2.0))))
            preview.assert_called_once()

        canvas.atom_near = None
        canvas.item = None
        canvas.preferred_item = _FakeItem("bond", 0)
        set_tool_setting_for(canvas, "active_bond_style", "single")
        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(3.0, 3.0))))
        self.assertEqual(canvas.bond_style_calls[-1], (0, "single", 1))
        self.assertEqual(canvas.cycle_calls, [])
        canvas.preferred_item = None

        with mock.patch.object(tool, "_set_preview_items") as preview:
            self.assertTrue(tool.on_mouse_move(_FakeEvent(QPointF(4.0, 4.0))))
            preview.assert_called_once()

        with (
            mock.patch.object(tool, "_clear_preview_items") as clear_preview,
            mock.patch.object(
                bond_tool_module,
                "default_bond_endpoint_for",
                return_value=QPointF(canvas.default_endpoint),
            ),
        ):
            tool._press_scene_pos = QPointF(2.0, 2.0)
            tool._start_pos = QPointF(10.0, 0.0)
            tool._start_atom_id = 1
            self.assertTrue(tool.on_mouse_release(_FakeEvent(QPointF(2.5, 2.5))))
            clear_preview.assert_called_once()
        start, end = canvas.added_bonds[-1]
        self.assertEqual((start.x(), start.y()), (10.0, 0.0))
        self.assertEqual((end.x(), end.y()), (15.0, 0.0))

        tool._start_pos = None
        self.assertFalse(tool.on_mouse_move(_FakeEvent(QPointF(0.0, 0.0))))
        self.assertFalse(tool.on_mouse_release(_FakeEvent(QPointF(0.0, 0.0))))

    def test_arrow_tool_preview_drag_and_deactivate_cleanup(self) -> None:
        canvas = _FakePreviewCanvas()
        tool = ArrowTool(canvas, mode="auto", context=_tool_context_for(canvas))
        tool.activate()

        self.assertEqual(canvas.drag_mode, canvas.DragMode.NoDrag)
        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(1.0, 2.0))))
        self.assertTrue(tool.on_mouse_move(_FakeEvent(QPointF(5.0, 6.0))))
        self.assertEqual(canvas.preview_arrow_calls[-1][2], "reaction")

        self.assertTrue(tool.on_mouse_release(_FakeEvent(QPointF(8.0, 9.0))))
        start, end, arrow_type = canvas.add_arrow_calls[-1]
        self.assertEqual((start.x(), start.y()), (1.0, 2.0))
        self.assertEqual((end.x(), end.y()), (8.0, 9.0))
        self.assertEqual(arrow_type, "reaction")
        self.assertTrue(canvas.scene_obj.removed_items)

        tool.on_mouse_press(_FakeEvent(QPointF(2.0, 3.0)))
        tool.on_mouse_move(_FakeEvent(QPointF(4.0, 7.0)))
        tool.deactivate()
        self.assertIsNone(tool._start_pos)
        self.assertIsNone(tool._preview_item)

    def test_preview_drag_release_clears_start_position_when_commit_raises(
        self,
    ) -> None:
        canvas = _FakePreviewCanvas()
        canvas.services.scene_decoration_service.add_arrow = mock.Mock(
            side_effect=RuntimeError("commit")
        )
        tool = ArrowTool(canvas, mode="auto", context=_tool_context_for(canvas))

        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(1.0, 2.0))))
        self.assertTrue(tool.on_mouse_move(_FakeEvent(QPointF(5.0, 6.0))))

        with self.assertRaisesRegex(RuntimeError, "commit"):
            tool.on_mouse_release(_FakeEvent(QPointF(8.0, 9.0)))

        self.assertIsNone(tool._start_pos)
        self.assertIsNone(tool._preview_item)

    def test_ts_bracket_tool_preview_drag_and_deactivate_cleanup(self) -> None:
        canvas = _FakePreviewCanvas()
        tool = TSBracketTool(canvas, context=_tool_context_for(canvas))
        tool.activate()

        self.assertTrue(tool.on_mouse_press(_FakeEvent(QPointF(3.0, 4.0))))
        self.assertTrue(tool.on_mouse_move(_FakeEvent(QPointF(9.0, 10.0))))
        self.assertEqual(len(canvas.preview_ts_bracket_calls), 1)

        self.assertTrue(tool.on_mouse_release(_FakeEvent(QPointF(12.0, 13.0))))
        start, end, bracket_kind = canvas.add_ts_bracket_calls[-1]
        self.assertEqual((start.x(), start.y()), (3.0, 4.0))
        self.assertEqual((end.x(), end.y()), (12.0, 13.0))
        self.assertEqual(bracket_kind, "square_pair")

        tool.on_mouse_press(_FakeEvent(QPointF(0.0, 1.0)))
        tool.on_mouse_move(_FakeEvent(QPointF(2.0, 3.0)))
        tool.deactivate()
        self.assertIsNone(tool._start_pos)
        self.assertIsNone(tool._preview_item)

    def test_preview_drag_base_and_inherited_false_paths(self) -> None:
        canvas = _FakePreviewCanvas()
        preview_tool = PreviewDragTool(
            "preview", canvas, context=_tool_context_for(canvas)
        )
        with self.assertRaises(NotImplementedError):
            preview_tool._build_preview(QPointF(1.0, 2.0))
        with self.assertRaises(NotImplementedError):
            preview_tool._commit_drag(QPointF(3.0, 4.0))

        tool = ArrowTool(canvas, context=_tool_context_for(canvas))
        self.assertFalse(
            tool.on_mouse_press(_FakeEvent(button=Qt.MouseButton.RightButton))
        )
        self.assertFalse(tool.on_mouse_move(_FakeEvent(QPointF(1.0, 2.0))))
        self.assertFalse(tool.on_mouse_release(_FakeEvent(QPointF(1.0, 2.0))))

    def test_perspective_release_falls_through_when_no_rotation_was_active(
        self,
    ) -> None:
        context = mock.Mock()
        tool = PerspectiveTool(SimpleNamespace(), context=context)

        # No rotation begun: an empty-canvas press started a rubber-band
        # marquee in the base view, and the release must reach the base
        # handler to finalize it instead of being swallowed.
        self.assertFalse(tool.on_mouse_release(_FakeEvent(QPointF(1.0, 2.0))))
        context.end_selection_3d_rotation.assert_not_called()

        tool._rotating = True
        self.assertTrue(tool.on_mouse_release(_FakeEvent(QPointF(1.0, 2.0))))
        context.end_selection_3d_rotation.assert_called_once_with()
        self.assertFalse(tool._rotating)
