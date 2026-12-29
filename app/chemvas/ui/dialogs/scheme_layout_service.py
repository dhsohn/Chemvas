from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtWidgets import QGraphicsRectItem

from chemvas.features.scheme_layout import (
    MAX_LAYOUT_ROWS,
    LayoutBlock,
    LayoutRequest,
    merged_layout_groups,
    wrap_layout_row,
)
from chemvas.ui.annotations.state import scene_item_state_for
from chemvas.ui.canvas.canvas_document_state import document_item_lists_for
from chemvas.ui.canvas.canvas_mark_registry import mark_registry_for
from chemvas.ui.canvas.graphics_items import note_paint_scene_path
from chemvas.ui.export.export_scope import content_bounds, export_item_closure

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QGraphicsItem, QGraphicsTextItem

    from chemvas.ui.canvas.canvas_view import CanvasView


@dataclass(frozen=True)
class _Caption:
    index: int
    item: QGraphicsTextItem
    bounds: QRectF
    baseline: float


@dataclass(frozen=True)
class _Block:
    request: LayoutBlock
    bounds: QRectF
    anchor_y: float
    captions: tuple[_Caption, ...]

    @property
    def width(self) -> float:
        return max(self.bounds.width(), *(c.bounds.width() for c in self.captions), 0.0)


@dataclass(frozen=True)
class _Line:
    source_row: int
    source_start: int
    blocks: tuple[_Block, ...]
    connectors: tuple[tuple[str, int], ...]
    leading_connector: tuple[str, int] | None = None


@dataclass(frozen=True)
class CanvasLayoutPlan:
    """Measured moves and requested colors; planning never changes the canvas."""

    atom_moves: tuple[tuple[LayoutBlock, float, float], ...]
    item_moves: dict[tuple[str, int], tuple[float, float]]
    report: dict[str, object]
    arrow_colors: dict[int, str] = field(default_factory=dict)


def _caption(index: int, item: QGraphicsTextItem) -> _Caption:
    document = item.document()
    assert document is not None
    block = document.begin()
    while block.isValid():
        if block.textList() is not None:
            raise ValueError(
                f"note {index} uses an automatic list and cannot be a caption level; "
                "keep it as a group item by omitting its caption number"
            )
        block = block.next()
    bounds = note_paint_scene_path(item).boundingRect()
    if bounds.isEmpty():
        raise ValueError(f"caption note {index} has no visible text")
    for child in export_item_closure([item]):
        if (
            not isinstance(child, QGraphicsRectItem)
            or child.data(0) != "note_box"
            or not child.isVisible()
            or child.effectiveOpacity() == 0
        ):
            continue
        pen, brush = child.pen(), child.brush()
        has_stroke = pen.style() != Qt.PenStyle.NoPen and pen.color().alpha() > 0
        has_fill = brush.style() != Qt.BrushStyle.NoBrush and brush.color().alpha() > 0
        if has_stroke:
            bounds = bounds.united(child.sceneBoundingRect())
        elif has_fill:
            bounds = bounds.united(child.mapRectToScene(child.rect()))
    layout = document.firstBlock().layout()
    if layout is None or layout.lineCount() == 0:
        raise ValueError(f"caption note {index} has no text baseline")
    line = layout.lineAt(0)
    baseline = item.mapToScene(
        QPointF(0.0, layout.position().y() + line.y() + line.ascent())
    ).y()
    return _Caption(index, item, bounds, baseline)


class _LayoutGeometry:
    """Index ring membership for one read-only measurement pass."""

    def __init__(self, canvas: CanvasView) -> None:
        self.canvas = canvas
        self.rings = canvas.runtime_state.ring_items()
        self.by_atom: dict[int, list[tuple[int, set[int]]]] = {}
        self.empty: list[int] = []
        for index, ring in enumerate(self.rings):
            members = set(ring.data(2) or [])
            if members:
                # A complete match must contain any one representative atom.
                self.by_atom.setdefault(min(members), []).append((index, members))
            else:
                self.empty.append(index)

    def rings_for(self, atom_ids: set[int]) -> list[QGraphicsItem]:
        if not self.rings:
            return []
        indices = self.empty.copy()
        for atom in atom_ids:
            for index, members in self.by_atom.get(atom, ()):
                if members <= atom_ids:
                    indices.append(index)
        return [self.rings[i] for i in sorted(indices)]


def _block(
    geometry: _LayoutGeometry, request: LayoutBlock, items: dict[str, list[Any]]
) -> _Block:
    bounds = _molecular_bounds(
        geometry,
        set(request.atoms),
        [items[kind][index] for kind, index in request.items],
    )
    model = geometry.canvas.model
    anchor_y = (
        model.atoms[request.anchor_atom].y
        if request.anchor_atom is not None
        else bounds.center().y()
    )
    return _Block(
        request,
        bounds,
        anchor_y,
        tuple(_caption(index, items["notes"][index]) for index in request.captions),
    )


def _molecular_bounds(
    geometry: _LayoutGeometry,
    atom_ids: set[int],
    extra: list[QGraphicsItem] | None = None,
) -> QRectF:
    canvas = geometry.canvas
    labels = canvas.runtime_state.atom_graphics_state.atom_items
    graphics: list[QGraphicsItem] = [labels[a] for a in atom_ids if a in labels]
    model = canvas.model
    bond_items = canvas.runtime_state.bond_graphics_state.bond_items
    # The disposable layout canvas draws bonds in model order.
    incident = canvas.services.move_controller.bond_ids_for_atom_ids(atom_ids)
    for bond_id in sorted(incident):
        bond = model.bonds[bond_id]
        if bond is not None and bond.a in atom_ids:
            graphics.extend(bond_items.get(bond_id, ()))
    registry = mark_registry_for(canvas)
    for atom_id in atom_ids:
        graphics.extend(registry.get_for_atom(atom_id) or [])
    graphics.extend(geometry.rings_for(atom_ids))
    graphics.extend(extra or [])
    bounds = content_bounds(export_item_closure(graphics))
    if bounds is None:
        raise ValueError("each layout block must contain visible structure geometry")
    return bounds


def _rect_values(bounds: QRectF) -> list[float]:
    return [bounds.left(), bounds.top(), bounds.right(), bounds.bottom()]


def _plan_align_y(
    geometry: _LayoutGeometry, request: LayoutRequest
) -> CanvasLayoutPlan:
    atom_moves: list[tuple[LayoutBlock, float, float]] = []
    item_moves: dict[tuple[str, int], tuple[float, float]] = {}
    placements: list[dict[str, object]] = []
    rows: list[dict[str, object]] = []
    extent = QRectF()
    for row_index, row in enumerate(request.rows):
        bounds = [_molecular_bounds(geometry, set(block.atoms)) for block in row.blocks]
        references = row.reference_blocks or tuple(range(len(row.blocks)))
        target = (
            min(bounds[i].top() for i in references)
            + max(bounds[i].bottom() for i in references)
        ) / 2
        rows.append(
            {"row": row_index, "reference_blocks": list(references), "target_y": target}
        )
        for column, block in enumerate(row.blocks):
            for part_index, part in enumerate(block.parts or (block.atoms,)):
                before = (
                    _molecular_bounds(geometry, set(part))
                    if block.parts
                    else bounds[column]
                )
                dy = target - before.center().y()
                after = before.translated(0, dy)
                extent = extent.united(after)
                atom_moves.append((LayoutBlock(part), 0.0, dy))
                placements.append(
                    {
                        "row": row_index,
                        "column": column,
                        "part": part_index,
                        "atoms": list(part),
                        "center_x": before.center().x(),
                        "anchor_y": target,
                        "dx": 0.0,
                        "dy": dy,
                        "bounds_before": _rect_values(before),
                        "bounds_after": _rect_values(after),
                    }
                )
            for kind, index in block.items:
                if kind != "notes":
                    item_moves[(kind, index)] = (0.0, dy)
    return CanvasLayoutPlan(
        tuple(atom_moves),
        item_moves,
        {
            "mode": "align-y",
            "row_count": len(rows),
            "block_count": sum(len(row.blocks) for row in request.rows),
            "part_count": len(atom_moves),
            "rows": rows,
            "placements": placements,
            "layout_width": extent.width(),
            "layout_height": extent.height(),
            "bounds_scope": "aligned molecular paint only; fixed notes and decorations excluded",
        },
    )


def _line_geometry(
    request: LayoutRequest,
    rows: list[tuple[_Block, ...]],
    connector_bounds: dict[tuple[str, int], QRectF],
) -> tuple[
    list[_Line],
    dict[int | str, list[float]],
    dict[int | str, list[float]],
    dict[int | str, float],
]:
    """Resolve line breaks and widths before any scene mutation."""
    wrapped = request.max_row_width is not None
    lines: list[_Line] = []
    for source_row, (row_request, blocks) in enumerate(
        zip(request.rows, rows, strict=True)
    ):
        slices: tuple[tuple[int, int], ...]
        if request.max_row_width is None:
            slices = ((0, len(blocks)),)
        else:
            try:
                slices = wrap_layout_row(
                    [block.width for block in blocks],
                    [
                        connector_bounds[index].width()
                        for index in row_request.connectors
                    ],
                    gap=request.gap,
                    max_row_width=request.max_row_width,
                    keep_with_next=[
                        kind == "notes" for kind, _ in row_request.connectors
                    ]
                    if any(kind == "notes" for kind, _ in row_request.connectors)
                    else (),
                )
            except ValueError as exc:
                raise ValueError(f"source row {source_row}: {exc}") from exc
        for start, stop in slices:
            lines.append(
                _Line(
                    source_row,
                    start,
                    blocks[start:stop],
                    row_request.connectors[start : stop - 1],
                    row_request.connectors[start - 1]
                    if start and row_request.connectors
                    else None,
                )
            )
    if len(lines) > MAX_LAYOUT_ROWS:
        raise ValueError(f"wrapped layout exceeds the {MAX_LAYOUT_ROWS}-row limit")

    # Explicit comparison groups share columns only with their own rows;
    # ungrouped rows retain block-count sharing. Captions count toward cell
    # widths. Width-limited lines keep independent widths to respect the budget.
    columns: dict[int | str, list[float]] = {}
    slots: dict[int | str, list[float]] = {}
    for line_index, line in enumerate(lines):
        count = len(line.blocks)
        key = _column_key(request, line, line_index)
        widths = columns.setdefault(key, [0.0] * count)
        gaps = slots.setdefault(key, [request.gap] * (count - 1))
        for index, block in enumerate(line.blocks):
            widths[index] = max(widths[index], block.width)
        for index, arrow_index in enumerate(line.connectors):
            gaps[index] = max(
                gaps[index], connector_bounds[arrow_index].width() + 2 * request.gap
            )
    row_widths = {
        count: sum(widths) + sum(slots[count]) for count, widths in columns.items()
    }
    if wrapped:
        for line_index, line in enumerate(lines):
            if line.leading_connector is not None:
                row_widths[line_index] += (
                    connector_bounds[line.leading_connector].width() + request.gap
                )
            assert request.max_row_width is not None
            if row_widths[line_index] > request.max_row_width + 1e-6:
                raise ValueError(
                    f"display row {line_index} exceeds max_row_width after measuring "
                    "all native structure, caption and arrow bounds"
                )
    return lines, columns, slots, row_widths


def _column_key(request: LayoutRequest, line: _Line, index: int) -> int | str:
    if request.max_row_width is not None:
        return index
    return request.rows[line.source_row].column_group or len(line.blocks)


def _place_row_captions(
    blocks: tuple[_Block, ...],
    centers: list[float],
    caption_top: float,
    request: LayoutRequest,
    item_moves: dict[tuple[str, int], tuple[float, float]],
) -> float:
    # Group by baseline in block order, visiting only occupied caption slots.
    levels: list[list[tuple[float, _Caption]]] = []
    for center, block in zip(centers, blocks, strict=True):
        for level, caption in enumerate(block.captions):
            if level == len(levels):
                levels.append([])
            levels[level].append((center, caption))

    for entries in levels:
        ascent = max(c.baseline - c.bounds.top() for _, c in entries)
        descent = max(c.bounds.bottom() - c.baseline for _, c in entries)
        baseline = caption_top + ascent
        for center, caption in entries:
            item_moves[("notes", caption.index)] = (
                center - caption.bounds.center().x(),
                baseline - caption.baseline,
            )
        caption_top = baseline + descent + request.line_gap
    return caption_top - request.line_gap


def _place_structure_captions(
    blocks: tuple[_Block, ...],
    centers: list[float],
    axis: float,
    request: LayoutRequest,
    item_moves: dict[tuple[str, int], tuple[float, float]],
) -> tuple[float, list[dict[str, object]]]:
    bottom = axis
    placements: list[dict[str, object]] = []
    for column, (center, block) in enumerate(zip(centers, blocks, strict=True)):
        caption_top = (
            axis + block.bounds.bottom() - block.anchor_y + request.caption_gap
        )
        for caption in block.captions:
            item_moves[("notes", caption.index)] = (
                center - caption.bounds.center().x(),
                caption_top - caption.bounds.top(),
            )
            caption_bottom = caption_top + caption.bounds.height()
            placements.append(
                {
                    "column": column,
                    "note": caption.index,
                    "center_x": center,
                    "top": caption_top,
                    "bottom": caption_bottom,
                }
            )
            bottom = max(bottom, caption_bottom)
            caption_top = caption_bottom + request.line_gap
    return bottom, placements


def plan_canvas_layout(
    canvas: CanvasView,
    source: dict[str, Any],
    request: LayoutRequest,
    *,
    items: dict[str, list[Any]] | None = None,
) -> CanvasLayoutPlan:
    """Measure native paint and validate all line budgets before any mutation."""
    geometry = _LayoutGeometry(canvas)
    if request.mode == "align-y":
        return _plan_align_y(geometry, request)
    if items is None:
        items = document_item_lists_for(canvas)
    rows = [
        tuple(_block(geometry, block, items) for block in row.blocks)
        for row in request.rows
    ]
    connector_bounds: dict[tuple[str, int], QRectF] = {}
    connector_axes: dict[tuple[str, int], float] = {}
    for row in request.rows:
        for reference in row.connectors:
            kind, index = reference
            item = items[kind][index]
            bounds = (
                note_paint_scene_path(item).boundingRect()
                if kind == "notes"
                else content_bounds(export_item_closure([item]))
            )
            if bounds is None or bounds.isEmpty():
                raise ValueError(
                    f"row connector {kind} {index} has no visible geometry"
                )
            connector_bounds[reference] = bounds
            connector_axes[reference] = (
                bounds.center().y()
                if kind == "notes"
                else float(source["arrows"][index]["start"][1])
            )

    wrapped = request.max_row_width is not None
    lines, columns, slots, row_widths = _line_geometry(request, rows, connector_bounds)
    total_width = max(row_widths.values())
    # Keep the requested content in its source region, not at the sheet centre.
    # Unassigned annotations do not participate in this anchor and stay put.
    source_bounds = QRectF(rows[0][0].bounds)
    for measured_row in rows:
        for block in measured_row:
            source_bounds = source_bounds.united(block.bounds)
            for caption in block.captions:
                source_bounds = source_bounds.united(caption.bounds)
    for bounds in connector_bounds.values():
        source_bounds = source_bounds.united(bounds)
    origin_x, origin_y = source_bounds.left(), source_bounds.top()
    top = origin_y
    atom_moves: list[tuple[LayoutBlock, float, float]] = []
    item_moves: dict[tuple[str, int], tuple[float, float]] = {}
    placements: list[dict[str, object]] = []
    line_provenance: list[dict[str, object]] = []
    caption_placements: list[dict[str, object]] = []

    for row_number, line in enumerate(lines):
        blocks = line.blocks
        count = len(blocks)
        key = _column_key(request, line, row_number)
        above = max(block.anchor_y - block.bounds.top() for block in blocks)
        below = max(block.bounds.bottom() - block.anchor_y for block in blocks)
        line_arrows = line.connectors + (
            (line.leading_connector,) if line.leading_connector is not None else ()
        )
        for connector_reference in line_arrows:
            above = max(
                above,
                connector_axes[connector_reference]
                - connector_bounds[connector_reference].top(),
            )
            below = max(
                below,
                connector_bounds[connector_reference].bottom()
                - connector_axes[connector_reference],
            )
        axis = top + above
        cursor = origin_x + (0.0 if wrapped else (total_width - row_widths[key]) / 2)
        if line.leading_connector is not None:
            connector_reference = line.leading_connector
            bounds = connector_bounds[connector_reference]
            item_moves[connector_reference] = (
                origin_x - bounds.left(),
                axis - connector_axes[connector_reference],
            )
            cursor = origin_x + bounds.width() + request.gap
        if wrapped:
            line_provenance.append(
                {
                    "display_row": row_number,
                    "source_row": line.source_row,
                    "source_columns": list(
                        range(line.source_start, line.source_start + count)
                    ),
                    "leading_arrow": line.leading_connector[1]
                    if line.leading_connector is not None
                    else None,
                    "arrows": [
                        connector_reference
                        for kind, connector_reference in line.connectors
                        if kind == "arrows"
                    ],
                    "connectors": [list(reference) for reference in line.connectors],
                    "width": row_widths[key],
                }
            )
        centers = []
        for column, block in enumerate(blocks):
            center = cursor + columns[key][column] / 2
            centers.append(center)
            dx, dy = center - block.bounds.center().x(), axis - block.anchor_y
            atom_moves.append((block.request, dx, dy))
            for reference in block.request.items:
                item_moves[reference] = (dx, dy)
            placements.append(
                {
                    "row": row_number,
                    "column": column,
                    "atoms": list(block.request.atoms),
                    "center_x": center,
                    "anchor_y": axis,
                    "dx": dx,
                    "dy": dy,
                }
            )
            if wrapped:
                placements[-1].update(
                    source_row=line.source_row,
                    source_column=line.source_start + column,
                )
            cursor += columns[key][column]
            if column < count - 1:
                if line.connectors:
                    connector_reference = line.connectors[column]
                    bounds = connector_bounds[connector_reference]
                    item_moves[connector_reference] = (
                        cursor + slots[key][column] / 2 - bounds.center().x(),
                        axis - connector_axes[connector_reference],
                    )
                cursor += slots[key][column]

        row_bottom = axis + below
        if request.caption_alignment == "structure":
            caption_bottom, records = _place_structure_captions(
                blocks, centers, axis, request, item_moves
            )
            row_bottom = max(row_bottom, caption_bottom)
            caption_placements.extend(
                {"row": row_number, **record} for record in records
            )
        elif any(block.captions for block in blocks):
            row_bottom = _place_row_captions(
                blocks, centers, row_bottom + request.caption_gap, request, item_moves
            )
        top = row_bottom + request.row_gap

    report: dict[str, object] = {
        "row_count": len(lines),
        "block_count": len(atom_moves),
        "layout_width": total_width,
        "layout_height": top - request.row_gap - origin_y,
        "placements": placements,
    }
    if wrapped:
        report.update(
            max_row_width=request.max_row_width,
            logical_row_count=len(rows),
            lines=line_provenance,
        )
    if any(row.column_group is not None for row in request.rows):
        report["column_groups"] = [row.column_group for row in request.rows]
    if request.caption_alignment != "row":
        report.update(
            caption_alignment=request.caption_alignment,
            caption_placements=caption_placements,
        )
    arrow_colors = {
        index: request.arrow_color
        for row in request.rows
        for index in row.arrows
        if request.arrow_color is not None
    }
    if arrow_colors:
        report["arrow_color_changes"] = [
            {
                "arrow": index,
                "before": source["arrows"][index].get("color"),
                "after": color,
            }
            for index, color in arrow_colors.items()
        ]
    return CanvasLayoutPlan(tuple(atom_moves), item_moves, report, arrow_colors)


def arrange_canvas(
    canvas: CanvasView, source: dict[str, Any], request: LayoutRequest
) -> tuple[dict[str, Any], dict[str, object]]:
    """Arrange a disposable canvas without rewriting text or molecular properties.

    Text HTML and unselected records retain their exact source values. Only
    explicitly requested row-arrow colors change outside geometry and groups.
    """
    items = document_item_lists_for(canvas)
    plan = plan_canvas_layout(canvas, source, request, items=items)
    move_controller = canvas.services.move_controller
    for index, color in plan.arrow_colors.items():
        arrow = items["arrows"][index]
        state = scene_item_state_for(canvas, arrow)
        canvas.services.scene_item_controller.apply_scene_item_state(
            arrow, {**state, "color": color}
        )
    for block_request, dx, dy in plan.atom_moves:
        move_controller.move_atoms(
            set(block_request.atoms), dx, dy, update_selection=False
        )
    for (kind, index), (dx, dy) in plan.item_moves.items():
        move_controller.move_item(items[kind][index], dx, dy, update_selection=False)

    candidate = deepcopy(source)
    for index, color in plan.arrow_colors.items():
        candidate["arrows"][index]["color"] = color
    selected_atoms = {atom for block, _, _ in plan.atom_moves for atom in block.atoms}
    model = canvas.model
    for atom_id, atom in candidate["model"]["atoms"].items():
        if int(atom_id) in selected_atoms:
            live = model.atoms[int(atom_id)]
            if request.mode == "align-y":
                atom["y"] = live.y
            else:
                atom.update(x=live.x, y=live.y)
    for ring in candidate.get("ring_fills", []):
        if set(ring["atom_ids"]).issubset(selected_atoms):
            if request.mode == "align-y":
                atom = ring["atom_ids"][0]
                original = source["model"]["atoms"].get(
                    atom, source["model"]["atoms"].get(str(atom))
                )
                dy = model.atoms[atom].y - original["y"]
                ring["points"] = [[x, y + dy] for x, y in ring["points"]]
            else:
                ring["points"] = [
                    [model.atoms[a].x, model.atoms[a].y] for a in ring["atom_ids"]
                ]
    for index, mark in enumerate(candidate.get("marks", [])):
        if mark.get("atom_id") in selected_atoms:
            current = scene_item_state_for(canvas, items["marks"][index])
            if request.mode == "align-y":
                mark["y"] = current["y"]
            else:
                mark.update(x=current["x"], y=current["y"])
    coordinate_keys = {
        "notes": ("x", "y"),
        "ts_brackets": ("left", "top", "right", "bottom"),
        "shapes": ("left", "top", "right", "bottom"),
        "arrows": ("start", "end", "control"),
    }
    for kind, index in plan.item_moves:
        current = scene_item_state_for(canvas, items[kind][index])
        for coordinate_key in coordinate_keys[kind]:
            if coordinate_key in candidate[kind][index]:
                if request.mode == "align-y" and coordinate_key in {
                    "x",
                    "left",
                    "right",
                    "control",
                }:
                    continue
                if request.mode == "align-y" and coordinate_key in {"start", "end"}:
                    old = candidate[kind][index][coordinate_key]
                    candidate[kind][index][coordinate_key] = [
                        old[0],
                        current[coordinate_key][1],
                    ]
                else:
                    candidate[kind][index][coordinate_key] = current[coordinate_key]
    if request.mode != "align-y":
        candidate["groups"] = merged_layout_groups(source, request)
    return candidate, plan.report


__all__ = ["CanvasLayoutPlan", "arrange_canvas", "plan_canvas_layout"]
