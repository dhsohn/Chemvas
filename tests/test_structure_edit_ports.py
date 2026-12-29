"""Structure edits run through named ports; only recording needs a canvas."""

import pytest

from chemvas.domain.document import MoleculeModel
from chemvas.ui.molecule.structure_build_committer import (
    StructureBuildCommitter,
    StructureEditPorts,
)


class _Point:
    def __init__(self, x, y):
        self._x, self._y = x, y

    def x(self):
        return self._x

    def y(self):
        return self._y


def _committer():
    model = MoleculeModel()
    calls = []
    ports = StructureEditPorts(
        model=lambda: model,
        bond_length=lambda: 20.0,
        atom_bond_ids=dict,
        add_atom=model.add_atom,
        add_bond=model.add_bond,
        add_bond_graphics=lambda bond_id: calls.append(("graphics", bond_id)),
        update_bond_geometry=lambda bond_id: calls.append(("geometry", bond_id)),
        add_or_update_atom_label=lambda atom_id, text, **kwargs: calls.append(
            ("label", atom_id, text, kwargs)
        ),
        create_ring_fill_item=lambda points, atom_ids: ("fill", tuple(atom_ids)),
        attach_scene_item=lambda item: calls.append(("attach", item)),
    )
    return StructureBuildCommitter(ports), model, calls


def test_ring_edits_use_only_the_ports():
    committer, model, calls = _committer()
    points = [_Point(0, 0), _Point(20, 0), _Point(10, 17)]
    atom_ids = committer.add_ring_from_points(points, ["C", "N", "C"])
    assert len(model.atoms) == 3 and len([b for b in model.bonds if b]) == 3
    assert committer.bond_id_between(atom_ids[0], atom_ids[1]) is not None
    # A point within a fifth of a bond of an existing atom merges into it.
    merge = [(atom_ids[0], 0.0, 0.0)]
    assert committer.add_atom_with_merge(_Point(3, 0), "C", merge) == atom_ids[0]
    assert ("attach", ("fill", tuple(atom_ids))) in calls
    assert ("graphics", 0) in calls
    assert (
        "label",
        atom_ids[1],
        "N",
        {"record": False, "allow_merge": False, "show_carbon": False},
    ) in calls


def test_recording_without_a_canvas_is_refused_by_name():
    committer, _model, _calls = _committer()
    with pytest.raises(RuntimeError, match="records no desktop history"):
        committer.begin_recorded_change()


def test_alternating_ring_reuses_existing_bonds_for_both_orientations():
    committer, model, _calls = _committer()
    ring = [model.add_atom("C", i, 0) for i in range(6)]
    model.add_bond(1, 0, 2)
    model.add_bond(0, model.add_atom("C", 0, 1))
    # The first orientation would add a second double bond at atom 0.
    orders = [1, 2, 1, 2, 1, 2]
    assert committer.resolved_ring_bond_orders(ring, orders) == [2, 1, 2, 1, 2, 1]
    assert orders == [1, 2, 1, 2, 1, 2]


def test_ring_preview_preserves_the_order_of_an_existing_closing_edge():
    committer, model, _calls = _committer()
    ring = [model.add_atom("C", i, 0) for i in range(6)]
    model.add_bond(0, 5, 2)
    assert committer.resolved_ring_bond_orders(ring, None) == [1] * 6
    assert committer.resolved_ring_bond_orders(ring, None, retain_existing=True) == [
        1,
        1,
        1,
        1,
        1,
        2,
    ]


def test_ring_build_checks_only_existing_endpoints_and_skips_repeated_edges():
    committer, model, _calls = _committer()
    for i in range(3):
        model.add_atom("C", i, 0)
    model.add_bond(1, 0, 2)
    checked = []

    def exists(a, b):
        checked.append((a, b))
        return committer.bond_id_between(a, b) is not None

    start = committer.add_missing_ring_bonds(
        [0, 1, 2, 1], [1, 2, 1, 1], first_new_id=2, bond_exists=exists
    )
    assert start == 1
    assert checked == [(0, 1)]
    assert [(b.a, b.b, b.order) for b in model.bonds] == [(1, 0, 2), (1, 2, 2)]
