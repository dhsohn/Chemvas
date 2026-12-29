import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QTransform
from PyQt6.QtWidgets import QApplication, QGraphicsView

from chemvas.ui.canvas.canvas_view import CanvasView
from tests.canvas_factory import build_canvas_view


class _FakeWheelEvent:
    def __init__(
        self,
        pixel_delta: QPoint,
        angle_delta: QPoint,
        modifiers: "Qt.KeyboardModifier | None" = None,
    ) -> None:
        self._pixel_delta = pixel_delta
        self._angle_delta = angle_delta
        self._modifiers = (
            modifiers if modifiers is not None else Qt.KeyboardModifier.NoModifier
        )
        self.accept = mock.Mock()

    def pixelDelta(self) -> QPoint:
        return self._pixel_delta

    def angleDelta(self) -> QPoint:
        return self._angle_delta

    def modifiers(self) -> "Qt.KeyboardModifier":
        return self._modifiers

    def position(self) -> QPointF:
        return QPointF(10.0, 10.0)


class CanvasViewWheelAndScrollTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def _new_view(self):
        view = build_canvas_view()
        view.runtime_state.input_view_state.base_transform = QTransform().translate(
            3.0, 4.0
        )
        view.setTransform(QTransform().scale(2.0, 2.0))
        hbar = SimpleNamespace(value=mock.Mock(return_value=120), setValue=mock.Mock())
        vbar = SimpleNamespace(value=mock.Mock(return_value=240), setValue=mock.Mock())
        view.horizontalScrollBar = lambda: hbar
        view.verticalScrollBar = lambda: vbar
        return view, hbar, vbar

    def test_wheel_event_uses_pixel_delta_and_accepts(self) -> None:
        with mock.patch.object(
            QGraphicsView, "wheelEvent", new=mock.Mock(return_value=None)
        ) as base_wheel:
            view, hbar, vbar = self._new_view()
            event = _FakeWheelEvent(QPoint(15, -7), QPoint(99, 99))

            CanvasView.wheelEvent(view, event)

            self.assertTrue(
                view.runtime_state.input_view_state.base_transform.isIdentity()
            )
            self.assertTrue(view.transform().isIdentity())
            hbar.setValue.assert_called_once_with(105)
            vbar.setValue.assert_called_once_with(247)
            event.accept.assert_called_once_with()
            self.assertEqual(base_wheel.call_count, 0)

    def test_wheel_event_falls_back_to_angle_delta_when_pixel_delta_is_null(
        self,
    ) -> None:
        with mock.patch.object(
            QGraphicsView, "wheelEvent", new=mock.Mock(return_value=None)
        ) as base_wheel:
            view, hbar, vbar = self._new_view()
            event = _FakeWheelEvent(QPoint(0, 0), QPoint(8, -6))

            CanvasView.wheelEvent(view, event)

            self.assertTrue(
                view.runtime_state.input_view_state.base_transform.isIdentity()
            )
            self.assertTrue(view.transform().isIdentity())
            hbar.setValue.assert_called_once_with(116)
            vbar.setValue.assert_called_once_with(243)
            event.accept.assert_called_once_with()
            self.assertEqual(base_wheel.call_count, 0)

    def test_wheel_event_delegates_to_super_when_deltas_are_zero(self) -> None:
        with mock.patch.object(
            QGraphicsView, "wheelEvent", new=mock.Mock(return_value=None)
        ) as base_wheel:
            view, hbar, vbar = self._new_view()
            event = _FakeWheelEvent(QPoint(0, 0), QPoint(0, 0))

            CanvasView.wheelEvent(view, event)

            self.assertTrue(
                view.runtime_state.input_view_state.base_transform.isIdentity()
            )
            self.assertTrue(view.transform().isIdentity())
            hbar.setValue.assert_not_called()
            vbar.setValue.assert_not_called()
            event.accept.assert_not_called()
            base_wheel.assert_called_once_with(event)

    def test_ctrl_wheel_zooms_in_and_out_without_scrolling(self) -> None:
        with mock.patch.object(
            QGraphicsView, "wheelEvent", new=mock.Mock(return_value=None)
        ) as base_wheel:
            view, hbar, vbar = self._new_view()
            view.runtime_state.input_view_state.zoom = 1.0

            zoom_in = _FakeWheelEvent(
                QPoint(0, 0),
                QPoint(0, 120),
                modifiers=Qt.KeyboardModifier.ControlModifier,
            )
            CanvasView.wheelEvent(view, zoom_in)
            self.assertGreater(view.runtime_state.input_view_state.zoom, 1.0)
            zoom_in.accept.assert_called_once_with()

            zoomed = view.runtime_state.input_view_state.zoom
            zoom_out = _FakeWheelEvent(
                QPoint(0, 0),
                QPoint(0, -120),
                modifiers=Qt.KeyboardModifier.ControlModifier,
            )
            CanvasView.wheelEvent(view, zoom_out)
            self.assertLess(view.runtime_state.input_view_state.zoom, zoomed)

            hbar.setValue.assert_not_called()
            vbar.setValue.assert_not_called()
            self.assertEqual(base_wheel.call_count, 0)

    def test_pixel_only_zoom_keeps_the_event_point_without_a_mouse_move(self) -> None:
        view = build_canvas_view()
        self.addCleanup(view.close)
        view.resize(360, 280)
        view.show()
        self.app.processEvents()
        view.centerOn(0, 0)
        event = _FakeWheelEvent(
            QPoint(0, 60), QPoint(), Qt.KeyboardModifier.ControlModifier
        )
        point = view.mapToScene(event.position().toPoint())
        view.wheelEvent(event)
        event.accept.assert_called_once_with()
        self.assertGreater(view.transform().m11(), 1.0)
        offset = view.viewportTransform().map(point) - event.position()
        self.assertLessEqual(abs(offset.x()), 1.0)
        self.assertLessEqual(abs(offset.y()), 1.0)

        reverse = _FakeWheelEvent(
            QPoint(0, -60), QPoint(), Qt.KeyboardModifier.ControlModifier
        )
        view.wheelEvent(reverse)
        self.assertAlmostEqual(view.transform().m11(), 1.0)

    def test_large_wheel_deltas_stop_at_both_zoom_limits(self) -> None:
        view = build_canvas_view()
        for angle, expected in ((1000000, 5.0), (-1000000, 0.2)):
            event = _FakeWheelEvent(
                QPoint(), QPoint(0, angle), Qt.KeyboardModifier.ControlModifier
            )
            view.wheelEvent(event)
            self.assertEqual(view.transform().m11(), expected)
            event.accept.assert_called_once_with()

    def test_ctrl_wheel_with_another_modifier_pans_instead_of_zooming(self) -> None:
        control = Qt.KeyboardModifier.ControlModifier
        shift = Qt.KeyboardModifier.ShiftModifier
        alt = Qt.KeyboardModifier.AltModifier
        meta = Qt.KeyboardModifier.MetaModifier
        cases = (
            (shift, QPoint(0, 120), (120, 180)),
            # macOS reports a Shift+wheel notch on the horizontal axis.
            (shift, QPoint(120, 0), (60, 240)),
            (alt, QPoint(0, 120), (120, 180)),
            (meta, QPoint(0, 120), (120, 180)),
            (shift | alt, QPoint(0, 120), (120, 180)),
        )
        for extra, angle, (x, y) in cases:
            with self.subTest(extra=extra, angle=angle):
                view, hbar, vbar = self._new_view()
                view.runtime_state.input_view_state.zoom = 1.0
                event = _FakeWheelEvent(QPoint(), angle, control | extra)

                CanvasView.wheelEvent(view, event)

                self.assertEqual(view.runtime_state.input_view_state.zoom, 1.0)
                hbar.setValue.assert_called_once_with(x)
                vbar.setValue.assert_called_once_with(y)
                event.accept.assert_called_once_with()

    def test_ctrl_wheel_clears_the_transient_transform_before_anchoring(self) -> None:
        view, _hbar, _vbar = self._new_view()
        state = view.runtime_state.input_view_state
        state.zoom = 1.0
        state.perspective_shear = 0.25
        state.perspective_scale_y = 0.5
        seen = []

        def record(*_args, **_kwargs) -> None:
            seen.append(
                (
                    state.base_transform.isIdentity(),
                    state.perspective_shear,
                    state.perspective_scale_y,
                    view.transform().isIdentity(),
                )
            )

        event = _FakeWheelEvent(
            QPoint(), QPoint(0, 120), Qt.KeyboardModifier.ControlModifier
        )
        with mock.patch(
            "chemvas.ui.canvas.canvas_pointer_controller.set_zoom_for",
            side_effect=record,
        ):
            CanvasView.wheelEvent(view, event)

        self.assertEqual(seen, [(True, 0.0, 1.0, True)])

    def test_native_gesture_type_without_gesture_data_goes_to_qt(self) -> None:
        view = build_canvas_view()
        self.addCleanup(view.close)
        event = QEvent(QEvent.Type.NativeGesture)
        with mock.patch.object(
            QGraphicsView, "viewportEvent", new=mock.Mock(return_value=False)
        ) as base_viewport:
            self.assertFalse(CanvasView.viewportEvent(view, event))
        base_viewport.assert_called_once_with(event)
