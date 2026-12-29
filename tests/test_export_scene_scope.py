from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsItemGroup,
    QGraphicsPathItem,
    QGraphicsRectItem,
    QGraphicsScene,
)

from chemvas.ui.export.export_scope import (
    collect_export_items,
    content_bounds,
    export_item_closure,
    exported_scene,
    item_export_bounds,
    set_label_outline_mode,
)


class _OutlineRectItem(QGraphicsRectItem):
    def __init__(self, rect: QRectF) -> None:
        super().__init__(rect)
        self.outline_modes: list[bool] = []

    def set_outline_mode(self, enabled: bool) -> None:
        self.outline_modes.append(enabled)


class _ExportBoundsRectItem(QGraphicsRectItem):
    def export_scene_bounding_rect(self) -> QRectF:
        return QRectF(2.0, 3.0, 4.0, 5.0)


@pytest.mark.parametrize(
    "role",
    [
        "selection_outline",
        "selection_lasso",
        "snap_mark",
        "bond_preview",
        "template_preview",
    ],
)
def test_export_scene_scope_filters_visible_content_and_bounds(role: str) -> None:
    app = QApplication.instance() or QApplication([])
    scene = QGraphicsScene()
    content = QGraphicsRectItem(0.0, 0.0, 10.0, 10.0)
    content.setData(0, "atom")
    hidden = QGraphicsRectItem(20.0, 0.0, 10.0, 10.0)
    hidden.setData(0, "bond")
    hidden.setVisible(False)
    overlay = QGraphicsRectItem(100.0, 0.0, 5.0, 5.0)
    overlay.setData(0, role)
    scene.addItem(content)
    scene.addItem(hidden)
    scene.addItem(overlay)

    assert collect_export_items(scene) == [content]
    with exported_scene(scene, collect_export_items(scene)):
        assert not overlay.isVisible()
    assert overlay.isVisible()
    assert content_bounds(collect_export_items(scene)) == content.sceneBoundingRect()
    assert app is not None


def test_export_scene_scope_prefers_custom_export_bounds() -> None:
    item = _ExportBoundsRectItem(0.0, 0.0, 100.0, 100.0)

    assert item_export_bounds(item) == QRectF(2.0, 3.0, 4.0, 5.0)


@pytest.mark.parametrize("outline,fill", [(False, False), (True, False), (False, True)])
def test_shape_export_bounds_exclude_only_shapes_without_visible_paint(outline, fill):
    app = QApplication.instance() or QApplication([])
    path = QPainterPath()
    path.addRect(QRectF(300, 200, 60, 50))
    item = QGraphicsPathItem(path)
    item.setData(0, "shape")
    item.setPen(QPen(Qt.GlobalColor.black) if outline else QPen(Qt.PenStyle.NoPen))
    item.setBrush(QColor("red") if fill else QBrush(Qt.BrushStyle.NoBrush))
    bounds = item_export_bounds(item)
    assert bounds.isNull() == (not outline and not fill)
    if outline or fill:
        assert bounds == item.sceneBoundingRect()
    assert app is not None


def test_exported_scene_hides_non_export_items_and_restores_outline_mode() -> None:
    app = QApplication.instance() or QApplication([])
    scene = QGraphicsScene()
    export_item = _OutlineRectItem(QRectF(0.0, 0.0, 10.0, 10.0))
    hidden_item = QGraphicsRectItem(20.0, 0.0, 10.0, 10.0)
    scene.addItem(export_item)
    scene.addItem(hidden_item)

    assert set_label_outline_mode([hidden_item], True) == []

    with exported_scene(scene, [export_item]):
        assert export_item.isVisible()
        assert not hidden_item.isVisible()
        assert export_item.outline_modes == [True]

    assert hidden_item.isVisible()
    assert export_item.outline_modes == [True, False]
    assert app is not None


def test_exported_scene_keeps_export_item_descendants_visible() -> None:
    app = QApplication.instance() or QApplication([])
    scene = QGraphicsScene()
    group = QGraphicsItemGroup()
    group.setData(0, "orbital")
    child = QGraphicsRectItem(0.0, 0.0, 10.0, 10.0)
    group.addToGroup(child)
    unrelated = QGraphicsRectItem(20.0, 0.0, 10.0, 10.0)
    scene.addItem(group)
    scene.addItem(unrelated)

    assert export_item_closure([group]) == [group, child]

    with exported_scene(scene, [group]):
        assert group.isVisible()
        assert child.isVisible()
        assert not unrelated.isVisible()

    assert unrelated.isVisible()
    assert app is not None


@pytest.mark.parametrize("role", ["note_select", "snap_mark"])
def test_exported_scene_excludes_transient_descendants(role: str) -> None:
    app = QApplication.instance() or QApplication([])
    scene = QGraphicsScene()
    note = QGraphicsRectItem(0.0, 0.0, 10.0, 10.0)
    note.setData(0, "note")
    overlay = QGraphicsRectItem(-2.0, -2.0, 14.0, 14.0, note)
    overlay.setData(0, role)
    child_content = QGraphicsRectItem(1.0, 1.0, 2.0, 2.0, note)
    child_content.setData(0, "mark")
    scene.addItem(note)

    assert export_item_closure([note]) == [note, child_content]

    with exported_scene(scene, [note]):
        assert note.isVisible()
        assert child_content.isVisible()
        assert not overlay.isVisible()

    assert overlay.isVisible()
    assert app is not None
