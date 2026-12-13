"""Limit a working drawing's synthetic native source to pasted chemistry."""

from __future__ import annotations

from typing import TYPE_CHECKING

from chemvas.domain.document import connected_atom_components
from chemvas.domain.document.cdxml_source import COLLECTIONS, parse_native_xml
from chemvas.features.cdxml_native_writer import transform_native
from chemvas.ui.canvas.native_document_layout import native_object_projections
from chemvas.ui.export.cdxml_working_document import serialize_working_document

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET

    from PyQt6.QtCore import QRectF

    from chemvas.ui.scene.scene_render_context import SceneRenderContext


def clipboard_graph(state: dict) -> tuple[dict, list[int]] | None:
    source = state["cdxml_source"]
    if parse_native_xml(source["xml"]).get("ChemvasClipboard") != "yes":
        return None
    if any(any(ids) for ids in source["items"].values()):
        raise ValueError("Clipboard chemistry cannot own native drawing objects.")

    # Recompute ownership after edits. Never split a bond between serializers.
    model = state["model"]
    bound = set(map(int, source["atoms"]))
    components = connected_atom_components(
        map(int, model["atoms"]), ((b["a"], b["b"]) for b in model["bonds"])
    )
    atoms = {aid for group in components if bound.intersection(group) for aid in group}
    graph = dict(model)
    for field in ("atoms", "atom_annotations"):
        graph[field] = {
            k: v for k, v in model.get(field, {}).items() if int(k) in atoms
        }
    graph["bonds"] = [b for b in model["bonds"] if b["a"] in atoms]
    marks = [
        i
        for i, mark in enumerate(state.get("marks", []))
        if mark.get("atom_id") in atoms
    ]
    native = {key: value for key, value in state.items() if key not in COLLECTIONS}
    native["model"] = graph
    native["marks"] = [state["marks"][i] for i in marks]
    native["cdxml_source"] = {**source, "items": {"marks": [None] * len(marks)}}
    return native, marks


def serialize_mixed_document(
    context: SceneRenderContext,
    rect: QRectF,
    root: ET.Element,
    objects: dict[tuple[str, str | int], str],
    offset: list[float],
) -> bytes:
    """Align the pasted graph to today's sheet and export other items once."""
    # A resize changes the page origin but not scene coordinates.
    dx, dy = -rect.x() - offset[0], -rect.y() - offset[1]
    if dx or dy:
        page = root.find("page")
        assert page is not None
        for child in page:
            transform_native(child, tx=dx, ty=dy)
        page.set("BoundingBox", f"0 0 {rect.width():.12g} {rect.height():.12g}")
    projections = native_object_projections(context)
    owned = {item for key in objects for item in projections.get(key, [])}
    return serialize_working_document(context, rect, clipboard=(root, owned))
