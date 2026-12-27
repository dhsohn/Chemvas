"""Short-lived labels for unmarked carbons separated by a selection."""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

from PyQt6.QtGui import QColor

from chemvas.ui.canvas.graphics_items import AtomDotItem, AtomLabelItem

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from PyQt6.QtWidgets import QGraphicsItem, QGraphicsScene

    from chemvas.ui.scene.scene_render_context import SceneRenderContext


def detached_carbon_colors(
    context: SceneRenderContext, items: Sequence[QGraphicsItem]
) -> dict[int, str]:
    """Only atoms that had neighbours but no longer have any in the fragment."""
    selected = {item.data(1) for item in items if item.data(0) == "atom"}
    neighbors = context.state.graph_state.atom_neighbors
    return {
        key: context.model.atoms[key].color
        for key in selected
        if neighbors.get(key)
        and neighbors[key].isdisjoint(selected)
        and not context.state.mark_registry.get_for_atom(key)
        and context.model.atoms[key].element == "C"
    }


def fragment_labels(
    context: SceneRenderContext,
    items: Sequence[QGraphicsItem],
    colors: Mapping[int, str],
) -> list[AtomLabelItem]:
    """Use the visible positions of implicit carbons, without editing the model."""
    labels = []
    for item in items:
        # Radical dots share this graphics class and carry mark metadata.
        if not isinstance(item, AtomDotItem) or item.data(0) != "atom":
            continue
        color = colors.get(item.data(1))
        if color is None:
            continue
        label = AtomLabelItem()
        label.setFont(context.renderer.atom_font())
        label.setDefaultTextColor(QColor(color))
        label.setPlainText("C")
        label.setZValue(item.zValue())
        point = item.scenePos()
        context.atom_labels.position_label(label, point.x(), point.y())
        labels.append(label)
    return labels


@contextmanager
def temporary_fragment_labels(
    scene: QGraphicsScene, labels: Sequence[AtomLabelItem]
) -> Iterator[None]:
    try:
        for label in labels:
            scene.addItem(label)
        yield
    finally:
        for label in labels:
            if (owner := label.scene()) is not None:
                owner.removeItem(label)
