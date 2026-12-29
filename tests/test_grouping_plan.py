"""Group plans preserve selection order while absorbing overlapping groups."""

import pytest

from chemvas.domain.document import Bond
from chemvas.domain.document.groups import SceneGroup
from chemvas.features.groups import (
    group_extensions,
    grouping_plan,
    restored_groups,
    snapshot_groups,
)


def test_grouping_preserves_first_occurrence_across_absorption_rounds():
    groups = {
        9: SceneGroup({1}, [40, 10]),
        4: SceneGroup({3}, [30, 20]),
        2: SceneGroup({2}, [50, 60]),
    }
    # The first group brings in atom 1, which reaches the group of atom 2.
    plan = grouping_plan(groups, [Bond(1, 2)], set(), [10, 20])
    assert plan is not None
    assert plan.atom_ids == {1, 2, 3}
    assert plan.item_ids == [10, 20, 30, 40, 50, 60]
    assert plan.absorbed == [2, 4, 9]
    assert groups[9].item_ids == [40, 10]


def test_regrouping_a_subset_of_one_whole_group_is_a_noop():
    group = SceneGroup({1, 2}, [20, 10, 30])
    assert grouping_plan({1: group}, [Bond(1, 2)], {1}, [30, 20]) is None


def test_annotation_only_grouping_never_scans_bonds():
    class UnrelatedBonds:
        def __iter__(self):
            raise AssertionError("annotation grouping scanned the molecule graph")

    plan = grouping_plan(
        {1: SceneGroup(set(), [1, 2])}, UnrelatedBonds(), set(), [2, 3]
    )
    assert plan is not None
    assert plan.item_ids == [2, 3, 1]


def test_annotation_absorption_reuses_one_bond_iterator():
    groups = {1: SceneGroup({1}, [10]), 2: SceneGroup({2, 3}, [20])}
    plan = grouping_plan(groups, iter([Bond(1, 2), Bond(3, 4)]), set(), [10])
    assert plan is not None
    assert plan.atom_ids == {1, 2, 3, 4}
    assert plan.absorbed == [1, 2]


def test_molecule_counts_as_one_object_regardless_of_selected_atoms():
    bonds = [Bond(1, 2), Bond(2, 3)]
    with pytest.raises(ValueError, match="at least two objects"):
        grouping_plan({}, bonds, {1, 3}, [])
    plan = grouping_plan({}, bonds, {1, 4}, [])
    assert plan is not None
    assert plan.atom_ids == {1, 2, 3, 4}


def test_group_extensions_combine_disconnected_changes_without_mutating_owners():
    groups = {7: SceneGroup({1, 3}), 2: SceneGroup({5}), 4: SceneGroup({7, 8})}
    bonds = [Bond(1, 2), Bond(3, 4), Bond(5, 6), Bond(7, 8), None]
    updates = group_extensions(groups, bonds, [3, 1, 2, 0, 1, 4])
    assert list(updates) == [2, 7]
    assert updates == {2: {5, 6}, 7: {1, 2, 3, 4}}
    assert groups[7].atom_ids == {1, 3}


def test_deleted_bonds_do_not_trigger_a_graph_scan():
    class IndexedBonds(list):
        def __iter__(self):
            raise AssertionError("deleted bond triggered a graph scan")

    assert group_extensions({1: SceneGroup({1})}, IndexedBonds([None]), [0]) == {}


def test_group_round_trip_uses_indexed_atoms_and_accepts_one_shot_iterables():
    class IndexedAtoms(dict):
        def __iter__(self):
            raise AssertionError("group persistence scanned all atoms")

    groups = {1: SceneGroup({1, 3}, [10, 20]), 2: SceneGroup({1, 2}, [20, 30])}
    refs = {10: ("notes", 0), 20: ("notes", 1)}
    for atoms in (IndexedAtoms.fromkeys([1, 2]), iter([1, 2])):
        saved = snapshot_groups(groups, atoms, refs)
        assert saved == [
            {"atoms": [1], "items": [["notes", 0], ["notes", 1]]},
            {"atoms": [2], "items": []},
        ]
    for atoms in (IndexedAtoms.fromkeys([1, 2]), iter([1, 2])):
        assert restored_groups(saved, atoms, {"notes": [11, 22]}) == [
            SceneGroup({1}, [11, 22]),
            SceneGroup({2}, []),
        ]
