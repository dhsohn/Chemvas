"""The point shape shared by Qt and Qt-free geometry callers.

Services that only read coordinates accept any object with ``x()``/``y()``
accessors: the canvas passes ``QPointF``, and Qt-free features and tests pass
their own point types through the same typed signatures.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterable


class PointLike(Protocol):
    """Any point read through ``x()``/``y()`` accessors (e.g. ``QPointF``)."""

    def x(self) -> float: ...

    def y(self) -> float: ...


def point_bounds(
    points: Iterable[tuple[float, float]],
) -> tuple[float, float, float, float] | None:
    """Return left, top, right and bottom in one pass, or None for no points."""
    iterator = iter(points)
    try:
        left, top = next(iterator)
    except StopIteration:
        return None
    right, bottom = left, top
    for x, y in iterator:
        if x < left:
            left = x
        elif x > right:
            right = x
        if y < top:
            top = y
        elif y > bottom:
            bottom = y
    return left, top, right, bottom


__all__ = ["PointLike", "point_bounds"]
