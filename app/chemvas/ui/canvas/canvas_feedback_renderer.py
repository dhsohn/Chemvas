"""View-only drawing feedback; no scene item can leak into a figure export."""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainterPath, QPen

from chemvas.shell.palette import PALETTE
from chemvas.ui.canvas.canvas_atom_graphics_state import visible_atom_item_for
from chemvas.ui.canvas.canvas_scene_items_state import SCENE_ITEM_COLLECTION_ATTRS
from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for

_START_HINT_TITLE = "Start drawing"
_START_HINT_LINES = (
    "Drag on the page to draw, or pick another tool above",
    "Insert menu for ready-made structures and images",
)
_START_HINT_WIDTH = 360.0


def _start_hint_applies(canvas) -> bool:
    """Whether the document is empty and no press has begun drawing in it.

    Hover and insert previews are scene items too, so the document is asked
    instead of the scene. A note counts from the moment it opens for typing.
    """
    if canvas.model.atoms:
        return False
    state = canvas.runtime_state
    if any(
        state.document_collection(name).order for name in SCENE_ITEM_COLLECTION_ATTRS
    ):
        return False
    tool = canvas.services.tool_controller.active
    return tool is None or not tool.has_active_gesture


def refresh_start_hint_for(canvas) -> bool:
    """Repaint the page if the hint has come or gone; returns whether it applies.

    Only an edited region repaints by itself, and the hint is elsewhere.
    """
    state = canvas.runtime_state.input_view_state
    applies = _start_hint_applies(canvas)
    if applies != state.start_hint_shown:
        state.start_hint_shown = applies
        canvas.viewport().update()
    return applies


def _draw_start_hint(canvas, painter, transform) -> None:
    """Say how to begin on an empty page; drawing on it removes the hint."""
    if not refresh_start_hint_for(canvas):
        return
    sheet = transform.mapRect(sheet_rect_for(canvas))
    if sheet.width() < _START_HINT_WIDTH:
        return
    font = QFont(painter.font())
    font.setPixelSize(17)
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.setPen(QColor(PALETTE["text_muted"]))
    line = QRectF(
        sheet.center().x() - _START_HINT_WIDTH / 2,
        sheet.center().y() - 38,
        _START_HINT_WIDTH,
        24,
    )
    painter.drawText(line, Qt.AlignmentFlag.AlignCenter, _START_HINT_TITLE)
    font.setPixelSize(13)
    font.setWeight(QFont.Weight.Normal)
    painter.setFont(font)
    painter.setPen(QColor(PALETTE["text_faint"]))
    line.translate(0, 6)
    for text in _START_HINT_LINES:
        line.translate(0, 22)
        painter.drawText(line, Qt.AlignmentFlag.AlignCenter, text)


def _draw_valence_warnings(canvas, painter, transform, rect) -> None:
    model = canvas.model
    warnings = canvas.runtime_state.valence_warnings.warnings_for(model)
    if not warnings:
        return
    painter.setPen(QPen(QColor(PALETTE["danger_text"]), 1.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for atom_id in warnings:
        item = visible_atom_item_for(canvas, atom_id)
        if item is None:
            atom = model.atoms[atom_id]
            bounds = QRectF(atom.x - 3, atom.y - 3, 6, 6)
        else:
            bounds = item.sceneBoundingRect()
        if not rect.intersects(bounds):
            continue
        bounds = transform.mapRect(bounds).adjusted(-3, -2, 3, 3)
        left, bottom = bounds.left(), bounds.bottom()
        wave = QPainterPath(QPointF(left, bottom))
        for x in range(2, max(4, round(bounds.width())) + 1, 2):
            wave.lineTo(left + x, bottom + (2 if x % 4 else 0))
        painter.drawPath(wave)


def _draw_angle_guide(painter, transform, segment) -> None:
    """Measure the angle in scene coordinates and size the guide in pixels."""
    start, end = (QPointF(*point) for point in segment)
    angle = (
        round(math.degrees(math.atan2(start.y() - end.y(), end.x() - start.x()))) % 360
    )
    start, end = transform.map(start), transform.map(end)
    delta = end - start
    length = math.hypot(delta.x(), delta.y())
    if length == 0:
        return
    extension = delta * (18.0 / length)
    pen = QPen(QColor(13, 148, 136, 120), 0.75, Qt.PenStyle.DashLine)
    painter.setPen(pen)
    painter.drawLine(start - extension, end + extension)
    font = QFont(painter.font())
    font.setPixelSize(10)
    painter.setFont(font)
    badge = QRectF(end.x() + 12, end.y() - 24, 38, 18)
    painter.setPen(QPen(QColor(PALETTE["checked_border"]), 0.75))
    painter.setBrush(QColor(PALETTE["checked_bg"]))
    painter.drawRoundedRect(badge, 4, 4)
    painter.setPen(QColor(PALETTE["checked_text"]))
    painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, f"{angle}°")


def draw_canvas_feedback_for(canvas, painter, rect) -> None:
    transform = painter.worldTransform()
    painter.save()
    try:
        painter.resetTransform()
        _draw_start_hint(canvas, painter, transform)
        if canvas.runtime_state.tool_settings_state.valence_checking:
            _draw_valence_warnings(canvas, painter, transform, rect)
        tool = canvas.services.tool_controller.active
        segment = tool.angle_guide if tool is not None else None
        if segment is not None:
            _draw_angle_guide(painter, transform, segment)
    finally:
        painter.restore()
