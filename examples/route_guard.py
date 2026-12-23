"""Check a saved reaction route against its planned positions and source."""

from pathlib import Path

from scheme_guard import _STATE_TOL, _as_point, _bonded_components, verify_scheme
from scheme_rows import _bounds


def _xy(record):
    return [record["x"], record["y"]]


def _match(actual, expected, label):
    a = _as_point(actual, label)
    b = _as_point(expected, label)
    if any(abs(x - y) > _STATE_TOL for x, y in zip(a, b, strict=True)):
        raise ValueError(f"Unexpected planned coordinates for {label}")


def _coordinates(saved, expected):
    atoms = saved["model"]["atoms"]
    targets = expected["model"]["atoms"]
    if atoms.keys() != targets.keys():
        raise ValueError("Planned atom set changed")
    for key, atom in atoms.items():
        _match(_xy(atom), _xy(targets[key]), f"atom {key}")
    for i, (arrow, target) in enumerate(
        zip(saved["arrows"], expected["arrows"], strict=True)
    ):
        for field in ("start", "end"):
            _match(arrow[field], target[field], f"arrow {i} {field}")
        if arrow.get("control") is not None or target.get("control") is not None:
            raise ValueError("Expected a straight route arrow")
    for i, (note, target) in enumerate(
        zip(saved["notes"], expected["notes"], strict=True)
    ):
        _match(_xy(note), _xy(target), f"note {i}")


def _check_axes(blocks, spans):
    for field, centers in (
        ("column", [(left + right) / 2 for left, right, _ in spans]),
        ("row", [y for _, _, y in spans]),
    ):
        axes = {}
        for block, center in zip(blocks, centers, strict=True):
            axes.setdefault(block[field], []).append(center)
        previous = float("-inf")
        for index in sorted(axes):
            if min(axes[index]) <= previous:
                raise ValueError(f"Inverted route {field} axes")
            previous = max(axes[index])


def _check_edges(blocks, spans, arrows, edges):
    unused = set(range(len(arrows)))
    for edge in edges:
        i, src, dst = edge["arrow"], edge["from"], edge["to"]
        if i not in unused or not (0 <= src < len(blocks) and 0 <= dst < len(blocks)):
            raise ValueError("Invalid route edge")
        unused.remove(i)
        arrow = arrows[i]
        x1, y1 = arrow["start"]
        x2, y2 = arrow["end"]
        _, right, source_y = spans[src]
        left, _, target_y = spans[dst]
        rows = blocks[dst]["row"] - blocks[src]["row"]
        dy = y2 - y1
        top, bottom = sorted((source_y, target_y))
        mid_y = (y1 + y2) / 2
        if (
            arrow.get("kind", "arrow") != "arrow"
            or arrow.get("double")
            or blocks[dst]["column"] != blocks[src]["column"] + 1
            or not right < x1 < x2 < left
            or (rows == 0 and abs(dy) > 1e-6)
            or (rows != 0 and rows * dy <= 0)
            or not top - 1e-6 <= mid_y <= bottom + 1e-6
        ):
            raise ValueError(f"Arrow {i} outside its route corridor")
    if unused:
        raise ValueError("Missing route edges")


def verify_route(
    before: Path, after: Path, plan: dict, expected_state: dict, placements: list[dict]
) -> str:
    """Verify a validated plan and return the rigid-layout invariant digest."""

    def check(saved):
        _coordinates(saved, expected_state)
        blocks = plan["blocks"]
        model = saved["model"]
        atoms = model["atoms"]
        components, _ = _bonded_components(set(map(int, atoms)), model["bonds"])
        remaining = set(map(frozenset, components))
        spans = []
        for block, placement in zip(blocks, placements, strict=True):
            ids = frozenset(block["atoms"])
            if ids != set(placement["atoms"]) or ids not in remaining:
                raise ValueError("Placement does not match route block")
            remaining.remove(ids)
            spans.append(_bounds(atoms, block))
        if remaining:
            raise ValueError("Missing route blocks")
        _check_axes(blocks, spans)
        _check_edges(blocks, spans, saved["arrows"], plan["edges"])
        unused = set(range(len(saved["notes"])))
        for entry in plan["notes"]:
            i = entry["note"]
            if i not in unused:
                raise ValueError("Invalid route note assignment")
            unused.remove(i)
            if "x" in entry or "y" in entry:
                _match(_xy(saved["notes"][i]), _xy(entry), f"absolute note {i}")
        if unused:
            raise ValueError("Missing route notes")

    try:
        return verify_scheme(before, after, placements, _route_check=check)
    except AttributeError as exc:
        raise ValueError("Invalid route records") from exc
