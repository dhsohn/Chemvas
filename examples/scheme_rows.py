"""Validate explicit reaction rows and their saved layout geometry."""

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from scheme_guard import (
    _as_point,
    _bonded_components,
    _is_finite,
    _load,
    _parse_atom_ids,
)

from chemvas.features.cdxml_document import embed_document

_TOL = 1e-4
_UNSUPPORTED = (
    "notes",
    "ts_brackets",
    "shapes",
    "orbitals",
    "calculation_plan",
    "perspective",
)


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate layout field")
    return obj


def _fields(obj, keys):
    if not isinstance(obj, dict) or obj.keys() != keys:
        raise ValueError(f"Expected exactly these fields: {sorted(keys)}")


def _ids(values):
    if (
        not isinstance(values, list)
        or not values
        or any(type(i) is not int or i < 0 for i in values)
    ):
        raise ValueError("Expected a nonempty list of nonnegative integer IDs")
    ids = frozenset(values)
    if len(ids) != len(values):
        raise ValueError("Duplicate ID")
    return ids


def _components(state, components):
    model = state["model"]
    atoms = _parse_atom_ids(model["atoms"])
    if not isinstance(components, list):
        raise ValueError("Expected inspected components")
    parts = set()
    seen = set()
    for component in components:
        part = _ids(component["atom_ids"])
        if seen & part:
            raise ValueError("Overlapping components")
        parts.add(part)
        seen.update(part)
    if seen != atoms:
        raise ValueError("Components must cover all saved atoms")
    bonded, _ = _bonded_components(atoms, model["bonds"])
    if parts != set(map(frozenset, bonded)):
        raise ValueError("Components disagree with saved bonds")

    groups = state.get("groups")
    if groups is not None and groups != []:
        if not isinstance(groups, list):
            raise ValueError("Expected a list of groups")
        remaining = parts.copy()
        for group in groups:
            _fields(group, {"atoms", "items"})
            ids = _ids(group["atoms"])
            if group["items"] != [] or ids not in remaining:
                raise ValueError("Unsupported group")
            remaining.remove(ids)
        if remaining:
            raise ValueError("Incomplete component groups")
    for ring in state.get("ring_fills") or ():
        ids = _ids(ring["atom_ids"])
        if not any(ids <= part for part in parts):
            raise ValueError("Ring fill spans components")
    for mark in state.get("marks") or ():
        if type(mark["atom_id"]) is not int or mark["atom_id"] not in atoms:
            raise ValueError("Unattached mark")
    return parts


def _arrow(arrow):
    if (
        not isinstance(arrow, dict)
        or arrow.get("kind", "arrow") != "arrow"
        or arrow.get("double")
        or arrow.get("control") is not None
    ):
        raise ValueError("Expected a single straight arrow")
    x, y = _as_point(arrow.get("start"), "arrow start")
    end, end_y = _as_point(arrow.get("end"), "arrow end")
    if x >= end or abs(y - end_y) > 1e-6:
        raise ValueError("Expected a horizontal rightward arrow")
    return x, end, y


def _bounds(atoms, block):
    points = [atoms[str(i)] for i in block["atoms"]]
    xs, ys = ([p[key] for p in points] for key in ("x", "y"))
    if not all(map(_is_finite, xs + ys)):
        raise ValueError("Invalid atom coordinates")
    return min(xs), max(xs), (min(ys) + max(ys)) / 2


def _check_rows(rows, state, parts):
    arrows = state["arrows"]
    if not isinstance(rows, list) or not rows or not isinstance(arrows, list):
        raise ValueError("Expected layout rows and document arrows")
    unused = set(range(len(arrows)))
    transitions = []
    for row in rows:
        _fields(row, {"blocks", "arrows"})
        blocks = row["blocks"]
        indices = _ids(row["arrows"])
        if not isinstance(blocks, list) or len(blocks) != len(indices) + 1:
            raise ValueError("Expected one arrow per transition")
        if not indices <= unused:
            raise ValueError("Unknown or repeated arrow")
        unused -= indices
        centers = []
        for block in blocks:
            _fields(block, {"atoms"})
            ids = _ids(block["atoms"])
            if ids not in parts:
                raise ValueError("Expected one unused complete component per block")
            parts.remove(ids)
            lo, hi, y = _bounds(state["model"]["atoms"], block)
            centers.append(((lo + hi) / 2, y))
        for col, index in enumerate(row["arrows"]):
            left, right = centers[col : col + 2]
            start, end, y = _arrow(arrows[index])
            mid = (start + end) / 2
            if not left[0] < mid < right[0]:
                raise ValueError("Source arrow must lie between adjacent centers")
            transitions.append((left, right, mid, y))
    if parts or unused:
        raise ValueError("Layout must use all components and arrows")

    # Only reject a vertical inversion where both arrows fit either span.
    # Overlapping source rows need no inferred axis or nearest-row assignment.
    for left, right, mid, y in transitions:
        for a, b, other_mid, other_y in transitions:
            if (
                left[0] < other_mid < right[0]
                and a[0] < mid < b[0]
                and max(left[1], right[1]) < min(a[1], b[1])
                and y > other_y
            ):
                raise ValueError("Source arrows are reversed across rows")


def read_rows(
    path: Path, digest: str, state: dict, components: list, has_snapshot: bool
) -> list[dict]:
    """Return the original rows, preserving every explicit atom and arrow order."""
    try:
        plan = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object
        )
        _fields(plan, {"format", "version", "source_sha256", "rows"})
        if (
            plan["format"] != "chemvas-scheme-layout"
            or type(plan["version"]) is not int
            or plan["version"] != 1
            or not re.fullmatch("[0-9a-f]{64}", digest)
            or plan["source_sha256"] != digest
        ):
            raise ValueError("Invalid layout format, version or source_sha256")
        if not has_snapshot or any(state.get(key) for key in _UNSUPPORTED):
            raise ValueError("Expected a supported Chemvas snapshot")
        _check_rows(plan["rows"], state, _components(state, components))
        return plan["rows"]
    except (
        OSError,
        LookupError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise ValueError(f"Invalid scheme layout: {exc}") from exc


def placement_axes(placements: list, rows: list) -> list[float]:
    """Check row-major placement order and shared columns for equal-length rows."""
    if not isinstance(placements, list) or len(placements) != sum(
        len(row["blocks"]) for row in rows
    ):
        raise ValueError("Incorrect placement count")
    axes, columns = [], {}
    entries = iter(placements)
    for r, row in enumerate(rows):
        blocks = row["blocks"]
        previous = None
        for c, block in enumerate(blocks):
            p = next(entries)
            if (
                not isinstance(p, dict)
                or type(p.get("row")) is not int
                or type(p.get("column")) is not int
                or (p["row"], p["column"]) != (r, c)
                or p.get("atoms") != block["atoms"]
                or any(type(i) is not int for i in p["atoms"])
                or not all(
                    _is_finite(p.get(k)) for k in ("dx", "dy", "center_x", "anchor_y")
                )
            ):
                raise ValueError("Invalid layout placement")
            x, y = p["center_x"], p["anchor_y"]
            if c == 0:
                if axes and y <= axes[-1]:
                    raise ValueError("Row axes must increase")
                axes.append(float(y))
            if abs(y - axes[-1]) > _TOL or (previous is not None and x <= previous):
                raise ValueError("Misaligned or reversed row")
            if abs(columns.setdefault((len(blocks), c), x) - x) > _TOL:
                raise ValueError("Misaligned columns")
            previous = x
    return axes


def retain_source_pngs(source: Path, candidate: Path) -> bytes | None:
    """Keep source rasters across translations, leaving geometry for verify_scheme."""
    _, original = _load(source)
    state, translated = _load(candidate)
    before = original.findall("./page/embeddedobject")
    after = translated.findall("./page/embeddedobject")
    changed = False
    for old, new in zip(before, after, strict=True):
        if not old.get("id") or old.get("id") != new.get("id"):
            raise ValueError("Embedded object ID changed")
        if "PNG" not in old.attrib or "PNG" not in new.attrib:
            raise ValueError("Missing embedded object PNG")
        if bytes.fromhex(old.attrib["PNG"]) != bytes.fromhex(new.attrib["PNG"]):
            new.set("PNG", old.attrib["PNG"])
            changed = True
    if not changed:
        return None
    native = ET.tostring(translated, encoding="utf-8", xml_declaration=True)
    return embed_document(native, state)


def verify_rows(after_state: dict, axes: list, rows: list) -> None:
    """Check saved geometry after verify_scheme has verified rigid translations."""
    try:
        atoms = after_state["model"]["atoms"]
        for row, axis in zip(rows, axes, strict=True):
            if not _is_finite(axis):
                raise ValueError("Invalid row axis")
            spans = [_bounds(atoms, block) for block in row["blocks"]]
            for col, index in enumerate(row["arrows"]):
                start, end, y = _arrow(after_state["arrows"][index])
                if (
                    abs(y - axis) > _TOL
                    or not spans[col][1] < start < end < spans[col + 1][0]
                ):
                    raise ValueError(f"Saved arrow {index} is misplaced")
    except (LookupError, TypeError, OverflowError) as exc:
        raise ValueError(f"Invalid saved geometry: {exc}") from exc
