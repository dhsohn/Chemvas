from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPixmap

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable


class MainWindowIconPixmapFactory:
    def __init__(
        self,
        *,
        default_size: int,
        device_pixel_ratio: Callable[[], float] | None = None,
    ) -> None:
        self._default_size = default_size
        self._device_pixel_ratio = (
            self._screen_device_pixel_ratio
            if device_pixel_ratio is None
            else device_pixel_ratio
        )

    @staticmethod
    def _screen_device_pixel_ratio() -> float:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            return max(1.0, screen.devicePixelRatio())
        return 2.0

    def _render_pixmap(
        self, painter_fn: Callable[[QPainter], None], size: int, dpr: float
    ) -> QPixmap:
        # Render into a HiDPI-backed pixmap so the painter keeps working in
        # logical coordinates while the bitmap stays crisp on Retina.
        pixmap = QPixmap(round(size * dpr), round(size * dpr))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter_fn(painter)
        painter.end()
        return pixmap

    @staticmethod
    def _disabled_pixmap(source: QPixmap) -> QPixmap:
        # Keep the source ink and antialiased edges at 60% opacity.
        disabled = QPixmap(source)
        painter = QPainter(disabled)
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_DestinationIn
        )
        painter.fillRect(disabled.rect(), QColor(0, 0, 0, 153))
        painter.end()
        return disabled

    @classmethod
    def _icon_from_pixmaps(cls, pixmaps: list[QPixmap]) -> QIcon:
        icon = QIcon()
        for pixmap in pixmaps:
            disabled = cls._disabled_pixmap(pixmap)
            for state in (QIcon.State.Off, QIcon.State.On):
                for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
                    icon.addPixmap(pixmap, mode, state)
                icon.addPixmap(disabled, QIcon.Mode.Disabled, state)
        return icon

    def make_icon(
        self, painter_fn: Callable[[QPainter], None], size: int | None = None
    ) -> QIcon:
        size = self._default_size if size is None else size
        dpr = self._device_pixel_ratio()
        return self._icon_from_pixmaps([self._render_pixmap(painter_fn, size, dpr)])

    def make_sized_icon(
        self,
        sized_painter_fn: Callable[[QPainter, int], None],
        sizes: Iterable[int],
        *,
        checked_painter_fn: Callable[[QPainter, int], None] | None = None,
    ) -> QIcon:
        """Build a single QIcon holding a crisp pixmap for each requested logical
        size, so small toolbars/option bars get an exact render instead of a
        downscale of one large bitmap. ``sized_painter_fn`` receives the painter
        and the logical size it should render at."""
        dpr = self._device_pixel_ratio()

        def render_at(size: int, paint_fn: Callable[[QPainter, int], None]) -> QPixmap:
            def paint(painter: QPainter) -> None:
                paint_fn(painter, size)

            return self._render_pixmap(paint, size, dpr)

        sizes = tuple(sizes)
        icon = self._icon_from_pixmaps(
            [render_at(size, sized_painter_fn) for size in sizes]
        )
        if checked_painter_fn is not None:
            for size in sizes:
                pixmap = render_at(size, checked_painter_fn)
                for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
                    icon.addPixmap(pixmap, mode, QIcon.State.On)
                icon.addPixmap(
                    self._disabled_pixmap(pixmap), QIcon.Mode.Disabled, QIcon.State.On
                )
        return icon


__all__ = ["MainWindowIconPixmapFactory"]
