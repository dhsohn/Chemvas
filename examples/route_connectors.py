"""Build editable CDXML arrows for left-to-right reaction routes."""

from collections import defaultdict
from math import isfinite


def _point(x, y):
    return f"{float(x)} {float(y)} 0"


def _arc(tail, head, center, radius, angle):
    x, y = center
    return dict(
        Tail3D=_point(*tail),
        Head3D=_point(*head),
        Center3D=_point(x, y),
        MajorAxisEnd3D=_point(x + radius, y),
        MinorAxisEnd3D=_point(x, y - radius),
        AngularSize=str(angle),
    )


def connectors(
    ports: list[tuple[tuple[float, float], tuple[float, float]]], bond: float
) -> list[list[dict[str, str]]]:
    """Return segments by edge. The first edge owns any shared stem or head.

    A straight spine always owns its whole shaft, regardless of input order.
    Duplicate edges leave empty groups after their first occurrence.
    """
    if not isfinite(bond) or bond <= 0:
        raise ValueError("Expected a positive finite bond length")
    style = dict(
        LineWidth=str(0.025 * bond), LineType="Bold", BoldWidth=str(0.06 * bond)
    )
    tip = dict(
        HeadSize="2000",
        ArrowheadWidth="500",
        ArrowheadCenterSize="1750",
        ArrowheadHead="Full",
        ArrowheadType="Solid",
    )
    starts = defaultdict(list)
    ends = defaultdict(list)
    unique = {}
    for i, (start, end) in enumerate(ports):
        x, y = start
        u, v = end
        if not all(map(isfinite, (x, y, u, v))) or u <= x:
            raise ValueError(f"Expected finite left-to-right ports on edge {i}")
        if (start, end) in unique:
            continue
        unique[start, end] = i
        starts[start].append(i)
        ends[end].append(i)

    result = [[] for _ in ports]
    seen = set()

    def emit(i, attrs):
        key = attrs["Tail3D"], attrs["Head3D"], attrs.get("AngularSize")
        if key not in seen:
            seen.add(key)
            result[i].append({**style, **attrs})

    def line(i, start, end, terminal=False):
        attrs = dict(Tail3D=_point(*start), Head3D=_point(*end))
        if terminal:
            attrs.update(tip)
        emit(i, attrs)

    for i in unique.values():
        start, end = ports[i]
        outgoing, incoming = starts[start], ends[end]
        if len(outgoing) > 1 and len(incoming) > 1:
            raise ValueError(f"Ambiguous fork and join on edge {i}")
        group = outgoing if len(outgoing) > 1 else incoming
        if i != group[0]:
            continue

        # Intersect the available spans so unequal branches have the same
        # tangent point, including when the straight spine is the shortest.
        left = max(ports[j][0][0] for j in group)
        right = min(ports[j][1][0] for j in group)
        room = right - left - 0.5 * bond
        if room <= 0 or not isfinite(room):
            raise ValueError(f"Insufficient space for arrowhead on edge {i}")
        middle = left + min((right - left) / 2, room * 0.6)
        radius = min(0.65 * bond, 0.8 * (left + room - middle))
        directions = {}
        for j in group:
            (_, y), (_, v) = ports[j]
            direction = (v > y) - (v < y)
            if direction in directions:
                raise ValueError(
                    f"Ambiguous branches in the same direction at edge {j}"
                )
            directions[direction] = j
            if direction:
                radius = min(radius, 0.45 * abs(v - y))

        has_spine = 0 in directions
        if has_spine:
            spine = directions.pop(0)
            line(spine, *ports[spine], terminal=True)
        if not directions:
            continue
        if radius <= 0:
            raise ValueError(f"Insufficient space for fillets on edge {i}")
        a, b = middle - radius, middle + radius
        for sign, j in directions.items():
            (x, y), (u, v) = ports[j]
            top = y + sign * radius
            bottom = v - sign * radius
            if len(starts[x, y]) == 1 or not has_spine:
                line(j, (x, y), (a, y))
            # Positive y points down. CDXML clockwise sweeps are negative.
            emit(j, _arc((a, y), (middle, top), (a, top), radius, -90 * sign))
            line(j, (middle, top), (middle, bottom))
            emit(j, _arc((middle, bottom), (b, v), (b, bottom), radius, 90 * sign))
            if len(ends[u, v]) == 1 or not has_spine:
                line(j, (b, v), (u, v), terminal=True)
    return result
