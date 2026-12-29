import os
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.runtime_services import canvas_runtime_services

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeySequence, QTransform
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsTextItem,
    QGraphicsView,
)

from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.features.hover import HoverState
from chemvas.ui.canvas.canvas_atom_graphics_state import CanvasAtomGraphicsState
from chemvas.ui.canvas.canvas_input_controller import CanvasInputController
from chemvas.ui.canvas.canvas_insert_state import CanvasInsertState
from chemvas.ui.canvas.canvas_scene_items_state import CanvasSceneItemsState
from chemvas.ui.canvas.input_view_state import InputViewState
from chemvas.ui.canvas.sheet_setup_state import SheetSetupState
from tests.runtime_state import canvas_runtime_state


class _Scene(QGraphicsScene):
    def __init__(self) -> None:
        super().__init__()
        self.focus_item_override = None

    def focusItem(self):
        if self.focus_item_override is not None:
            return self.focus_item_override
        return super().focusItem()


class _FakeEvent:
    def __init__(
        self,
        *,
        key=Qt.Key.Key_unknown,
        text="",
        modifiers=Qt.KeyboardModifier.NoModifier,
        matches=None,
        event_type=None,
        gesture_type=None,
    ) -> None:
        self._key = key
        self._text = text
        self._modifiers = modifiers
        self._matches = set(matches or ())
        self._event_type = event_type
        self._gesture_type = gesture_type
        self.accept = mock.Mock()

    def key(self):
        return self._key

    def text(self):
        return self._text

    def modifiers(self):
        return self._modifiers

    def matches(self, standard_key) -> bool:
        return standard_key in self._matches

    def type(self):
        return self._event_type

    def gestureType(self):
        return self._gesture_type


class _Canvas(QGraphicsView):
    def __init__(self) -> None:
        self.scene_obj = _Scene()
        super().__init__(self.scene_obj)
        insert_state = CanvasInsertState()
        insert_state.template_active = False
        self.runtime_state = canvas_runtime_state(
            atom_graphics_state=CanvasAtomGraphicsState(),
            hover_preview_state=HoverState(),
            input_view_state=InputViewState(),
            insert_state=insert_state,
            scene_items_state=CanvasSceneItemsState(),
            sheet_setup_state=SheetSetupState(),
        )
        insert_controller = SimpleNamespace(
            cancel_template_insert=mock.Mock(),
        )
        self.history_service = SimpleNamespace(
            undo=mock.Mock(),
            redo=mock.Mock(),
        )
        scene_clipboard_controller = SimpleNamespace(
            copy_selection_to_clipboard=mock.Mock(return_value=False),
            paste_selection_from_clipboard=mock.Mock(return_value=False),
        )
        scene_delete_controller = SimpleNamespace(
            delete_selected_items=mock.Mock(),
            delete_atom=mock.Mock(),
            delete_bond=mock.Mock(),
            delete_ring=mock.Mock(),
        )
        atom_label_service = SimpleNamespace(add_or_update_atom_label=mock.Mock())
        self.hover_controller = SimpleNamespace(
            clear_hover_highlight=mock.Mock(),
            refresh=mock.Mock(),
        )
        self.chemdraw_shortcut_service = SimpleNamespace(
            handle_shortcut=mock.Mock(return_value=False)
        )
        self.tool_mode_controller = SimpleNamespace(set_tool=mock.Mock())
        self.services = canvas_runtime_services(
            history_service=self.history_service,
            insert_controller=insert_controller,
            scene_clipboard_controller=scene_clipboard_controller,
            scene_delete_controller=scene_delete_controller,
            atom_label_service=atom_label_service,
            hover=self.hover_controller,
            chemdraw_shortcut_service=self.chemdraw_shortcut_service,
        )
        self.undo = mock.Mock(
            side_effect=AssertionError("canvas undo wrapper should not run")
        )
        self.redo = mock.Mock(
            side_effect=AssertionError("canvas redo wrapper should not run")
        )
        self.copy_selection_to_clipboard = mock.Mock(
            side_effect=AssertionError("canvas copy wrapper should not run")
        )
        self.paste_selection_from_clipboard = mock.Mock(
            side_effect=AssertionError("canvas paste wrapper should not run")
        )
        self.delete_selected_items = mock.Mock(
            side_effect=AssertionError("canvas delete wrapper should not run")
        )
        self.clear_atom_label = mock.Mock(
            side_effect=AssertionError("canvas label wrapper should not run")
        )
        self.delete_atom = mock.Mock(
            side_effect=AssertionError("canvas atom delete wrapper should not run")
        )
        self.delete_bond = mock.Mock(
            side_effect=AssertionError("canvas bond delete wrapper should not run")
        )
        self._ring_for_bond = mock.Mock(return_value=None)
        self.delete_ring = mock.Mock()
        self.model = MoleculeModel(
            atoms={
                7: Atom("C", 0.0, 0.0),
                8: Atom("O", 1.0, 0.0),
            },
            bonds=[Bond(7, 8, 1), Bond(7, 8, 1)],
        )

    def add_selected_item(self):
        item = QGraphicsRectItem(0.0, 0.0, 4.0, 4.0)
        item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.scene_obj.addItem(item)
        item.setSelected(True)
        return item


def _input_controller(canvas: _Canvas) -> CanvasInputController:
    return CanvasInputController(
        canvas,
        scene_delete_controller=canvas.services.scene_delete_controller,
        scene_clipboard_controller=canvas.services.scene_clipboard_controller,
        history_service=canvas.services.history_service,
        hover_controller=canvas.hover_controller,
        chemdraw_shortcut_service=canvas.chemdraw_shortcut_service,
        tool_mode_controller=canvas.tool_mode_controller,
        prepare_for_document_edit=mock.Mock(),
    )


class CanvasInputControllerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_key_press_event_covers_text_editor_escape_and_standard_shortcuts(
        self,
    ) -> None:
        canvas = _Canvas()
        controller = _input_controller(canvas)

        focus_item = QGraphicsTextItem()
        focus_item.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        canvas.scene_obj.focus_item_override = focus_item
        with mock.patch.object(
            QGraphicsView, "keyPressEvent", new=mock.Mock(return_value=None)
        ) as base_key_press:
            controller.key_press_event(_FakeEvent(key=Qt.Key.Key_A))
        base_key_press.assert_called_once()

        canvas = _Canvas()
        controller = _input_controller(canvas)
        canvas.scene_obj.focus_item_override = QGraphicsTextItem()
        canvas.runtime_state.insert_state.template_active = True
        template_event = _FakeEvent(key=Qt.Key.Key_Escape)
        controller.key_press_event(template_event)
        canvas.tool_mode_controller.set_tool.assert_called_once_with("select")
        canvas.services.insert_controller.cancel_template_insert.assert_not_called()
        template_event.accept.assert_called_once_with()

        canvas = _Canvas()
        controller = _input_controller(canvas)
        undo_event = _FakeEvent(
            key=Qt.Key.Key_Z, matches={QKeySequence.StandardKey.Undo}
        )
        redo_event = _FakeEvent(
            key=Qt.Key.Key_Y, matches={QKeySequence.StandardKey.Redo}
        )
        copy_event = _FakeEvent(
            key=Qt.Key.Key_C, matches={QKeySequence.StandardKey.Copy}
        )
        paste_event = _FakeEvent(
            key=Qt.Key.Key_V, matches={QKeySequence.StandardKey.Paste}
        )
        canvas.services.scene_clipboard_controller.copy_selection_to_clipboard.return_value = True
        canvas.services.scene_clipboard_controller.paste_selection_from_clipboard.return_value = True

        controller.key_press_event(undo_event)
        controller.key_press_event(redo_event)
        controller.key_press_event(copy_event)
        controller.key_press_event(paste_event)

        canvas.history_service.undo.assert_called_once_with()
        canvas.history_service.redo.assert_called_once_with()
        canvas.services.scene_clipboard_controller.copy_selection_to_clipboard.assert_called_once_with()
        canvas.services.scene_clipboard_controller.paste_selection_from_clipboard.assert_called_once_with()
        canvas.undo.assert_not_called()
        canvas.redo.assert_not_called()
        canvas.copy_selection_to_clipboard.assert_not_called()
        canvas.paste_selection_from_clipboard.assert_not_called()
        undo_event.accept.assert_called_once_with()
        redo_event.accept.assert_called_once_with()
        copy_event.accept.assert_called_once_with()
        paste_event.accept.assert_called_once_with()

    def test_key_press_select_all_switches_to_select_tool_and_selects(self) -> None:
        canvas = _Canvas()
        controller = _input_controller(canvas)
        event = _FakeEvent(
            key=Qt.Key.Key_A, matches={QKeySequence.StandardKey.SelectAll}
        )

        select_all = mock.Mock(return_value=True)
        canvas.services.selection = SimpleNamespace(select_all=select_all)
        controller.key_press_event(event)

        canvas.tool_mode_controller.set_tool.assert_called_once_with("select")
        select_all.assert_called_once_with()
        event.accept.assert_called_once_with()

    def test_key_press_ctrl_g_groups_and_ctrl_shift_g_ungroups(self) -> None:
        canvas = _Canvas()
        controller = _input_controller(canvas)
        group_event = _FakeEvent(
            key=Qt.Key.Key_G,
            modifiers=Qt.KeyboardModifier.ControlModifier,
        )
        ungroup_event = _FakeEvent(
            key=Qt.Key.Key_G,
            modifiers=Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.ShiftModifier,
        )

        with (
            mock.patch(
                "chemvas.ui.canvas.canvas_input_controller.group_selection_for",
                return_value=True,
            ) as group,
            mock.patch(
                "chemvas.ui.canvas.canvas_input_controller.ungroup_selection_for",
                return_value=True,
            ) as ungroup,
        ):
            controller.key_press_event(group_event)
            controller.key_press_event(ungroup_event)

        group.assert_called_once_with(canvas)
        ungroup.assert_called_once_with(canvas)
        group_event.accept.assert_called_once_with()
        ungroup_event.accept.assert_called_once_with()

    def test_key_press_g_with_extra_modifiers_does_not_group(self) -> None:
        canvas = _Canvas()
        controller = _input_controller(canvas)
        control = Qt.KeyboardModifier.ControlModifier
        alt = Qt.KeyboardModifier.AltModifier
        meta = Qt.KeyboardModifier.MetaModifier
        shift = Qt.KeyboardModifier.ShiftModifier

        with (
            mock.patch(
                "chemvas.ui.canvas.canvas_input_controller.group_selection_for"
            ) as group,
            mock.patch(
                "chemvas.ui.canvas.canvas_input_controller.ungroup_selection_for"
            ) as ungroup,
            mock.patch.object(
                QGraphicsView, "keyPressEvent", new=mock.Mock(return_value=None)
            ),
        ):
            for modifiers in (
                control | alt,
                control | alt | shift,
                control | meta,
                control | meta | shift,
            ):
                controller.key_press_event(
                    _FakeEvent(key=Qt.Key.Key_G, modifiers=modifiers)
                )

        group.assert_not_called()
        ungroup.assert_not_called()

    def test_meta_combinations_are_not_chemdraw_shortcuts(self) -> None:
        canvas = _Canvas()
        controller = _input_controller(canvas)
        canvas.chemdraw_shortcut_service.handle_shortcut.return_value = True
        canvas.runtime_state.hover_preview_state.atom_id = 3
        meta = Qt.KeyboardModifier.MetaModifier

        with mock.patch(
            "chemvas.ui.canvas.canvas_input_controller.scene_pos_from_global_pos_for",
            return_value=None,
        ):
            for modifiers in (meta, meta | Qt.KeyboardModifier.ShiftModifier):
                event = _FakeEvent(key=Qt.Key.Key_1, text="1", modifiers=modifiers)
                self.assertFalse(controller.handle_chemdraw_shortcut(event))
                self.assertFalse(controller.should_override_chemdraw_shortcut(event))

        canvas.chemdraw_shortcut_service.handle_shortcut.assert_not_called()

    def test_handle_view_key_applies_only_zoom_and_fit_keys(self) -> None:
        canvas = _Canvas()
        controller = _input_controller(canvas)
        control = Qt.KeyboardModifier.ControlModifier

        with (
            mock.patch(
                "chemvas.ui.canvas.canvas_input_controller.zoom_in_for"
            ) as zoom_in,
            mock.patch(
                "chemvas.ui.canvas.canvas_input_controller.zoom_out_for"
            ) as zoom_out,
        ):
            assert controller.handle_view_key(
                _FakeEvent(key=Qt.Key.Key_Equal, modifiers=control)
            )
            assert controller.handle_view_key(
                _FakeEvent(key=Qt.Key.Key_Minus, modifiers=control)
            )
            for key, text in (
                (Qt.Key.Key_Plus, "+"),
                (Qt.Key.Key_Space, " "),
                (Qt.Key.Key_Delete, ""),
            ):
                assert not controller.handle_view_key(_FakeEvent(key=key, text=text))
        zoom_in.assert_called_once_with(canvas)
        zoom_out.assert_called_once_with(canvas)

    def test_key_press_event_view_function_keys_and_cut(self) -> None:
        canvas = _Canvas()
        controller = _input_controller(canvas)

        with (
            mock.patch(
                "chemvas.ui.canvas.canvas_input_controller.reset_zoom_for"
            ) as reset_zoom,
            mock.patch(
                "chemvas.ui.canvas.canvas_input_controller.fit_canvas_to_view_for"
            ) as fit_view,
            mock.patch(
                "chemvas.ui.canvas.canvas_input_controller.zoom_in_for"
            ) as zoom_in,
            mock.patch(
                "chemvas.ui.canvas.canvas_input_controller.zoom_out_for"
            ) as zoom_out,
        ):
            for key in (Qt.Key.Key_F5, Qt.Key.Key_F6, Qt.Key.Key_F7, Qt.Key.Key_F8):
                event = _FakeEvent(key=key)
                controller.key_press_event(event)
                event.accept.assert_called_once_with()
        reset_zoom.assert_called_once_with(canvas)
        fit_view.assert_called_once_with(canvas)
        zoom_in.assert_called_once_with(canvas)
        zoom_out.assert_called_once_with(canvas)

        cut_event = _FakeEvent(key=Qt.Key.Key_X, matches={QKeySequence.StandardKey.Cut})
        canvas.services.scene_clipboard_controller.copy_selection_to_clipboard.return_value = True
        controller.key_press_event(cut_event)
        canvas.services.scene_clipboard_controller.copy_selection_to_clipboard.assert_called_once_with(
            cutting=True
        )
        canvas.services.scene_delete_controller.delete_selected_items.assert_called_once_with()
        cut_event.accept.assert_called_once_with()

        canvas = _Canvas()
        controller = _input_controller(canvas)
        empty_cut_event = _FakeEvent(
            key=Qt.Key.Key_X, matches={QKeySequence.StandardKey.Cut}
        )
        with mock.patch.object(
            QGraphicsView, "keyPressEvent", new=mock.Mock(return_value=None)
        ):
            controller.key_press_event(empty_cut_event)
        canvas.services.scene_delete_controller.delete_selected_items.assert_not_called()
        empty_cut_event.accept.assert_not_called()

    def test_escape_returns_to_selection_and_unhandled_clipboard_keys_fall_through(
        self,
    ) -> None:
        canvas = _Canvas()
        controller = _input_controller(canvas)

        escape_event = _FakeEvent(key=Qt.Key.Key_Escape)
        copy_event = _FakeEvent(
            key=Qt.Key.Key_C, matches={QKeySequence.StandardKey.Copy}
        )
        paste_event = _FakeEvent(
            key=Qt.Key.Key_V, matches={QKeySequence.StandardKey.Paste}
        )

        with mock.patch.object(
            QGraphicsView, "keyPressEvent", new=mock.Mock(return_value=None)
        ) as base_key_press:
            controller.key_press_event(escape_event)
            controller.key_press_event(copy_event)
            controller.key_press_event(paste_event)

        self.assertEqual(base_key_press.call_count, 2)
        escape_event.accept.assert_called_once_with()
        controller.tool_mode_controller.set_tool.assert_called_once_with("select")
        copy_event.accept.assert_not_called()
        paste_event.accept.assert_not_called()

    def test_modified_delete_without_cut_leaves_scene_and_gesture_alone(self):
        canvas = _Canvas()
        controller = _input_controller(canvas)
        flags = Qt.KeyboardModifier
        delete = controller.scene_delete
        hover = canvas.runtime_state.hover_preview_state
        targets = ((7, None), (8, None), (None, 0), (None, None))
        with mock.patch.object(QGraphicsView, "keyPressEvent") as forward:
            for key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                for modifiers in (
                    flags.ControlModifier,
                    flags.AltModifier,
                    flags.ShiftModifier,
                    flags.MetaModifier,
                    flags.MetaModifier | flags.KeypadModifier,
                ):
                    with self.subTest(key=key, modifiers=modifiers):
                        for atom, bond in targets:
                            hover.atom_id, hover.bond_id = atom, bond
                            if atom is None and bond is None:
                                canvas.add_selected_item()
                            event = _FakeEvent(key=key, modifiers=modifiers)
                            controller.key_press_event(event)
                            forward.assert_called_with(canvas, event)
                            event.accept.assert_not_called()
                            canvas.scene_obj.clearSelection()
        controller._prepare_for_document_edit.assert_not_called()
        delete.delete_selected_items.assert_not_called()
        delete.delete_atom.assert_not_called()
        delete.delete_bond.assert_not_called()
        controller.atom_labels.add_or_update_atom_label.assert_not_called()

    def test_offsheet_delete_override_leaves_modified_keys_to_qt(self):
        canvas = _Canvas()
        controller = _input_controller(canvas)
        canvas.services.selection.preferred_structure_hit_at_scene_pos = mock.Mock(
            return_value=SimpleNamespace(kind="atom")
        )
        module = "chemvas.ui.canvas.canvas_input_controller"
        flags = Qt.KeyboardModifier
        with (
            mock.patch(f"{module}.scene_pos_from_global_pos_for"),
            mock.patch(f"{module}.scene_pos_in_sheet_for", return_value=False),
            mock.patch(f"{module}.notify_error_for") as notify,
            mock.patch.object(QGraphicsView, "keyPressEvent"),
        ):
            for key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                plain = _FakeEvent(key=key, modifiers=flags.KeypadModifier)
                self.assertTrue(controller.should_override_chemdraw_shortcut(plain))
                for modifiers in (flags.MetaModifier, flags.ShiftModifier):
                    event = _FakeEvent(key=key, modifiers=modifiers)
                    self.assertFalse(
                        controller.should_override_chemdraw_shortcut(event)
                    )
                    controller.key_press_event(event)
            notify.assert_not_called()
            controller._prepare_for_document_edit.assert_not_called()

    def test_modified_delete_in_note_is_forwarded_before_scene_cut(self):
        canvas = _Canvas()
        controller = _input_controller(canvas)
        note = QGraphicsTextItem()
        note.setData(0, "note")
        note.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        canvas.scene_obj.focus_item_override = note
        event = _FakeEvent(
            key=Qt.Key.Key_Delete,
            modifiers=Qt.KeyboardModifier.ShiftModifier,
            matches={QKeySequence.StandardKey.Cut},
        )
        with mock.patch.object(QGraphicsView, "keyPressEvent") as forward:
            controller.key_press_event(event)
            forward.assert_called_once_with(canvas, event)
        controller.scene_clipboard.copy_selection_to_clipboard.assert_not_called()
        controller._prepare_for_document_edit.assert_not_called()

    def test_refused_shift_delete_cut_preserves_selection_and_hover_target(self):
        for selected in (True, False):
            with self.subTest(selected=selected):
                canvas = _Canvas()
                controller = _input_controller(canvas)
                if selected:
                    canvas.add_selected_item()
                canvas.runtime_state.hover_preview_state.atom_id = 7
                # Model Qt platforms that bind Shift+Delete to Cut.
                event = _FakeEvent(
                    key=Qt.Key.Key_Delete,
                    modifiers=Qt.KeyboardModifier.ShiftModifier,
                    matches={QKeySequence.StandardKey.Cut},
                )
                controller.key_press_event(event)
                clipboard = canvas.services.scene_clipboard_controller
                clipboard.copy_selection_to_clipboard.assert_called_once_with(
                    cutting=True
                )
                delete = canvas.services.scene_delete_controller
                delete.delete_selected_items.assert_not_called()
                delete.delete_atom.assert_not_called()
                event.accept.assert_called_once_with()

    def test_key_press_event_covers_delete_chemdraw_and_fallback_paths(self) -> None:
        canvas = _Canvas()
        controller = _input_controller(canvas)
        canvas.add_selected_item()
        selected_delete_event = _FakeEvent(key=Qt.Key.Key_Delete)
        controller.key_press_event(selected_delete_event)
        canvas.services.scene_delete_controller.delete_selected_items.assert_called_once_with()
        canvas.delete_selected_items.assert_not_called()
        selected_delete_event.accept.assert_called_once_with()

        canvas = _Canvas()
        controller = _input_controller(canvas)
        note = QGraphicsTextItem("note")
        note.setData(0, "note")
        canvas.scene_obj.addItem(note)
        canvas.runtime_state.selection_state.selected_notes = [note]
        note_delete_event = _FakeEvent(key=Qt.Key.Key_Delete)
        controller.key_press_event(note_delete_event)
        canvas.services.scene_delete_controller.delete_selected_items.assert_called_once_with()
        note_delete_event.accept.assert_called_once_with()

        canvas = _Canvas()
        controller = _input_controller(canvas)
        canvas.runtime_state.hover_preview_state.atom_id = 7
        atom_delete_event = _FakeEvent(key=Qt.Key.Key_Delete)
        controller.key_press_event(atom_delete_event)
        canvas.hover_controller.clear_hover_highlight.assert_called_once_with()
        canvas.services.scene_delete_controller.delete_atom.assert_called_once_with(
            7, record=True
        )
        canvas.delete_atom.assert_not_called()
        atom_delete_event.accept.assert_called_once_with()

        canvas = _Canvas()
        controller = _input_controller(canvas)
        canvas.runtime_state.hover_preview_state.atom_id = 8
        label_clear_event = _FakeEvent(key=Qt.Key.Key_Backspace)
        controller.key_press_event(label_clear_event)
        canvas.services.atom_label_service.add_or_update_atom_label.assert_called_once_with(
            8, "C", show_carbon=False
        )
        canvas.clear_atom_label.assert_not_called()
        canvas.services.scene_delete_controller.delete_atom.assert_not_called()
        label_clear_event.accept.assert_called_once_with()

        # A labelled atom with no bonds is deleted, not turned into an
        # invisible carbon: hiding the label would leave nothing to see.
        canvas = _Canvas()
        controller = _input_controller(canvas)
        canvas.model.bonds = []
        canvas.runtime_state.hover_preview_state.atom_id = 8
        lone_delete_event = _FakeEvent(key=Qt.Key.Key_Delete)
        controller.key_press_event(lone_delete_event)
        canvas.services.atom_label_service.add_or_update_atom_label.assert_not_called()
        canvas.services.scene_delete_controller.delete_atom.assert_called_once_with(
            8, record=True
        )
        lone_delete_event.accept.assert_called_once_with()

        canvas = _Canvas()
        controller = _input_controller(canvas)
        canvas.runtime_state.hover_preview_state.bond_id = 1

        def clear_hover() -> None:
            canvas.runtime_state.hover_preview_state.bond_id = None

        canvas.hover_controller.clear_hover_highlight.side_effect = clear_hover
        bond_delete_event = _FakeEvent(key=Qt.Key.Key_Delete)
        controller.key_press_event(bond_delete_event)
        canvas.hover_controller.clear_hover_highlight.assert_called_once_with()
        canvas.services.scene_delete_controller.delete_bond.assert_called_once_with(
            1, record=True
        )
        canvas.delete_bond.assert_not_called()
        bond_delete_event.accept.assert_called_once_with()

        canvas = _Canvas()
        controller = _input_controller(canvas)
        noop_delete_event = _FakeEvent(key=Qt.Key.Key_Delete)
        controller.key_press_event(noop_delete_event)
        noop_delete_event.accept.assert_called_once_with()
        canvas.services.scene_delete_controller.delete_ring.assert_not_called()

        canvas = _Canvas()
        canvas.chemdraw_shortcut_service.handle_shortcut.return_value = True
        controller = _input_controller(canvas)
        shortcut_event = _FakeEvent(key=Qt.Key.Key_A)
        controller.key_press_event(shortcut_event)
        canvas.chemdraw_shortcut_service.handle_shortcut.assert_called_once_with(
            shortcut_event
        )
        shortcut_event.accept.assert_called_once_with()

        canvas = _Canvas()
        controller = _input_controller(canvas)
        fallback_event = _FakeEvent(key=Qt.Key.Key_A)
        with mock.patch.object(
            QGraphicsView, "keyPressEvent", new=mock.Mock(return_value=None)
        ) as base_key_press:
            controller.key_press_event(fallback_event)
        base_key_press.assert_called_once()

    def test_shortcut_override_and_event_paths_cover_service_and_native_gesture(
        self,
    ) -> None:
        canvas = _Canvas()
        canvas.chemdraw_shortcut_service.handle_shortcut.return_value = True
        controller = _input_controller(canvas)

        event = _FakeEvent(key=Qt.Key.Key_A)
        self.assertTrue(controller.handle_chemdraw_shortcut(event))
        canvas.chemdraw_shortcut_service.handle_shortcut.assert_called_once_with(event)

        atom_event = _FakeEvent(
            key=Qt.Key.Key_Return,
            modifiers=Qt.KeyboardModifier.NoModifier,
        )
        canvas.runtime_state.hover_preview_state.atom_id = 3
        self.assertTrue(controller.should_override_chemdraw_shortcut(atom_event))

        bond_event = _FakeEvent(
            key=Qt.Key.Key_unknown,
            text="b",
            modifiers=Qt.KeyboardModifier.ShiftModifier,
        )
        canvas.runtime_state.hover_preview_state.atom_id = None
        canvas.runtime_state.hover_preview_state.bond_id = 5
        self.assertTrue(controller.should_override_chemdraw_shortcut(bond_event))

        reject_event = _FakeEvent(
            key=Qt.Key.Key_unknown,
            text="c",
            modifiers=Qt.KeyboardModifier.ControlModifier,
        )
        canvas.runtime_state.hover_preview_state.bond_id = None
        self.assertFalse(controller.should_override_chemdraw_shortcut(reject_event))
        self.assertEqual(canvas.hover_controller.refresh.call_count, 3)

        canvas = _Canvas()
        controller = _input_controller(canvas)
        canvas.runtime_state.hover_preview_state.atom_id = 3
        shortcut_override_event = _FakeEvent(
            event_type=QEvent.Type.ShortcutOverride,
            key=Qt.Key.Key_Return,
        )
        with mock.patch.object(
            QGraphicsView, "event", new=mock.Mock(return_value=False)
        ) as base_event:
            self.assertTrue(controller.event(shortcut_override_event))
        canvas.hover_controller.refresh.assert_called_once_with()
        shortcut_override_event.accept.assert_called_once_with()
        base_event.assert_not_called()

        class _FakeNativeGestureEvent(_FakeEvent):
            pass

        canvas = _Canvas()
        controller = _input_controller(canvas)
        canvas.runtime_state.input_view_state.base_transform = QTransform().translate(
            3.0, 4.0
        )
        canvas.setTransform(QTransform().scale(2.0, 2.0))
        native_event = _FakeNativeGestureEvent(
            event_type=QEvent.Type.NativeGesture,
            gesture_type=Qt.NativeGestureType.ZoomNativeGesture,
        )
        with mock.patch.object(
            QGraphicsView, "event", new=mock.Mock(return_value=False)
        ) as base_event:
            self.assertTrue(
                controller.event(
                    native_event, native_gesture_event_type=_FakeNativeGestureEvent
                )
            )
        self.assertTrue(
            canvas.runtime_state.input_view_state.base_transform.isIdentity()
        )
        self.assertTrue(canvas.transform().isIdentity())
        native_event.accept.assert_called_once_with()
        base_event.assert_not_called()

        canvas = _Canvas()
        controller = _input_controller(canvas)
        fallback_event = _FakeNativeGestureEvent(
            event_type=QEvent.Type.NativeGesture,
            gesture_type=object(),
        )
        with mock.patch.object(
            QGraphicsView, "event", new=mock.Mock(return_value=False)
        ) as base_event:
            self.assertFalse(
                controller.event(
                    fallback_event, native_gesture_event_type=_FakeNativeGestureEvent
                )
            )
        base_event.assert_called_once()
