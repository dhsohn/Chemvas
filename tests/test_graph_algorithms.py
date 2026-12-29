from itertools import combinations
from types import SimpleNamespace

from chemvas.domain.document import Atom, Bond, MoleculeModel, connected_atom_components
from chemvas.domain.document.graph import uneven_bond_lengths
from chemvas.features.graph import (
    adjacency_for_bonds,
    connected_components_for_nodes,
    edge_has_reachable_alternative_path,
    find_rings,
    reachable_component_without_edge,
    reachable_from,
)


def _bond(a: int, b: int) -> SimpleNamespace:
    return SimpleNamespace(a=a, b=b)


def _components_by_traversal(
    adjacency: dict[int, set[int]],
) -> tuple[tuple[int, ...], ...]:
    remaining = set(adjacency)
    components = []
    while remaining:
        start = min(remaining)
        remaining.remove(start)
        stack = [start]
        members = []
        while stack:
            current = stack.pop()
            members.append(current)
            for neighbor in adjacency[current]:
                if neighbor in remaining:
                    remaining.remove(neighbor)
                    stack.append(neighbor)
        components.append(tuple(sorted(members)))
    return tuple(components)


def test_find_rings_returns_ordered_single_ring_for_simple_cycle() -> None:
    bonds = [
        _bond(0, 1),
        _bond(1, 2),
        _bond(2, 3),
        _bond(3, 4),
        _bond(4, 5),
        _bond(5, 0),
    ]

    rings = find_rings(bonds)

    assert len(rings) == 1
    assert frozenset(rings[0]) == {0, 1, 2, 3, 4, 5}
    # consecutive entries (and wrap-around) must be bonded
    edges = {frozenset((b.a, b.b)) for b in bonds}
    ring = rings[0]
    for index in range(len(ring)):
        assert frozenset((ring[index], ring[(index + 1) % len(ring)])) in edges


def test_find_rings_finds_both_fused_rings_and_ignores_substituents() -> None:
    naphthalene = [
        _bond(0, 1),
        _bond(1, 2),
        _bond(2, 3),
        _bond(3, 4),
        _bond(4, 5),
        _bond(5, 0),
        _bond(5, 6),
        _bond(6, 7),
        _bond(7, 8),
        _bond(8, 9),
        _bond(9, 0),
        _bond(2, 10),  # exocyclic substituent
    ]

    rings = find_rings(naphthalene)

    assert sorted(sorted(r) for r in rings) == [[0, 1, 2, 3, 4, 5], [0, 5, 6, 7, 8, 9]]


def test_find_rings_completes_cycle_basis_when_shortest_candidates_are_dependent() -> (
    None
):
    # The four atoms 1-4 form K4 and atom 0 adds one more triangle on edge
    # 3-4.  One-shortest-path-per-edge can choose dependent candidates here,
    # but the graph's cycle rank is E - V + C = 8 - 5 + 1 = 4.
    bonds = [
        _bond(0, 3),
        _bond(0, 4),
        _bond(1, 2),
        _bond(1, 3),
        _bond(1, 4),
        _bond(2, 3),
        _bond(2, 4),
        _bond(3, 4),
    ]

    rings = find_rings(bonds)

    assert len(rings) == 4
    edges = {frozenset((bond.a, bond.b)) for bond in bonds}
    assert all(
        frozenset((ring[index], ring[(index + 1) % len(ring)])) in edges
        for ring in rings
        for index in range(len(ring))
    )


def test_find_rings_keeps_first_edge_orientation_across_duplicate_and_empty_slots():
    bonds = [
        None,
        _bond(8, 3),
        _bond(2, 3),
        _bond(8, 2),
        _bond(8, 4),
        _bond(4, 3),
        _bond(2, 8),
        _bond(8, 8),
        _bond(3, 8),
        _bond(99, 99),
    ]

    assert find_rings(iter(bonds)) == [[8, 2, 3], [8, 3, 4]]


def test_single_ring_keeps_its_orientation_when_bridge_edges_come_first():
    edges = [(9, 11), (1, 9), (10, 0), (0, 1), (1, 2), (2, 10), (90, 91)]

    assert find_rings(_bond(a, b) for a, b in edges) == [[10, 2, 1, 0]]


def test_disconnected_rings_are_sorted_by_size_then_path_across_components():
    edges = [
        (1, 2),
        (7, 5),
        (2, 3),
        (5, 6),
        (30, 31),
        (3, 4),
        (6, 7),
        (4, 1),
        (12, 11),
        (11, 13),
        (13, 12),
    ]
    assert find_rings(_bond(a, b) for a, b in edges) == [
        [7, 6, 5],
        [12, 13, 11],
        [1, 4, 3, 2],
    ]


def test_find_rings_accepts_single_pass_bond_iterables() -> None:
    bonds = (_bond(a, b) for a, b in ((0, 1), (1, 2), (2, 0)))

    rings = find_rings(bonds)

    assert len(rings) == 1
    assert frozenset(rings[0]) == {0, 1, 2}


def test_find_rings_returns_empty_for_acyclic_graph() -> None:
    assert find_rings([_bond(0, 1), _bond(1, 2), _bond(2, 3)]) == []
    assert find_rings([]) == []


def test_connected_components_for_nodes_filters_to_requested_atom_ids() -> None:
    adjacency = {
        1: {2},
        2: {1, 3},
        3: {2},
        4: {5},
        5: {4},
    }

    components = connected_components_for_nodes({1, 2, 4, 9}, adjacency)

    assert components == [{1, 2}, {4}, {9}]


def test_domain_and_ui_components_match_every_undirected_graph_through_five_nodes() -> (
    None
):
    for node_count in range(6):
        nodes = tuple(range(node_count))
        possible_edges = tuple(combinations(nodes, 2))
        for mask in range(1 << len(possible_edges)):
            edges = tuple(
                edge for index, edge in enumerate(possible_edges) if mask & (1 << index)
            )
            adjacency = {node: set() for node in nodes}
            for first, second in edges:
                adjacency[first].add(second)
                adjacency[second].add(first)

            expected = _components_by_traversal(adjacency)
            canonical = connected_atom_components(reversed(nodes), reversed(edges))
            ui_components = connected_components_for_nodes(set(nodes), adjacency)

            assert canonical == expected
            assert (
                tuple(tuple(sorted(component)) for component in ui_components)
                == expected
            )


def test_reachability_helpers_can_skip_one_direct_edge() -> None:
    adjacency = {
        1: {2, 3},
        2: {1, 4},
        3: {1, 4},
        4: {2, 3},
    }

    assert reachable_component_without_edge(1, adjacency, blocked_edge=(1, 2)) == {
        1,
        2,
        3,
        4,
    }
    assert reachable_component_without_edge(
        1, {1: {2}, 2: {1}}, blocked_edge=(1, 2)
    ) == {1}
    assert edge_has_reachable_alternative_path(1, 2, adjacency, skip_direct_edge=True)
    assert edge_has_reachable_alternative_path(1, 2, adjacency, skip_direct_edge=False)
    assert not edge_has_reachable_alternative_path(
        1, 2, {1: {2}, 2: {1}}, skip_direct_edge=True
    )


def test_blocked_edge_is_undirected_even_when_neither_endpoint_is_the_seed():
    adjacency = {1: {2}, 2: {1, 3}, 3: {2, 4}, 4: {3}}
    for edge in ((2, 3), (3, 2)):
        assert reachable_component_without_edge(1, adjacency, blocked_edge=edge) == {
            1,
            2,
        }
        assert reachable_component_without_edge(4, adjacency, blocked_edge=edge) == {
            3,
            4,
        }


def test_adjacency_for_bonds_and_reachable_from_ignore_empty_bond_slots() -> None:
    bonds = [
        SimpleNamespace(a=1, b=2),
        None,
        SimpleNamespace(a=3, b=4),
        SimpleNamespace(a=4, b=5),
    ]

    adjacency = adjacency_for_bonds(bonds)

    assert adjacency == {1: {2}, 2: {1}, 3: {4}, 4: {3, 5}, 5: {4}}
    assert reachable_from({3}, adjacency) == {3, 4, 5}
    assert reachable_from(set(), adjacency) == set()


def test_length_check_distinguishes_ring_systems_on_opposite_sides_of_a_bridge():
    # Both squares have one displaced corner. A diagonal makes only the first
    # one a fused system. The long connecting edge is itself a bridge.
    atoms = {
        start + index: Atom("C", x + offset, y)
        for start, offset in ((0, 0), (4, 10))
        for index, (x, y) in enumerate(((0, 0), (1, 0), (1, 1), (0, 4)))
    }
    bonds = [Bond(start + i, start + (i + 1) % 4) for start in (0, 4) for i in range(4)]
    atoms[8] = Atom("C", -1, 0)  # A unit tail keeps the median at sqrt(2).
    model = MoleculeModel(
        atoms=atoms, bonds=[*bonds, Bond(0, 2), Bond(1, 4), Bond(0, 8)]
    )

    assert [(a, b) for a, b, _, _ in uneven_bond_lengths(model)] == [
        (1, 4),
        (4, 7),
        (6, 7),
    ]


def test_length_check_uses_each_components_scale_and_exempts_the_whole_component():
    atoms = {}
    bonds = []
    for start, scale in ((20, 10.0), (0, 1.0)):
        for i, x in enumerate((0, 1, 2, 3, 4, 7)):
            atoms[start + i] = Atom("C", x * scale, start)
        bonds.extend(Bond(start + i, start + i + 1) for i in range(5))
    model = MoleculeModel(atoms=atoms, bonds=bonds)

    assert uneven_bond_lengths(model) == [(4, 5, 3.0, 1.0), (24, 25, 3.0, 10.0)]
    assert uneven_bond_lengths(model, exempt_atoms=iter([0])) == [(24, 25, 3.0, 10.0)]


def test_uniform_length_range_skips_component_grouping(monkeypatch):
    from chemvas.domain.document import graph

    def unexpected_grouping(*args):
        raise AssertionError("Every possible length ratio is within tolerance")

    monkeypatch.setattr(graph, "_bond_components", unexpected_grouping)
    model = MoleculeModel(
        atoms={i: Atom("C", x, 0) for i, x in enumerate((0, 1, 2, 3, 4, 6))},
        bonds=[Bond(i, i + 1) for i in range(5)],
    )
    assert uneven_bond_lengths(model) == []


def test_branched_tree_outlier_needs_no_bridge_search(monkeypatch):
    from chemvas.domain.document import graph

    def unexpected_search(*args):
        raise AssertionError("No cycle in a connected tree")

    monkeypatch.setattr(graph, "_bridge_indices", unexpected_search)
    model = MoleculeModel(
        atoms={i: Atom("C", x, 0) for i, x in enumerate((0, 1, 2, 3, 4, 7))},
        bonds=[Bond(0, 1), Bond(1, 2), Bond(2, 3), Bond(2, 4), Bond(4, 5)],
    )
    assert uneven_bond_lengths(model) == [(4, 5, 3.0, 1.0)]


def test_length_check_counts_only_cycle_atoms_for_the_isolated_ring_limit():
    for size in (8, 9):
        atoms = {i: Atom("C", i, 0) for i in range(size)}
        atoms[size] = Atom("C", size + 2, 0)
        model = MoleculeModel(
            atoms=atoms,
            bonds=[Bond(i, i + 1) for i in range(size)] + [Bond(size - 1, 0)],
        )
        expected = [(size - 1, size, 3.0, 1.0)]
        if size == 8:
            expected.insert(0, (0, 7, 7.0, 1.0))
        assert uneven_bond_lengths(model) == expected


def test_spiro_rings_are_one_exempt_system_despite_the_shared_cut_vertex():
    # Each triangle has a short side, but no edge separates the two cycles.
    model = MoleculeModel(
        atoms={i: Atom("C", x, 0) for i, x in enumerate((0, 1, 5, -1, -5))},
        bonds=[Bond(0, 1), Bond(1, 2), Bond(2, 0), Bond(0, 3), Bond(3, 4), Bond(4, 0)],
    )
    assert uneven_bond_lengths(model) == []
