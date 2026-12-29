"""Which native attributes name other objects, shared by save and deletion.

The native writer refuses to save a reference to a removed object. The deletion
preflight refuses the edit first, for the references it can judge from the
removed atoms and bonds alone.
"""

from __future__ import annotations

# Each value is a list of atom IDs read as reactant/product pairs.
ATOM_MAP_KEYS = (
    "ReactionStepAtomMap",
    "ReactionStepAtomMapAuto",
    "ReactionStepAtomMapManual",
)
# Neither save nor another deletion in the editor can clear these. Order decides
# which broken reference is reported first.
STRUCTURE_REFERENCE_KEYS = (
    "BondOrdering",
    "BondCircularOrdering",
    "CrossingBonds",
    "BracketedObjectIDs",
    "Attachments",
    "BondID",
    "InnerAtomID",
    *ATOM_MAP_KEYS,
)
# A step keeps its other members when one of these loses an object.
PRUNABLE_STEP_KEYS = (
    "ReactionStepArrows",
    "ReactionStepObjectsAboveArrow",
    "ReactionStepObjectsBelowArrow",
)
# Everything save validates. The keys added here can be resolved by cleanup or
# by deleting scene items along with the structure, so only save judges them.
REFERENCE_KEYS = (
    *STRUCTURE_REFERENCE_KEYS,
    *PRUNABLE_STEP_KEYS,
    "ReactionStepReactants",
    "ReactionStepProducts",
    "GraphicID",
    "BasisObjects",
    "object",
    "SupersededBy",
)

__all__ = [
    "ATOM_MAP_KEYS",
    "PRUNABLE_STEP_KEYS",
    "REFERENCE_KEYS",
    "STRUCTURE_REFERENCE_KEYS",
]
