"""Lay out a validated route by translating saved document coordinates."""

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field

from PyQt6.QtCore import QRectF

from chemvas.bootstrap.document_cli_shared import offscreen_canvas
from chemvas.ui.canvas.canvas_document_state import document_item_lists_for
from chemvas.ui.canvas.graphics_items import note_paint_scene_path
from chemvas.ui.dialogs.scheme_layout_service import _LayoutGeometry, _molecular_bounds
from chemvas.ui.export.export_scope import content_bounds, export_item_closure


@dataclass
class _Slot:
    column: int
    row: float
    x: float
    y: float
    bounds: QRectF
    notes: list[tuple[int, float, float]] = field(default_factory=list)
    offset: float = 0.0

    @property
    def radius(self):
        return max(self.x - self.bounds.left(), self.bounds.right() - self.x)

    def stack(self, index, rect, side, gap):
        dx = self.x - rect.center().x()
        if side == "above":
            dy = self.bounds.top() - gap - rect.bottom()
        else:
            dy = self.bounds.bottom() + gap - rect.top()
        self.notes.append((index, dx, dy))
        self.bounds = self.bounds.united(rect.translated(dx, dy))


def _measure(state, plan, gap):
    # Even columns hold structures, odd columns hold the intervening arrows.
    slots = {}
    overall = QRectF()
    blocks = plan["blocks"]
    min_pitch = 0.0
    with offscreen_canvas(state, command="repair-route") as (canvas, _):
        geometry = _LayoutGeometry(canvas)
        items = document_item_lists_for(canvas)
        for i, block in enumerate(blocks):
            rect = _molecular_bounds(geometry, set(block["atoms"]))
            center = rect.center()
            slots["block", i] = _Slot(
                2 * block["column"], block["row"], center.x(), center.y(), rect
            )
            overall = overall.united(rect)
        for edge in plan["edges"]:
            i = edge["arrow"]
            left, right = blocks[edge["from"]], blocks[edge["to"]]
            rect = content_bounds(export_item_closure([items["arrows"][i]]))
            if rect is None or rect.isEmpty():
                raise ValueError(f"Arrow {i} has no visible geometry")
            arrow = state["arrows"][i]
            x, y = arrow["start"]
            end_x, end_y = arrow["end"]
            # Keep both endpoints inside the vertical span of their branch.
            span = abs(right["row"] - left["row"])
            if span:
                min_pitch = max(min_pitch, abs(end_y - y) / span)
            slots["arrow", i] = _Slot(
                2 * left["column"] + 1,
                (left["row"] + right["row"]) / 2,
                (x + end_x) / 2,
                (y + end_y) / 2,
                rect,
            )
            overall = overall.united(rect)
        for entry in plan["notes"]:
            i = entry["note"]
            rect = note_paint_scene_path(items["notes"][i]).boundingRect()
            if rect.isEmpty():
                raise ValueError(f"Note {i} has no visible text")
            overall = overall.united(rect)
            if "side" in entry:
                kind = "block" if "block" in entry else "arrow"
                slots[kind, entry[kind]].stack(i, rect, entry["side"], gap)
    return slots, overall.center(), min_pitch


def _grid(slots, center, gap, row_gap, min_pitch):
    columns = defaultdict(lambda: defaultdict(list))
    for slot in slots.values():
        columns[slot.column][slot.row].append(slot)

    pitch = max(row_gap, min_pitch)
    radii = {}
    for column, rows in columns.items():
        # Equal midpoints can occur on crossing edges. Give them separate
        # horizontal space without moving either shaft off its row midpoint.
        radius = 0.0
        previous = None
        for row, group in sorted(rows.items()):
            width = sum(2 * s.radius for s in group) + gap * (len(group) - 1)
            radius = max(radius, width / 2)
            cursor = -width / 2
            for slot in group:
                slot.offset = cursor + slot.radius
                cursor += 2 * slot.radius + gap
            above = max(s.y - s.bounds.top() for s in group)
            below = max(s.bounds.bottom() - s.y for s in group)
            if previous is not None:
                last_row, last_below = previous
                pitch = max(pitch, (last_below + row_gap + above) / (row - last_row))
            previous = row, below
        radii[column] = radius

    axes = {0: 0.0}
    for col in range(1, max(columns), 2):
        if col in radii:
            distance = max(radii[col - 1], radii[col + 1]) + gap + radii[col]
            axes[col] = axes[col - 1] + distance
            axes[col + 1] = axes[col] + distance
        else:
            axes[col + 1] = axes[col - 1] + radii[col - 1] + gap + radii[col + 1]
    origin = center.x() - axes[max(axes)] / 2
    rows = [s.row for s in slots.values()]
    middle = (min(rows) + max(rows)) / 2
    return {
        key: (
            origin + axes[s.column] + s.offset - s.x,
            center.y() + (s.row - middle) * pitch - s.y,
        )
        for key, s in slots.items()
    }


def arrange_route(
    state: dict, plan: dict, gap: float, row_gap: float
) -> tuple[dict, list[dict]]:
    """Return a translated state and one rigid displacement per route block."""
    slots, center, min_pitch = _measure(state, plan, gap)
    moves = _grid(slots, center, gap, row_gap, min_pitch)
    candidate = deepcopy(state)
    placements = []
    deltas = {}
    atoms = candidate["model"]["atoms"]
    for i, block in enumerate(plan["blocks"]):
        dx, dy = moves["block", i]
        placements.append({"atoms": list(block["atoms"]), "dx": dx, "dy": dy})
        for atom_id in block["atoms"]:
            atom = atoms[str(atom_id)]
            atom["x"] += dx
            atom["y"] += dy
            deltas[atom_id] = dx, dy
    for ring in candidate.get("ring_fills") or ():
        dx, dy = deltas[ring["atom_ids"][0]]
        ring["points"] = [[x + dx, y + dy] for x, y in ring["points"]]
    for i, arrow in enumerate(candidate.get("arrows") or ()):
        dx, dy = moves["arrow", i]
        for key in ("start", "end"):
            x, y = arrow[key]
            arrow[key] = [x + dx, y + dy]
    edges = {edge["arrow"]: edge for edge in plan["edges"]}
    for key, slot in slots.items():
        dx, dy = moves[key]
        for i, nx, ny in slot.notes:
            note = candidate["notes"][i]
            # Centre an outer condition over the horizontal arm and keep its
            # clearance independent of the original shaft's vertical extent.
            if key[0] == "arrow":
                edge = edges[key[1]]
                left = slots["block", edge["from"]]
                right = slots["block", edge["to"]]
                if left.row != right.row:
                    above = note["y"] + ny < slot.y
                    target = (left.row > right.row) == above
                    anchor = edge["to" if target else "from"]
                    axis = slots["block", anchor].y + moves["block", anchor][1]
                    arrow = candidate["arrows"][key[1]]
                    end = arrow["end" if target else "start"]
                    nx += (end[0] - slot.x - dx) / 2
                    ny += min(0, axis - end[1]) if above else max(0, axis - end[1])
            note["x"] += nx + dx
            note["y"] += ny + dy
    for entry in plan["notes"]:
        if "x" in entry:
            candidate["notes"][entry["note"]].update(x=entry["x"], y=entry["y"])
    return candidate, placements
