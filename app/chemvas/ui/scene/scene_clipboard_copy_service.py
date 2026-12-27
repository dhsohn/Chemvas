from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtGui import QColor

from chemvas.ui.canvas.graphics_items import AtomDotItem, AtomLabelItem
from chemvas.ui.export.export_scope import exported_scene, item_export_bounds
from chemvas.ui.scene.scene_clipboard_copy_io import build_clipboard_mime_data
from chemvas.ui.scene.scene_clipboard_transaction_logic import (
    build_clipboard_copy_plan,
    clipboard_copy_cache_values,
)
from chemvas.ui.selection.selection_queries import selection_items_for_copy_for

if TYPE_CHECKING:
    from collections.abc import Callable


def _copied_carbon_labels(canvas, items, payload: dict | None) -> list[AtomLabelItem]:
    """Draw newly explicit carbons in the clipboard image without editing the model."""
    if not payload:
        return []
    colors = {
        atom["id"]: atom["color"]
        for atom in payload.get("atoms", ())
        if atom.get("explicit_label") and atom.get("element") == "C"
    }
    if not colors:
        return []
    labels = []
    for item in items:
        # Radical dots share this graphics class and carry mark metadata.
        if not isinstance(item, AtomDotItem) or item.data(0) != "atom":
            continue
        color = colors.get(item.data(1))
        if color is None:
            continue
        label = AtomLabelItem()
        label.setFont(canvas.renderer.atom_font())
        label.setDefaultTextColor(QColor(color))
        label.setPlainText("C")
        label.setZValue(item.zValue())
        point = item.scenePos()
        canvas.render_context.atom_labels.position_label(label, point.x(), point.y())
        labels.append(label)
    return labels


def copy_selection_to_clipboard_for_canvas(
    canvas,
    *,
    clipboard,
    payload_provider: Callable[[], dict | None],
) -> bool:
    items = selection_items_for_copy_for(canvas)
    if not items:
        return False
    payload = payload_provider()
    labels = _copied_carbon_labels(canvas, items, payload)
    items = [*items, *labels]
    bond_line_width = canvas.renderer.style.bond_line_width
    # Ignore unpainted frames and shapes when sizing a raster. Keep the
    # full native selection, even when none of its items paint.
    raster_items = [
        item
        for item in items
        if item.data(0) not in ("image", "note_box", "shape")
        or not item_export_bounds(item).isNull()
    ]
    plan = build_clipboard_copy_plan(
        raster_items or items,
        payload=payload,
        bond_line_width=bond_line_width,
        device_pixel_ratio=float(canvas.devicePixelRatioF()),
    )
    if plan is None:
        return False
    scene = canvas.scene()
    try:
        for label in labels:
            scene.addItem(label)
        with exported_scene(scene, items):
            mime_data = build_clipboard_mime_data(
                canvas,
                items=items,
                plan=plan,
                payload_mime_type=str(canvas.CLIPBOARD_SELECTION_MIME),
                bond_line_width=bond_line_width,
            )
    finally:
        for label in labels:
            if (owner := label.scene()) is not None:
                owner.removeItem(label)
    paste_source_json, paste_count = clipboard_copy_cache_values(plan.payload_json)
    canvas.runtime_state.scene_clipboard_state.record_paste_source(
        paste_source_json, paste_count
    )
    clipboard.setMimeData(mime_data)
    return True


__all__ = ["copy_selection_to_clipboard_for_canvas"]
