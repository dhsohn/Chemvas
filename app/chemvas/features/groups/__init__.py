"""Group membership rules for the canvas, kept Qt-free.

A group holds whole molecules (atom ids) and standalone annotations (record
ids). Callers own the id spaces; these rules only compare and combine them.
"""

from __future__ import annotations

from collections.abc import Mapping, Set
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from chemvas.domain.document.groups import SceneGroup
from chemvas.domain.document.schema import VALID_ARROW_KINDS
from chemvas.features.graph import (
    adjacency_for_bonds,
    reachable_from,
)

if TYPE_CHECKING:
    from collections.abc import Container, Iterable, Sequence

    from chemvas.domain.document import Bond

GROUPABLE_STANDALONE_KINDS = frozenset(
    {"note", "image", "ts_bracket", "shape", "orbital"}
) | frozenset(VALID_ARROW_KINDS)

# Saved group item references name these state collections.
GROUP_ITEM_COLLECTIONS = (
    "images",
    "notes",
    "marks",
    "arrows",
    "ts_brackets",
    "shapes",
    "orbitals",
)

GROUP_CONNECTION_MESSAGE = (
    "These structures belong to different groups. Select both structures, "
    "use Edit > Group, then retry the connection."
)

GROUP_SIZE_MESSAGE = (
    "Group needs at least two objects: a molecule is one object. "
    "Select its caption or another object too, then use Edit > Group."
)


def group_ids_for_members(
    groups: Mapping[int, SceneGroup],
    atom_ids: set[int],
    item_ids: Iterable[int],
) -> set[int]:
    """Groups that hold any of the atoms or items."""
    items = set(item_ids)
    return {
        group_id
        for group_id, group in groups.items()
        if not group.atom_ids.isdisjoint(atom_ids)
        or (items and not items.isdisjoint(group.item_ids))
    }


def connection_allowed(
    groups: Mapping[int, SceneGroup],
    bonds: Iterable[Bond | None],
    anchors: set[int],
) -> bool:
    """Whether joining the anchors' molecules keeps every molecule in one group."""
    if len(groups) < 2:
        return True
    connected = reachable_from(anchors, adjacency_for_bonds(bonds))
    return len(group_ids_for_members(groups, connected, ())) < 2


def growth_anchors(
    bonds: Sequence[Bond | None],
    *,
    atom_id: int | None = None,
    bond_id: int | None = None,
) -> set[int]:
    """Atoms a growth shortcut attaches to: the hovered atom or bond ends."""
    anchors = {atom_id} if atom_id is not None else set()
    if bond_id is not None and 0 <= bond_id < len(bonds):
        bond = bonds[bond_id]
        if bond is not None:
            anchors.update((bond.a, bond.b))
    return anchors


def group_extensions(
    groups: Mapping[int, SceneGroup],
    bonds: Sequence[Bond | None],
    bond_ids: Iterable[int],
) -> dict[int, set[int]]:
    """New atom sets for groups whose molecule new bonds connected to more atoms.

    Raises ``ValueError`` when a new bond joined two groups' molecules.
    """
    if not groups:
        return {}
    touched = {
        atom_id
        for bond_id in bond_ids
        if (bond := bonds[bond_id]) is not None
        for atom_id in (bond.a, bond.b)
    }
    if not touched:
        return {}
    adjacency = adjacency_for_bonds(bonds)
    additions: dict[int, set[int]] = {}
    while touched:
        component = reachable_from({touched.pop()}, adjacency)
        touched.difference_update(component)
        owners = group_ids_for_members(groups, component, ())
        if len(owners) > 1:
            raise ValueError(GROUP_CONNECTION_MESSAGE)
        if owners:
            owner = owners.pop()
            new_atoms = component - groups[owner].atom_ids
            if new_atoms:
                additions.setdefault(owner, set()).update(new_atoms)
    # A group can own several disconnected molecules. Copy its membership
    # once, after collecting all additions, leaving the undo snapshot intact.
    return {
        group_id: groups[group_id].atom_ids | new_atoms
        for group_id, new_atoms in sorted(additions.items())
    }


def group_atoms_after_merge(
    groups: Mapping[int, SceneGroup],
    bonds: Iterable[Bond | None],
    survivor_id: int,
    removed_atom_ids: set[int],
) -> tuple[int, set[int]] | None:
    """The one group that keeps a merged atom's molecule, with its new atoms.

    Raises ``ValueError`` when the merge joined two groups' molecules.
    """
    if not groups or not removed_atom_ids:
        return None
    component = reachable_from({survivor_id}, adjacency_for_bonds(bonds))
    owners = group_ids_for_members(groups, component | removed_atom_ids, ())
    if len(owners) > 1:
        raise ValueError(GROUP_CONNECTION_MESSAGE)
    if not owners:
        return None
    group_id = next(iter(owners))
    previous = groups[group_id].atom_ids
    atom_ids = (previous - removed_atom_ids) | component
    return None if atom_ids == previous else (group_id, atom_ids)


@dataclass(frozen=True, slots=True)
class GroupingPlan:
    atom_ids: set[int]
    item_ids: list[int]
    absorbed: list[int]


def grouping_plan(
    groups: Mapping[int, SceneGroup],
    bonds: Iterable[Bond | None],
    atom_ids: set[int],
    item_ids: Sequence[int],
) -> GroupingPlan | None:
    """Plan Edit > Group for the selected atoms and standalone items.

    The group takes whole molecules and absorbs every group it overlaps. None
    means nothing changes. Raises ``ValueError`` when fewer than two objects
    would form a new group.
    """
    if not atom_ids and not item_ids:
        return None
    # Annotation selections only need the graph if an absorbed group
    # introduces atoms. The bond iterable may be single-use.
    adjacency = adjacency_for_bonds(bonds) if atom_ids else None
    merged_atom_ids = (
        reachable_from(atom_ids, adjacency) if adjacency is not None else set()
    )
    overlapping = group_ids_for_members(groups, merged_atom_ids, item_ids)
    if not overlapping:
        if adjacency is None and len(item_ids) < 2:
            raise ValueError(GROUP_SIZE_MESSAGE)
        if adjacency is not None and not item_ids:
            # A single connected molecule counts as just one object.
            first = next(iter(atom_ids))
            if atom_ids <= reachable_from({first}, adjacency):
                raise ValueError(GROUP_SIZE_MESSAGE)
    merged_items = list(item_ids)
    seen_items = set(merged_items)
    absorbed_ids: set[int] = set()
    # Older documents may hold partial-molecule groups; absorbing one also
    # absorbs groups its remaining molecule atoms reach.
    while remaining := overlapping - absorbed_ids:
        added_atoms: set[int] = set()
        for group_id in sorted(remaining):
            for member in groups[group_id].item_ids:
                if member not in seen_items:
                    seen_items.add(member)
                    merged_items.append(member)
            added_atoms.update(groups[group_id].atom_ids)
        absorbed_ids |= remaining
        added_atoms.difference_update(merged_atom_ids)
        if added_atoms:
            if adjacency is None:
                adjacency = adjacency_for_bonds(bonds)
            merged_atom_ids.update(reachable_from(added_atoms, adjacency))
        overlapping = group_ids_for_members(groups, merged_atom_ids, merged_items)
    if len(overlapping) == 1:
        existing = groups[next(iter(overlapping))]
        if merged_atom_ids <= existing.atom_ids and seen_items.issubset(
            existing.item_ids
        ):
            return None
    return GroupingPlan(merged_atom_ids, merged_items, sorted(overlapping))


def _atom_membership(atom_ids: Iterable[int]) -> Container[int]:
    """Reuse indexed collections and materialize one-shot inputs only once."""
    if isinstance(atom_ids, (Mapping, Set)):
        return atom_ids
    return set(atom_ids)


def snapshot_groups(
    groups: Mapping[int, SceneGroup],
    live_atom_ids: Iterable[int],
    item_refs: Mapping[int, tuple[str, int]],
) -> list[dict[str, Any]]:
    """Saved group records, keeping only live members.

    Groups are disjoint at runtime; the first group keeps a member that drifted
    into two, since overlapping members fail validation. Emptied groups go.
    """
    live = _atom_membership(live_atom_ids)
    saved: list[dict[str, Any]] = []
    seen_atoms: set[int] = set()
    seen_refs: set[tuple[str, int]] = set()
    for group_id in sorted(groups):
        group = groups[group_id]
        atoms = sorted(
            atom_id
            for atom_id in group.atom_ids
            if atom_id in live and atom_id not in seen_atoms
        )
        refs = [
            ref
            for item in group.item_ids
            if (ref := item_refs.get(item)) is not None and ref not in seen_refs
        ]
        if not atoms and not refs:
            continue
        seen_atoms.update(atoms)
        seen_refs.update(refs)
        saved.append({"atoms": atoms, "items": [list(ref) for ref in refs]})
    return saved


def restored_groups(
    records: Iterable[Mapping[str, object]],
    live_atom_ids: Iterable[int],
    item_lists: Mapping[str, Sequence[int]],
) -> list[SceneGroup]:
    """Runtime groups for saved records, in saved order, skipping empty ones."""
    live = _atom_membership(live_atom_ids)
    restored = []
    for record in records:
        atom_ids = {
            atom_id
            for raw_id in record.get("atoms", [])  # type: ignore[attr-defined]
            if (atom_id := int(raw_id)) in live
        }
        items = []
        for kind, index in record.get("items", []):  # type: ignore[attr-defined]
            candidates = item_lists.get(kind, ())
            if 0 <= index < len(candidates):
                items.append(candidates[index])
        if atom_ids or items:
            restored.append(SceneGroup(atom_ids, items))
    return restored


__all__ = [
    "GROUPABLE_STANDALONE_KINDS",
    "GROUP_CONNECTION_MESSAGE",
    "GROUP_ITEM_COLLECTIONS",
    "GROUP_SIZE_MESSAGE",
    "GroupingPlan",
    "connection_allowed",
    "group_atoms_after_merge",
    "group_extensions",
    "group_ids_for_members",
    "grouping_plan",
    "growth_anchors",
    "restored_groups",
    "snapshot_groups",
]
