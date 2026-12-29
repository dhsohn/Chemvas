from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QPointF

from chemvas.features.selection import selection_transform_center

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from chemvas.domain.document import Atom


def bounding_box_center_for_atoms(
    atom_ids: Collection[int],
    *,
    atoms: Mapping[int, Atom],
) -> QPointF | None:
    center = selection_transform_center(
        (atom.x, atom.y)
        for atom_id in atom_ids
        if (atom := atoms.get(atom_id)) is not None
    )
    return None if center is None else QPointF(*center)


__all__ = ["bounding_box_center_for_atoms"]
