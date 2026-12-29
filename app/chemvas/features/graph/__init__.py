"""Derived graph state and the pure operations on its indexes.

Pure here means unwired, not side-effect-free: importing this package pulls in
no Qt and no drawing surface, directly or transitively, and the bonds it reads
arrive as the sequences and ``bond_for_id`` callables its callers hand in. It
names no document type of its own, though ``algorithms`` brings the document
package into the import closure. Writing is ordinary -- ``ensure_*`` and
``add_*`` add keys to the index mapping they are given, and ``remove_*``
mutates the sets stored in it, all in place.

``cached_bond_in_cycle`` is the one operation handed the whole
``CanvasGraphState`` rather than a single index, and the one that writes a
cache on it. An entry in ``bond_cycle_cache`` is fresh only for the
``graph_version`` stored beside it, so the two have to arrive together;
separate arguments would let a caller pair a cache with a version that is not
its own.

Consistency contract (shared by every consumer):

- The indexes are derived state; the bond list on the model is the truth.
- Read helpers use populated index entries as the fast path. Missing or empty
  entries fall back to scanning the model because they cannot prove absence.
- A missing or empty entry means the index may never have learned about that
  atom, so it cannot prove that no model bond exists.
- ``CanvasGraphService`` repairs stale derived indexes when a read path finds
  model truth that the index missed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from chemvas.domain.document import Bond
from chemvas.features.graph.algorithms import (
    adjacency_for_bonds,
    axis_from_rotation_hint_policy,
    connected_components_for_nodes,
    edge_has_reachable_alternative_path,
    find_rings,
    preferred_rotation_side_for_bond_policy,
    reachable_component_without_edge,
    reachable_from,
    selected_ring_cycles,
)

if TYPE_CHECKING:
    from collections.abc import (
        Callable,
        Collection,
        Iterable,
        Mapping,
        MutableMapping,
        Sequence,
    )

    from chemvas.domain.document import MoleculeModel
    from chemvas.features.graph.algorithms import BondLike


@dataclass(slots=True, kw_only=True)
class CanvasGraphState:
    atom_neighbors: dict[int, set[int]] = field(default_factory=dict)
    atom_bond_ids: dict[int, set[int]] = field(default_factory=dict)
    graph_version: int = 0
    selection_component_cache_signature: tuple[frozenset[int], int] | None = None
    selection_component_cache: list[set[int]] = field(default_factory=list)
    bond_cycle_cache: dict[int, tuple[int, bool]] = field(default_factory=dict)

    def bump_version(self) -> None:
        self.graph_version += 1
        self.selection_component_cache_signature = None

    def reset(self) -> None:
        self.atom_neighbors = {}
        self.atom_bond_ids = {}
        self.graph_version = 0
        self.selection_component_cache_signature = None
        self.selection_component_cache = []
        self.bond_cycle_cache = {}


def connected_atom_unit_vectors(
    model: MoleculeModel, atom_id: int
) -> list[tuple[float, float]]:
    atom = model.atoms.get(atom_id)
    if atom is None:
        return []
    vectors = []
    for bond in model.bonds:
        if bond is None or (bond.a != atom_id and bond.b != atom_id):
            continue
        other = model.atoms.get(bond.b if bond.a == atom_id else bond.a)
        if other is None:
            continue
        dx, dy = other.x - atom.x, other.y - atom.y
        length = math.hypot(dx, dy)
        if length > 1e-9:
            vectors.append((dx / length, dy / length))
    return vectors


def build_ring_edge_index(
    atom_ids: Collection[int],
    bonds: Iterable[Bond | None],
) -> dict[tuple[int, int], list[int]]:
    """The scene's canonical topology order, preferring rings of full bonds.

    Dotted partial bonds (e.g. forming bonds in a transition state) can close a
    pseudo-ring through an aromatic edge; that edge still belongs to its ring of
    full bonds, so its inward double bond keeps facing the benzene centre.
    """
    live = [
        edge
        for edge in bonds
        if edge is not None and edge.a in atom_ids and edge.b in atom_ids
    ]
    topology = {(min(edge.a, edge.b), max(edge.a, edge.b)) for edge in live}
    partial = {
        (min(edge.a, edge.b), max(edge.a, edge.b))
        for edge in live
        if edge.style == "dotted"
    }
    rings = find_rings(Bond(a, b) for a, b in sorted(topology))
    by_edge: dict[tuple[int, int], list[int]] = {}
    partial_counts: dict[tuple[int, int], int] = {}
    for ring in rings:
        edges = [
            (min(a, b), max(a, b))
            for a, b in zip(ring, [*ring[1:], ring[0]], strict=True)
        ]
        count = sum(edge in partial for edge in edges)
        for edge in edges:
            if edge not in by_edge or count < partial_counts[edge]:
                by_edge[edge], partial_counts[edge] = list(ring), count
    return by_edge


def ring_atom_ids_for_bond(
    bond: BondLike,
    preferred_rings: Iterable[Sequence[int]],
    topology: Mapping[tuple[int, int], list[int]],
) -> list[int] | None:
    """Prefer the first live document ring; fall back to cached graph topology."""
    a, b = bond.a, bond.b
    for atom_ids in preferred_rings:
        for index, atom_id in enumerate(atom_ids):
            if atom_id == a and (
                atom_ids[index - 1] == b or atom_ids[(index + 1) % len(atom_ids)] == b
            ):
                return list(atom_ids)
    return topology.get((min(a, b), max(a, b)))


def ensure_neighbor_entry(
    atom_neighbors: MutableMapping[int, set[int]],
    atom_id: int,
) -> None:
    atom_neighbors.setdefault(atom_id, set())


def ensure_bond_index_entry(
    atom_bond_ids: MutableMapping[int, set[int]],
    atom_id: int,
) -> None:
    atom_bond_ids.setdefault(atom_id, set())


def add_neighbor_edge(
    atom_neighbors: MutableMapping[int, set[int]],
    a_id: int,
    b_id: int,
) -> None:
    atom_neighbors.setdefault(a_id, set()).add(b_id)
    atom_neighbors.setdefault(b_id, set()).add(a_id)


def remove_neighbor_edge(
    atom_neighbors: MutableMapping[int, set[int]],
    a_id: int,
    b_id: int,
) -> bool:
    changed = False
    neighbors_a = atom_neighbors.get(a_id)
    if neighbors_a is not None and b_id in neighbors_a:
        neighbors_a.remove(b_id)
        changed = True
    neighbors_b = atom_neighbors.get(b_id)
    if neighbors_b is not None and a_id in neighbors_b:
        neighbors_b.remove(a_id)
        changed = True
    return changed


def add_bond_to_atom_index(
    atom_bond_ids: MutableMapping[int, set[int]],
    bond_id: int,
    a_id: int,
    b_id: int,
) -> None:
    atom_bond_ids.setdefault(a_id, set()).add(bond_id)
    atom_bond_ids.setdefault(b_id, set()).add(bond_id)


def remove_bond_from_atom_index(
    atom_bond_ids: MutableMapping[int, set[int]],
    bond_id: int,
    a_id: int,
    b_id: int,
) -> None:
    bonds_a = atom_bond_ids.get(a_id)
    if bonds_a is not None:
        bonds_a.discard(bond_id)
    bonds_b = atom_bond_ids.get(b_id)
    if bonds_b is not None:
        bonds_b.discard(bond_id)


def bond_matches_atoms(bond: BondLike | None, a_id: int, b_id: int) -> bool:
    if bond is None:
        return False
    return (bond.a == a_id and bond.b == b_id) or (bond.a == b_id and bond.b == a_id)


def first_matching_bond_id(
    bonds: Iterable[BondLike | None],
    a_id: int,
    b_id: int,
    *,
    skip_bond_id: int | None = None,
) -> int | None:
    for bond_id, bond in enumerate(bonds):
        if skip_bond_id is not None and bond_id == skip_bond_id:
            continue
        if bond_matches_atoms(bond, a_id, b_id):
            return bond_id
    return None


def bond_id_between_indexed_atoms(
    atom_bond_ids: MutableMapping[int, set[int]],
    bonds: Iterable[BondLike | None],
    a_id: int,
    b_id: int,
    *,
    bond_for_id: Callable[[int], BondLike | None],
    skip_bond_id: int | None = None,
    scan_index_misses: bool = False,
) -> int | None:
    if a_id == b_id:
        return None

    bonds_a = atom_bond_ids.get(a_id)
    bonds_b = atom_bond_ids.get(b_id)
    if bonds_a and bonds_b:
        shared = bonds_a & bonds_b
        if skip_bond_id is not None:
            shared.discard(skip_bond_id)
        if not shared and not scan_index_misses:
            return None
        # Parallel bonds must resolve to the lowest valid ID.
        for bond_id in sorted(shared) if len(shared) > 1 else shared:
            if bond_matches_atoms(bond_for_id(bond_id), a_id, b_id):
                return bond_id

    # Missing, empty or stale entries cannot prove absence. Check the model.
    return first_matching_bond_id(bonds, a_id, b_id, skip_bond_id=skip_bond_id)


def build_bond_adjacency_index(
    atom_ids: Iterable[int],
    bonds: Iterable[BondLike | None],
) -> tuple[dict[int, set[int]], dict[int, set[int]]]:
    atom_neighbors: dict[int, set[int]] = {atom_id: set() for atom_id in atom_ids}
    atom_bond_ids: dict[int, set[int]] = {atom_id: set() for atom_id in atom_neighbors}
    for bond_id, bond in enumerate(bonds):
        if bond is None:
            continue
        for endpoint, other in ((bond.a, bond.b), (bond.b, bond.a)):
            if endpoint not in atom_neighbors:
                atom_neighbors[endpoint] = set()
                atom_bond_ids[endpoint] = set()
            atom_neighbors[endpoint].add(other)
            atom_bond_ids[endpoint].add(bond_id)
    return atom_neighbors, atom_bond_ids


def _candidate_bond_ids(
    atom_ids: set[int],
    atom_bond_ids: Mapping[int, set[int]],
    bonds: Sequence[BondLike | None],
) -> set[int]:
    bond_ids: set[int] = set()
    # Atoms with missing or empty index entries get a scan fallback, mirroring
    # bond_id_between_indexed_atoms: those entries cannot prove that no model
    # bond exists.
    scan_atom_ids: set[int] = set()
    for atom_id in atom_ids:
        indexed = atom_bond_ids.get(atom_id)
        if indexed:
            bond_ids.update(indexed)
        else:
            scan_atom_ids.add(atom_id)
    if scan_atom_ids:
        for bond_id, bond in enumerate(bonds):
            if bond is None:
                continue
            if bond.a in scan_atom_ids or bond.b in scan_atom_ids:
                bond_ids.add(bond_id)
    return bond_ids


def _classify_bonds(
    atom_ids: set[int],
    bond_ids: set[int],
    bond_for_id: Callable[[int], BondLike | None],
    *,
    junctions: set[int] | None = None,
) -> tuple[set[int], set[int]]:
    internal: set[int] = set()
    boundary: set[int] = set()
    for bond_id in bond_ids:
        bond = bond_for_id(bond_id)
        if bond is None:
            continue
        a_in = bond.a in atom_ids
        b_in = bond.b in atom_ids
        if a_in and b_in:
            internal.add(bond_id)
        elif a_in or b_in:
            boundary.add(bond_id)
            if junctions is not None:
                junctions.update((bond.a, bond.b))
    return internal, boundary


def bond_sets_for_atom_ids(
    atom_ids: set[int],
    atom_bond_ids: MutableMapping[int, set[int]],
    bonds: Sequence[BondLike | None],
    *,
    bond_for_id: Callable[[int], BondLike | None],
) -> tuple[set[int], set[int]]:
    candidates = _candidate_bond_ids(atom_ids, atom_bond_ids, bonds)
    return _classify_bonds(atom_ids, candidates, bond_for_id)


def geometry_bond_sets_for_atom_ids(
    atom_ids: set[int],
    atom_bond_ids: MutableMapping[int, set[int]],
    bonds: Sequence[BondLike | None],
    *,
    bond_for_id: Callable[[int], BondLike | None],
) -> tuple[set[int], set[int]]:
    """Separate rigid edges from joins affected at either boundary endpoint."""
    junctions: set[int] = set()
    internal, dependent = _classify_bonds(
        atom_ids,
        _candidate_bond_ids(atom_ids, atom_bond_ids, bonds),
        bond_for_id,
        junctions=junctions,
    )
    if not junctions:
        return internal, dependent

    adjacent = _candidate_bond_ids(junctions, atom_bond_ids, bonds)
    adjacent.difference_update(dependent)
    for bond_id in adjacent:
        bond = bond_for_id(bond_id)
        if bond is not None and (bond.a in junctions or bond.b in junctions):
            dependent.add(bond_id)
            internal.discard(bond_id)
    return internal, dependent


def has_indexed_parallel_bond(
    atom_bond_ids: Mapping[int, set[int]], bond: BondLike, bond_id: int
) -> bool:
    """A parallel bond keeps the endpoints connected when this bond is skipped."""
    first = atom_bond_ids.get(bond.a)
    second = atom_bond_ids.get(bond.b)
    if not first or not second:
        return False
    if len(first) > len(second):
        first, second = second, first
    for other_id in first:
        if other_id != bond_id and other_id in second:
            return True
    return False


def cached_bond_in_cycle(
    graph: CanvasGraphState,
    bond_id: int,
    bond_for_id: Callable[[int], BondLike | None],
) -> bool:
    """Whether ``bond_id`` lies on a cycle, memoized against ``graph_version``.

    This is the only writer of ``graph.bond_cycle_cache``. The graph service
    and the rotation planarity helpers both route here, so one entry cannot be
    written under one notion of freshness and read under another.
    """

    cached = graph.bond_cycle_cache.get(bond_id)
    if cached is not None and cached[0] == graph.graph_version:
        return cached[1]
    bond = bond_for_id(bond_id)
    if bond is None:
        graph.bond_cycle_cache[bond_id] = (graph.graph_version, False)
        return False
    has_alt_between = has_indexed_parallel_bond(graph.atom_bond_ids, bond, bond_id)
    if not has_alt_between and (
        len(graph.atom_neighbors.get(bond.a, ())) < 2
        or len(graph.atom_neighbors.get(bond.b, ())) < 2
    ):
        in_cycle = False
    else:
        in_cycle = edge_has_reachable_alternative_path(
            bond.a,
            bond.b,
            graph.atom_neighbors,
            skip_direct_edge=not has_alt_between,
        )
    graph.bond_cycle_cache[bond_id] = (graph.graph_version, in_cycle)
    return in_cycle


__all__ = [
    "CanvasGraphState",
    "add_bond_to_atom_index",
    "add_neighbor_edge",
    "adjacency_for_bonds",
    "axis_from_rotation_hint_policy",
    "bond_id_between_indexed_atoms",
    "bond_matches_atoms",
    "bond_sets_for_atom_ids",
    "build_bond_adjacency_index",
    "build_ring_edge_index",
    "cached_bond_in_cycle",
    "connected_atom_unit_vectors",
    "connected_components_for_nodes",
    "edge_has_reachable_alternative_path",
    "ensure_bond_index_entry",
    "ensure_neighbor_entry",
    "find_rings",
    "first_matching_bond_id",
    "geometry_bond_sets_for_atom_ids",
    "has_indexed_parallel_bond",
    "preferred_rotation_side_for_bond_policy",
    "reachable_component_without_edge",
    "reachable_from",
    "remove_bond_from_atom_index",
    "remove_neighbor_edge",
    "ring_atom_ids_for_bond",
    "selected_ring_cycles",
]
