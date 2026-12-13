"""Which overlapping native objects have a stacking order a reader can see.

Saving a native document verifies that the CDXML snapshot reconstructs the
scene's stacking. A bond added in the editor has no source rank, so its
reconstructed place among older bonds is arbitrary. That arbitrariness is
harmless where two bonds of the same colour merely meet at their shared atom:
either order paints the same pixels. Everything else stays strictly protected:
different colours, translucency differences, bonds that overlap away from the
shared atom, bonds that do not share an atom (real crossings), marks, labels
and any item whose ink cannot be read.
"""

from __future__ import annotations

from math import hypot
from typing import TYPE_CHECKING

from PyQt6.QtCore import QPointF, QRectF, Qt

if TYPE_CHECKING:
    from collections.abc import Iterable

    from PyQt6.QtGui import QColor, QPainterPath
    from PyQt6.QtWidgets import QGraphicsItem

    from chemvas.ui.scene.scene_render_context import SceneRenderContext

Key = tuple[str, str | int]


def painted_pairs(
    items_by_key: dict[Key, list[QGraphicsItem]],
    context: SceneRenderContext,
    bounds: dict[QGraphicsItem, QRectF],
    scope: set[Key] | None,
) -> set[tuple[Key, Key]]:
    """Pairs ``(above, below)`` of different objects with overlapping ink.

    ``above`` is in front of ``below`` in the live scene. With a ``scope``,
    only pairs involving at least one of those objects are returned.
    """
    owners = {
        item: key
        for key, items in items_by_key.items()
        for item in items
        if not bounds[item].isEmpty()
    }
    ranks = {item: n for n, item in enumerate(context.scene.items())}
    pairs: set[tuple[Key, Key]] = set()
    for a in owners:
        for b in context.scene.items(
            bounds[a], Qt.ItemSelectionMode.IntersectsItemBoundingRect
        ):
            if (
                b in owners
                and owners[a] != owners[b]
                and (scope is None or owners[a] in scope or owners[b] in scope)
                and ranks[a] < ranks[b]
                and bounds[a].intersects(bounds[b])
                and not _invisible_order(owners[a], a, owners[b], b, context)
            ):
                pairs.add((owners[a], owners[b]))
    return pairs


def _invisible_order(
    key_a: Key,
    a: QGraphicsItem,
    key_b: Key,
    b: QGraphicsItem,
    context: SceneRenderContext,
) -> bool:
    """Whether swapping these two overlapping items cannot change the picture.

    Only an identically inked junction of two bonds qualifies.
    """
    if key_a[0] != "bonds" or key_b[0] != "bonds":
        return False
    shared = _shared_atom(key_a, key_b)
    if shared is None:
        return False
    ink_a, ink_b = _ink(a), _ink(b)
    if ink_a is None or ink_a != ink_b:
        return False
    atoms = context.model.atoms
    ends = [_atom_ids(key_a), _atom_ids(key_b)]
    try:
        joint = QPointF(atoms[shared].x, atoms[shared].y)
        reach = min(
            hypot(atoms[p].x - atoms[q].x, atoms[p].y - atoms[q].y) for p, q in ends
        )
    except (KeyError, AttributeError):
        return False
    overlap = _scene_shape(a).intersected(_scene_shape(b)).boundingRect()
    # A true junction stays within the near half of both bonds.
    return _within(overlap, joint, reach / 2)


def _atom_ids(key: Key) -> tuple[int, int]:
    first, second = str(key[1]).split(":")
    return int(first), int(second)


def _shared_atom(key_a: Key, key_b: Key) -> int | None:
    try:
        common = set(_atom_ids(key_a)) & set(_atom_ids(key_b))
    except ValueError:
        return None
    return common.pop() if len(common) == 1 else None


def _ink(item: QGraphicsItem) -> tuple[int, float] | None:
    """The item's paint colour and effective opacity, or None when unreadable."""
    pen = getattr(item, "pen", None)
    brush = getattr(item, "brush", None)
    colors: list[QColor] = []
    if callable(pen):
        stroke = pen()
        if stroke.style() != Qt.PenStyle.NoPen:
            if stroke.brush().style() != Qt.BrushStyle.SolidPattern:
                return None
            colors.append(stroke.color())
    if callable(brush):
        fill = brush()
        if fill.style() != Qt.BrushStyle.NoBrush:
            if fill.style() != Qt.BrushStyle.SolidPattern:
                return None
            colors.append(fill.color())
    if not colors or any(c.rgba() != colors[0].rgba() for c in colors):
        return None
    if colors[0].alpha() == 0:
        return None
    return colors[0].rgba(), item.effectiveOpacity()


def _scene_shape(item: QGraphicsItem) -> QPainterPath:
    return item.mapToScene(item.shape())


def _within(rect: QRectF, center: QPointF, radius: float) -> bool:
    if rect.isNull():
        return True  # Touching without area paints nothing twice.
    corners: Iterable[QPointF] = (
        rect.topLeft(),
        rect.topRight(),
        rect.bottomLeft(),
        rect.bottomRight(),
    )
    return all(hypot(p.x() - center.x(), p.y() - center.y()) <= radius for p in corners)
