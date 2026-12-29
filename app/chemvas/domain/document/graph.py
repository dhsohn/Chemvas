from __future__ import annotations

import math
import statistics
from typing import TYPE_CHECKING

from .state_values import bond_pair_key

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, KeysView

    from .model import MoleculeModel

# Calibrated in ADR 0095: a median of fewer bonds is moved by one outlier,
# Chemvas boat templates span 0.59-1.44 and RDKit acyclic or small-ring
# bonds in the measured set stay within 0.73-1.47 of their median.
UNEVEN_MIN_BONDS = 5
UNEVEN_SHORT_RATIO = 0.4
UNEVEN_LONG_RATIO = 2.0
_JUDGED_RING_ATOMS = 8


def bond_has_zero_length(model: MoleculeModel, a: int, b: int) -> bool:
    """Use exact document coordinates, independent of display offsets."""
    start, end = model.atoms[a], model.atoms[b]
    return (start.x, start.y) == (end.x, end.y)


def zero_length_bonds(model: MoleculeModel) -> set[tuple[int, int]]:
    """Identify collapsed edges by stable, undirected atom IDs."""
    return {
        bond_pair_key(bond.a, bond.b)
        for bond in model.bonds
        if bond is not None and bond_has_zero_length(model, bond.a, bond.b)
    }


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


class AtomComponents[AtomId: (int, str)]:
    """Track connected atoms as bonds arrive, retaining exact document IDs."""

    def __init__(self, atom_ids: Iterable[AtomId]) -> None:
        self._parents: dict[AtomId, AtomId] = {atom_id: atom_id for atom_id in atom_ids}

    @property
    def atom_ids(self) -> KeysView[AtomId]:
        return self._parents.keys()

    def root(self, atom_id: AtomId) -> AtomId:
        """Return the smallest ID in the atom's current component."""
        parents = self._parents
        while parents[atom_id] != atom_id:
            parents[atom_id] = parents[parents[atom_id]]
            atom_id = parents[atom_id]
        return atom_id

    def join(self, a: AtomId, b: AtomId) -> None:
        first = self.root(a)
        second = self.root(b)
        if first < second:
            self._parents[second] = first
        elif first > second:
            self._parents[first] = second


def connected_atom_components(
    atom_ids: Iterable[int],
    bond_pairs: Iterable[tuple[int, int]],
) -> tuple[tuple[int, ...], ...]:
    """Return complete atom components in stable minimum-atom order."""
    components = AtomComponents(atom_ids)
    live = components.atom_ids
    for a, b in bond_pairs:
        if a in live and b in live:
            components.join(a, b)

    # Inserting atoms in order also orders the groups by their smallest member.
    groups: dict[int, list[int]] = {}
    for atom_id in sorted(live):
        root = components.root(atom_id)
        groups.setdefault(root, []).append(atom_id)
    return tuple(tuple(group) for group in groups.values())


def model_atom_components(model: MoleculeModel) -> tuple[tuple[int, ...], ...]:
    """Group live atoms without materializing a separate set of bond pairs."""
    return connected_atom_components(
        model.atoms,
        ((bond.a, bond.b) for bond in model.bonds if bond is not None),
    )


def _bond_components(
    pairs: Collection[tuple[int, int]],
) -> Iterable[list[tuple[int, int]]]:
    """Group edges by connectivity without sorting or including isolated atoms."""
    components = AtomComponents(atom_id for pair in pairs for atom_id in pair)
    for a, b in pairs:
        components.join(a, b)
    groups: dict[int, list[tuple[int, int]]] = {}
    for pair in pairs:
        root = components.root(pair[0])
        groups.setdefault(root, []).append(pair)
    return groups.values()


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
    exempt = set(exempt_atoms)
    # Every component median lies between these extremes unless averaging
    # the middle two values overflows for an even-sized component.
    shortest, longest = min(lengths.values()), max(lengths.values())
    if (
        math.isfinite(longest + longest)
        and shortest / longest >= UNEVEN_SHORT_RATIO
        and longest / shortest <= UNEVEN_LONG_RATIO
    ):
        return []
    found = []
    for pairs in _bond_components(lengths):
        if len(pairs) < UNEVEN_MIN_BONDS:
            continue
        if exempt and any(a in exempt or b in exempt for a, b in pairs):
            continue
        median = statistics.median(lengths[pair] for pair in pairs)
        # Ring topology matters only if a length falls outside the tolerance.
        judged = None
        for pair in pairs:
            ratio = lengths[pair] / median
            if UNEVEN_SHORT_RATIO <= ratio <= UNEVEN_LONG_RATIO:
                continue
            if judged is None:
                judged = _acyclic_or_small_ring_bonds(pairs)
            if pair in judged:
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
    """Classify one connected component of ordinary bonds."""
    atom_count = len({atom_id for pair in pairs for atom_id in pair})
    if len(pairs) == atom_count - 1:
        # A connected tree has no rings to exclude.
        return set(pairs)
    single_cycle = len(pairs) == atom_count
    if single_cycle and atom_count <= _JUDGED_RING_ATOMS:
        return set(pairs)
    bridges = _bridge_indices(pairs)
    if single_cycle:
        # Every non-bridge edge belongs to the component's only cycle.
        if len(pairs) - len(bridges) <= _JUDGED_RING_ATOMS:
            return set(pairs)
        return {pairs[index] for index in bridges}

    if not bridges:
        # All edges belong to one multi-cycle system.
        return set()

    # Removing bridges leaves independent ring systems. Only a single cycle
    # has as many edges as atoms within one such system.
    judged = {pairs[index] for index in bridges}
    ring_edges = [pair for index, pair in enumerate(pairs) if index not in bridges]
    for edges in _bond_components(ring_edges):
        if len(edges) > _JUDGED_RING_ATOMS:
            continue
        atoms = {atom_id for pair in edges for atom_id in pair}
        if len(edges) == len(atoms):
            judged.update(edges)
    return judged


__all__ = [
    "UNEVEN_LONG_RATIO",
    "UNEVEN_MIN_BONDS",
    "UNEVEN_SHORT_RATIO",
    "AtomComponents",
    "connected_atom_components",
    "model_atom_components",
    "reject_new_zero_length_bonds",
    "uneven_bond_lengths",
    "zero_length_bonds",
]
