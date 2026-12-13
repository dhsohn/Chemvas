"""Qt-free placement of the parallel lines of a multiple bond.

Offsets are signed distances along the caller's bond normal, where positive is
the CDXML ``Left`` side. ``separation`` is the gap between adjacent lines. The
native canvas and the export clearance check share this placement; each caller
keeps its own choice of normal and separation.
"""

from __future__ import annotations

# Legacy canvas style stores the base spacing before double-line expansion.
CANVAS_DOUBLE_SPACING_FACTOR = 1.1


def bond_line_offsets(
    line_count: int, separation: float, double_position: str | None = None
) -> tuple[float, ...]:
    """Offsets for one, two or three lines.

    ``double_position`` only places a pair. ``Center`` and ``Right`` are
    honoured; ``Left``, a missing value or an unknown one is the canvas default
    side, ``Left``.
    """
    if line_count == 3:
        return (-separation, 0.0, separation)
    if line_count != 2:
        return (0.0,)
    if double_position == "Center":
        return (-separation / 2.0, separation / 2.0)
    if double_position == "Right":
        return (0.0, -separation)
    return (0.0, separation)
