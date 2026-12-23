"""Validate an explicit reaction route without inferring layout from positions."""

import json
import re
from pathlib import Path

from scheme_guard import _as_point, _is_finite
from scheme_rows import _bounds, _components, _fields, _ids, _unique_object

_LIMIT = 128
_UNSUPPORTED = (
    "marks",
    "ts_brackets",
    "brackets",
    "shapes",
    "orbitals",
    "calculation_plan",
    "perspective",
)


def _index(value, size):
    if type(value) is not int or not 0 <= value < size:
        raise ValueError(f"Expected integer index in [0, {size})")
    return value


def _check_blocks(blocks, state, components):
    if not isinstance(components, list) or len(components) != len(blocks):
        raise ValueError("Expected one component per block")
    parts = _components(state, components)
    cells = set()
    for block in blocks:
        _fields(block, {"atoms", "column", "row"})
        ids = _ids(block["atoms"])
        if ids not in parts:
            raise ValueError("Expected one unused complete component per block")
        parts.remove(ids)
        _bounds(state["model"]["atoms"], block)
        column = _index(block["column"], len(blocks))
        row = _index(block["row"], _LIMIT + 1)
        if (column, row) in cells:
            raise ValueError("Repeated grid cell")
        cells.add((column, row))
    columns = {column for column, _ in cells}
    if columns != set(range(len(columns))):
        raise ValueError("Columns must be consecutive from zero")


def _check_arrow(arrow, delta):
    if (
        not isinstance(arrow, dict)
        or arrow.get("kind", "arrow") != "arrow"
        or arrow.get("double", False) is not False
        or arrow.get("control") is not None
    ):
        raise ValueError("Expected a single straight arrow")
    if arrow.get("labels"):
        raise ValueError("Place branch conditions as free notes")
    x, y = _as_point(arrow.get("start"), "arrow start")
    u, v = _as_point(arrow.get("end"), "arrow end")
    dx, dy = u - x, v - y
    if not (_is_finite(dx) and _is_finite(dy) and dx > 0):
        raise ValueError("Expected a finite rightward arrow")
    if (dy > 0) - (dy < 0) != (delta > 0) - (delta < 0):
        raise ValueError("Arrow direction disagrees with route rows")


def _check_edges(edges, blocks, arrows):
    if not isinstance(arrows, list) or len(arrows) != len(edges):
        raise ValueError("Expected one arrow per edge")
    used = set()
    connected = set()
    spans = set()
    for edge in edges:
        _fields(edge, {"arrow", "from", "to"})
        index = _index(edge["arrow"], len(arrows))
        if index in used:
            raise ValueError("Repeated arrow")
        used.add(index)
        a = _index(edge["from"], len(blocks))
        b = _index(edge["to"], len(blocks))
        connected.update((a, b))
        column = blocks[a]["column"]
        # Strictly advancing columns also rule out cycles.
        if blocks[b]["column"] != column + 1:
            raise ValueError("Edges must advance exactly one column")
        start, end = blocks[a]["row"], blocks[b]["row"]
        _check_arrow(arrows[index], end - start)
        if (column, start, end) in spans:
            raise ValueError("Repeated edge")
        # A strict order reversal crosses. Equal endpoints are forks or joins.
        for col, left, right in spans:
            if col == column and (left - start) * (right - end) < 0:
                raise ValueError("Crossing route edges")
        spans.add((column, start, end))
    if len(connected) != len(blocks):
        raise ValueError("Every block must participate in an edge")


def _check_notes(plan, saved):
    notes = plan["notes"]
    if (
        not isinstance(notes, list)
        or not isinstance(saved, list)
        or len(notes) != len(saved)
    ):
        raise ValueError("Expected one placement per free note")
    used = set()
    for entry in notes:
        index = _index(entry["note"], len(saved))
        if index in used:
            raise ValueError("Repeated note")
        used.add(index)
        note = saved[index]
        _as_point([note["x"], note["y"]], "saved note")
        if "x" in entry or "y" in entry:
            _fields(entry, {"note", "x", "y"})
            _as_point([entry["x"], entry["y"]], "note placement")
        else:
            target = "block" if "block" in entry else "arrow"
            _fields(entry, {"note", target, "side"})
            _index(entry[target], len(plan["blocks" if target == "block" else "edges"]))
            if entry["side"] not in ("above", "below"):
                raise ValueError("Expected note above or below its target")


def read_route(
    path: Path, digest: str, state: dict, components: list, has_snapshot: bool
) -> dict:
    """Return the entire validated plan in its original order."""
    try:
        plan = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object
        )
        _fields(
            plan, {"format", "version", "source_sha256", "blocks", "edges", "notes"}
        )
        if (
            plan["format"] != "chemvas-route-layout"
            or type(plan["version"]) is not int
            or plan["version"] != 1
            or not re.fullmatch("[0-9a-f]{64}", digest)
            or plan["source_sha256"] != digest
        ):
            raise ValueError("Invalid route format, version or source_sha256")
        if has_snapshot is not True or any(state.get(key) for key in _UNSUPPORTED):
            raise ValueError("Expected a supported Chemvas snapshot")
        for key in ("blocks", "edges"):
            if not isinstance(plan[key], list) or not 1 <= len(plan[key]) <= _LIMIT:
                raise ValueError(f"Expected 1 to {_LIMIT} route {key}")
        _check_blocks(plan["blocks"], state, components)
        _check_edges(plan["edges"], plan["blocks"], state["arrows"])
        _check_notes(plan, state.get("notes", []))
        return plan
    except (
        OSError,
        LookupError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise ValueError(f"Invalid route layout: {exc}") from exc
