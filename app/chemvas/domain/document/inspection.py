"""Shared graph and electronic-annotation inspection.

Native schema validation stays in state.py. These semantic checks are used by
composition, patching and retained-plan validation, not by document opening:
an editable drawing may still need repair before its chemistry can be used.
Inventories own detached, request-local models; never cache them across edits.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from chemvas.domain.atom_aliases import (
    AliasAttachment,
    alias_attachment_inventory,
    modeled_atom_formal_charge,
)

from .cdxml_charge_edits import charge_edit_plan
from .cdxml_source import parse_native_xml
from .graph import connected_atom_components
from .marks import CHARGE_MARK_POLARITY, annotation_totals
from .state import deserialize_model_state

if TYPE_CHECKING:
    from .model import Bond, MoleculeModel


@dataclass(frozen=True, kw_only=True)
class ComponentSummary:
    index: int
    atom_ids: tuple[int, ...]
    bond_count: int
    formula_labels: tuple[tuple[str, int], ...]
    formal_charge: int
    radical_electrons: int
    bounds: tuple[float, float, float, float]


@dataclass(frozen=True)
class ComponentInventory:
    model: MoleculeModel
    components: tuple[ComponentSummary, ...]


@dataclass(frozen=True)
class GraphIndex:
    components: tuple[tuple[int, ...], ...]
    bond_counts: tuple[int, ...]
    indexed_bonds: tuple[tuple[int, Bond], ...]
    attachments_by_atom: Mapping[int, tuple[AliasAttachment, ...]]


def inspect_components(state: Mapping[str, object]) -> tuple[ComponentSummary, ...]:
    return inspect_component_inventory(state).components


def inspect_component_inventory(state: Mapping[str, object]) -> ComponentInventory:
    """Deserialize and annotate a document once for complete graph inspection."""
    return component_inventory(state, document_model(state))


def component_inventory(
    state: Mapping[str, object], model: MoleculeModel
) -> ComponentInventory:
    model.atom_annotations = document_annotations(state, model)
    graph = graph_index(model)
    return ComponentInventory(
        model=model,
        components=tuple(
            _component_summary(
                model,
                index,
                atom_ids,
                bond_count=graph.bond_counts[index],
                attachments_by_atom=graph.attachments_by_atom,
            )
            for index, atom_ids in enumerate(graph.components)
        ),
    )


def document_model(state: Mapping[str, object]) -> MoleculeModel:
    model_state = state.get("model")
    if not isinstance(model_state, Mapping):
        raise ValueError("Invalid Chemvas document state: model is missing.")
    return deserialize_model_state(cast("Mapping[str, object]", model_state))


def document_annotations(
    state: Mapping[str, object], model: MoleculeModel
) -> dict[int, dict[str, int]]:
    marks = state.get("marks", ())
    if not isinstance(marks, Sequence) or isinstance(marks, (str, bytes)):
        raise ValueError("Invalid Chemvas document state: marks are invalid.")
    native_charges: dict[int, int] = {}
    native_radicals: dict[int, int] = {}
    source = state.get("cdxml_source")
    if isinstance(source, Mapping):
        root = parse_native_xml(cast("str", source["xml"]))
        plan = charge_edit_plan(state, root, for_write=False)
        for key, charge in plan.charges.items():
            if int(key) in model.atoms:
                native_charges[int(key)] = charge
        # Native symbols and atom captions are display projections. Read the
        # multiplicity from the owning node, including when no symbol was drawn.
        nodes = {node.get("id"): node for node in root.iter("n")}
        for key, native in source["atoms"].items():
            atom_id = int(key)
            if atom_id not in model.atoms:
                continue
            radical = nodes[native].get("Radical")
            if radical in ("Doublet", "2"):
                native_radicals[atom_id] = 1
            elif radical in ("Triplet", "3"):
                native_radicals[atom_id] = 2
    return _resolve_annotations(
        model,
        cast("Sequence[object]", marks),
        native_charges,
        native_radicals,
    )


def _resolve_annotations(
    model: MoleculeModel,
    marks: Sequence[object],
    native_charges: Mapping[int, int],
    native_radicals: Mapping[int, int],
) -> dict[int, dict[str, int]]:
    kinds_by_atom: dict[int, list[str]] = {}
    electronic_marked_atom_ids: set[int] = set()
    charge_marked_atom_ids: set[int] = set()
    for raw_mark in marks:
        if not isinstance(raw_mark, Mapping):
            raise ValueError("Invalid Chemvas document state: mark entry is invalid.")
        atom_id = raw_mark.get("atom_id")
        kind = raw_mark.get("kind")
        if atom_id is None:
            continue
        if type(atom_id) is not int or atom_id not in model.atoms:
            raise ValueError("Invalid Chemvas document state: mark atom is invalid.")
        if not isinstance(kind, str):
            raise ValueError("Invalid Chemvas document state: mark kind is invalid.")
        if kind not in CHARGE_MARK_POLARITY and kind != "radical":
            continue
        electronic_marked_atom_ids.add(atom_id)
        kinds_by_atom.setdefault(atom_id, []).append(kind)
        if kind in CHARGE_MARK_POLARITY:
            charge_marked_atom_ids.add(atom_id)

    mark_totals: dict[int, dict[str, int]] = {}
    for atom_id, kinds in kinds_by_atom.items():
        formal_charge, radical_electrons = annotation_totals(kinds)
        mark_totals[atom_id] = {
            "formal_charge": formal_charge,
            "radical_electrons": radical_electrons,
        }

    # Native charge attributes own the electronic value. Their visible graphics
    # are projections, not additional charges; do not manufacture canvas marks.
    for atom_id, charge in native_charges.items():
        values = mark_totals.setdefault(atom_id, {})
        if atom_id in charge_marked_atom_ids and values["formal_charge"] != charge:
            raise ValueError(
                f"Conflicting native charge and marks for Chemvas atom {atom_id}."
            )
        values["formal_charge"] = charge
        electronic_marked_atom_ids.add(atom_id)
    for atom_id, count in native_radicals.items():
        values = mark_totals.setdefault(atom_id, {})
        if values.get("radical_electrons", 0) not in (0, count):
            raise ValueError(
                f"Conflicting native radical and marks for Chemvas atom {atom_id}."
            )
        values["radical_electrons"] = count
        electronic_marked_atom_ids.add(atom_id)

    normalized_marks = {
        atom_id: _normalize_annotation(values)
        for atom_id, values in mark_totals.items()
    }
    normalized_model = {
        int(atom_id): _normalize_annotation(values)
        for atom_id, values in model.atom_annotations.items()
    }
    model_electronic_atom_ids = {
        int(atom_id)
        for atom_id, values in model.atom_annotations.items()
        if any(key in values for key in ("formal_charge", "radical_electrons"))
    }
    for atom_id in model_electronic_atom_ids:
        if atom_id not in electronic_marked_atom_ids or normalized_marks.get(
            atom_id, {}
        ) != normalized_model.get(atom_id, {}):
            raise ValueError(
                "Conflicting charge/radical annotations for Chemvas atom "
                f"{atom_id}; repair the document's charge and radical marks."
            )

    resolved: dict[int, dict[str, int]] = {}
    for atom_id in electronic_marked_atom_ids:
        annotation = normalized_marks.get(atom_id, {})
        resolved[atom_id] = annotation or {"formal_charge": 0}
    return resolved


def _normalize_annotation(values: Mapping[str, int]) -> dict[str, int]:
    normalized: dict[str, int] = {}
    formal_charge = int(values.get("formal_charge", 0))
    radical_electrons = int(values.get("radical_electrons", 0))
    if formal_charge:
        normalized["formal_charge"] = formal_charge
    if radical_electrons:
        normalized["radical_electrons"] = radical_electrons
    return normalized


def _component_atom_ids(model: MoleculeModel) -> tuple[tuple[int, ...], ...]:
    return connected_atom_components(
        model.atoms,
        ((bond.a, bond.b) for bond in model.bonds if bond is not None),
    )


def graph_index(model: MoleculeModel) -> GraphIndex:
    components = _component_atom_ids(model)
    component_by_atom = {
        atom_id: index
        for index, atom_ids in enumerate(components)
        for atom_id in atom_ids
    }
    bond_counts = [0] * len(components)
    indexed_bonds: list[tuple[int, Bond]] = []
    attachment_inventory = alias_attachment_inventory(model)
    for bond in attachment_inventory.bonds:
        first_component = component_by_atom.get(bond.a)
        second_component = component_by_atom.get(bond.b)
        if first_component is not None and first_component == second_component:
            bond_counts[first_component] += 1
            indexed_bonds.append((first_component, bond))
    return GraphIndex(
        components=components,
        bond_counts=tuple(bond_counts),
        indexed_bonds=tuple(indexed_bonds),
        attachments_by_atom=attachment_inventory.attachments_by_atom,
    )


def _component_summary(
    model: MoleculeModel,
    index: int,
    atom_ids: tuple[int, ...],
    annotations: Mapping[int, Mapping[str, int]] | None = None,
    *,
    bond_count: int,
    attachments_by_atom: Mapping[int, tuple[AliasAttachment, ...]],
) -> ComponentSummary:
    active_annotations = (
        annotations if annotations is not None else model.atom_annotations
    )
    labels = Counter(model.atoms[atom_id].element for atom_id in atom_ids)
    xs = [model.atoms[atom_id].x for atom_id in atom_ids]
    ys = [model.atoms[atom_id].y for atom_id in atom_ids]
    return ComponentSummary(
        index=index,
        atom_ids=atom_ids,
        bond_count=bond_count,
        formula_labels=tuple(sorted(labels.items())),
        formal_charge=sum(
            _modeled_atom_formal_charge(
                model,
                atom_id,
                active_annotations.get(atom_id),
                attachments_by_atom.get(atom_id, ()),
            )
            for atom_id in atom_ids
        ),
        radical_electrons=sum(
            int(active_annotations.get(atom_id, {}).get("radical_electrons", 0))
            for atom_id in atom_ids
        ),
        bounds=(min(xs), min(ys), max(xs), max(ys)),
    )


def _modeled_atom_formal_charge(
    model: MoleculeModel,
    atom_id: int,
    annotation: Mapping[str, int] | None,
    attachments: Sequence[AliasAttachment],
) -> int:
    return modeled_atom_formal_charge(
        model.atoms[atom_id].element,
        annotation,
        atom_id=atom_id,
        attachments=attachments,
    )


__all__ = [
    "ComponentInventory",
    "ComponentSummary",
    "GraphIndex",
    "component_inventory",
    "document_annotations",
    "document_model",
    "graph_index",
    "inspect_component_inventory",
    "inspect_components",
]
