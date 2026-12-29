from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtWidgets import QAbstractGraphicsShapeItem

from chemvas.ui.annotations.items import NoteItem, OrbitalItem

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from PyQt6.QtWidgets import QGraphicsItem, QGraphicsScene

# Transient overlays that must never appear in an exported figure.
EXPORT_EXCLUDED_KINDS = frozenset(
    {
        "handle",
        "note_select",
        "selection_outline",
        "selection_lasso",
        "snap_mark",
        "bond_preview",
        "template_preview",
    }
)


def collect_export_items(scene: QGraphicsScene) -> list[QGraphicsItem]:
    """Visible content items only: real content always carries a role, while
    transient overlays are either role-less (hover/preview) or in the exclusion
    set, so both are dropped."""
    items: list[QGraphicsItem] = []
    for item in scene.items():
        if not item.isVisible():
            continue
        role = item.data(0)
        if role is None or role in EXPORT_EXCLUDED_KINDS:
            continue
        # A note's border/background is a child and can paint even when the
        # initial text cursor has no content to save.
        note = item.parentItem() if role == "note_box" else item
        if isinstance(note, NoteItem) and note.empty_draft:
            continue
        items.append(item)
    return items


def item_export_bounds(item: QGraphicsItem) -> QRectF:
    # Expanded export scopes also include the individual orbital lobes.
    if item.data(0) is None and isinstance(parent := item.parentItem(), OrbitalItem):
        return parent.lobe_export_bounds(item)
    if item.data(0) in ("shape", "note_box") and isinstance(
        item, QAbstractGraphicsShapeItem
    ):
        if not item.isVisible() or item.effectiveOpacity() == 0:
            return QRectF()
        pen, brush = item.pen(), item.brush()
        has_stroke = pen.style() != Qt.PenStyle.NoPen and pen.color().alpha() > 0
        has_fill = brush.style() != Qt.BrushStyle.NoBrush and brush.color().alpha() > 0
        if not (has_stroke or has_fill):
            return QRectF()
    bounds_getter = getattr(item, "export_scene_bounding_rect", None)
    if callable(bounds_getter):
        rect = bounds_getter()
        if isinstance(rect, QRectF):
            return QRectF(rect)
    return item.sceneBoundingRect()


def content_bounds(items: Sequence[QGraphicsItem]) -> QRectF | None:
    rect = QRectF()
    for item in items:
        item_rect = item_export_bounds(item)
        if item_rect.isNull():
            continue
        rect = QRectF(item_rect) if rect.isNull() else rect.united(item_rect)
    if rect.isNull() or rect.width() <= 0.0 or rect.height() <= 0.0:
        return None
    return rect


def set_label_outline_mode(
    items: Sequence[QGraphicsItem], enabled: bool
) -> list[QGraphicsItem]:
    changed: list[QGraphicsItem] = []
    for item in items:
        setter = getattr(item, "set_outline_mode", None)
        if callable(setter):
            setter(enabled)
            changed.append(item)
    return changed


def _item_with_descendants(item: QGraphicsItem) -> list[QGraphicsItem]:
    if item.data(0) in EXPORT_EXCLUDED_KINDS:
        return []
    items = [item]
    for child in item.childItems():
        items.extend(_item_with_descendants(child))
    return items


def export_item_closure(items: Sequence[QGraphicsItem]) -> list[QGraphicsItem]:
    expanded: list[QGraphicsItem] = []
    seen: set[QGraphicsItem] = set()
    for item in items:
        for descendant in _item_with_descendants(item):
            if descendant in seen:
                continue
            seen.add(descendant)
            expanded.append(descendant)
    return expanded


def visible_atom_ids(items: Sequence[QGraphicsItem]) -> set[int]:
    """Collect the atom IDs visible in an expanded export scope."""
    atom_ids: set[int] = set()
    for item in items:
        if item.data(0) == "atom" and item.isVisible():
            atom_id = item.data(1)
            if isinstance(atom_id, int):
                atom_ids.add(atom_id)
    return atom_ids


@contextmanager
def exported_scene(
    scene: QGraphicsScene, export_items: Sequence[QGraphicsItem]
) -> Iterator[None]:
    expanded_export_items = export_item_closure(export_items)
    export_set = set(expanded_export_items)
    editor = scene.focusItem()
    hidden = []
    muted = {}
    for item in scene.items():
        if not item.isVisible() or item in export_set:
            continue
        # Qt deselects hidden items and ends a focused note's edit. Suppress
        # their paint while rendering another object's CDXML preview.
        if item.isSelected() or (item is editor and isinstance(item, NoteItem)):
            muted[item] = item.opacity()
        else:
            hidden.append(item)
    outlined = set_label_outline_mode(expanded_export_items, True)
    try:
        for item in muted:
            item.setOpacity(0.0)
        for item in hidden:
            item.setVisible(False)
        yield
    finally:
        for item, opacity in muted.items():
            item.setOpacity(opacity)
        for item in hidden:
            item.setVisible(True)
        set_label_outline_mode(outlined, False)


__all__ = [
    "EXPORT_EXCLUDED_KINDS",
    "collect_export_items",
    "content_bounds",
    "export_item_closure",
    "exported_scene",
    "item_export_bounds",
    "set_label_outline_mode",
    "visible_atom_ids",
]
