"""Atomic page-sized CDXML saves through the existing native exporter."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING, Any

from chemvas.core.document_io import (
    DiskBaseline,
    atomic_create_bytes,
    atomic_write_via_temp,
)
from chemvas.features.cdxml_document import embed_document
from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for

if TYPE_CHECKING:
    from pathlib import Path

    from chemvas.ui.canvas.canvas_view import CanvasView


def prepare_native_page(
    canvas: CanvasView, state: dict[str, Any]
) -> tuple[ET.Element, dict[tuple[str, str | int], str], dict[str, Any], bool]:
    """Check native chemistry and reconstructible stacking before edit or save."""
    from chemvas.features.cdxml_native_writer import (
        native_document_tree,
    )
    from chemvas.ui.export.cdxml_document_paint_order import (
        normalize_document_paint_order,
        retain_resolved_paint_order,
    )
    from chemvas.ui.export.cdxml_mixed_document import (
        clipboard_graph,
    )
    from chemvas.ui.export.cdxml_native_text import write_native_caption

    graph = clipboard_graph(state)
    native, marks = graph if graph is not None else (state, [])
    root, objects = native_document_tree(native, note_writer=write_native_caption)
    if graph is not None:
        root.attrib.pop("ChemvasClipboard")
        objects = {
            (kind, marks[int(key)] if kind == "marks" else key): identity
            for (kind, key), identity in objects.items()
        }
    normalize_document_paint_order(
        root, objects, canvas.render_context, state["cdxml_source"]["xml"]
    )
    state = retain_resolved_paint_order(
        root,
        state,
        canvas.render_context,
        scope=None if graph is None else set(objects),
    )
    return root, objects, state, graph is not None


def serialize_cdxml_document(canvas: CanvasView, state: dict[str, Any]) -> bytes:
    if "cdxml_source" in state:
        # CLI callers may supply a previously saved snapshot directly.
        from chemvas.domain.document.cdxml_source import requires_native_source

        if not requires_native_source(state["cdxml_source"], state["model"]["atoms"]):
            state = state.copy()
            del state["cdxml_source"]
    if "cdxml_source" in state:
        from chemvas.ui.export.cdxml_mixed_document import serialize_mixed_document

        root, objects, state, mixed = prepare_native_page(canvas, state)
        if mixed:
            raw = serialize_mixed_document(
                canvas.render_context,
                sheet_rect_for(canvas),
                root,
                objects,
                state["cdxml_source"]["offset"],
            )
            return embed_document(raw, state)
        return embed_document(
            ET.tostring(root, encoding="utf-8", xml_declaration=True), state
        )
    from chemvas.ui.export.cdxml_working_document import serialize_working_document

    return embed_document(
        serialize_working_document(canvas.render_context, sheet_rect_for(canvas)), state
    )


def save_cdxml_document(
    canvas: CanvasView,
    path: str,
    state: dict[str, Any],
    *,
    create_only: bool = False,
    baseline: DiskBaseline | None = None,
) -> str:
    raw = serialize_cdxml_document(canvas, state)

    def write(temporary: Path) -> None:
        temporary.write_bytes(raw)

    if create_only:
        atomic_create_bytes(path, raw)
    else:
        atomic_write_via_temp(path, write, baseline=baseline)
    return hashlib.sha256(raw).hexdigest()
