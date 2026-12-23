from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter
from PyQt6.QtWidgets import QApplication

from chemvas.shell.icon_pixmap_factory import MainWindowIconPixmapFactory


def _opaque_pixel_count(image) -> int:
    return sum(
        1
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() > 0
    )


class MainWindowIconPixmapFactoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_make_icon_uses_default_size_and_hidpi_backing_store(self) -> None:
        factory = MainWindowIconPixmapFactory(
            default_size=30, device_pixel_ratio=lambda: 2.0
        )

        def draw(painter: QPainter) -> None:
            painter.setPen(Qt.GlobalColor.black)
            painter.drawLine(5, 5, 25, 25)

        icon = factory.make_icon(draw)
        pixmap = icon.pixmap(30, 30)

        self.assertIn(
            (60, 60), [(size.width(), size.height()) for size in icon.availableSizes()]
        )
        self.assertFalse(pixmap.isNull())
        self.assertGreater(_opaque_pixel_count(pixmap.toImage()), 0)

    def test_disabled_only_dims_each_states_own_hidpi_artwork(self) -> None:
        factory = MainWindowIconPixmapFactory(
            default_size=16, device_pixel_ratio=lambda: 2.0
        )
        ink = QColor(20, 40, 60)
        checked = QColor(80, 30, 10)

        def draw(painter: QPainter) -> None:
            painter.fillRect(2, 2, 8, 8, ink)

        plain = factory.make_icon(draw)
        sized = factory.make_sized_icon(
            lambda painter, size: draw(painter),
            (16, 30),
            checked_painter_fn=lambda painter, size: painter.fillRect(
                2, 2, 8, 8, checked
            ),
        )
        for icon, on_ink in ((plain, ink), (sized, checked)):
            for state, color in ((QIcon.State.Off, ink), (QIcon.State.On, on_ink)):
                for mode in QIcon.Mode:
                    with self.subTest(icon=icon, mode=mode.name, state=state.name):
                        pixmap = icon.pixmap(QSize(16, 16), 2.0, mode, state)
                        self.assertEqual(pixmap.devicePixelRatio(), 2.0)
                        self.assertEqual(pixmap.size(), QSize(32, 32))
                        image = pixmap.toImage()
                        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                        expected = QColor(color)
                        if mode == QIcon.Mode.Disabled:
                            expected.setAlpha(153)
                        self.assertEqual(image.pixelColor(8, 8), expected)

    def test_make_icon_accepts_size_override(self) -> None:
        factory = MainWindowIconPixmapFactory(
            default_size=30, device_pixel_ratio=lambda: 1.0
        )

        icon = factory.make_icon(lambda painter: painter.drawPoint(5, 5), size=18)

        self.assertIn(
            (18, 18), [(size.width(), size.height()) for size in icon.availableSizes()]
        )

    def test_make_sized_icon_renders_a_crisp_pixmap_per_size(self) -> None:
        factory = MainWindowIconPixmapFactory(
            default_size=30, device_pixel_ratio=lambda: 1.0
        )
        seen_sizes: list[int] = []

        def draw(painter: QPainter, size: int) -> None:
            seen_sizes.append(size)
            painter.drawPoint(size // 2, size // 2)

        icon = factory.make_sized_icon(draw, (16, 18, 30))

        available = [(size.width(), size.height()) for size in icon.availableSizes()]
        self.assertIn((16, 16), available)
        self.assertIn((18, 18), available)
        self.assertIn((30, 30), available)
        self.assertEqual(sorted(seen_sizes), [16, 18, 30])

    def test_make_icon_registers_visible_checked_and_active_states(self) -> None:
        factory = MainWindowIconPixmapFactory(
            default_size=30, device_pixel_ratio=lambda: 1.0
        )

        def draw(painter: QPainter) -> None:
            painter.setPen(Qt.GlobalColor.black)
            painter.drawLine(5, 5, 25, 25)

        icon = factory.make_icon(draw)

        for mode in (
            QIcon.Mode.Normal,
            QIcon.Mode.Active,
            QIcon.Mode.Selected,
        ):
            for state in (QIcon.State.Off, QIcon.State.On):
                with self.subTest(mode=mode.name, state=state.name):
                    pixmap = icon.pixmap(20, 20, mode, state)
                    self.assertFalse(pixmap.isNull())
                    self.assertGreater(_opaque_pixel_count(pixmap.toImage()), 0)
