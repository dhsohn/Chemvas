from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QFont, QTextDocument

from chemvas.domain.document import CLIPBOARD_SELECTION_VERSION, Bond
from chemvas.domain.document.bond_compatibility import incompatible_bond_style_reason
from chemvas.domain.document.marks import mark_to_state
from chemvas.features.annotations import sanitize_note_html
from chemvas.features.cdxml_clipboard import discard_partial_attributes
from chemvas.ui.canvas.canvas_document_state import snapshot_ring_fills
from chemvas.ui.canvas.canvas_scene_items_state import require_scene_record_id
from chemvas.ui.export.export_render_service import (
    render_scene_to_pdf_bytes,
    render_scene_to_svg_bytes,
)
from chemvas.ui.molecule.atom_coords_access import (
    stored_atom_coords_3d_matches_projection_for,
)
from chemvas.ui.scene.scene_clipboard_logic import build_selection_clipboard_payload
from chemvas.ui.scene.scene_clipboard_native import (
    preflight_pasted_structure,
    preserve_native_clipboard_selection,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from PyQt6.QtWidgets import QGraphicsItem


def build_selection_clipboard_payload_for_canvas(
    canvas,
    *,
    selected_items: Sequence[QGraphicsItem],
    explicit_atom_ids: set[int],
    selected_bond_ids: set[int],
    bonds: Sequence[Bond | None],
    atom_state_getter: Callable[[int], dict],
    bond_state_getter: Callable[[object], dict],
    scene_item_state_getter: Callable[[QGraphicsItem], dict],
    version: int,
) -> dict | None:
    image_records: list[int] = []

    def copied_item_state(item):
        state = scene_item_state_getter(item)
        if state.get("kind") == "image":
            image_records.append(require_scene_record_id(item))
        if state.get("kind") != "note":
            return state
        placement = canvas.runtime_state.native_caption_placements.get(item.data(3))
        if placement is not None or "native_caption" in state:
            # Whole-note copying severs retained-source bindings. Carry the
            # placement with the note and make inherited HTML defaults explicit
            # so another document's font defaults cannot change its faces.
            state = dict(state)
            if placement is not None:
                state["native_caption"] = list(placement)
            # Content comes from the authoritative note record, not its view.
            style = canvas.runtime_state.text_style_state
            font = QFont(style.text_font_family, style.text_font_size)
            font.setWeight(style.text_font_weight)
            font.setItalic(style.text_italic)
            document = QTextDocument()
            document.setDefaultFont(font)
            if state.get("html"):
                document.setHtml(state["html"])
            else:
                document.setPlainText(state["text"])
            state["html"] = (
                sanitize_note_html(
                    document.toHtml()
                    .replace("<body", "<div")
                    .replace("</body>", "</div>")
                )
                or ""
            )
        return state

    # Qt's selectedItems() is unordered. Paste creates annotations in payload
    # order, so equal-depth strokes need to arrive back to front. Structures
    # and rings already use model order and need no scene traversal.
    annotations = {
        item for item in selected_items if item.data(0) not in {"atom", "bond", "ring"}
    }
    if len(annotations) > 1:
        selected_items = [
            item
            for item in canvas.scene().items(Qt.SortOrder.AscendingOrder)
            if item in annotations
        ]
    payload = build_selection_clipboard_payload(
        selected_items=selected_items,
        explicit_atom_ids=explicit_atom_ids,
        selected_bond_ids=selected_bond_ids,
        bonds=bonds,
        ring_states=[
            {"kind": "ring", **state} for state in snapshot_ring_fills(canvas)
        ],
        mark_states=[
            (
                record_id,
                mark_to_state(canvas.runtime_state.mark_state.records[record_id]),
            )
            for record_id in canvas.runtime_state.mark_state.order
        ],
        atom_state_getter=atom_state_getter,
        bond_state_getter=bond_state_getter,
        scene_item_state_getter=copied_item_state,
        perspective_state_getter=(
            lambda atom_ids: (
                _selection_perspective_state_for_canvas(canvas, atom_ids)
                if version == CLIPBOARD_SELECTION_VERSION
                else None
            )
        ),
        version=version,
        groups=[
            (group.atom_ids, group.item_ids)
            for group in canvas.runtime_state.group_state.groups.values()
        ],
    )
    if payload is None:
        return None
    for bond in payload["bonds"]:
        reason = incompatible_bond_style_reason(bond["style"], bond["order"])
        if reason:
            raise ValueError(
                f"Cannot copy this bond. {reason}. Correct its style first."
            )
    preserve_native_clipboard_selection(canvas, payload, image_records)
    if payload["atoms"]:
        selected = {atom["id"] for atom in payload["atoms"]}
        partial = {
            endpoint
            for bond in bonds
            if bond is not None and (bond.a in selected) != (bond.b in selected)
            for endpoint in (bond.a, bond.b)
            if endpoint in selected
        }
        if "native_structure" in payload:
            discard_partial_attributes(
                payload,
                partial,
                ((bond.a, bond.b) for bond in bonds if bond is not None),
            )
        elif partial:
            # Only reveal carbons that lost their last visible connection in
            # this copy. Preserve authored hidden atoms and attached marks.
            for edge in payload["bonds"]:
                partial.discard(edge["a"])
                partial.discard(edge["b"])
            for mark in payload["marks"]:
                partial.discard(mark.get("atom_id"))
            for atom in payload["atoms"]:
                if atom["id"] in partial and atom["element"] == "C":
                    atom["explicit_label"] = True
    if "native_structure" in payload and any(
        item.get("kind") == "image" for item in payload["scene_items"]
    ):
        raise ValueError(
            "Cannot transfer the native structure with image projections. Select the molecule separately."
        )
    preflight_pasted_structure(payload)
    return payload


def _selection_perspective_state_for_canvas(canvas, atom_ids: set[int]) -> dict | None:
    model = canvas.model
    stored_coords = canvas.runtime_state.atom_coords_3d_state.atom_coords_3d
    coords_3d = [
        {"atom_id": atom_id, "coords": stored_coords[atom_id]}
        for atom_id in sorted(atom_ids)
        if atom_id in model.atoms
        and atom_id in stored_coords
        and stored_atom_coords_3d_matches_projection_for(
            canvas, atom_id, stored_coords[atom_id]
        )
    ]
    if not coords_3d:
        return None
    rotation = canvas.runtime_state.rotation_state
    return {
        "atom_coords_3d": coords_3d,
        "projection_center_3d": rotation.projection_center_3d,
        "projection_anchor_2d": rotation.projection_anchor_2d,
    }


def render_canvas_scene_region(canvas, painter, *, source: QRectF) -> None:
    target = QRectF(0, 0, source.width(), source.height())
    canvas.scene().render(painter, target, source)


def render_canvas_selection_vector_bytes(
    canvas,
    *,
    source: QRectF,
    items: Sequence[QGraphicsItem],
    title: str | None = None,
) -> tuple[bytes, bytes]:
    scene = canvas.scene()
    return (
        render_scene_to_svg_bytes(scene, source=source, items=items, title=title),
        render_scene_to_pdf_bytes(scene, source=source, items=items, title=title),
    )


__all__ = [
    "build_selection_clipboard_payload_for_canvas",
    "render_canvas_scene_region",
    "render_canvas_selection_vector_bytes",
]
