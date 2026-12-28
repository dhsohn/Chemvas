import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QTransform
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chemvas.features.rendering import ENDPOINT_SNAP_SCREEN_PX
from chemvas.ui.annotations.state import arrow_state_dict_for
from chemvas.ui.canvas.input_view_access import set_zoom_for
from chemvas.ui.scene.scene_decoration_build_access import SNAP_MARK_ROLE
from chemvas.ui.tools.endpoint_snap_access import (
    connection_for,
    endpoint_snap_radius_for,
    snapped_points_among_for,
)
from chemvas.ui.window.main_window_config import HANDLE_ACCENT_COLOR
from tests.canvas_factory import build_canvas_view


class SnapRadiusTest(unittest.TestCase):
    def test_the_catch_is_measured_on_the_smaller_axis(self) -> None:
        # The perspective tool squashes the view's vertical scale, and the reach
        # has to stay at least the nominal distance in every direction, so the
        # smaller scale governs.
        squashed = SimpleNamespace(transform=lambda: QTransform().scale(2.0, 0.5))

        self.assertAlmostEqual(
            endpoint_snap_radius_for(squashed), ENDPOINT_SNAP_SCREEN_PX / 0.5
        )

    def test_a_degenerate_view_scale_falls_back_to_one(self) -> None:
        flat = SimpleNamespace(transform=lambda: QTransform().scale(1.0, 0.0))

        self.assertAlmostEqual(endpoint_snap_radius_for(flat), ENDPOINT_SNAP_SCREEN_PX)


class SnapFeedbackTest(unittest.TestCase):
    """The endpoint snap has to be reachable, and it has to be visible."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        self.canvas = build_canvas_view()
        self.canvas.resize(800, 600)
        self.canvas.show()
        self.canvas.setFocus()
        self.app.processEvents()

    def tearDown(self) -> None:
        self.canvas.close()
        # A bare canvas is not deleted on close; delete it while the
        # application still exists rather than at interpreter exit.
        self.canvas.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def _press_and_move(self, start: QPointF, end: QPointF) -> None:
        QTest.mousePress(
            self.canvas.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            self.canvas.mapFromScene(start),
        )
        self.app.processEvents()
        QTest.mouseMove(self.canvas.viewport(), self.canvas.mapFromScene(end))
        self.app.processEvents()

    def _release(self, scene_pos: QPointF) -> None:
        QTest.mouseRelease(
            self.canvas.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            self.canvas.mapFromScene(scene_pos),
        )
        self.app.processEvents()

    def _drag(self, start: QPointF, end: QPointF) -> None:
        self._press_and_move(start, end)
        self._release(end)

    def _drag_onto(self, end: QPointF) -> None:
        """Drag to ``end`` from far enough away that it is never a click."""
        self._drag(QPointF(end.x() + 60.0, end.y() + 60.0), end)

    def _last_end(self) -> tuple[float, float]:
        return arrow_state_dict_for(
            self.canvas, self.canvas.runtime_state.arrow_items()[-1]
        )["end"]

    def _snap_marks(self):
        return [
            child
            for item in self.canvas.scene().items()
            for child in item.childItems()
            if child.data(0) == SNAP_MARK_ROLE
        ]

    def test_the_catch_is_the_same_distance_on_screen_at_every_zoom(self) -> None:
        for zoom in (0.5, 1.0, 2.0, 4.0):
            set_zoom_for(self.canvas, zoom)
            self.app.processEvents()
            scale = abs(self.canvas.transform().m11())
            on_screen = endpoint_snap_radius_for(self.canvas) * scale
            self.assertAlmostEqual(on_screen, ENDPOINT_SNAP_SCREEN_PX, places=6)

    def test_an_end_released_inside_the_catch_takes_the_endpoint(self) -> None:
        target = QPointF(-20.0, 0.0)
        self.canvas.services.scene_decoration_service.add_arrow(
            QPointF(-100.0, 0.0), target, "line_bold"
        )
        self.canvas.services.tool_mode_controller.set_line_kind("line_dashed")

        # The default zoom is 1:1, so a scene unit is a screen pixel here and
        # the catch is twelve of them.
        self._drag_onto(QPointF(target.x() + 11.0, target.y()))
        self.assertEqual(self._last_end(), (target.x(), target.y()))

        outside = QPointF(target.x() + 13.0, target.y())
        self._drag_onto(outside)
        self.assertEqual(self._last_end(), (outside.x(), outside.y()))

    def test_the_preview_rings_an_end_that_took_an_endpoint(self) -> None:
        self.canvas.services.scene_decoration_service.add_arrow(
            QPointF(-100.0, 0.0), QPointF(-20.0, 0.0), "line_bold"
        )
        self.canvas.services.tool_mode_controller.set_line_kind("line_dashed")

        onto = QPointF(-22.0, 2.0)
        self._press_and_move(QPointF(onto.x() + 60.0, onto.y() + 60.0), onto)
        self.assertEqual(len(self._snap_marks()), 1)
        self._release(onto)
        # The ring belongs to the preview, so it goes when the preview does.
        self.assertEqual(self._snap_marks(), [])

        away = QPointF(120.0, 90.0)
        self._press_and_move(QPointF(away.x() + 60.0, away.y() + 60.0), away)
        self.assertEqual(self._snap_marks(), [])
        self._release(away)

    def test_a_handle_that_took_another_endpoint_is_filled(self) -> None:
        self.canvas.services.scene_decoration_service.add_arrow(
            QPointF(-60.0, 0.0), QPointF(-20.0, 0.0), "line_bold"
        )
        connector = self.canvas.services.scene_decoration_service.add_arrow(
            QPointF(40.0, 40.0), QPointF(80.0, 40.0), "line_dashed"
        )
        handles = self.canvas.services
        handles.handle_overlay_service.show_endpoint_handles(connector)
        self.assertEqual(self._handle_fills(), ["#ffffff", "#ffffff"])

        handles.handle_controller.update_handle_drag(
            self.canvas.runtime_state.handle_state.active_handles[0],
            QPointF(-24.0, 3.0),
            arrow_state_dict_for(self.canvas, connector),
        )

        self.assertEqual(
            arrow_state_dict_for(self.canvas, connector)["start"], (-20.0, 0.0)
        )
        self.assertEqual(self._handle_fills(), [HANDLE_ACCENT_COLOR, "#ffffff"])

    def _handle_fills(self) -> list[str]:
        return [
            handle.brush().color().name()
            for handle in self.canvas.runtime_state.handle_state.active_handles
        ]

    def _select_connector(self, start, kind="line"):
        self.canvas.services.tool_mode_controller.set_tool("select")
        add = self.canvas.services.scene_decoration_service.add_arrow
        add(QPointF(-120, 0), QPointF(-60, 0), "arrow")
        line = add(QPointF(start, 0), QPointF(start + 80, 0), kind)
        pos = self.canvas.mapFromScene(line.path().pointAtPercent(0.25))
        QTest.mouseClick(self.canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        self.app.processEvents()
        return line

    def test_moving_a_line_onto_and_off_an_endpoint_updates_the_fill(self) -> None:
        line = self._select_connector(-20)
        self.assertEqual(self._handle_fills(), ["#ffffff", "#ffffff"])
        self._drag(QPointF(20, 0), QPointF(-18, 0))
        self.assertEqual(arrow_state_dict_for(self.canvas, line)["start"], (-60, 0))
        self.assertEqual(self._handle_fills(), [HANDLE_ACCENT_COLOR, "#ffffff"])
        self._drag(QPointF(-20, 0), QPointF(20, 0))
        self.assertEqual(arrow_state_dict_for(self.canvas, line)["start"], (-20, 0))
        self.assertEqual(self._handle_fills(), ["#ffffff", "#ffffff"])
        self.canvas.services.history_service.undo()
        self.assertEqual(self._handle_fills(), [HANDLE_ACCENT_COLOR, "#ffffff"])
        self.canvas.services.history_service.redo()
        self.assertEqual(self._handle_fills(), ["#ffffff", "#ffffff"])

    def test_nudging_a_curve_keeps_only_coincident_endpoints_filled(self) -> None:
        self._select_connector(-60, "curved_single")
        connected = [HANDLE_ACCENT_COLOR, "#ffffff", "#ffffff"]
        self.assertEqual(self._handle_fills(), connected)
        move = self.canvas.services.scene_transform_controller.translate_selected_items
        self.assertTrue(move(10, 0))
        self.assertEqual(self._handle_fills(), ["#ffffff"] * 3)
        self.assertTrue(move(-10, 0))
        self.assertEqual(self._handle_fills(), connected)

    def test_snapped_points_among_reports_only_points_on_an_endpoint(self) -> None:
        level = self.canvas.services.scene_decoration_service.add_arrow(
            QPointF(-60.0, 0.0), QPointF(-20.0, 0.0), "line_bold"
        )
        on_it, beside_it = QPointF(-20.0, 0.0), QPointF(-19.0, 0.0)

        caught = snapped_points_among_for(self.canvas, [on_it, beside_it])

        self.assertEqual([(point.x(), point.y()) for point in caught], [(-20.0, 0.0)])
        # An item's own ends are not evidence that it took anything.
        self.assertEqual(
            snapped_points_among_for(self.canvas, [on_it], exclude=level), []
        )


class MoveConnectTest(unittest.TestCase):
    """Carrying a line onto another line's end has to join them."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self) -> None:
        self.canvas = build_canvas_view()
        self.canvas.resize(800, 600)
        self.canvas.show()
        self.canvas.setFocus()
        self.app.processEvents()
        self.level = self.canvas.services.scene_decoration_service.add_arrow(
            QPointF(-120.0, -40.0), QPointF(-60.0, -40.0), "line_bold"
        )
        self.mover = self.canvas.services.scene_decoration_service.add_arrow(
            QPointF(0.0, 20.0), QPointF(60.0, 20.0), "line_dashed"
        )
        self.app.processEvents()

    def tearDown(self) -> None:
        self.canvas.close()
        # A bare canvas is not deleted on close; delete it while the
        # application still exists rather than at interpreter exit.
        self.canvas.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def _tool(self, name: str) -> None:
        self.canvas.services.tool_mode_controller.set_tool(name)
        self.app.processEvents()

    def _press(self, point: QPointF) -> None:
        QTest.mousePress(
            self.canvas.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            self.canvas.mapFromScene(point),
        )
        self.app.processEvents()

    def _move(self, start: QPointF, end: QPointF, steps: int = 4) -> None:
        for step in range(1, steps + 1):
            fraction = step / steps
            point = QPointF(
                start.x() + (end.x() - start.x()) * fraction,
                start.y() + (end.y() - start.y()) * fraction,
            )
            QTest.mouseMove(self.canvas.viewport(), self.canvas.mapFromScene(point))
            self.app.processEvents()
            QTest.qWait(20)

    def _release(self, point: QPointF) -> None:
        QTest.mouseRelease(
            self.canvas.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            self.canvas.mapFromScene(point),
        )
        self.app.processEvents()

    def _click(self, point: QPointF) -> None:
        self._press(point)
        self._release(point)

    def _rings(self) -> list:
        return [
            item
            for item in self.canvas.scene().items()
            if item.data(0) == SNAP_MARK_ROLE
        ]

    # The connector's left end starts at (0, 20) and the level's right end is
    # at (-60, -40); grabbing the connector at (30, 20) and dropping 57 units
    # left and up leaves the ends 4.24 apart, inside the catch.
    GRAB = QPointF(30.0, 20.0)
    NEAR = QPointF(-27.0, -37.0)
    TARGET = (-60.0, -40.0)

    def test_a_selected_line_carried_onto_another_end_connects_them(self) -> None:
        self._tool("select")
        self._click(self.GRAB)

        self._press(self.GRAB)
        self._move(self.GRAB, self.NEAR)
        self._release(self.NEAR)

        self.assertEqual(
            arrow_state_dict_for(self.canvas, self.mover)["start"], self.TARGET
        )

    def test_the_meeting_point_is_ringed_only_while_the_drag_holds_it(self) -> None:
        self._tool("move")

        self._press(self.GRAB)
        self._move(self.GRAB, self.NEAR)
        self.assertEqual(len(self._rings()), 1)
        centre = self._rings()[0].sceneBoundingRect().center()
        self.assertAlmostEqual(centre.x(), self.TARGET[0], places=6)
        self.assertAlmostEqual(centre.y(), self.TARGET[1], places=6)

        self._release(self.NEAR)

        self.assertEqual(self._rings(), [])

    def test_carrying_on_past_the_target_leaves_no_offset(self) -> None:
        # The correction is taken back before the next frame, so once the drag
        # leaves the target the items sit exactly where the pointer put them.
        self._tool("move")
        far = QPointF(self.NEAR.x() - 40.0, self.NEAR.y() - 40.0)

        self._press(self.GRAB)
        self._move(self.GRAB, self.NEAR)
        self._move(self.NEAR, far)
        self._release(far)

        travelled = (far.x() - self.GRAB.x(), far.y() - self.GRAB.y())
        self.assertEqual(
            arrow_state_dict_for(self.canvas, self.mover)["start"],
            (0.0 + travelled[0], 20.0 + travelled[1]),
        )
        self.assertEqual(self._rings(), [])

    def test_a_connected_move_undoes_in_one_step(self) -> None:
        self._tool("move")

        self._press(self.GRAB)
        self._move(self.GRAB, self.NEAR)
        self._release(self.NEAR)
        self.assertEqual(
            arrow_state_dict_for(self.canvas, self.mover)["start"], self.TARGET
        )
        self.assertEqual(
            arrow_state_dict_for(self.canvas, self.level)["end"], self.TARGET
        )

        self.canvas.services.history_service.undo()
        self.app.processEvents()

        self.assertEqual(
            arrow_state_dict_for(self.canvas, self.mover)["start"], (0.0, 20.0)
        )

    def test_a_click_without_movement_does_not_connect(self) -> None:
        # Qt delivers a move event at the press coordinate. Clicking a line that
        # already sits within reach of another's end must leave it alone.
        self._tool("move")
        near = self.canvas.services.scene_decoration_service.add_arrow(
            QPointF(-57.0, -37.0), QPointF(20.0, -37.0), "line_dashed"
        )

        self._press(QPointF(-20.0, -37.0))
        QTest.mouseMove(
            self.canvas.viewport(), self.canvas.mapFromScene(QPointF(-20.0, -37.0))
        )
        self.app.processEvents()
        self._release(QPointF(-20.0, -37.0))

        self.assertEqual(
            arrow_state_dict_for(self.canvas, near)["start"], (-57.0, -37.0)
        )
        self.assertEqual(self._rings(), [])

    def test_connection_reports_the_smallest_shift_and_ignores_its_own_ends(
        self,
    ) -> None:
        # The mover's own ends are 60 apart; only the level can be met.
        connection = connection_for(self.canvas, [self.mover])
        self.assertIsNone(connection)

        near_level = self.canvas.services.scene_decoration_service.add_arrow(
            QPointF(-57.0, -37.0), QPointF(-30.0, -37.0), "line_dashed"
        )
        shift, meeting_point = connection_for(self.canvas, [near_level])

        self.assertAlmostEqual(shift.x(), -3.0)
        self.assertAlmostEqual(shift.y(), -3.0)
        self.assertEqual((meeting_point.x(), meeting_point.y()), self.TARGET)

    def test_the_nearer_of_two_reachable_ends_is_the_one_that_connects(self) -> None:
        # Both ends of the moving line have a target within reach: its start is
        # three units from the level's end, its own end eight from the second
        # level's. The gesture is closest to joining the first, so that is the
        # pair that joins.
        self.canvas.services.scene_decoration_service.add_arrow(
            QPointF(80.0, 0.0), QPointF(40.0, 0.0), "line_bold"
        )
        mover = self.canvas.services.scene_decoration_service.add_arrow(
            QPointF(-57.0, -40.0), QPointF(40.0, 8.0), "line_dashed"
        )

        shift, meeting_point = connection_for(self.canvas, [mover])

        self.assertAlmostEqual(shift.x(), -3.0)
        self.assertAlmostEqual(shift.y(), 0.0)
        self.assertEqual((meeting_point.x(), meeting_point.y()), self.TARGET)


if __name__ == "__main__":
    unittest.main()
