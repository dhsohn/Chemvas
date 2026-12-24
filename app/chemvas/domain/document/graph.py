from __future__ import annotations

import math
import statistics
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


def _acyclic_or_small_ring_bonds(
    pairs: list[tuple[int, int]],
) -> set[tuple[int, int]]:
    """Classify edges with one iterative bridge search and a union-find pass."""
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

    # Edges left after removing bridges form ring systems. An isolated ring
    # has as many edges as atoms.
    root_of = {atom_id: atom_id for atom_id in adjacency}

    def find(atom_id: int) -> int:
        while root_of[atom_id] != atom_id:
            root_of[atom_id] = root_of[root_of[atom_id]]
            atom_id = root_of[atom_id]
        return atom_id

    for index, (a, b) in enumerate(pairs):
        if index not in bridges:
            root_of[find(a)] = find(b)
    edge_count: dict[int, int] = {}
    atom_count: dict[int, set[int]] = {}
    for index, (a, b) in enumerate(pairs):
        if index not in bridges:
            system = find(a)
            edge_count[system] = edge_count.get(system, 0) + 1
            atom_count.setdefault(system, set()).update((a, b))
    judged = set()
    for index, pair in enumerate(pairs):
        if index in bridges:
            judged.add(pair)
            continue
        system = find(pair[0])
        atoms = len(atom_count[system])
        if edge_count[system] == atoms <= _JUDGED_RING_ATOMS:
            judged.add(pair)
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
