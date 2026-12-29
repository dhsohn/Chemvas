"""Group plans preserve selection order while absorbing overlapping groups."""

from chemvas.domain.document import Bond
from chemvas.domain.document.groups import SceneGroup
from chemvas.features.groups import grouping_plan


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
