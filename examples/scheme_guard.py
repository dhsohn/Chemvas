"""Verify rigid scheme layout changes across editable state and native CDXML."""

from __future__ import annotations

import hashlib
import json
import math
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, Any

from chemvas.features.cdxml_document import parse_cdxml_document

if TYPE_CHECKING:
    from collections.abc import Callable

_STATE_TOL = 1e-9
_XML_TOL = 2e-9
_CONTAIN_TOL = 1e-6
_SEG_TOL = 1e-9
_ARROW_3D_ATTRS = (
    "Head3D",
    "Tail3D",
    "Center3D",
    "MajorAxisEnd3D",
    "MinorAxisEnd3D",
)

Point = tuple[float, float]
Box = tuple[float, float, float, float]
Entity = tuple[list[Point], Point]


def _load(path: Path) -> tuple[dict[str, Any], ET.Element]:
    raw = Path(path).read_bytes()
    document = parse_cdxml_document(raw)
    if not document.has_snapshot:
        raise ValueError("Document must contain a valid Chemvas snapshot")
    root = ET.fromstring(raw.decode("utf-8-sig"))
    return deepcopy(document.state), root


def _is_finite(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _as_point(value: object, label: str) -> Point:
    if (
        not isinstance(value, list)
        or len(value) != 2
        or not _is_finite(value[0])
        or not _is_finite(value[1])
    ):
        raise ValueError(f"Expected finite 2D coordinates for {label}")
    return float(value[0]), float(value[1])


def _close_state(actual: float, expected: float, delta: float) -> bool:
    if not (math.isfinite(actual) and math.isfinite(expected)):
        return False
    return math.isclose(
        actual,
        expected,
        rel_tol=1e-12 if delta else 0.0,
        abs_tol=_STATE_TOL if delta else 0.0,
    )


def _check_state_point(before: Point, after: Point, delta: Point, label: str) -> None:
    for start, end, shift in zip(before, after, delta, strict=True):
        if not _close_state(end, start + shift, shift):
            raise ValueError(f"Unexpected saved coordinates for {label}")


def _check_native_shift(before: float, after: float, delta: float, label: str) -> None:
    if not math.isclose(
        after - before,
        delta,
        rel_tol=0.0,
        abs_tol=_XML_TOL if delta else 0.0,
    ):
        raise ValueError(f"Unexpected native coordinates for {label}")


def _check_native_point(before: Point, after: Point, delta: Point, label: str) -> None:
    _check_native_shift(before[0], after[0], delta[0], label)
    _check_native_shift(before[1], after[1], delta[1], label)


def _check_native_box(before: Box, after: Box, delta: Point, label: str) -> None:
    _check_native_shift(before[0], after[0], delta[0], label)
    _check_native_shift(before[1], after[1], delta[1], label)
    _check_native_shift(before[2], after[2], delta[0], label)
    _check_native_shift(before[3], after[3], delta[1], label)


def _json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, allow_nan=False).encode("utf-8")


def _parse_atom_ids(atoms: dict[str, Any]) -> set[int]:
    ids: set[int] = set()
    for key in atoms:
        if not isinstance(key, str):
            raise ValueError("Invalid atom key")
        atom_id = int(key)
        if str(atom_id) != key or atom_id < 0:
            raise ValueError(f"Invalid atom key {key!r}")
        ids.add(atom_id)
    return ids


def _bonded_components(
    atom_ids: set[int], bonds: list[Any]
) -> tuple[list[set[int]], dict[int, set[int]]]:
    if not isinstance(bonds, list):
        raise ValueError("Expected bonds list")
    adj: dict[int, set[int]] = {aid: set() for aid in atom_ids}
    for bond in bonds:
        if not isinstance(bond, dict):
            raise ValueError("Invalid bond entry")
        a, b = bond["a"], bond["b"]
        if type(a) is not int or type(b) is not int or a not in adj or b not in adj:
            raise ValueError("Invalid bond endpoints")
        adj[a].add(b)
        adj[b].add(a)

    components: list[set[int]] = []
    atom_to_comp: dict[int, set[int]] = {}
    seen: set[int] = set()
    for start in sorted(atom_ids):
        if start in seen:
            continue
        comp: set[int] = set()
        stack = [start]
        while stack:
            node = stack.pop()
            if node in comp:
                continue
            comp.add(node)
            stack.extend(adj[node] - comp)
        seen.update(comp)
        components.append(comp)
        for aid in comp:
            atom_to_comp[aid] = comp
    return components, atom_to_comp


def _parse_placements(
    placements: list[dict[str, Any]],
    atom_ids: set[int],
    bonds: list[dict[str, Any]],
) -> tuple[list[tuple[list[int], Point]], dict[int, int], dict[int, Point]]:
    if not isinstance(placements, list) or not placements:
        raise ValueError("Expected a nonempty list of placements")
    parsed: list[tuple[list[int], Point]] = []
    owners: dict[int, int] = {}
    deltas: dict[int, Point] = {}
    for index, entry in enumerate(placements):
        if not isinstance(entry, dict) or not {"atoms", "dx", "dy"} <= entry.keys():
            raise ValueError("Placement must define atoms, dx, and dy")
        atoms = entry["atoms"]
        if not isinstance(atoms, list) or not atoms:
            raise ValueError("Placement atoms must be a nonempty list")
        dx, dy = entry["dx"], entry["dy"]
        if not _is_finite(dx) or not _is_finite(dy):
            raise ValueError("Placement displacement must be finite")
        shift = (float(dx), float(dy))
        for aid in atoms:
            if type(aid) is not int or aid not in atom_ids or aid in owners:
                raise ValueError("Invalid or duplicate placement atom")
            owners[aid] = index
            deltas[aid] = shift
        parsed.append((list(atoms), shift))

    for bond in bonds:
        if owners.get(bond["a"]) != owners.get(bond["b"]):
            raise ValueError("Placement splits a bonded component")
    return parsed, owners, deltas


def _expected_groups(
    old_groups: list[Any], parsed_placements: list[tuple[list[int], Point]]
) -> list[dict[str, Any]]:
    block_members = [
        {("atoms", aid) for aid in atoms} for atoms, _ in parsed_placements
    ]
    groups: list[dict[str, Any]] = []
    for raw_group in old_groups:
        if (
            not isinstance(raw_group, dict)
            or not {"atoms", "items"} <= raw_group.keys()
        ):
            raise ValueError("Invalid group record")
        members = {("atoms", aid) for aid in raw_group["atoms"]} | {
            (kind, idx) for kind, idx in raw_group["items"]
        }
        overlapping = [target for target in block_members if members & target]
        if overlapping:
            if len(overlapping) != 1 or not members <= overlapping[0]:
                raise ValueError("Layout split an existing group")
            continue
        groups.append(raw_group)
    groups.extend({"atoms": list(atoms), "items": []} for atoms, _ in parsed_placements)
    return groups


def _check_atoms(
    old_atoms: dict[str, Any],
    new_atoms: dict[str, Any],
    atom_deltas: dict[int, Point],
) -> dict[int, Point]:
    if not isinstance(old_atoms, dict) or not isinstance(new_atoms, dict):
        raise ValueError("Expected atoms mapping")
    if old_atoms.keys() != new_atoms.keys():
        raise ValueError("Atom set changed")
    coords: dict[int, Point] = {}
    for key, old_atom in old_atoms.items():
        new_atom = new_atoms[key]
        if not isinstance(old_atom, dict) or not isinstance(new_atom, dict):
            raise ValueError("Invalid atom record")
        ox, oy = old_atom.pop("x"), old_atom.pop("y")
        nx, ny = new_atom.pop("x"), new_atom.pop("y")
        if not (
            _is_finite(ox) and _is_finite(oy) and _is_finite(nx) and _is_finite(ny)
        ):
            raise ValueError(f"Non-finite coordinates on atom {key}")
        aid = int(key)
        before = (float(ox), float(oy))
        coords[aid] = before
        _check_state_point(
            before,
            (float(nx), float(ny)),
            atom_deltas.get(aid, (0.0, 0.0)),
            f"atom {aid}",
        )
    return coords


def _check_ring_fills(
    old_rfs: Any,
    new_rfs: Any,
    atom_ids: set[int],
    owners: dict[int, int],
    atom_deltas: dict[int, Point],
) -> list[Entity]:
    if not isinstance(old_rfs, list) or not isinstance(new_rfs, list):
        raise ValueError("Expected ring_fills list")
    if len(old_rfs) != len(new_rfs):
        raise ValueError("Ring fill count changed")
    entities: list[Entity] = []
    for idx, (old_rf, new_rf) in enumerate(zip(old_rfs, new_rfs, strict=True)):
        if not isinstance(old_rf, dict) or not isinstance(new_rf, dict):
            raise ValueError("Invalid ring fill record")
        rf_atoms = old_rf["atom_ids"]
        if not isinstance(rf_atoms, list) or rf_atoms != new_rf.get("atom_ids"):
            raise ValueError(f"Ring fill {idx} atom_ids changed")
        if rf_atoms:
            if any(type(aid) is not int or aid not in atom_ids for aid in rf_atoms):
                raise ValueError(f"Ring fill {idx} references unknown atom")
            rf_owners = {owners.get(aid) for aid in rf_atoms}
            if len(rf_owners) != 1:
                raise ValueError(f"Ring fill {idx} spans multiple placements")
            delta = atom_deltas.get(rf_atoms[0], (0.0, 0.0))
        else:
            delta = (0.0, 0.0)
        old_pts = old_rf.pop("points")
        new_pts = new_rf.pop("points")
        if (
            not isinstance(old_pts, list)
            or not isinstance(new_pts, list)
            or len(old_pts) != len(new_pts)
        ):
            raise ValueError(f"Ring fill {idx} points structure changed")
        before_pts: list[Point] = []
        for p_idx, (op, np) in enumerate(zip(old_pts, new_pts, strict=True)):
            before = _as_point(op, f"ring fill {idx} point {p_idx}")
            after = _as_point(np, f"ring fill {idx} point {p_idx}")
            _check_state_point(before, after, delta, f"ring fill {idx} point {p_idx}")
            before_pts.append(before)
        if before_pts:
            entities.append((before_pts, delta))
    return entities


def _check_arrows(old_arrows: Any, new_arrows: Any) -> list[Entity]:
    if not isinstance(old_arrows, list) or not isinstance(new_arrows, list):
        raise ValueError("Expected arrows list")
    if len(old_arrows) != len(new_arrows):
        raise ValueError("Arrow count changed")
    entities: list[Entity] = []
    for idx, (old_ar, new_ar) in enumerate(zip(old_arrows, new_arrows, strict=True)):
        if not isinstance(old_ar, dict) or not isinstance(new_ar, dict):
            raise ValueError("Invalid arrow record")
        if ("control" in old_ar) != ("control" in new_ar):
            raise ValueError(f"Arrow {idx} control presence changed")
        old_start = _as_point(old_ar.pop("start"), f"arrow {idx} start")
        new_start = _as_point(new_ar.pop("start"), f"arrow {idx} start")
        old_end = _as_point(old_ar.pop("end"), f"arrow {idx} end")
        new_end = _as_point(new_ar.pop("end"), f"arrow {idx} end")
        delta = (new_start[0] - old_start[0], new_start[1] - old_start[1])
        if not (math.isfinite(delta[0]) and math.isfinite(delta[1])):
            raise ValueError(f"Non-finite translation for arrow {idx}")
        _check_state_point(old_end, new_end, delta, f"arrow {idx} end")
        pts = [old_start, old_end]
        if "control" in old_ar:
            old_ctrl = old_ar.pop("control")
            new_ctrl = new_ar.pop("control")
            if old_ctrl is None:
                if new_ctrl is not None:
                    raise ValueError(f"Arrow {idx} control changed from null")
            else:
                before_ctrl = _as_point(old_ctrl, f"arrow {idx} control")
                after_ctrl = _as_point(new_ctrl, f"arrow {idx} control")
                _check_state_point(
                    before_ctrl, after_ctrl, delta, f"arrow {idx} control"
                )
                pts.append(before_ctrl)
        entities.append((pts, delta))
    return entities


def _parse_point_attr(raw: str, label: str) -> Point:
    parts = raw.split()
    if len(parts) != 2:
        raise ValueError(f"Expected 2 coordinates for {label}")
    x, y = float(parts[0]), float(parts[1])
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError(f"Non-finite coordinates for {label}")
    return x, y


def _parse_box_attr(raw: str, label: str, *, ordered: bool = True) -> Box:
    parts = raw.split()
    if len(parts) != 4:
        raise ValueError(f"Expected 4 coordinates for {label}")
    x1, y1, x2, y2 = (float(p) for p in parts)
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2)):
        raise ValueError(f"Non-finite coordinates for {label}")
    if ordered and (x2 < x1 or y2 < y1):
        raise ValueError(f"Invalid bounding box for {label}")
    return x1, y1, x2, y2


def _parse_3d_attr(raw: str, label: str) -> tuple[float, float, float]:
    parts = raw.split()
    if len(parts) != 3:
        raise ValueError(f"Expected 3 coordinates for {label}")
    x, y, z = (float(p) for p in parts)
    if not all(math.isfinite(v) for v in (x, y, z)):
        raise ValueError(f"Non-finite coordinates for {label}")
    return x, y, z


def _resolve_tables(root: ET.Element) -> None:
    color_tables = root.findall("./colortable")
    if len(color_tables) > 1:
        raise ValueError("Expected at most one CDXML colortable")
    colors = {"0": "rgb(1,1,1)", "1": "rgb(0,0,0)"}
    if color_tables:
        table = color_tables[0]
        for index, child in enumerate(table, start=2):
            if (
                child.tag != "color"
                or len(child) != 0
                or set(child.attrib) != {"r", "g", "b"}
            ):
                raise ValueError("Invalid CDXML colortable entry")
            channels = tuple(float(child.attrib[ch]) for ch in ("r", "g", "b"))
            if any(not math.isfinite(v) or not 0.0 <= v <= 1.0 for v in channels):
                raise ValueError("Invalid CDXML color channel value")
            colors[str(index)] = (
                f"rgb({channels[0]:.6g},{channels[1]:.6g},{channels[2]:.6g})"
            )
        root.remove(table)

    font_tables = root.findall("./fonttable")
    if len(font_tables) > 1:
        raise ValueError("Expected at most one CDXML fonttable")
    fonts: dict[str, str] = {}
    if font_tables:
        table = font_tables[0]
        for child in table:
            if child.tag != "font" or len(child) != 0 or "id" not in child.attrib:
                raise ValueError("Invalid CDXML fonttable entry")
            fid = child.attrib["id"]
            if fid in fonts:
                raise ValueError(f"Duplicate CDXML font id {fid!r}")
            spec = {k: v for k, v in child.attrib.items() if k != "id"}
            fonts[fid] = json.dumps(spec, sort_keys=True)
        root.remove(table)

    for elem in root.iter():
        for attr in ("color", "bgcolor"):
            if attr in elem.attrib:
                key = elem.attrib[attr]
                if key not in colors:
                    raise ValueError(f"Unknown CDXML color index {key!r}")
                elem.attrib[attr] = colors[key]
        if "font" in elem.attrib:
            key = elem.attrib["font"]
            if key not in fonts:
                raise ValueError(f"Unknown CDXML font id {key!r}")
            elem.attrib["font"] = fonts[key]


def _page_origin(page: ET.Element) -> Point:
    if "Width" in page.attrib and "Height" in page.attrib:
        cx = float(page.attrib["Width"]) / 2.0
        cy = float(page.attrib["Height"]) / 2.0
    elif "BoundingBox" in page.attrib:
        x1, y1, x2, y2 = _parse_box_attr(page.attrib["BoundingBox"], "page BoundingBox")
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    else:
        raise ValueError("CDXML page is missing dimensions")
    if not (math.isfinite(cx) and math.isfinite(cy)):
        raise ValueError("Invalid CDXML page dimensions")
    return cx, cy


def _check_fragment_node(
    old_node: ET.Element,
    new_node: ET.Element,
    page_atoms: dict[int, Point],
    native_atom_ids: set[int],
    atom_deltas: dict[int, Point],
) -> tuple[int, Point]:
    old_p = _parse_point_attr(old_node.attrib.pop("p"), "native atom")
    new_p = _parse_point_attr(new_node.attrib.pop("p"), "native atom")
    matches = [
        aid
        for aid, pt in page_atoms.items()
        if aid not in native_atom_ids
        and math.isclose(old_p[0], pt[0], rel_tol=0.0, abs_tol=_XML_TOL)
        and math.isclose(old_p[1], pt[1], rel_tol=0.0, abs_tol=_XML_TOL)
    ]
    if not matches:
        raise ValueError("Native fragment atom does not match saved state")
    if len(matches) > 1:
        narrowed = [
            aid
            for aid in matches
            if math.isclose(
                new_p[0] - old_p[0],
                atom_deltas.get(aid, (0.0, 0.0))[0],
                rel_tol=0.0,
                abs_tol=_XML_TOL,
            )
            and math.isclose(
                new_p[1] - old_p[1],
                atom_deltas.get(aid, (0.0, 0.0))[1],
                rel_tol=0.0,
                abs_tol=_XML_TOL,
            )
        ]
        if narrowed:
            matches = narrowed
    aid = matches[0]
    delta = atom_deltas.get(aid, (0.0, 0.0))
    _check_native_point(old_p, new_p, delta, f"native atom {aid}")
    _check_native_node_children(old_node, new_node, delta, f"atom {aid}")
    return aid, delta


def _check_native_label(
    old_label: ET.Element, new_label: ET.Element, delta: Point, label: str
) -> None:
    old_tp = _parse_point_attr(old_label.attrib.pop("p"), label)
    new_tp = _parse_point_attr(new_label.attrib.pop("p"), label)
    _check_native_point(old_tp, new_tp, delta, label)
    if "BoundingBox" in old_label.attrib and "BoundingBox" in new_label.attrib:
        _check_native_box(
            _parse_box_attr(old_label.attrib.pop("BoundingBox"), f"{label} box"),
            _parse_box_attr(new_label.attrib.pop("BoundingBox"), f"{label} box"),
            delta,
            f"{label} box",
        )


def _check_native_node_children(
    old_node: ET.Element, new_node: ET.Element, delta: Point, label: str
) -> None:
    if len(old_node) != len(new_node):
        raise ValueError(f"Native {label} label structure changed")
    nickname = old_node.get("NodeType") == "Nickname"
    for old_sub, new_sub in zip(old_node, new_node, strict=True):
        if old_sub.tag != new_sub.tag:
            raise ValueError(f"Native {label} child tag changed")
        if old_sub.tag == "t":
            _check_native_label(old_sub, new_sub, delta, f"{label} label")
        elif old_sub.tag == "fragment" and nickname:
            _check_nickname_fragment(old_sub, new_sub, delta, f"{label} nickname")


def _check_nickname_fragment(
    old_frag: ET.Element, new_frag: ET.Element, delta: Point, label: str
) -> None:
    # An expanded nickname moves rigidly with its owning atom. Only coordinates
    # are stripped here; ids, elements, charges, bonds and Z stay in the final
    # canonical comparison.
    if len(old_frag) != len(new_frag):
        raise ValueError(f"Native {label} element count changed")
    if "BoundingBox" in old_frag.attrib and "BoundingBox" in new_frag.attrib:
        _check_native_box(
            _parse_box_attr(old_frag.attrib.pop("BoundingBox"), f"{label} box"),
            _parse_box_attr(new_frag.attrib.pop("BoundingBox"), f"{label} box"),
            delta,
            f"{label} box",
        )
    node_count = 0
    for old_child, new_child in zip(old_frag, new_frag, strict=True):
        if old_child.tag != new_child.tag:
            raise ValueError(f"Native {label} child tags changed")
        if old_child.tag != "n":
            continue
        node_label = f"{label} node {old_child.get('id')!r}"
        old_p = _parse_point_attr(old_child.attrib.pop("p"), node_label)
        new_p = _parse_point_attr(new_child.attrib.pop("p"), node_label)
        _check_native_point(old_p, new_p, delta, node_label)
        _check_native_node_children(old_child, new_child, delta, node_label)
        node_count += 1
    if not node_count:
        raise ValueError(f"Native {label} has no atoms")


def _parse_bond_z(raw: str | None) -> int | None:
    if raw is None:
        return None
    digits = raw[1:] if raw.startswith(("-", "+")) else raw
    if not digits or not digits.isascii() or not digits.isdigit():
        raise ValueError(f"Invalid native bond Z value {raw!r}")
    return int(raw)


def _cross(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _point_on_segment(p: Point, a: Point, b: Point, ab_len: float) -> bool:
    if not (
        min(a[0], b[0]) - _SEG_TOL <= p[0] <= max(a[0], b[0]) + _SEG_TOL
        and min(a[1], b[1]) - _SEG_TOL <= p[1] <= max(a[1], b[1]) + _SEG_TOL
    ):
        return False
    if ab_len <= _SEG_TOL:
        return math.hypot(p[0] - a[0], p[1] - a[1]) <= _SEG_TOL
    return abs(_cross(a, b, p)) <= _SEG_TOL * ab_len


def _opposite_signs(u: float, v: float) -> bool:
    return (u > 0.0 and v < 0.0) or (u < 0.0 and v > 0.0)


def _segments_intersect(a: Point, b: Point, c: Point, d: Point) -> bool:
    if not (
        max(a[0], b[0]) + _SEG_TOL >= min(c[0], d[0])
        and max(c[0], d[0]) + _SEG_TOL >= min(a[0], b[0])
        and max(a[1], b[1]) + _SEG_TOL >= min(c[1], d[1])
        and max(c[1], d[1]) + _SEG_TOL >= min(a[1], b[1])
    ):
        return False
    ab_len = math.hypot(b[0] - a[0], b[1] - a[1])
    cd_len = math.hypot(d[0] - c[0], d[1] - c[1])
    if (
        _point_on_segment(c, a, b, ab_len)
        or _point_on_segment(d, a, b, ab_len)
        or _point_on_segment(a, c, d, cd_len)
        or _point_on_segment(b, c, d, cd_len)
    ):
        return True
    o1 = _cross(a, b, c)
    o2 = _cross(a, b, d)
    o3 = _cross(c, d, a)
    o4 = _cross(c, d, b)
    return _opposite_signs(o1, o2) and _opposite_signs(o3, o4)


def _check_crossing_bond_z_order(
    node_points: dict[str, Point],
    malformed_nodes: bool,
    bonds: list[tuple[str | None, str | None, str | None, str | None]],
) -> None:
    if not bonds or not any(old_raw != new_raw for _, _, old_raw, new_raw in bonds):
        return
    if malformed_nodes:
        raise ValueError("Malformed native fragment atom ids for bond Z-order check")

    resolved: list[tuple[str, str, Point, Point, int | None, int | None]] = []
    for b_id, e_id, old_raw, new_raw in bonds:
        if (
            not b_id
            or not e_id
            or b_id == e_id
            or b_id not in node_points
            or e_id not in node_points
        ):
            raise ValueError("Malformed native bond endpoints for bond Z-order check")
        resolved.append(
            (
                b_id,
                e_id,
                node_points[b_id],
                node_points[e_id],
                _parse_bond_z(old_raw),
                _parse_bond_z(new_raw),
            )
        )

    for idx, (b1, e1, p1, q1, old_z1, new_z1) in enumerate(resolved):
        for b2, e2, p2, q2, old_z2, new_z2 in resolved[idx + 1 :]:
            if old_z1 == new_z1 and old_z2 == new_z2:
                continue
            if b1 == b2 or b1 == e2 or e1 == b2 or e1 == e2:
                continue
            if not _segments_intersect(p1, q1, p2, q2):
                continue
            if old_z1 is None or old_z2 is None or new_z1 is None or new_z2 is None:
                raise ValueError("Crossing native bond Z-order presence changed")
            old_cmp = (old_z1 > old_z2) - (old_z1 < old_z2)
            new_cmp = (new_z1 > new_z2) - (new_z1 < new_z2)
            if old_cmp != new_cmp:
                raise ValueError("Crossing native bond Z-order changed")


def _check_fragment(
    old_frag: ET.Element,
    new_frag: ET.Element,
    page_atoms: dict[int, Point],
    native_atom_ids: set[int],
    atom_deltas: dict[int, Point],
    atom_to_comp: dict[int, set[int]],
) -> None:
    if len(old_frag) != len(new_frag):
        raise ValueError("Native fragment element count changed")
    frag_atoms: set[int] = set()
    frag_delta: Point | None = None
    old_node_points: dict[str, Point] = {}
    malformed_nodes = False
    bond_records: list[tuple[str | None, str | None, str | None, str | None]] = []
    old_bond_zs: list[str] = []
    new_bond_zs: list[str] = []

    for old_child, new_child in zip(old_frag, new_frag, strict=True):
        if old_child.tag != new_child.tag:
            raise ValueError("Native fragment child tags changed")
        if old_child.tag == "n":
            node_id = old_child.attrib.get("id")
            old_p = _parse_point_attr(old_child.attrib["p"], "native atom")
            if not node_id or node_id.strip() != node_id or node_id in old_node_points:
                malformed_nodes = True
            else:
                old_node_points[node_id] = old_p
            aid, delta = _check_fragment_node(
                old_child, new_child, page_atoms, native_atom_ids, atom_deltas
            )
            native_atom_ids.add(aid)
            frag_atoms.add(aid)
            if frag_delta is None:
                frag_delta = delta
            elif frag_delta != delta:
                raise ValueError("Native fragment spans inconsistent translations")
        elif old_child.tag == "b":
            old_z = old_child.attrib.pop("Z", None)
            new_z = new_child.attrib.pop("Z", None)
            if old_z is not None:
                old_bond_zs.append(old_z)
            if new_z is not None:
                new_bond_zs.append(new_z)
            bond_records.append(
                (
                    old_child.attrib.get("B"),
                    old_child.attrib.get("E"),
                    old_z,
                    new_z,
                )
            )

    if not frag_atoms or frag_delta is None:
        raise ValueError("Native fragment has no atoms")
    if sorted(old_bond_zs) != sorted(new_bond_zs):
        raise ValueError("Native bond Z-order multiset changed")
    _check_crossing_bond_z_order(old_node_points, malformed_nodes, bond_records)
    if any(not atom_to_comp[aid] <= frag_atoms for aid in frag_atoms):
        raise ValueError("Native fragment splits a bonded component")
    if "BoundingBox" in old_frag.attrib and "BoundingBox" in new_frag.attrib:
        _check_native_box(
            _parse_box_attr(old_frag.attrib.pop("BoundingBox"), "fragment box"),
            _parse_box_attr(new_frag.attrib.pop("BoundingBox"), "fragment box"),
            frag_delta,
            "fragment box",
        )


def _box_encloses(box: Box, pts: list[Point]) -> bool:
    min_x, max_x = min(box[0], box[2]), max(box[0], box[2])
    min_y, max_y = min(box[1], box[3]), max(box[1], box[3])
    return all(
        min_x - _CONTAIN_TOL <= px <= max_x + _CONTAIN_TOL
        and min_y - _CONTAIN_TOL <= py <= max_y + _CONTAIN_TOL
        for px, py in pts
    )


def _box_matches_entity(pair: tuple[Box, Box], entity: Entity) -> bool:
    before_box, after_box = pair
    pts, delta = entity
    if not _box_encloses(before_box, pts):
        return False
    return all(
        math.isclose(
            after_val - before_val,
            shift,
            rel_tol=0.0,
            abs_tol=_XML_TOL if shift else 0.0,
        )
        for before_val, after_val, shift in zip(
            before_box, after_box, (delta[0], delta[1], delta[0], delta[1]), strict=True
        )
    )


def _check_native_arrow(
    old_el: ET.Element,
    new_el: ET.Element,
    shifted_arrows: list[Entity],
    used_arrows: set[int],
) -> None:
    old_bb = (
        _parse_box_attr(old_el.attrib.pop("BoundingBox"), "arrow box", ordered=False)
        if "BoundingBox" in old_el.attrib and "BoundingBox" in new_el.attrib
        else None
    )
    new_bb = (
        _parse_box_attr(new_el.attrib.pop("BoundingBox"), "arrow box", ordered=False)
        if old_bb is not None
        else None
    )
    coords_3d: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = []
    for attr in _ARROW_3D_ATTRS:
        if attr in old_el.attrib and attr in new_el.attrib:
            coords_3d.append(
                (
                    _parse_3d_attr(old_el.attrib.pop(attr), f"arrow {attr}"),
                    _parse_3d_attr(new_el.attrib.pop(attr), f"arrow {attr}"),
                )
            )
    if old_bb is None and not coords_3d:
        raise ValueError("Native arrow element lacks translatable coordinates")

    for idx, (pts, delta) in enumerate(shifted_arrows):
        if idx in used_arrows:
            continue
        if (
            old_bb is not None
            and new_bb is not None
            and not _box_matches_entity((old_bb, new_bb), (pts, delta))
        ):
            continue
        if any(
            not math.isclose(
                n3[0] - o3[0],
                delta[0],
                rel_tol=0.0,
                abs_tol=_XML_TOL if delta[0] else 0.0,
            )
            or not math.isclose(
                n3[1] - o3[1],
                delta[1],
                rel_tol=0.0,
                abs_tol=_XML_TOL if delta[1] else 0.0,
            )
            or n3[2] != o3[2]
            for o3, n3 in coords_3d
        ):
            continue
        used_arrows.add(idx)
        return
    raise ValueError("Native arrow translation does not match verified arrow state")


def _arrow_group_points(group: ET.Element) -> list[Point]:
    if len(group) != 3 or any(el.tag != "arrow" or len(el) for el in group):
        raise ValueError("Expected three native arrow segments")
    points: list[Point] = []
    for segment in group:
        for attr in ("Tail3D", "Head3D"):
            x, y, z = _parse_3d_attr(segment.get(attr, ""), f"arrow segment {attr}")
            if z != 0:
                raise ValueError("Expected planar native arrow segments")
            points.append((x, y))
    # The two head strokes can meet the tip at opposite ends.
    tip = points[1]
    if tip not in points[2:4] or tip not in points[4:] or len(set(points)) != 4:
        raise ValueError("Invalid native arrow group geometry")
    return points


def _shaft_matches(points: list[Point], shaft: list[Point], delta: Point) -> bool:
    return all(
        math.isclose(actual, expected + shift, rel_tol=0.0, abs_tol=_XML_TOL)
        for endpoint, reference in zip(points[:2], shaft, strict=True)
        for actual, expected, shift in zip(endpoint, reference, delta, strict=True)
    )


def _check_native_arrow_group(
    old_el: ET.Element,
    new_el: ET.Element,
    shifted_arrows: list[Entity],
    used_arrows: set[int],
) -> None:
    before = _arrow_group_points(old_el)
    after = _arrow_group_points(new_el)
    for idx, (shaft, delta) in enumerate(shifted_arrows):
        if idx in used_arrows or len(shaft) != 2:
            continue
        if not (
            _shaft_matches(before, shaft, (0.0, 0.0))
            and _shaft_matches(after, shaft, delta)
        ):
            continue
        try:
            for start, end in zip(before, after, strict=True):
                _check_native_point(start, end, delta, "arrow segment")
        except ValueError:
            continue
        for group in (old_el, new_el):
            for segment in group:
                del segment.attrib["Tail3D"], segment.attrib["Head3D"]
        used_arrows.add(idx)
        return
    raise ValueError("Native arrow group does not match verified arrow state")


def _match_embedded_objects(
    embedded_pairs: list[tuple[Box, Box]],
    required_entities: list[Entity],
    optional_entities: list[Entity],
) -> None:
    entities = required_entities + optional_entities
    req_count = len(required_entities)
    eo_count = len(embedded_pairs)
    ent_to_eos: list[list[int]] = [
        [eo for eo, pair in enumerate(embedded_pairs) if _box_matches_entity(pair, ent)]
        for ent in entities
    ]
    eo_to_ents: list[list[int]] = [[] for _ in range(eo_count)]
    for ent_idx, eos in enumerate(ent_to_eos):
        for eo_idx in eos:
            eo_to_ents[eo_idx].append(ent_idx)

    match_eo: dict[int, int] = {}
    match_ent: dict[int, int] = {}

    def augment_entity(ent: int, seen: set[int]) -> bool:
        for eo in ent_to_eos[ent]:
            if eo in seen:
                continue
            seen.add(eo)
            if eo not in match_eo or augment_entity(match_eo[eo], seen):
                match_eo[eo] = ent
                match_ent[ent] = eo
                return True
        return False

    for ent in range(req_count):
        if not augment_entity(ent, set()):
            raise ValueError("Missing or mismatched embedded object for scheme element")

    def augment_eo(eo: int, seen: set[int]) -> bool:
        for ent in eo_to_ents[eo]:
            if ent in seen:
                continue
            seen.add(ent)
            if ent not in match_ent or augment_eo(match_ent[ent], seen):
                match_ent[ent] = eo
                match_eo[eo] = ent
                return True
        return False

    for eo in range(eo_count):
        if eo not in match_eo and not augment_eo(eo, set()):
            raise ValueError(
                "Embedded object box translation does not match verified scheme changes"
            )


def _strip_structural_whitespace(elem: ET.Element) -> None:
    if elem.tag in {"t", "s"}:
        return
    if elem.text is not None and not elem.text.strip():
        elem.text = None
    for child in elem:
        if child.tail is not None and not child.tail.strip():
            child.tail = None
        _strip_structural_whitespace(child)


def _check_native_xml(
    old_root: ET.Element,
    new_root: ET.Element,
    components: list[set[int]],
    atom_to_comp: dict[int, set[int]],
    before_atoms: dict[int, Point],
    atom_deltas: dict[int, Point],
    ring_fill_entities: list[Entity],
    arrow_entities: list[Entity],
) -> str:
    _resolve_tables(old_root)
    _resolve_tables(new_root)
    old_pages = old_root.findall("./page")
    new_pages = new_root.findall("./page")
    if len(old_pages) != 1 or len(new_pages) != 1:
        raise ValueError("Expected exactly one CDXML page")
    old_page, new_page = old_pages[0], new_pages[0]
    cx, cy = _page_origin(old_page)
    if _page_origin(new_page) != (cx, cy):
        raise ValueError("CDXML page dimensions changed")
    if len(old_page) != len(new_page):
        raise ValueError("CDXML page element count changed")

    page_atoms = {aid: (x + cx, y + cy) for aid, (x, y) in before_atoms.items()}
    shifted_arrows: list[Entity] = [
        ([(x + cx, y + cy) for x, y in pts], delta) for pts, delta in arrow_entities
    ]
    shifted_rfs: list[Entity] = [
        ([(x + cx, y + cy) for x, y in pts], delta) for pts, delta in ring_fill_entities
    ]

    native_atom_ids: set[int] = set()
    used_arrows: set[int] = set()
    embedded_pairs: list[tuple[Box, Box]] = []

    for old_el, new_el in zip(old_page, new_page, strict=True):
        if old_el.tag != new_el.tag:
            raise ValueError("CDXML page element order or tags changed")
        if old_el.tag == "fragment":
            _check_fragment(
                old_el, new_el, page_atoms, native_atom_ids, atom_deltas, atom_to_comp
            )
        elif old_el.tag == "embeddedobject":
            old_png = bytes.fromhex(old_el.attrib["PNG"])
            new_png = bytes.fromhex(new_el.attrib["PNG"])
            if not old_png or old_png != new_png:
                raise ValueError("Embedded object PNG bytes changed")
            hex_png = old_png.hex()
            old_el.attrib["PNG"] = hex_png
            new_el.attrib["PNG"] = hex_png
            old_bb = _parse_box_attr(
                old_el.attrib.pop("BoundingBox"), "embeddedobject BoundingBox"
            )
            new_bb = _parse_box_attr(
                new_el.attrib.pop("BoundingBox"), "embeddedobject BoundingBox"
            )
            if not (
                math.isclose(
                    new_bb[2] - old_bb[2],
                    new_bb[0] - old_bb[0],
                    rel_tol=0.0,
                    abs_tol=_XML_TOL,
                )
                and math.isclose(
                    new_bb[3] - old_bb[3],
                    new_bb[1] - old_bb[1],
                    rel_tol=0.0,
                    abs_tol=_XML_TOL,
                )
            ):
                raise ValueError("Embedded object bounding box resized")
            embedded_pairs.append((old_bb, new_bb))
        elif old_el.tag in {"arrow", "graphic"}:
            _check_native_arrow(old_el, new_el, shifted_arrows, used_arrows)
        elif old_el.tag == "group" and old_el.find("arrow") is not None:
            _check_native_arrow_group(old_el, new_el, shifted_arrows, used_arrows)

    required_entities: list[Entity] = []
    for comp in components:
        if comp.isdisjoint(native_atom_ids):
            pts = [page_atoms[aid] for aid in sorted(comp)]
            delta = atom_deltas.get(next(iter(comp)), (0.0, 0.0))
            required_entities.append((pts, delta))
    for idx, entity in enumerate(shifted_arrows):
        if idx not in used_arrows:
            required_entities.append(entity)

    _match_embedded_objects(embedded_pairs, required_entities, shifted_rfs)

    _strip_structural_whitespace(old_root)
    _strip_structural_whitespace(new_root)
    old_xml = ET.canonicalize(ET.tostring(old_root, encoding="unicode"))
    new_xml = ET.canonicalize(ET.tostring(new_root, encoding="unicode"))
    if old_xml != new_xml:
        raise ValueError("Native CDXML changed beyond verified translations")
    return old_xml


def _check_route_notes(old, new, old_root, new_root):
    from repair_guard import _check_position, _position

    # Strip only verified coordinates. All rich text and native markup remain
    # in the ordinary scheme comparisons and the invariant digest.
    pairs = zip(
        old["notes"],
        new["notes"],
        old_root.findall("./page/t"),
        new_root.findall("./page/t"),
        strict=True,
    )
    for index, (note, saved, caption, revised) in enumerate(pairs):
        start = _as_point([note.pop("x"), note.pop("y")], "source note")
        end = _as_point([saved.pop("x"), saved.pop("y")], "saved note")
        _check_position(index, start, end, _position(caption), _position(revised))


def verify_scheme(
    before: Path,
    after: Path,
    placements: list[dict[str, Any]],
    *,
    _route_check: Callable[[dict[str, Any]], None] | None = None,
) -> str:
    """Return a position-independent invariant digest for verified scheme layouts."""
    try:
        old, old_root = _load(before)
        new, new_root = _load(after)

        if _route_check is not None:
            _route_check(new)
            _check_route_notes(old, new, old_root, new_root)

        old_model = old["model"]
        new_model = new["model"]
        if not isinstance(old_model, dict) or not isinstance(new_model, dict):
            raise ValueError("Expected model dictionary in document state")
        atom_ids = _parse_atom_ids(old_model["atoms"])
        components, atom_to_comp = _bonded_components(atom_ids, old_model["bonds"])
        parsed_placements, owners, atom_deltas = _parse_placements(
            placements, atom_ids, old_model["bonds"]
        )

        before_atoms = _check_atoms(old_model["atoms"], new_model["atoms"], atom_deltas)
        ring_fill_entities = _check_ring_fills(
            old["ring_fills"], new["ring_fills"], atom_ids, owners, atom_deltas
        )
        arrow_entities = _check_arrows(old["arrows"], new["arrows"])

        old_groups = old.pop("groups", [])
        new_groups = new.pop("groups", [])
        if not isinstance(old_groups, list) or not isinstance(new_groups, list):
            raise ValueError("Expected groups list")
        if new_groups != old_groups and new_groups != _expected_groups(
            old_groups, parsed_placements
        ):
            raise ValueError("Saved groups changed unexpectedly")

        old_bytes = _json(old)
        if old_bytes != _json(new):
            raise ValueError("Saved document changed beyond allowed rigid translations")

        old_xml = _check_native_xml(
            old_root,
            new_root,
            components,
            atom_to_comp,
            before_atoms,
            atom_deltas,
            ring_fill_entities,
            arrow_entities,
        )
        return hashlib.sha256(old_bytes + b"\0" + old_xml.encode("utf-8")).hexdigest()
    except (
        OSError,
        LookupError,
        TypeError,
        ArithmeticError,
        RecursionError,
        UnicodeError,
        ET.ParseError,
    ) as exc:
        raise ValueError(f"Cannot verify scheme layout: {exc}") from exc


__all__ = ["verify_scheme"]
