from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

Point2D = tuple[float, float]


@dataclass(frozen=True)
class DotRow:
    origin: Point2D
    step: Point2D
    count: int

    def center(self, index: int) -> Point2D:
        return self.origin[0] + self.step[0] * (index + 0.5), self.origin[
            1
        ] + self.step[1] * (index + 0.5)

    def centers(self) -> Iterator[Point2D]:
        for index in range(self.count):
            yield self.center(index)

    def touches(self, box: tuple[float, float, float, float], radius: float) -> bool:
        # Centers are monotone on each axis, including reversed bond directions.
        # Compare gaps to the radius directly to keep exact tangencies clear.
        if self.count > 2:
            x, y = self.center(0)
            u, v = self.center(self.count - 1)
            if (
                box[0] - max(x, u) >= radius
                or min(x, u) - box[2] >= radius
                or box[1] - max(y, v) >= radius
                or min(y, v) - box[3] >= radius
            ):
                return False

        # Distance to a rectangle is convex along the row. Search the discrete
        # minimum without allocating dots for an arbitrarily long XML bond.
        def distance(i: int) -> float:
            x, y = self.center(i)
            return math.hypot(
                max(box[0] - x, 0, x - box[2]), max(box[1] - y, 0, y - box[3])
            )

        if self.count <= 1:
            return distance(0) < radius
        lo, hi = 0, self.count - 1
        while lo < hi:
            mid = (lo + hi) // 2
            left = distance(mid)
            if left < radius:
                return True
            right = distance(mid + 1)
            if right < radius:
                return True
            if left <= right:
                hi = mid
            else:
                lo = mid + 1
        # The final index was one of the two centers just checked.
        return False


def dotted_radius(width: float) -> float:
    return max(0.4, width * 0.58)


def dotted_spacing(interval: float, radius: float) -> float:
    return max(interval * 0.95, radius * 4)


def dotted_trim(interval: float, radius: float) -> float:
    return max(interval * 0.4, radius * 1.75)


def dotted_bond_dot_centers(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    start_trim: float,
    end_trim: float,
    target_spacing: float,
) -> list[Point2D]:
    row = dotted_row(
        x1,
        y1,
        x2,
        y2,
        start_trim=start_trim,
        end_trim=end_trim,
        target_spacing=target_spacing,
    )
    return list(row.centers())


def dotted_row(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    start_trim: float,
    end_trim: float,
    target_spacing: float,
) -> DotRow:
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length <= 1e-6:
        return DotRow((x1, y1), (0, 0), 1)

    ux = dx / length
    uy = dy / length
    if start_trim == 0 and end_trim == 0:
        start_x, start_y = x1, y1
        usable_length = length
    else:
        trim_total = start_trim + end_trim
        if trim_total >= length * 0.8:
            scale = (length * 0.8) / trim_total if trim_total > 1e-6 else 0.0
            start_trim *= scale
            end_trim *= scale

        start_x = x1 + ux * start_trim
        start_y = y1 + uy * start_trim
        end_x = x2 - ux * end_trim
        end_y = y2 - uy * end_trim
        usable_length = math.hypot(end_x - start_x, end_y - start_y)

        if usable_length <= 1e-6:
            return DotRow(((x1 + x2) * 0.5, (y1 + y2) * 0.5), (0, 0), 1)

    count = max(1, int(usable_length / target_spacing))
    step = usable_length / count
    return DotRow((start_x, start_y), (ux * step, uy * step), count)


__all__ = [
    "DotRow",
    "dotted_bond_dot_centers",
    "dotted_radius",
    "dotted_row",
    "dotted_spacing",
    "dotted_trim",
]
