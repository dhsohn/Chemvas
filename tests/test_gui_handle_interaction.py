import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QEventLoop, QPointF, QRectF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QToolButton

from chemvas.bootstrap.main_window import build_main_window
from chemvas.ui.annotations.state import scene_item_state_for
from chemvas.ui.canvas.canvas_hit_testing_service import CanvasHitTestingService
from chemvas.ui.canvas.canvas_tool_settings_state import set_tool_setting_for
from chemvas.ui.canvas.input_view_access import set_zoom_for
from chemvas.ui.scene.scene_decoration_access import add_ts_bracket_for
from chemvas.ui.window.main_window_ports import active_canvas_for_window


class GuiHandleInteractionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        self.window = build_main_window()
        self.window.show()
        active_canvas_for_window(self.window).setFocus()
        self._drain_events()

    def tearDown(self) -> None:
        document_service = self.window.services.canvas_document_service
        for canvas in self.window.tab_references.all_canvases():
            document_service.mark_clean(canvas)
        self.window.close()
        self._drain_events()

    def _drain_events(self) -> None:
        # QTest.qWait without its sleep: nothing these tests wait for runs on a
        # timer longer than 0 ms.
        self.app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_first_click_on_an_orbital_exposes_its_resize_handle(self):
        canvas = active_canvas_for_window(self.window)
        canvas.services.tool_mode_controller.set_tool("select")
        set_tool_setting_for(canvas, "active_orbital_type", "p")
        canvas.services.scene_decoration_service.add_orbital(QPointF(0, 0))
        orbital = canvas.runtime_state.orbital_items()[0]
        point = canvas.mapFromScene(
            orbital.childItems()[0].sceneBoundingRect().center()
        )
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.app.processEvents()
        self.assertEqual(
            [
                handle.data(1)
                for handle in canvas.runtime_state.handle_state.active_handles
            ],
            ["orbital_scale", "orbital_rotate"],
        )
        handle = canvas.runtime_state.handle_state.active_handles[0]
        start = canvas.mapFromScene(handle.pos())
        end = canvas.mapFromScene(handle.pos() + QPointF(30, 0))
        QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(canvas.viewport(), end, 30)
        QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
        self.assertGreater(orbital.scale(), 1.0)
        canvas.services.history_service.undo()
        self.assertAlmostEqual(orbital.scale(), 1.0)

    def test_second_click_on_an_orbital_hides_its_handles(self):
        canvas = active_canvas_for_window(self.window)
        canvas.services.tool_mode_controller.set_tool("select")
        set_tool_setting_for(canvas, "active_orbital_type", "p")
        orbital = canvas.services.scene_decoration_service.add_orbital(QPointF(0, 0))
        set_zoom_for(canvas, 1.0)
        point = canvas.mapFromScene(
            orbital.childItems()[0].sceneBoundingRect().center()
        )
        for count in (2, 0, 2):
            QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
            self.app.processEvents()
            self.assertEqual(
                len(canvas.runtime_state.handle_state.active_handles), count
            )
            self.assertTrue(orbital.isSelected())

    def _select_p_orbital(self):
        canvas = active_canvas_for_window(self.window)
        canvas.services.tool_mode_controller.set_tool("select")
        set_tool_setting_for(canvas, "active_orbital_type", "p")
        orbital = canvas.services.scene_decoration_service.add_orbital(QPointF(0, 0))
        set_zoom_for(canvas, 4.0)
        canvas.centerOn(0, 0)
        point = orbital.childItems()[0].sceneBoundingRect().center()
        QTest.mouseClick(
            canvas.viewport(), Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(point)
        )
        return canvas, orbital

    def _drag_orbital_grip(self, canvas, kind, offset, delta):
        handle = next(
            h
            for h in canvas.runtime_state.handle_state.active_handles
            if h.data(1) == kind
        )
        start = handle.scenePos() + offset
        left = Qt.MouseButton.LeftButton
        view = canvas.viewport()
        QTest.mousePress(view, left, pos=canvas.mapFromScene(start))
        QTest.mouseMove(view, canvas.mapFromScene(start + delta / 2))
        QTest.mouseRelease(view, left, pos=canvas.mapFromScene(start + delta))

    def test_dragging_scale_grip_outward_twice_keeps_growing_orbital(self):
        canvas, orbital = self._select_p_orbital()
        radius = orbital.base_handle_dist
        self._drag_orbital_grip(canvas, "orbital_scale", QPointF(), QPointF(radius, 0))
        self.assertAlmostEqual(orbital.scale(), 2.0)
        self._drag_orbital_grip(canvas, "orbital_scale", QPointF(1, 0), QPointF(2, 0))
        self.assertAlmostEqual(orbital.scale(), 2.0 * (radius + 3) / (radius + 1))
        self.assertEqual(orbital.rotation(), 0.0)
        after = orbital.orbital_state()
        canvas.services.history_service.undo()
        self.assertAlmostEqual(orbital.scale(), 2.0)
        canvas.services.history_service.redo()
        self.assertEqual(orbital.orbital_state(), after)

    def test_orbital_resize_after_undo_and_redo_keeps_the_center_fixed(self):
        canvas, orbital = self._select_p_orbital()
        delta = QPointF(orbital.base_handle_dist / 2, 0)
        self._drag_orbital_grip(canvas, "orbital_scale", QPointF(), delta)
        history = canvas.services.history_service
        for action in (history.undo, history.redo):
            action()
            self.assertEqual(
                [h.data(1) for h in canvas.runtime_state.handle_state.active_handles],
                ["orbital_scale", "orbital_rotate"],
            )
        self._drag_orbital_grip(canvas, "orbital_scale", QPointF(), delta)
        self.assertAlmostEqual(orbital.scale(), 2.25)
        self.assertEqual(orbital.orbital_state()["center"], (0.0, 0.0))

        canvas.services.handle_overlay_service.clear_handles()
        history.undo()
        history.redo()
        self.assertTrue(orbital.isSelected())
        self.assertEqual(canvas.runtime_state.handle_state.active_handles, [])

    def test_rotation_grip_adds_the_sweep_to_the_existing_orbital_angle(self):
        canvas, orbital = self._select_p_orbital()
        radius = orbital.base_handle_dist
        for expected in (90.0, 180.0):
            self._drag_orbital_grip(
                canvas,
                "orbital_rotate",
                QPointF(0, -1),
                QPointF(radius + 1, radius + 1),
            )
            self.assertAlmostEqual(orbital.rotation(), expected)
            self.assertAlmostEqual(orbital.scale(), 1.0)
        canvas.services.history_service.undo()
        self.assertAlmostEqual(orbital.rotation(), 90.0)
        canvas.services.history_service.redo()
        self.assertAlmostEqual(orbital.rotation(), 180.0)

    def test_orbital_frame_tracks_resize_and_rotation_before_and_after_release(self):
        canvas, orbital = self._select_p_orbital()
        radius = orbital.base_handle_dist
        view = canvas.viewport()
        left = Qt.MouseButton.LeftButton
        for kind, delta in (
            ("orbital_scale", QPointF(radius, 0)),
            ("orbital_rotate", QPointF(radius, radius)),
        ):
            start = next(
                handle.scenePos()
                for handle in canvas.runtime_state.handle_state.active_handles
                if handle.data(1) == kind
            )
            QTest.mousePress(view, left, pos=canvas.mapFromScene(start))
            QTest.mouseMove(view, canvas.mapFromScene(start + delta / 2))
            for released in (False, True):
                if released:
                    QTest.mouseRelease(
                        view, left, pos=canvas.mapFromScene(start + delta)
                    )
                with self.subTest(kind=kind, released=released):
                    (frame,) = (
                        item
                        for item in canvas.scene().items()
                        if item.data(0) == "selection_outline"
                        and item.data(2) == {"kind": "frame"}
                    )
                    self.assertEqual(
                        frame.mapRectToScene(frame.path().boundingRect()),
                        canvas.services.selection.outline_service.current_selection_frame_rect(),
                    )

    def test_orbital_options_include_molecular_orbital_kinds(self):
        canvas = active_canvas_for_window(self.window)
        canvas.services.tool_mode_controller.set_tool("orbital")
        for label, kind in (
            ("MO bonding", "mo_bonding"),
            ("MO antibonding", "mo_antibonding"),
        ):
            buttons = [
                button
                for button in self.window.findChildren(QToolButton)
                if button.toolTip() == f"Orbital: {label}"
            ]
            self.assertEqual(len(buttons), 1)
            self.assertTrue(buttons[0].isVisible())
            QTest.mouseClick(buttons[0], Qt.MouseButton.LeftButton)
            canvas.services.scene_decoration_service.add_orbital(QPointF(0, 0))
            self.assertEqual(
                canvas.runtime_state.orbital_items()[-1].data(2)["kind"], kind
            )

    def test_ts_bracket_has_screen_space_pick_margin_and_moves_on_first_drag(self):
        canvas = active_canvas_for_window(self.window)
        canvas.services.tool_mode_controller.set_tool("select")
        bracket = add_ts_bracket_for(canvas, QRectF(-100, -60, 100, 120))
        hit = CanvasHitTestingService(
            canvas, viewport_transform=canvas.viewportTransform
        )
        for zoom in (0.5, 1.0, 2.0):
            set_zoom_for(canvas, zoom)
            self.assertAlmostEqual(canvas.viewportTransform().m11(), zoom)
            self.assertIs(hit.item_at_scene_pos(QPointF(-100 - 4 / zoom, 0)), bracket)
        set_zoom_for(canvas, 1.0)
        start = canvas.mapFromScene(QPointF(-100, 0))
        end = canvas.mapFromScene(QPointF(-100, 30))
        before = bracket.sceneBoundingRect()
        QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(canvas.viewport(), end, 30)
        QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
        self.assertAlmostEqual(bracket.sceneBoundingRect().top() - before.top(), 30)
        canvas.services.history_service.undo()
        self.assertEqual(bracket.sceneBoundingRect(), before)

    def test_show_orbital_handles_and_drag_scale_updates_target_and_clears(
        self,
    ) -> None:
        active_canvas_for_window(
            self.window
        ).services.geometry_controller.set_bond_length(20.0)
        set_tool_setting_for(
            active_canvas_for_window(self.window), "active_orbital_type", "p"
        )
        active_canvas_for_window(
            self.window
        ).services.scene_decoration_service.add_orbital(QPointF(0.0, 0.0))
        orbital = active_canvas_for_window(self.window).runtime_state.orbital_items()[0]

        active_canvas_for_window(
            self.window
        ).services.handle_overlay_service.show_orbital_handles(orbital)

        self.assertEqual(
            len(
                active_canvas_for_window(
                    self.window
                ).runtime_state.handle_state.active_handles
            ),
            2,
        )
        self.assertIs(
            active_canvas_for_window(self.window).runtime_state.handle_state.target,
            orbital,
        )
        scale_handle = next(
            handle
            for handle in active_canvas_for_window(
                self.window
            ).runtime_state.handle_state.active_handles
            if handle.data(1) == "orbital_scale"
        )

        active_canvas_for_window(
            self.window
        ).services.handle_controller.update_handle_drag(
            scale_handle,
            QPointF(40.0, 0.0),
            scene_item_state_for(active_canvas_for_window(self.window), orbital),
        )

        self.assertGreater(orbital.scale(), 1.0)
        self.assertEqual(
            len(
                active_canvas_for_window(
                    self.window
                ).runtime_state.handle_state.active_handles
            ),
            2,
        )
        self.assertIs(
            active_canvas_for_window(self.window).runtime_state.handle_state.target,
            orbital,
        )

        active_canvas_for_window(
            self.window
        ).services.handle_overlay_service.clear_handles()

        self.assertEqual(
            active_canvas_for_window(
                self.window
            ).runtime_state.handle_state.active_handles,
            [],
        )
        self.assertIsNone(
            active_canvas_for_window(self.window).runtime_state.handle_state.target
        )

    def test_show_curved_handles_and_drag_endpoint_updates_arrow_geometry(self) -> None:
        active_canvas_for_window(
            self.window
        ).services.geometry_controller.set_bond_length(20.0)
        curved = active_canvas_for_window(
            self.window
        ).services.scene_decoration_service.add_arrow(
            QPointF(0.0, 0.0), QPointF(30.0, 0.0), "curved_single"
        )
        active_canvas_for_window(self.window).services.move_controller.move_item(
            curved, 40.0, -15.0
        )

        active_canvas_for_window(
            self.window
        ).services.handle_overlay_service.show_curved_handles(curved)

        self.assertEqual(
            len(
                active_canvas_for_window(
                    self.window
                ).runtime_state.handle_state.active_handles
            ),
            3,
        )
        start_handle = next(
            handle
            for handle in active_canvas_for_window(
                self.window
            ).runtime_state.handle_state.active_handles
            if handle.data(1) == "curved_start"
        )

        active_canvas_for_window(
            self.window
        ).services.handle_controller.update_handle_drag(
            start_handle,
            QPointF(30.0, -10.0),
            scene_item_state_for(active_canvas_for_window(self.window), curved),
        )

        record = active_canvas_for_window(self.window).render_context.arrows.record(
            curved
        )
        self.assertEqual(record.start, (30.0, -10.0))
        self.assertEqual(curved.pos(), QPointF())
        self.assertEqual(start_handle.data(2), curved)
        self.assertEqual(
            len(
                active_canvas_for_window(
                    self.window
                ).runtime_state.handle_state.active_handles
            ),
            3,
        )
        self.assertIs(
            active_canvas_for_window(self.window).runtime_state.handle_state.target,
            curved,
        )
