from __future__ import annotations

import math
import statistics
from collections import Counter
from typing import TYPE_CHECKING

from .state_values import bond_pair_key

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .model import MoleculeModel

# Calibrated in ADR 0095: a median of fewer bonds is moved by one outlier,
# Chemvas boat templates span 0.59-1.44 and RDKit acyclic or small-ring
# bonds in the measured set stay within 0.73-1.47 of their median.
UNEVEN_MIN_BONDS = 5
UNEVEN_SHORT_RATIO = 0.4
UNEVEN_LONG_RATIO = 2.0
_JUDGED_RING_ATOMS = 8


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


def _find_root(parents: dict[int, int], atom_id: int) -> int:
    while parents[atom_id] != atom_id:
        parents[atom_id] = parents[parents[atom_id]]
        atom_id = parents[atom_id]
    return atom_id


def _join_atoms(parents: dict[int, int], a: int, b: int) -> None:
    first = _find_root(parents, a)
    second = _find_root(parents, b)
    if first < second:
        parents[second] = first
    elif first > second:
        parents[first] = second


def connected_atom_components(
    atom_ids: Iterable[int],
    bond_pairs: Iterable[tuple[int, int]],
) -> tuple[tuple[int, ...], ...]:
    """Return complete atom components in stable minimum-atom order."""
    parents = {atom_id: atom_id for atom_id in atom_ids}
    for a, b in bond_pairs:
        if a in parents and b in parents:
            _join_atoms(parents, a, b)

    # Inserting atoms in order also orders the groups by their smallest member.
    groups: dict[int, list[int]] = {}
    for atom_id in sorted(parents):
        root = _find_root(parents, atom_id)
        groups.setdefault(root, []).append(atom_id)
    return tuple(tuple(group) for group in groups.values())


def uneven_bond_lengths(
    model: MoleculeModel, *, exempt_atoms: Iterable[int] = ()
) -> list[tuple[int, int, float, float]]:
    """Return ``(a, b, ratio, median)`` for bonds far from their structure's median.

    Ordinary bonds are non-dotted bonds of positive length. Each structure,
    connected by ordinary bonds, is compared with its own median so that two
    molecules drawn at different scales are not compared with each other.
    Only acyclic bonds and bonds of an isolated ring of up to eight atoms are
    judged: fused, bridged, spiro and larger rings are often projected with
    deliberately uneven bonds. Structures containing an ``exempt_atoms`` atom,
    such as a perspective projection, are skipped. Work is linear in bonds
    apart from sorting.
    """
    lengths: dict[tuple[int, int], float] = {}
    for bond in model.bonds:
        if bond is None or "dotted" in bond.style:
            continue
        a, b = model.atoms[bond.a], model.atoms[bond.b]
        length = math.hypot(b.x - a.x, b.y - a.y)
        if length > 0.0 and math.isfinite(length):
            lengths[bond_pair_key(bond.a, bond.b)] = length
    if len(lengths) < UNEVEN_MIN_BONDS:
        return []
    judged = _acyclic_or_small_ring_bonds(list(lengths))
    exempt = set(exempt_atoms)
    components = connected_atom_components(
        {atom_id for pair in lengths for atom_id in pair}, lengths
    )
    component_of = {
        atom_id: index
        for index, component in enumerate(components)
        for atom_id in component
    }
    grouped: list[list[tuple[int, int]]] = [[] for _ in components]
    for pair in lengths:
        grouped[component_of[pair[0]]].append(pair)
    found = []
    for component, pairs in zip(components, grouped, strict=True):
        if len(pairs) < UNEVEN_MIN_BONDS or exempt.intersection(component):
            continue
        median = statistics.median(lengths[pair] for pair in pairs)
        for pair in pairs:
            ratio = lengths[pair] / median
            if pair in judged and not (
                UNEVEN_SHORT_RATIO <= ratio <= UNEVEN_LONG_RATIO
            ):
                found.append((pair[0], pair[1], ratio, median))
    return sorted(found)


def _bridge_indices(pairs: list[tuple[int, int]]) -> set[int]:
    """Find bonds outside cycles using an iterative depth-first search."""
    adjacency: dict[int, list[tuple[int, int]]] = {}
    for index, (a, b) in enumerate(pairs):
        adjacency.setdefault(a, []).append((b, index))
        adjacency.setdefault(b, []).append((a, index))
    order: dict[int, int] = {}
    low: dict[int, int] = {}
    bridges: set[int] = set()
    for root in adjacency:
        if root in order:
            continue
        order[root] = low[root] = len(order)
        stack = [(root, -1, iter(adjacency[root]))]
        while stack:
            atom_id, via, edges = stack[-1]
            for neighbor, index in edges:
                if index == via:
                    continue
                if neighbor in order:
                    low[atom_id] = min(low[atom_id], order[neighbor])
                    continue
                order[neighbor] = low[neighbor] = len(order)
                stack.append((neighbor, index, iter(adjacency[neighbor])))
                break
            else:
                stack.pop()
                if stack:
                    parent = stack[-1][0]
                    low[parent] = min(low[parent], low[atom_id])
                    if low[atom_id] > order[parent]:
                        bridges.add(via)

    return bridges


def _acyclic_or_small_ring_bonds(
    pairs: list[tuple[int, int]],
) -> set[tuple[int, int]]:
    bridges = _bridge_indices(pairs)
    if len(bridges) == len(pairs):
        return set(pairs)

    # Removing bridges leaves independent ring systems. Only a single cycle
    # has as many edges as atoms within one such system.
    judged = {pairs[index] for index in bridges}
    ring_edges = [pair for index, pair in enumerate(pairs) if index not in bridges]
    parents = {atom_id: atom_id for pair in ring_edges for atom_id in pair}
    for a, b in ring_edges:
        _join_atoms(parents, a, b)

    atom_counts = Counter(_find_root(parents, atom_id) for atom_id in parents)
    systems: dict[int, list[tuple[int, int]]] = {}
    for pair in ring_edges:
        root = _find_root(parents, pair[0])
        systems.setdefault(root, []).append(pair)
    for root, edges in systems.items():
        if len(edges) == atom_counts[root] <= _JUDGED_RING_ATOMS:
            judged.update(edges)
    return judged


__all__ = [
    "UNEVEN_LONG_RATIO",
    "UNEVEN_MIN_BONDS",
    "UNEVEN_SHORT_RATIO",
    "connected_atom_components",
    "reject_new_zero_length_bonds",
    "uneven_bond_lengths",
    "zero_length_bonds",
]
