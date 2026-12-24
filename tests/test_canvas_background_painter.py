from __future__ import annotations

import itertools
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QTransform

import chemvas.ui.canvas.canvas_background_painter as background_painter
from chemvas.shell.palette import PALETTE
from chemvas.ui.canvas.canvas_tool_settings_state import CanvasToolSettingsState


class _CountingToolSettings:
    """Tool settings whose grid flag counts how often the painter reads it."""

    def __init__(self, *, grid_snap_enabled: bool) -> None:
        self._grid_snap_enabled = grid_snap_enabled
        self.grid_snap_reads = 0

    @property
    def grid_snap_enabled(self) -> bool:
        self.grid_snap_reads += 1
        return self._grid_snap_enabled


def _canvas_with_grid(settings) -> SimpleNamespace:
    return SimpleNamespace(runtime_state=SimpleNamespace(tool_settings_state=settings))


def test_draw_canvas_background_paints_workspace_shadow_and_sheet(monkeypatch) -> None:
    settings = _CountingToolSettings(grid_snap_enabled=False)
    canvas = _canvas_with_grid(settings)
    painter = mock.Mock()
    painter.transform.return_value = QTransform()
    viewport_rect = QRectF(-100.0, -80.0, 200.0, 160.0)
    sheet_rect = QRectF(-20.0, -10.0, 40.0, 20.0)
    monkeypatch.setattr(
        background_painter, "sheet_rect_for", mock.Mock(return_value=sheet_rect)
    )

    background_painter.draw_canvas_background_for(canvas, painter, viewport_rect)

    painter.save.assert_called_once_with()
    painter.restore.assert_called_once_with()
    background_painter.sheet_rect_for.assert_called_once_with(canvas)
    assert [call.args for call in painter.fillRect.call_args_list] == [
        (viewport_rect, QColor(PALETTE["surface_desk"])),
        (sheet_rect, QColor("#ffffff")),
    ]
    # The shadow layers only widen, and never reach past the page by much.
    layers = [call.args[0] for call in painter.drawRoundedRect.call_args_list]
    assert len(layers) > 2
    assert all(outer.contains(inner) for inner, outer in itertools.pairwise(layers))
    assert 5.0 < sheet_rect.left() - layers[-1].left() < 15.0
    assert painter.setBrush.call_args.args == (Qt.BrushStyle.NoBrush,)
    painter.drawRect.assert_called_once_with(sheet_rect)
    pen = painter.setPen.call_args.args[0]
    assert pen.color() == QColor(PALETTE["sheet_border"])
    assert pen.widthF() == 1.0
    # With the grid off the painter asks once and draws no lines.
    assert settings.grid_snap_reads == 1
    painter.drawLines.assert_not_called()


def test_a_view_filled_by_the_page_skips_the_desk_and_shadow(monkeypatch) -> None:
    canvas = _canvas_with_grid(CanvasToolSettingsState(grid_snap_enabled=False))
    painter = mock.Mock()
    sheet_rect = QRectF(-200.0, -100.0, 400.0, 200.0)
    monkeypatch.setattr(
        background_painter, "sheet_rect_for", mock.Mock(return_value=sheet_rect)
    )

    background_painter.draw_canvas_background_for(
        canvas, painter, QRectF(-50.0, -40.0, 100.0, 80.0)
    )

    painter.fillRect.assert_called_once_with(sheet_rect, QColor("#ffffff"))
    painter.drawRoundedRect.assert_not_called()


def test_draw_canvas_background_draws_square_grid_lines_when_the_grid_is_on(
    monkeypatch,
) -> None:
    canvas = _canvas_with_grid(CanvasToolSettingsState(grid_snap_enabled=True))
    painter = mock.Mock()
    painter.transform.return_value = QTransform()
    sheet_rect = QRectF(0.0, 0.0, 40.0, 30.0)
    monkeypatch.setattr(
        background_painter, "sheet_rect_for", mock.Mock(return_value=sheet_rect)
    )
    monkeypatch.setattr(
        background_painter, "grid_step_for", mock.Mock(return_value=10.0)
    )

    background_painter.draw_canvas_background_for(
        canvas, painter, QRectF(-100.0, -100.0, 400.0, 400.0)
    )

    lines = painter.drawLines.call_args.args[0]
    # 5 columns and 4 rows; intersections match the square snap coordinates.
    assert len(lines) == 9
    points = [point for line in lines for point in (line.p1(), line.p2())]
    assert all(
        sheet_rect.contains(point) or sheet_rect.intersects(QRectF(point, point))
        for point in points
    )
    assert min(point.x() for point in points) == 0.0
    assert max(point.x() for point in points) == 40.0


def test_draw_canvas_background_skips_a_grid_too_dense_to_read(monkeypatch) -> None:
    canvas = _canvas_with_grid(CanvasToolSettingsState(grid_snap_enabled=True))
    painter = mock.Mock()
    dense = (background_painter.MIN_GRID_SPACING_PX / 10.0) * 0.5
    painter.transform.return_value = QTransform().scale(dense, dense)
    monkeypatch.setattr(
        background_painter,
        "sheet_rect_for",
        mock.Mock(return_value=QRectF(0.0, 0.0, 400.0, 300.0)),
    )
    monkeypatch.setattr(
        background_painter, "grid_step_for", mock.Mock(return_value=10.0)
    )

    background_painter.draw_canvas_background_for(
        canvas, painter, QRectF(-100.0, -100.0, 900.0, 900.0)
    )

    painter.drawLines.assert_not_called()
