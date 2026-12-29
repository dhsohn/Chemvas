"""Native caption typography and transient layout derived from retained CDXML."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from dataclasses import replace
from itertools import pairwise
from typing import TYPE_CHECKING

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtGui import QImage, QTextCharFormat, QTextCursor, QTextFormat, QTransform

from chemvas.domain.document.bond_line_offsets import CANVAS_DOUBLE_SPACING_FACTOR
from chemvas.domain.document.cdxml_source import native_bond_key, parse_native_xml
from chemvas.features.cdxml_bond_metrics import (
    canvas_bond_metrics,
    resolve_bond_dimensions,
    resolved_native_bond_metrics,
)
from chemvas.features.cdxml_preservation import SPECIAL_BOND_STYLES

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QGraphicsItem

    from chemvas.ui.scene.scene_render_context import SceneRenderContext


def native_object_projections(
    context: SceneRenderContext,
) -> dict[tuple[str, str | int], list[QGraphicsItem]]:
    """Graphics keyed by the existing native writer's stable record bindings."""
    from chemvas.ui.canvas.canvas_document_state import GROUP_COLLECTION_STATES
    from chemvas.ui.export.export_scope import export_item_closure

    projections: dict[tuple[str, str | int], list[QGraphicsItem]] = {}
    atoms = context.state.atom_graphics_state
    for collection in (atoms.atom_items, atoms.atom_dots):
        for aid, item in collection.items():
            projections.setdefault(("atoms", str(aid)), []).append(item)
    for bid, bond in enumerate(context.model.bonds):
        if bond is not None:
            key = native_bond_key(bond.a, bond.b)
            projections["bonds", key] = list(
                context.state.bond_graphics_state.bond_items.get(bid, ())
            )
    for kind, name in GROUP_COLLECTION_STATES.items():
        for index, item in enumerate(context.state.scene_items(name, saved=True)):
            if item is not None:
                projections[kind, index] = [item]
    return {key: export_item_closure(items) for key, items in projections.items()}


def restore_native_paint_order(context: SceneRenderContext, state: dict) -> None:
    """Restore retained native order within the editor's existing paint layers.

    Graph IDs and model array order are unchanged. Missing/tied source ranks
    retain the renderer's stable insertion order. Cross-layer orders still use
    the established native presentation; save verifies their reconstruction.
    """
    source = state.get("cdxml_source")
    if source is None:
        return
    root = parse_native_xml(source["xml"])
    byid = {
        e.get("id"): float(e.get("Z", "0"))
        for e in root.iter()
        if e.tag not in {"font", "objecttag"} and e.get("id") is not None
    }
    bindings = {
        (kind, key): identity
        for kind in ("atoms", "bonds")
        for key, identity in source[kind].items()
    }
    bindings.update(
        ((kind, index), identity)
        for kind, identities in source["items"].items()
        for index, identity in enumerate(identities)
        if identity is not None
    )
    native_z = {
        item: byid[bindings[key]]
        for key, items in native_object_projections(context).items()
        if key in bindings
        for item in items
    }
    bands: dict[tuple[QGraphicsItem | None, float], list[QGraphicsItem]] = {}
    for item in context.scene.items(Qt.SortOrder.AscendingOrder):
        bands.setdefault((item.parentItem(), item.zValue()), []).append(item)
    for items in bands.values():
        bound = iter(
            sorted((i for i in items if i in native_z), key=native_z.__getitem__)
        )
        ordered = [next(bound) if i in native_z else i for i in items]
        for above, below in pairwise(reversed(ordered)):
            below.stackBefore(above)


def native_bond_metrics(
    state: dict,
) -> tuple[
    dict[tuple[int, int], dict[str, float]],
    dict[int | None, dict[str, float]],
    dict[tuple[int, int], str],
    dict[tuple[int, int], str],
]:
    source = state.get("cdxml_source")
    if source is None:
        return {}, {}, {}, {}
    root = parse_native_xml(source["xml"])
    parents = {child: parent for parent in root.iter() for child in parent}
    bonds = {
        identity: element
        for element in root.iter("b")
        if (identity := element.get("id"))
    }
    nodes = {
        identity: element
        for element in root.iter("n")
        if (identity := element.get("id"))
    }
    result = {}
    automatic = {}
    native_orders = {}
    for key, native_id in source["bonds"].items():
        a, b = (int(part) for part in key.split(":"))
        bond = bonds[native_id]
        result[a, b] = resolved_native_bond_metrics(bond, parents, nodes)
        direction = (a, b) if source["atoms"][str(a)] == bond.get("B") else (b, a)
        if (order := bond.get("Order")) and order in SPECIAL_BOND_STYLES:
            native_orders[direction] = order
        # Only the unchanged automatic family follows neighboring atoms.
        if (
            bond.get("Order") in {"2", "1.5"}
            and bond.get("Display", "Solid") in {"Solid", "Dash"}
            and bond.get("DoublePosition") not in {"Left", "Right", "Center"}
        ):
            automatic[direction] = (
                "dotted_double"
                if bond.get("Display") == "Dash" or bond.get("Order") == "1.5"
                else "double"
            )
    # A new bond inherits from its containing fragment, or the page for a
    # new component. A working drawing keeps its own unrelated components.
    defaults: dict[int | None, dict[str, float]] = {}
    cache = {}

    def inherited(parent):
        if parent not in cache:
            probe = ET.Element("b")
            parents[probe] = parent
            cache[parent] = canvas_bond_metrics(
                resolve_bond_dimensions(probe, parents), 0
            )
        return cache[parent]

    if root.get("ChemvasClipboard") != "yes":
        defaults[None] = inherited(root.find("page"))
    for atom_id, native in source["atoms"].items():
        defaults[int(atom_id)] = inherited(parents[nodes[native]])
    return result, defaults, automatic, native_orders


@contextmanager
def native_bond_style(context, bond_id):
    graphics = context.state.bond_graphics_state
    if not graphics.native_metrics and not graphics.native_defaults:
        yield
        return
    bond = context.model.bond_for_id(bond_id)
    if bond is None:
        yield
        return
    a, b = context.model.atoms[bond.a], context.model.atoms[bond.b]
    with bond_paint_style(
        context,
        bond.a,
        bond.b,
        bond.order,
        bond.style,
        math.hypot(b.x - a.x, b.y - a.y),
    ):
        yield


@contextmanager
def bond_paint_style(context, a_id, b_id, order, style, length):
    """Resolve native metrics at the current length for a preview or committed bond."""
    graphics = context.state.bond_graphics_state
    if not graphics.native_metrics and not graphics.native_defaults:
        yield
        return
    metrics = graphics.metrics_for(
        a_id if a_id is not None else -1,
        b_id if b_id is not None else -2,
        context.state.graph_state.atom_neighbors,
    )
    previous = context.renderer.style
    if metrics:
        metrics = metrics.copy()
        # Percentage spacing follows a live endpoint drag as well as a reload.
        if (percent := metrics.pop("spacing_percent", None)) is not None:
            metrics["bond_spacing_px"] = percent * length / 100
        # Only the double-line painter expands the base spacing. Triple
        # bonds (including projected 2.5) already use the finished gap.
        if order != 3 and style != "double_either":
            metrics["bond_spacing_px"] /= CANVAS_DOUBLE_SPACING_FACTOR
        scale = context.renderer.metric_scale()
        context.renderer.style = replace(
            previous, **{key: value / scale for key, value in metrics.items()}
        )
    previous_style = graphics.painting_style
    graphics.painting_style = (a_id, b_id, style)
    try:
        yield
    finally:
        graphics.painting_style = previous_style
        context.renderer.style = previous


def native_caption_layouts(state: dict) -> dict[int, tuple[float, float, str, float]]:
    source = state.get("cdxml_source")
    if source is None:
        return {}
    root = parse_native_xml(source["xml"])
    nodes = {e.get("id"): e for e in root.iter("t")}
    originals = dict(
        zip(source["baseline_items"]["notes"], source["baseline"]["notes"], strict=True)
    )
    layouts = {}
    for index, native_id in enumerate(source["items"]["notes"]):
        node = nodes.get(native_id)
        original = originals.get(native_id)
        if node is None or not node.get("p") or original is None:
            continue
        px, py = (float(v) for v in node.get("p", "").split())
        layouts[index] = (
            px - source["offset"][0] - original["x"],
            py - source["offset"][1] - original["y"],
            node.get("Justification", root.get("CaptionJustification", "Left")),
            float(node.get("RotationAngle", "0")) / 65536,
        )
    return layouts


def place_native_caption(
    item, placement: tuple[float, float, str, float] | None
) -> None:
    if placement is None:
        return
    set_derived_layout = getattr(item, "set_derived_layout", None)
    if set_derived_layout is not None:
        # Editable captions re-anchor whenever their text or format changes;
        # the installer applies the placement once immediately.
        set_derived_layout(lambda note: _place_caption(note, placement))
    else:
        _place_caption(item, placement)
    # Captions are annotations above the retained graphic projections.
    item.setZValue(2)


def _place_caption(item, placement: tuple[float, float, str, float]) -> None:
    px, py, alignment, rotation = placement
    scale = _caption_font_scale(item)
    item.setTextWidth(-1)
    item.setTextWidth(item.document().idealWidth())
    item.boundingRect()  # Materialize QTextLayout before reading its baseline.
    layout = item.document().begin().layout()
    line = layout.lineAt(0)
    anchor = line.naturalTextRect().left()
    if alignment == "Center":
        anchor += line.naturalTextWidth() / 2
    elif alignment == "Right":
        anchor += line.naturalTextWidth()
    item.setTransform(
        QTransform()
        .translate(px, py)
        .rotate(rotation)
        .scale(scale, scale)
        .translate(
            -layout.position().x() - anchor,
            -layout.position().y() - line.y() - line.ascent(),
        )
    )


def _caption_font_scale(item) -> float:
    """Shape native point fonts at 100x precision without changing their sizes.

    Qt rounds the font engine's pixel size even for fractional point fonts.
    A 7200-DPI layout device and a 1/100 scene transform retain hundredths of
    a CDXML point, including mixed runs. Old snapshots containing pixel fonts
    retain their existing layout and saved HTML.
    """
    document = item.document()
    if not hasattr(item, "_native_caption_device"):
        pixel_fonts = any(
            f.toCharFormat().font().pixelSize() > 0 for f in document.allFormats()
        )
        item._native_caption_device = None
        if not pixel_fonts:
            device = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
            device.setDotsPerMeterX(round(7200 / 0.0254))
            device.setDotsPerMeterY(round(7200 / 0.0254))
            item._native_caption_device = device
            document.documentLayout().setPaintDevice(device)
    if item._native_caption_device is None:
        # A clipboard wrapper supplies source defaults. Qt can retain both its
        # point size and a run's overriding pixel size, paint with pixels, then
        # serialize only points. Remove that shadowed property before publishing
        # legacy pixel HTML so materializing the record keeps the painted size.
        changes = []
        block = document.begin()
        while block.isValid():
            fragments = block.begin()
            while not fragments.atEnd():
                fragment = fragments.fragment()
                fmt = fragment.charFormat()
                if fmt.font().pixelSize() > 0 and fmt.hasProperty(
                    QTextFormat.Property.FontPointSize
                ):
                    fmt.clearProperty(QTextFormat.Property.FontPointSize)
                    changes.append((fragment.position(), fragment.length(), fmt))
                fragments += 1
            block = block.next()
        if changes:
            with QSignalBlocker(document):
                cursor = QTextCursor(document)
                cursor.joinPreviousEditBlock()
                for start, length, fmt in changes:
                    cursor.setPosition(start)
                    cursor.setPosition(start + length, QTextCursor.MoveMode.KeepAnchor)
                    cursor.setCharFormat(fmt)
                cursor.endEditBlock()
        return 1.0

    # Pasted HTML can introduce pixel fonts. In this native point document a
    # requested 12px run means 12 scene points, not 12/100 of a point. Join the
    # conversion to the text edit so one Undo still undoes the whole paste.
    changes = []
    largest_size = document.defaultFont().pointSizeF()
    block = document.begin()
    while block.isValid():
        fragments = block.begin()
        while not fragments.atEnd():
            fragment = fragments.fragment()
            font = fragment.charFormat().font()
            pixels = font.pixelSize()
            largest_size = max(largest_size, pixels, font.pointSizeF())
            if pixels > 0:
                changes.append((fragment.position(), fragment.length(), pixels))
            fragments += 1
        block = block.next()
    if changes:
        with QSignalBlocker(document):
            cursor = QTextCursor(document)
            cursor.joinPreviousEditBlock()
            for start, length, pixels in changes:
                cursor.setPosition(start)
                cursor.setPosition(start + length, QTextCursor.MoveMode.KeepAnchor)
                fmt = QTextCharFormat()
                fmt.setFontPointSize(float(pixels))
                cursor.mergeCharFormat(fmt)
            cursor.endEditBlock()
    # Large native captions are supported up to 1000pt. Keep the shaping
    # engine below its glyph-size limit while retaining tenth-point precision.
    resolution = 10 if largest_size > 300 else 100
    dpi = 72 * resolution
    if item._native_caption_device.logicalDpiY() != dpi:
        device = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
        device.setDotsPerMeterX(round(dpi / 0.0254))
        device.setDotsPerMeterY(round(dpi / 0.0254))
        item._native_caption_device = device
        document.documentLayout().setPaintDevice(device)
    return 1 / resolution


def apply_native_presentation(context: SceneRenderContext, item) -> None:
    """Give an annotation projection its retained CDXML presentation.

    Document load and history re-creation both call this once the item
    carries its final record ID. The native styles and caption placements are
    keyed by that ID, so a projection materialized under a temporary ID was
    drawn without them.
    """
    record_id = item.data(3)
    state = context.state
    if record_id in state.native_arrow_styles:
        context.arrows.render_record(item, context.arrows.record(item))
    placement = state.native_caption_placements.get(record_id)
    if placement is None and record_id in state.note_state.records:
        placement = state.note_state.records[record_id].native_caption
    if placement is not None:
        place_native_caption(item, placement)
    elif hasattr(item, "set_derived_layout"):
        # A projection without a retained caption anchor keeps Qt's layout.
        item.set_derived_layout(None)
