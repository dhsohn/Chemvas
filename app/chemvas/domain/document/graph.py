from __future__ import annotations

from typing import TYPE_CHECKING

from .state_values import bond_pair_key

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .model import MoleculeModel


def zero_length_bonds(model: MoleculeModel) -> set[tuple[int, int]]:
    """Identify collapsed edges by stable, undirected atom IDs."""
    collapsed = set()
    for bond in model.bonds:
        if bond is None:
            continue
        a, b = model.atoms[bond.a], model.atoms[bond.b]
        if (a.x, a.y) == (b.x, b.y):
            collapsed.add(bond_pair_key(bond.a, bond.b))
    return collapsed


def reject_new_zero_length_bonds(
    model: MoleculeModel, *, existing: set[tuple[int, int]] | None = None
) -> None:
    """Validate only the final automated edit. Existing files stay repairable."""
    collapsed = zero_length_bonds(model)
    if existing:
        collapsed.difference_update(existing)
    if collapsed:
        a, b = min(collapsed)
        raise ValueError(
            f"zero-length bond between atoms {a} and {b}: use distinct coordinates"
        )


def connected_atom_components(
    atom_ids: Iterable[int],
    bond_pairs: Iterable[tuple[int, int]],
) -> tuple[tuple[int, ...], ...]:
    """Return complete atom components in stable minimum-atom order."""

    nodes = set(atom_ids)
    adjacency: dict[int, set[int]] = {atom_id: set() for atom_id in nodes}
    for first, second in bond_pairs:
        if first not in adjacency or second not in adjacency:
            continue
        adjacency[first].add(second)
        adjacency[second].add(first)

    remaining = set(nodes)
    components: list[tuple[int, ...]] = []
    # Sorting seeds once avoids rescanning every remaining atom for each
    # isolated component while retaining the same minimum-atom order.
    for start in sorted(nodes):
        if start not in remaining:
            continue
        stack = [start]
        component: set[int] = set()
        while stack:
            atom_id = stack.pop()
            if atom_id in component:
                continue
            component.add(atom_id)
            stack.extend(adjacency[atom_id] - component)
        remaining -= component
        components.append(tuple(sorted(component)))
    return tuple(components)


__all__ = [
    "connected_atom_components",
    "reject_new_zero_length_bonds",
    "zero_length_bonds",
]
