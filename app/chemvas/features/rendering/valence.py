"""Conservative editor warnings for ordinary, explicitly drawn bonds.

This is a drawing aid, not a chemical validity gate. Aliases, radicals,
unsupported charge states, hypervalent elements and partial bonds are unassessed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from chemvas.domain.document import MoleculeModel

_LIMITS = {
    "H": {0: 1},
    "B": {0: 3, -1: 4},
    "C": {0: 4, -1: 3, 1: 3},
    "N": {0: 3, -1: 2, 1: 4},
    "O": {0: 2, -1: 1, 1: 3},
    "F": {0: 1, -1: 0},
}
_COVALENT_NEIGHBORS = frozenset(
    {"H", "B", "C", "N", "O", "F", "Si", "P", "S", "Cl", "Ge", "As", "Se", "Br", "I"}
)


class ValenceWarningCache:
    """One derived result, checked against the model's actual chemical values.

    The mutable model also changes through undo and exact rollback. Its graph
    index version does not cover element/charge edits, so it cannot validate
    these warnings. Reading a lightweight key still costs O(atoms + bonds),
    but avoids rebuilding valence totals and classifying the graph on repaint.
    Coordinates, colours and labels do not affect the policy.
    """

    def __init__(self) -> None:
        self._signature: tuple[object, ...] | None = None
        self._warnings: frozenset[int] = frozenset()

    def warnings_for(self, model: MoleculeModel) -> frozenset[int]:
        signature = (
            tuple((atom_id, atom.element) for atom_id, atom in model.atoms.items()),
            tuple(
                (bond.a, bond.b, bond.order, "dotted" in bond.style)
                for bond in model.bonds
                if bond is not None
            ),
            tuple(
                (
                    atom_id,
                    values.get("formal_charge", 0),
                    values.get("radical_electrons", 0),
                )
                for atom_id, values in model.atom_annotations.items()
            ),
        )
        if signature != self._signature:
            warnings = frozenset(overvalent_atom_ids(model))
            # Publish together only after a successful calculation.
            self._signature, self._warnings = signature, warnings
        return self._warnings


def overvalent_atom_ids(model: MoleculeModel) -> set[int]:
    remaining: dict[int, int] = {}
    unsupported: set[int] = set()
    for atom_id, atom in model.atoms.items():
        if atom.element not in _COVALENT_NEIGHBORS:
            unsupported.add(atom_id)
            continue
        limits = _LIMITS.get(atom.element)
        if limits is None:
            continue
        annotation = model.atom_annotations.get(atom_id)
        if annotation and annotation.get("radical_electrons", 0):
            continue
        charge = annotation.get("formal_charge", 0) if annotation else 0
        limit = limits.get(charge)
        if limit is not None:
            remaining[atom_id] = limit

    for bond in model.bonds:
        if bond is None:
            continue
        if "dotted" in bond.style or bond.a in unsupported or bond.b in unsupported:
            # Exclude just these endpoints, even if later bonds are ordinary.
            remaining.pop(bond.a, None)
            remaining.pop(bond.b, None)
            continue
        for atom_id in (bond.a, bond.b):
            if atom_id in remaining:
                remaining[atom_id] -= bond.order
    return {atom_id for atom_id, available in remaining.items() if available < 0}
