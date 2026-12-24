from __future__ import annotations

from PyQt6.QtCore import QLineF, QRectF, Qt
from PyQt6.QtGui import QColor, QPen

from chemvas.features.rendering import grid_lines
from chemvas.shell.palette import PALETTE
from chemvas.ui.canvas.canvas_tool_settings_state import (
    GRID_COLOR,
    MIN_GRID_SPACING_PX,
    grid_step_for,
)
from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for

_SHADOW_SPREAD_PX = 9
_SHADOW_DROP_PX = 2
_SHADOW_LAYER_ALPHA = 3


def draw_canvas_background_for(canvas, painter, rect) -> None:
    painter.save()
    sheet_rect = sheet_rect_for(canvas)
    if not sheet_rect.contains(rect):
        painter.fillRect(rect, QColor(PALETTE["surface_desk"]))
        _draw_sheet_shadow(painter, sheet_rect)
    painter.fillRect(sheet_rect, QColor("#ffffff"))
    pen = QPen(QColor(PALETTE["sheet_border"]))
    pen.setCosmetic(True)
    pen.setWidthF(1.0)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(sheet_rect)
    _draw_grid(canvas, painter, rect, sheet_rect)
    painter.restore()


def _draw_sheet_shadow(painter, sheet_rect: QRectF) -> None:
    """A soft shadow just below the page, the same size on screen at any zoom."""
    transform = painter.transform()
    sx = abs(transform.m11()) or 1.0
    sy = abs(transform.m22()) or 1.0
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, _SHADOW_LAYER_ALPHA))
    # Equal faint layers, each a little wider than the last, add up to an even
    # falloff; the page painted over them hides everything but the rim.
    for spread in range(1, _SHADOW_SPREAD_PX + 1):
        painter.drawRoundedRect(
            sheet_rect.adjusted(
                -spread / sx,
                (_SHADOW_DROP_PX - spread) / sy,
                spread / sx,
                (_SHADOW_DROP_PX + spread) / sy,
            ),
            spread / sx,
            spread / sy,
        )


def _draw_grid(canvas, painter, rect, sheet_rect) -> None:
    if not canvas.runtime_state.tool_settings_state.grid_snap_enabled:
        return
    step = grid_step_for(canvas)
    if step <= 0.0:
        return
    # The exposed rect can be far larger than the page; only the part of the
    # sheet actually on screen needs points.
    area = sheet_rect.intersected(rect)
    if area.isEmpty():
        return
    # Perspective squashes the vertical scale independently, so the denser
    # of the two axes decides whether the grid is still readable.
    transform = painter.transform()
    scale = min(abs(transform.m11()), abs(transform.m22())) or 1.0
    if step * scale < MIN_GRID_SPACING_PX:
        return
    settings = canvas.runtime_state.tool_settings_state
    color = QColor(GRID_COLOR)
    color.setAlphaF(settings.grid_opacity)
    pen = QPen(color)
    pen.setWidthF(0.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setClipRect(area, Qt.ClipOperation.IntersectClip)
    lines = [
        QLineF(*line)
        for line in grid_lines(
            (area.left(), area.top(), area.right(), area.bottom()),
            step=step,
            style=settings.grid_style,
        )
    ]
    if lines:
        painter.drawLines(lines)


__all__ = ["draw_canvas_background_for"]
