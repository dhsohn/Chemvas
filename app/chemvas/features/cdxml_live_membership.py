"""Which baseline native objects still belong to the live document.

The source XML can still describe deleted and retyped objects after a save.
Deletion and transfer checks use the same view of surviving native IDs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from chemvas.domain.document.cdxml_source import native_bond_key
from chemvas.domain.document.cdxml_stereo_descriptors import added_bond_sites

if TYPE_CHECKING:
    from collections.abc import Container, Mapping

    from chemvas.domain.document import MoleculeModel


@dataclass(frozen=True, slots=True)
class LiveNativeMembership:
    """Native ids still present, plus edits that leave the baseline XML behind."""

    absent: frozenset[str]
    live_bonds: frozenset[str]
    retyped_atoms: frozenset[str]
    added_sites: frozenset[int]

    def dropped_baseline_chemistry(self, native_id: str | None) -> bool:
        """True when a retype has left element-bound XML attributes behind.

        Isotope, stereo and hydrogen counts belong to the
        baseline element. Atom-query properties are not in that set: a later
        save keeps them, so transfer reads those from the live node.
        """
        return native_id in self.retyped_atoms

    def still_in_enhanced_group(self, native_id: str | None) -> bool:
        # Unbound nested nodes still count when testing completeness.
        return native_id not in self.absent and not self.dropped_baseline_chemistry(
            native_id
        )


def current_live_native_membership(
    source: Mapping[str, Any], model: MoleculeModel
) -> LiveNativeMembership:
    """Resolve bindings from the validated native source against this edit."""
    baseline = source["baseline"]["model"]
    original = {str(k): v["element"] for k, v in baseline["atoms"].items()}
    absent = set()
    retyped = set()
    for key, native in source["atoms"].items():
        atom = model.atoms.get(int(key))
        if atom is None:
            absent.add(native)
        elif atom.element != original[str(key)]:
            retyped.add(native)

    old_pairs = {native_bond_key(b["a"], b["b"]): b for b in baseline["bonds"]}
    pairs = {native_bond_key(b.a, b.b): b for b in model.bonds if b is not None}
    live_bonds = set()
    for pair, native in source["bonds"].items():
        if pair in pairs:
            live_bonds.add(native)
        else:
            absent.add(native)
    return LiveNativeMembership(
        absent=frozenset(absent),
        live_bonds=frozenset(live_bonds),
        retyped_atoms=frozenset(retyped),
        added_sites=frozenset(added_bond_sites(old_pairs, pairs)),
    )


def copied_circular_ordering(
    raw_refs: list[str],
    resolved: list[str],
    *,
    endpoints: tuple[int, int],
    selected: Container[str],
    membership: LiveNativeMembership,
) -> list[str] | None:
    """Keep a live circular order, or drop one a new bond has invalidated.

    Deleted references are refused before that drop, including when a sprout
    and a deletion land together. An invalidated order is dropped before the
    selection is checked, so it is not rejected merely because the old
    references were left unselected.
    """
    if any(ref not in membership.live_bonds for ref in raw_refs):
        raise ValueError("Missing native BondCircularOrdering reference.")
    if membership.added_sites.intersection(endpoints):
        return None
    if not all(ref in selected for ref in resolved):
        raise ValueError("Missing native BondCircularOrdering reference.")
    return resolved
