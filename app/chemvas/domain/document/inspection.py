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

from .cdxml_charge_edits import ChargeEditPlan, charge_edit_plan
from .cdxml_source import ValidatedNativeTree, parse_native_xml
from .graph import connected_atom_components
from .marks import CHARGE_MARK_POLARITY
from .state import deserialize_model_state

if TYPE_CHECKING:
    import xml.etree.ElementTree as ET

    from .cdxml_source import CdxmlSource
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
    state: Mapping[str, object],
    model: MoleculeModel,
    *,
    native_root: ET.Element | None = None,
    native_objects: Mapping[str, ET.Element] | None = None,
) -> dict[int, dict[str, int]]:
    """Inspect marks, optionally reusing the unmodified tree and its object index."""
    marks = _document_marks(state)
    source = state.get("cdxml_source")
    if not isinstance(source, Mapping):
        return _resolve_annotations(model, marks, {}, {})
    if native_root is None:
        native_root = parse_native_xml(cast("str", source["xml"]))
        native_objects = None
    plan = charge_edit_plan(state, native_root, for_write=False, by_id=native_objects)
    return _native_annotations(model, marks, source["atoms"], native_root, plan)


def validated_native_charge_plan(
    state: Mapping[str, object], root: ET.Element | ValidatedNativeTree
) -> ChargeEditPlan:
    """Check native write constraints and model consistency before editing XML."""
    objects = None
    if isinstance(root, ValidatedNativeTree):
        root, objects = root
    plan = charge_edit_plan(state, root, for_write=True, by_id=objects)
    # A successful write plan already has the effective charges. Inspection
    # alone also permits edits that cannot be represented on a native node.
    source = cast("CdxmlSource", state["cdxml_source"])
    _native_annotations(
        document_model(state),
        _document_marks(state),
        source["atoms"],
        root,
        plan,
        validated_objects=objects,
    )
    return plan


def _document_marks(state: Mapping[str, object]) -> Sequence[object]:
    marks = state.get("marks", ())
    if not isinstance(marks, Sequence) or isinstance(marks, (str, bytes)):
        raise ValueError("Invalid Chemvas document state: marks are invalid.")
    return cast("Sequence[object]", marks)


def _native_annotations(
    model: MoleculeModel,
    marks: Sequence[object],
    native_atoms: Mapping[str, str],
    root: ET.Element,
    plan: ChargeEditPlan,
    *,
    validated_objects: Mapping[str, ET.Element] | None = None,
) -> dict[int, dict[str, int]]:
    native_charges: dict[int, int] = {}
    native_radicals: dict[int, int] = {}
    for key, charge in plan.charges.items():
        if int(key) in model.atoms:
            native_charges[int(key)] = charge
    # Native symbols and atom captions are display projections. Read the
    # multiplicity from the owning node, including when no symbol was drawn.
    # Validation guarantees every atom binding points to a unique node.
    # Raw inspection still resolves IDs among nodes only.
    nodes = validated_objects
    if nodes is None:
        nodes = {
            node.attrib["id"]: node for node in root.iter("n") if "id" in node.attrib
        }
    for key, native in native_atoms.items():
        atom_id = int(key)
        if atom_id not in model.atoms:
            continue
        radical = nodes[native].get("Radical")
        if radical in ("Doublet", "2"):
            native_radicals[atom_id] = 1
        elif radical in ("Triplet", "3"):
            native_radicals[atom_id] = 2
    return _resolve_annotations(model, marks, native_charges, native_radicals)


def _electronic_mark_totals(
    model: MoleculeModel, marks: Sequence[object]
) -> dict[int, dict[str, int]]:
    mark_totals: dict[int, dict[str, int]] = {}
    for raw_mark in marks:
        # Most marks are plain dicts. Avoid the ABC check on that hot path.
        if not isinstance(raw_mark, (dict, Mapping)):
            raise ValueError("Invalid Chemvas document state: mark entry is invalid.")
        atom_id = raw_mark.get("atom_id")
        kind = raw_mark.get("kind")
        if atom_id is None:
            continue
        if type(atom_id) is not int or atom_id not in model.atoms:
            raise ValueError("Invalid Chemvas document state: mark atom is invalid.")
        if not isinstance(kind, str):
            raise ValueError("Invalid Chemvas document state: mark kind is invalid.")
        if kind == "radical":
            field, delta = "radical_electrons", 1
        elif kind in CHARGE_MARK_POLARITY:
            field, delta = "formal_charge", CHARGE_MARK_POLARITY[kind]
        else:
            continue
        # A cancelled pair of charge marks is explicit, unlike a radical alone.
        values = mark_totals.setdefault(atom_id, {})
        values[field] = values.get(field, 0) + delta
    return mark_totals


def _resolve_annotations(
    model: MoleculeModel,
    marks: Sequence[object],
    native_charges: Mapping[int, int],
    native_radicals: Mapping[int, int],
) -> dict[int, dict[str, int]]:
    mark_totals = _electronic_mark_totals(model, marks)
    # Native charge attributes own the electronic value. Their visible graphics
    # are projections, not additional charges; do not manufacture canvas marks.
    for atom_id, charge in native_charges.items():
        values = mark_totals.setdefault(atom_id, {})
        if "formal_charge" in values and values["formal_charge"] != charge:
            raise ValueError(
                f"Conflicting native charge and marks for Chemvas atom {atom_id}."
            )
        values["formal_charge"] = charge
    for atom_id, count in native_radicals.items():
        values = mark_totals.setdefault(atom_id, {})
        if values.get("radical_electrons", 0) not in (0, count):
            raise ValueError(
                f"Conflicting native radical and marks for Chemvas atom {atom_id}."
            )
        values["radical_electrons"] = count

    for atom_id, values in mark_totals.items():
        mark_totals[atom_id] = _normalize_annotation(values)
    normalized_model: dict[int, dict[str, int]] = {}
    model_electronic_atom_ids: set[int] = set()
    for key, values in model.atom_annotations.items():
        atom_id = int(key)
        normalized_model[atom_id] = _normalize_annotation(values)
        # Explicit zeros still require a corresponding entry in the drawing.
        if "formal_charge" in values or "radical_electrons" in values:
            model_electronic_atom_ids.add(atom_id)
    for atom_id in model_electronic_atom_ids:
        if mark_totals.get(atom_id) != normalized_model[atom_id]:
            raise ValueError(
                "Conflicting charge/radical annotations for Chemvas atom "
                f"{atom_id}; repair the document's charge and radical marks."
            )

    # Preserve the previous set iteration order and explicit zero annotations.
    return {
        atom_id: mark_totals[atom_id] or {"formal_charge": 0}
        for atom_id in set(mark_totals.keys())
    }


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
    *,
    bond_count: int,
    attachments_by_atom: Mapping[int, tuple[AliasAttachment, ...]],
) -> ComponentSummary:
    first = model.atoms[atom_ids[0]]
    left = right = first.x
    top = bottom = first.y
    labels: Counter[str] = Counter()
    formal_charge = radical_electrons = 0
    for atom_id in atom_ids:
        atom = model.atoms[atom_id]
        labels[atom.element] += 1
        left = min(left, atom.x)
        top = min(top, atom.y)
        right = max(right, atom.x)
        bottom = max(bottom, atom.y)
        annotation = model.atom_annotations.get(atom_id)
        formal_charge += modeled_atom_formal_charge(
            atom.element,
            annotation,
            atom_id=atom_id,
            attachments=attachments_by_atom.get(atom_id, ()),
        )
        if annotation:
            radical_electrons += int(annotation.get("radical_electrons", 0))
    return ComponentSummary(
        index=index,
        atom_ids=atom_ids,
        bond_count=bond_count,
        formula_labels=tuple(sorted(labels.items())),
        formal_charge=formal_charge,
        radical_electrons=radical_electrons,
        bounds=(left, top, right, bottom),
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
    "validated_native_charge_plan",
]
