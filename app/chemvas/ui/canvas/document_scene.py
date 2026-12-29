"""Populate native document graphics without an editor, history, or view."""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor

from chemvas.domain.document.perspective import perspective_from_state
from chemvas.ui.annotations.materialize import create_scene_item_from_state
from chemvas.ui.canvas.canvas_scene_items_state import require_scene_record_id
from chemvas.ui.canvas.molecule_scene_renderer import (
    prepare_molecule_for_scene,
    render_molecule,
)
from chemvas.ui.canvas.native_document_layout import (
    apply_native_presentation,
    native_bond_metrics,
    native_caption_layouts,
    restore_native_paint_order,
)
from chemvas.ui.canvas.sheet_setup_logic import normalize_sheet_setup
from chemvas.ui.scene.scene_geometry import (
    mark_clearance_shift,
    mark_is_clear_at,
    superscript_shift,
)
from chemvas.ui.scene.scene_selectability import make_item_selectable

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from PyQt6.QtWidgets import QGraphicsTextItem

    from chemvas.ui.scene.scene_render_context import SceneRenderContext


@contextmanager
def detached_document_scene(state: dict) -> Iterator[SceneRenderContext]:
    """Build one saved-state scene in the caller's existing Qt application."""
    from PyQt6.QtCore import QCoreApplication, QEvent
    from PyQt6.QtWidgets import QGraphicsScene

    from chemvas.adapters.qt.renderer import Renderer
    from chemvas.domain.document import deserialize_model_state
    from chemvas.features.graph import build_bond_adjacency_index
    from chemvas.ui.canvas.sheet_setup_state import sheet_rects
    from chemvas.ui.scene.scene_render_context import SceneRenderState
    from chemvas.ui.scene.scene_rendering import build_scene_render_context

    scene = QGraphicsScene()
    try:
        model = deserialize_model_state(state["model"])
        drawing_state = SceneRenderState()
        graph = drawing_state.graph_state
        graph.atom_neighbors, graph.atom_bond_ids = build_bond_adjacency_index(
            model.atoms, model.bonds
        )
        context = build_scene_render_context(
            scene_provider=lambda: scene,
            model_provider=lambda: model,
            renderer=Renderer(),
            state=drawing_state,
        )
        populate_document_scene(context, state)
        sheet = drawing_state.sheet_setup_state
        sheet.rect, scene_rect = sheet_rects(
            sheet.size_name, sheet.orientation, sheet.custom_size_mm
        )
        scene.setSceneRect(scene_rect)
        yield context
    finally:
        scene.deleteLater()
        QCoreApplication.sendPostedEvents(scene, QEvent.Type.DeferredDelete)


def populate_document_scene(
    context: SceneRenderContext,
    state: dict,
    *,
    note_item_factory: Callable[[], QGraphicsTextItem] | None = None,
) -> None:
    """Draw validated state on its cleared scene after the caller installs its model."""
    settings = state["settings"]
    context.renderer.set_bond_length(settings["bond_length_px"])
    tools = context.state.tool_settings_state
    for name in ("arrow_line_width", "arrow_head_scale", "orbital_phase_enabled"):
        setattr(tools, name, settings[name])
    text = context.state.text_style_state
    for name in (
        "text_font_family",
        "text_font_size",
        "text_font_weight",
        "text_italic",
        "text_line_spacing",
        "note_box_enabled",
        "note_box_alpha",
        "note_border_enabled",
        "note_border_width",
        "note_padding",
    ):
        setattr(text, name, settings[name])
    for name in ("text_color", "note_box_color", "note_border_color"):
        setattr(text, name, QColor(settings[name]))
    text.text_alignment = {
        "left": Qt.AlignmentFlag.AlignLeft,
        "center": Qt.AlignmentFlag.AlignHCenter,
        "right": Qt.AlignmentFlag.AlignRight,
        "justify": Qt.AlignmentFlag.AlignJustify,
    }[settings["text_alignment"]]
    sheet = context.state.sheet_setup_state
    sheet.size_name, sheet.orientation, sheet.custom_size_mm = normalize_sheet_setup(
        settings["sheet_size"],
        settings["sheet_orientation"],
        settings.get("sheet_custom_size_mm"),
    )

    drawing_items = context.state.scene_items_state

    def attach(item_state: dict, collection_name: str):
        collection = getattr(drawing_items, collection_name)
        item = create_scene_item_from_state(
            context, item_state, note_item_factory=note_item_factory
        )
        if item is None:
            if item_state["kind"] == "mark" and item_state.get("_auto_position"):
                raise RuntimeError(
                    "Failed to materialize an atom annotation as a scene mark."
                )
            raise RuntimeError("Failed to materialize a document scene item.")
        kind = item_state["kind"]
        if kind == "mark":
            atom_id = item_state.get("atom_id")
            if isinstance(atom_id, int):
                context.state.mark_registry.add_for_atom(atom_id, item)
        make_item_selectable(item)
        if isinstance(collection, dict):
            record_id = require_scene_record_id(item)
            context.state.document_collection(collection_name).add(record_id)
            collection[record_id] = item
        else:
            collection.append(item)
        context.scene.addItem(item)
        return item

    for item_state in state["ring_fills"]:
        attach({**item_state, "kind": "ring"}, "ring_items")
    for item_state in state.get("images", []):
        attach(item_state, "image_items")

    rotation = context.state.rotation_state
    (
        context.state.atom_coords_3d_state.atom_coords_3d,
        rotation.projection_center_3d,
        rotation.projection_anchor_2d,
    ) = perspective_from_state(state.get("perspective"))
    from chemvas.ui.molecule.native_atom_labels import native_atom_labels

    context.state.atom_graphics_state.native_labels = native_atom_labels(state)
    graphics = context.state.bond_graphics_state
    (
        graphics.native_metrics,
        graphics.native_defaults,
        graphics.automatic_sides,
        graphics.native_orders,
    ) = native_bond_metrics(state)
    prepare_molecule_for_scene(context.model)
    render_molecule(context)

    caption_layouts = native_caption_layouts(state)
    placements = context.state.native_caption_placements
    placements.clear()
    for index, item_state in enumerate(state["notes"]):
        item = attach({**item_state, "kind": "note"}, "note_items")
        if index in caption_layouts:
            placements[require_scene_record_id(item)] = caption_layouts[index]
            apply_native_presentation(context, item)
    for item_state in state["marks"]:
        mark = {
            **item_state,
            "kind": "mark",
            "mark_kind": item_state["kind"],
        }
        if item_state.get("_auto_position") is True:
            atom_id = item_state["atom_id"]
            atom = context.model.atoms.get(atom_id)
            if atom is None:
                raise RuntimeError(
                    "Failed to materialize an atom annotation as a scene mark."
                )
            offset = context.geometry.mark_offset_from_click(
                atom_id,
                QPointF(float(item_state["x"]), float(item_state["y"])),
                kind=item_state["kind"],
            )
            if not state.get("cdxml_source"):
                # MOL supplies no mark positions. Native CDXML has its own
                # rendering pass below and saved offsets bypass both.
                offset = context.geometry.free_mark_offset(
                    atom_id, offset, kind=item_state["kind"]
                )
            mark.update(
                dx=offset.x(),
                dy=offset.y(),
                x=atom.x + offset.x(),
                y=atom.y + offset.y(),
            )
            if item_state["kind"] in {"plus", "minus"}:
                mark["text"] = "+" if item_state["kind"] == "plus" else "-"
            else:
                mark.pop("text", None)
        item = attach(mark, "mark_items")
        if state.get("cdxml_source") and item_state.get("_auto_position"):
            # Measure only new render-time marks. Stored offsets remain authored.
            label = context.state.atom_graphics_state.atom_items.get(
                item_state["atom_id"]
            )
            if label is not None and (mark["dx"] or mark["dy"]):
                _place_imported_mark(
                    item, label, item_state["kind"], mark["dx"], mark["dy"]
                )
    from chemvas.ui.annotations.native_arrows import native_arrow_styles

    styles = native_arrow_styles(state)
    context.state.native_arrow_styles.clear()
    for index, item_state in enumerate(state["arrows"]):
        item = attach(item_state, "arrow_items")
        if index in styles:
            context.state.native_arrow_styles[require_scene_record_id(item)] = styles[
                index
            ]
            apply_native_presentation(context, item)
    for item_state in state["ts_brackets"]:
        attach(item_state, "ts_bracket_items")
    for item_state in state["shapes"]:
        attach(item_state, "shape_items")
    for item_state in state["orbitals"]:
        attach(
            {**item_state, "kind": "orbital", "orbital_kind": item_state["kind"]},
            "orbital_items",
        )
    restore_native_paint_order(context, state)


def _place_imported_mark(item, label, kind: str, dx: float, dy: float) -> None:
    ink = label.export_scene_bounding_rect()
    symbol = item.export_scene_bounding_rect()
    if ink.isEmpty() or symbol.isEmpty():
        return
    box = ink.adjusted(-1, -1, 1, 1)
    # Even when every candidate is blocked, keep the mark off its own label.
    radial = mark_clearance_shift(box, symbol, dx, dy)
    if dx and dy < 0 and len(label.toPlainText()) == 1:
        candidates = [superscript_shift(box, ink, symbol, dx)]
        if kind in {"plus", "minus"}:
            # A triple bond can block both the superscript and the diagonal.
            # The opposite side may have its own bond.
            candidates.append(radial)
            candidates.append(superscript_shift(box, ink, symbol, -dx))
            candidates.append(
                (ink.center().x() - symbol.center().x(), box.top() - symbol.bottom())
            )
        for shift in candidates:
            if mark_is_clear_at(item, label, shift):
                item.moveBy(*shift)
                return
    item.moveBy(*radial)
