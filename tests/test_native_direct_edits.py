"""A directly opened native document refuses edits its CDXML save cannot write."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from PyQt6.QtCore import QPointF

from chemvas.features.cdxml_native_writer import update_native_document
from tests.test_mixed_working_paste import views as views
from tests.test_native_clipboard_attributes import _copy
from tests.test_native_structure_clipboard import OMe, _open, _paste
from tests.test_native_structure_growth import _grow

TOOLS = ["draw", "sprout", "acetyl", "benzene", "ring", "template"]
ORIGINS = pytest.mark.parametrize("paste", [False, True], ids=["open", "paste"])

# Hydroxyl ends keep both pieces native through copy and paste.
TWO_FRAGMENTS = (
    b'<CDXML><page id="1" BoundingBox="0 0 400 300">'
    b'<fragment id="2"><n id="3" p="100 100" Element="8" NumHydrogens="1">'
    b'<t p="100 100"><s>OH</s></t></n><n id="4" p="120 100"/>'
    b'<b id="5" B="3" E="4"/></fragment>'
    b'<fragment id="6"><n id="7" p="180 100"/>'
    b'<n id="8" p="200 100" Element="8" NumHydrogens="1">'
    b'<t p="200 100"><s>OH</s></t></n>'
    b'<b id="9" B="7" E="8"/></fragment></page></CDXML>'
)


def _nitrogen(attributes: str) -> bytes:
    return (
        '<CDXML><page id="1" BoundingBox="0 0 400 300"><fragment id="2">'
        '<n id="3" p="100 100"/>'
        f'<n id="4" p="120 100" Element="7" {attributes}><t p="120 100"><s>N</s></t></n>'
        '<b id="5" B="3" E="4"/></fragment></page></CDXML>'
    ).encode()


def _document(views, raw, paste):
    source, target = views
    if paste:
        _open(source, raw)
        assert _paste(target, _copy(source))
    else:
        _open(target, raw)
    return target


def _atom_at_right(view):
    return max(view.model.atoms, key=lambda i: view.model.atoms[i].x)


def _writable(state):
    if "cdxml_source" in state:
        assert update_native_document(state)


class _Probe:
    """The document and both history stacks before an edit."""

    def __init__(self, view):
        self.view = view
        self.session = view.services.canvas_document_session_service
        self.history = view.services.history_service
        self.errors: list[str] = []
        view.runtime_state.callback_state.error = self.errors.append
        self.mark()

    def mark(self):
        self.state = self.session.snapshot_state()
        self.undo = tuple(self.history.state.history)
        self.redo = tuple(self.history.state.redo_stack)

    def refused(self, reason):
        assert len(self.errors) == 1
        assert "Cannot save this" in self.errors[0]
        assert reason in self.errors[0]
        assert self.session.snapshot_state() == self.state
        assert tuple(self.history.state.history) == self.undo
        assert tuple(self.history.state.redo_stack) == self.redo
        _writable(self.state)

    def committed(self):
        """One writable, reversible history entry and no refusal."""
        assert not self.errors
        after = self.session.snapshot_state()
        assert after != self.state
        assert len(self.history.state.history) == len(self.undo) + 1
        _writable(after)
        self.history.undo()
        assert self.session.snapshot_state() == self.state
        self.history.redo()
        assert self.session.snapshot_state() == after


def _relabel(view, atom_id, text):
    view.services.atom_label_service.add_or_update_atom_label(atom_id, text)


def _bond(view, first, second):
    builder = view.services.structure_build_service
    return builder.add_bond_between_points(
        builder.atom_point(first), builder.atom_point(second), "single", 1
    )


@ORIGINS
@pytest.mark.parametrize("tool", TOOLS)
def test_growth_from_contracted_atom_is_refused(views, tool, paste):
    view = _document(views, OMe, paste)
    probe = _Probe(view)

    assert not _grow(view, _atom_at_right(view), tool)

    probe.refused("edit was cancelled")


@pytest.mark.parametrize("tool", TOOLS)
def test_relabelled_contracted_atom_accepts_growth(views, tool):
    view = _document(views, OMe, False)
    atom_id = _atom_at_right(view)
    _relabel(view, atom_id, "N")
    probe = _Probe(view)

    _grow(view, atom_id, tool)

    probe.committed()


def test_contracted_definition_cannot_return_to_a_grown_atom(views, tmp_path):
    view = _document(views, OMe, False)
    atom_id = _atom_at_right(view)
    _relabel(view, atom_id, "N")
    assert _grow(view, atom_id, "sprout") is not None
    probe = _Probe(view)

    _relabel(view, atom_id, "OMe")

    probe.refused("edit was cancelled")


@pytest.mark.parametrize("tool", TOOLS)
def test_direct_growth_rolls_back_unrepresentable_stacking(views, tool):
    view = _document(views, _nitrogen(""), False)
    probe = _Probe(view)

    with patch(
        "chemvas.ui.export.cdxml_document_writer.prepare_native_page",
        side_effect=ValueError("unrepresentable paint order"),
    ) as check:
        _grow(view, _atom_at_right(view), tool)

    check.assert_called_once()
    probe.refused("unrepresentable paint order")


@ORIGINS
def test_bond_between_fragments_is_refused(views, paste):
    view = _document(views, TWO_FRAGMENTS, paste)
    by_x = sorted(view.model.atoms, key=lambda i: view.model.atoms[i].x)
    probe = _Probe(view)

    assert not _bond(view, by_x[1], by_x[2])

    probe.refused("two native fragments")


@ORIGINS
def test_bridge_through_a_new_atom_is_refused(views, paste):
    view = _document(views, TWO_FRAGMENTS, paste)
    by_x = sorted(view.model.atoms, key=lambda i: view.model.atoms[i].x)
    builder = view.services.structure_build_service
    start = builder.atom_point(by_x[1])
    middle = (start + builder.atom_point(by_x[2])) / 2 + QPointF(0, -30)
    assert builder.add_bond_between_points(start, middle, "single", 1) is not None
    probe = _Probe(view)

    assert not builder.add_bond_between_points(
        middle, builder.atom_point(by_x[2]), "single", 1
    )

    probe.refused("two native fragments")


def test_bonds_inside_one_fragment_are_accepted(views, tmp_path):
    # Exercise fragment ownership with an elemental label free to accept bonds.
    view = _document(views, TWO_FRAGMENTS.replace(b">OH<", b">O<"), False)
    by_x = sorted(view.model.atoms, key=lambda i: view.model.atoms[i].x)
    builder = view.services.structure_build_service
    start = builder.atom_point(by_x[0])
    apex = (start + builder.atom_point(by_x[1])) / 2 + QPointF(0, -18)
    assert builder.add_bond_between_points(start, apex, "single", 1) is not None
    probe = _Probe(view)

    assert builder.add_bond_between_points(
        apex, builder.atom_point(by_x[1]), "single", 1
    )

    probe.committed()


@pytest.mark.parametrize(
    "attributes",
    ['Charge="1"', 'Charge="-1"', 'Radical="Doublet"'],
    ids=["cation", "anion", "radical"],
)
def test_relabelling_native_charged_or_radical_atom_is_refused(views, attributes):
    view = _document(views, _nitrogen(attributes), False)
    probe = _Probe(view)

    _relabel(view, _atom_at_right(view), "S")

    probe.refused("charged or radical")


@pytest.mark.parametrize("attributes", ["", 'Radical="0"', 'Charge="0"', 'Charge="+0"'])
@ORIGINS
def test_relabelling_neutral_atom_is_accepted(views, attributes, paste):
    view = _document(views, _nitrogen(attributes), paste)
    probe = _Probe(view)

    _relabel(view, _atom_at_right(view), "S")

    probe.committed()


@pytest.mark.parametrize("attributes", ['Charge="1"', 'Radical="Doublet"'])
def test_other_edits_beside_a_charged_or_radical_atom_are_accepted(views, attributes):
    view = _document(views, _nitrogen(attributes), False)
    probe = _Probe(view)

    _relabel(view, min(view.model.atoms, key=lambda i: view.model.atoms[i].x), "S")

    probe.committed()


def test_hydrogen_label_on_a_marked_charge_is_refused(views):
    view = _document(views, _nitrogen(""), False)
    atom_id = _atom_at_right(view)
    view.services.canvas_mark_scene_service.change_charge_for_atom(atom_id, 1)
    probe = _Probe(view)

    _relabel(view, atom_id, "OH")

    probe.refused("must be neutral")
    _relabel(view, atom_id, "S")
    assert len(probe.errors) == 1
    assert view.model.atoms[atom_id].element == "S"


def test_charge_mark_on_a_new_hydrogen_label_is_refused(views):
    view = _document(views, _nitrogen(""), False)
    atom_id = view.services.atom_label_service.add_labelled_atom("OH", 100, 100)
    probe = _Probe(view)

    view.services.canvas_mark_scene_service.change_charge_for_atom(atom_id, 1)

    probe.refused("must be neutral")


def test_deleted_native_bond_can_be_redrawn(views):
    # Labelled ends survive the deletion, unlike bare carbons.
    raw = (
        b'<CDXML><page id="1" BoundingBox="0 0 400 300"><fragment id="2">'
        b'<n id="3" p="100 100" Element="8"><t p="100 100"><s>O</s></t></n>'
        b'<n id="4" p="120 100" Element="7"><t p="120 100"><s>N</s></t></n>'
        b'<b id="5" B="3" E="4"/></fragment></page></CDXML>'
    )
    view = _document(views, raw, False)
    by_x = sorted(view.model.atoms, key=lambda i: view.model.atoms[i].x)
    view.services.scene_delete_controller.delete_bond(0)
    probe = _Probe(view)

    assert _bond(view, by_x[0], by_x[1])

    probe.committed()


def test_explicit_zero_radical_allows_charge_mark(views):
    view = _document(views, _nitrogen('Radical="0"'), False)
    probe = _Probe(view)
    view.services.canvas_mark_scene_service.change_charge_for_atom(
        _atom_at_right(view), 1
    )
    probe.committed()


@pytest.mark.parametrize("label", ["Ph", "Ac", "OMe"])
def test_unsupported_relabel_is_refused(views, label):
    view = _document(views, _nitrogen(""), False)
    probe = _Probe(view)
    _relabel(view, _atom_at_right(view), label)
    probe.refused("elemental label")


def test_relabel_preserves_externally_mapped_definition(views):
    from tests.test_native_deletion_preflight import UNGROUPED_OME

    raw = UNGROUPED_OME.replace(
        b"</page>",
        b'<scheme id="40"><step id="41" ReactionStepAtomMap="7 8"/></scheme></page>',
    )
    view = _document(views, raw, False)
    probe = _Probe(view)
    _relabel(
        view, next(i for i, a in view.model.atoms.items() if a.element == "OMe"), "N"
    )
    probe.refused("ReactionStepAtomMap")


def test_native_charge_cannot_be_overwritten_by_mark(views):
    view = _document(views, _nitrogen('Charge="1"'), False)
    probe = _Probe(view)
    view.services.canvas_mark_scene_service.change_charge_for_atom(
        _atom_at_right(view), -1
    )
    probe.refused("keeps native charge")


def test_merge_cannot_remove_bracket_member(views):
    from tests.test_cdxml_stereo_descriptors import NATIVE

    raw = NATIVE.replace(
        b"</page>", b'<bracketedgroup id="40" BracketedObjectIDs="16"/></page>'
    )
    view = _document(views, raw, False)
    mapping = view.runtime_state.document_metadata_state.cdxml_source["atoms"]
    atom = view.model.atoms[next(int(k) for k, v in mapping.items() if v == "16")]
    probe = _Probe(view)
    view.services.atom_label_service.add_labelled_atom("N", atom.x, atom.y)
    probe.refused("BracketedObjectIDs")


def test_second_charge_mark_does_not_replace_first_history_entry(views):
    view = _document(views, _nitrogen(""), False)
    change = view.services.canvas_mark_scene_service.change_charge_for_atom
    atom = _atom_at_right(view)
    change(atom, 1)
    probe = _Probe(view)
    change(atom, 1)
    probe.refused("several new charge marks")
