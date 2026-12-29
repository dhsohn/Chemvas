"""Pure rules for what one document edit changes beyond its target.

The desktop editor and the headless Graph Patch both remove bonds; what else
that removal has to take with it (atoms left bare, ring fills that no longer
describe a bonded cycle) is a property of the document, not of the caller.
This module holds those rules once so every path computes the same answer.
The functions only compute; applying the result, recording history and
refreshing the scene stay with the caller.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .state_values import ring_atom_ids_form_cycle

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

    from .model import Atom, Bond


def atom_shows_itself(atom: Atom) -> bool:
    """Whether an atom is drawn without any bond: a heteroatom or an explicit
    label. An implicit carbon shows nothing, so a bond removal that leaves it
    bare leaves an invisible atom unless a mark still points at it."""
    return atom.element.upper() != "C" or bool(atom.explicit_label)


def bond_endpoint_ids(
    bonds: Sequence[Bond | None], bond_ids: Iterable[int]
) -> tuple[int, ...]:
    """The atoms at the ends of ``bond_ids``, in bond order, each once."""
    seen: dict[int, None] = {}
    for bond_id in bond_ids:
        if not (0 <= bond_id < len(bonds)):
            continue
        bond = bonds[bond_id]
        if bond is None:
            continue
        seen.setdefault(bond.a, None)
        seen.setdefault(bond.b, None)
    return tuple(seen)


def orphaned_atom_ids(
    bonds: Sequence[Bond | None],
    *,
    candidate_atom_ids: Iterable[int],
    keeps_visible: Callable[[int], bool],
    removed_bond_ids: Collection[int] = (),
    removed_atom_ids: Collection[int] = (),
    atom_exists: Callable[[int], bool] | None = None,
) -> tuple[int, ...]:
    """Candidates a bond removal leaves bare and nothing keeps on the sheet.

    A candidate survives when it keeps a bond outside ``removed_bond_ids``, is
    already being removed, no longer exists, or ``keeps_visible`` says a label
    or a mark still shows it. ``bonds`` may be the model before or after the
    removal; a removed bond that is already gone simply has no index to skip.
    The result keeps the candidates' order so callers build history in the
    same sequence they always did.
    """
    candidates = tuple(candidate_atom_ids)
    pending = set(candidates)
    pending.difference_update(removed_atom_ids)
    if not pending:
        return ()
    removed_bonds = set(removed_bond_ids)
    for bond_id, bond in enumerate(bonds):
        if bond is None or bond_id in removed_bonds:
            continue
        pending.discard(bond.a)
        pending.discard(bond.b)
        if not pending:
            return ()
    orphaned: dict[int, None] = {}
    for atom_id in candidates:
        if atom_id not in pending or atom_id in orphaned:
            continue
        if atom_exists is not None and not atom_exists(atom_id):
            continue
        if keeps_visible(atom_id):
            continue
        orphaned[atom_id] = None
    return tuple(orphaned)


def broken_ring_fill_indices(
    ring_fill_atom_ids: Sequence[object],
    *,
    atom_ids: set[int],
    bond_pairs: set[tuple[int, int]],
) -> tuple[int, ...]:
    """Ring fills whose atom list no longer forms a bonded cycle.

    ``ring_fill_atom_ids`` holds each fill's stored atom list as found; a
    value that is not a list of ints is broken too, since it cannot describe
    a cycle. ``atom_ids`` and ``bond_pairs`` are the document as it will be
    once the edit is applied.
    """
    return tuple(
        index
        for index, raw in enumerate(ring_fill_atom_ids)
        if not ring_fill_is_intact(raw, atom_ids=atom_ids, bond_pairs=bond_pairs)
    )


def ring_fill_is_intact(
    ring_fill_atom_ids: object,
    *,
    atom_ids: Collection[int],
    bond_pairs: Collection[tuple[int, int]],
) -> bool:
    """Whether one fill's stored atom list still describes a bonded cycle."""
    return (
        isinstance(ring_fill_atom_ids, list)
        and all(type(atom_id) is int for atom_id in ring_fill_atom_ids)
        and ring_atom_ids_form_cycle(ring_fill_atom_ids, atom_ids, bond_pairs)
    )


def unmarked_isolated_carbon_ids(
    atom_ids: set[int],
    *,
    atoms: Mapping[int, Atom],
    bonds: Sequence[Bond | None],
    has_visible_label: Callable[[int], bool],
    has_marks: Callable[[int], bool],
) -> set[int]:
    """Surviving carbons that a user mark-removal edit must reveal."""
    candidates = {
        atom_id
        for atom_id in atom_ids
        if (atom := atoms.get(atom_id)) is not None
        and atom.element.upper() == "C"
        and not has_visible_label(atom_id)
        and not has_marks(atom_id)
    }
    if not candidates:
        return set()
    # Check live model bonds once for the affected candidates, not all
    # document atoms; stale adjacency must not reveal a bonded carbon.
    for bond in bonds:
        if bond is not None:
            candidates.discard(bond.a)
            candidates.discard(bond.b)
    return candidates


__all__ = [
    "atom_shows_itself",
    "bond_endpoint_ids",
    "broken_ring_fill_indices",
    "orphaned_atom_ids",
    "ring_fill_is_intact",
    "unmarked_isolated_carbon_ids",
]
