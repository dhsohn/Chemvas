from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from functools import cached_property
from typing import Any, cast

from chemvas.domain.document import (
    VALID_BOND_ORDERS,
    VALID_BOND_STYLES,
    Atom,
    Bond,
    MoleculeModel,
    atom_shows_itself,
    bond_pair_key,
    build_normalized_document_payload,
    deserialize_model_state,
    is_document_number,
    is_hex_color,
    model_bond_pairs,
    orphaned_atom_ids,
    ring_fill_is_intact,
    serialize_model_state,
)
from chemvas.domain.document.graph import (
    model_atom_components,
    reject_new_zero_length_bonds,
    zero_length_bonds,
)
from chemvas.domain.document.inspection import (
    inspect_component_inventory,
)
from chemvas.domain.document.perspective import translate_projected_point_3d
from chemvas.domain.document.plan_validation import validate_inventory_plan
from chemvas.domain.document.source_digest import validate_source_digest
from chemvas.domain.isotopes import isotope_input, parse_isotope_label
from chemvas.features.cdxml_charge_geometry import translate_linked_charge_images
from chemvas.features.cdxml_native_writer import native_label_conflicts
from chemvas.features.document_composition import compose_document_state
from chemvas.features.graph import first_matching_bond_id
from chemvas.features.rendering import incompatible_bond_style_reason

DOCUMENT_PATCH_FORMAT = "chemvas-graph-patch"
DOCUMENT_PATCH_VERSION = 1
MAX_PATCH_OPERATIONS = 256

_PATCH_KEYS = frozenset(("format", "version", "source_sha256", "operations"))
_ATOM_FIELDS = frozenset(("element", "x", "y", "color", "explicit_label"))
_ATOM_UPDATE_FIELDS = frozenset(("element", "isotope", "color", "explicit_label"))
_BOND_UPDATE_FIELDS = frozenset(("order", "style", "color"))
_SUPPORTED_OPERATIONS = (
    "add_atom",
    "update_atom",
    "move_atom",
    "set_terminal_angle",
    "add_bond",
    "update_bond",
    "remove_bond",
    "add_note",
    "move_note",
    "update_note",
)


@dataclass(frozen=True)
class DocumentPatchResult:
    payload: dict[str, Any]
    operations: tuple[dict[str, object], ...]
    before: dict[str, int]
    after: dict[str, int]
    calculation_plan_present: bool


def _inspect_element(label: str, conflicting_caption: str | None) -> dict[str, object]:
    parsed = None if label == conflicting_caption else parse_isotope_label(label)
    if parsed:
        return {"element": parsed[0], "isotope": parsed[1]}
    return {"element": label}


def inspect_document_graph(state: Mapping[str, object]) -> dict[str, object]:
    """Return a deterministic, complete graph inventory for an agent."""
    inventory = inspect_component_inventory(state)
    model = inventory.model
    components = inventory.components
    annotations = model.atom_annotations
    attached_marks: dict[int, list[str]] = {}
    for raw_mark in cast("list[object]", state.get("marks", [])):
        if not isinstance(raw_mark, Mapping):
            continue
        atom_id = _state_atom_id(raw_mark.get("atom_id"))
        kind = raw_mark.get("kind")
        if atom_id is not None and isinstance(kind, str):
            attached_marks.setdefault(atom_id, []).append(kind)

    conflicts = native_label_conflicts(state)
    atoms = [
        {
            "id": atom_id,
            **_inspect_element(atom.element, conflicts.get(atom_id)),
            "x": atom.x,
            "y": atom.y,
            "color": atom.color,
            "explicit_label": atom.explicit_label,
            "annotation": dict(sorted(annotations.get(atom_id, {}).items())),
            "attached_mark_kinds": sorted(attached_marks.get(atom_id, [])),
        }
        for atom_id, atom in sorted(model.atoms.items())
    ]
    bonds = [
        {
            "a": bond.a,
            "b": bond.b,
            "order": bond.order,
            "style": bond.style,
            "color": bond.color,
        }
        for bond in sorted(
            (item for item in model.bonds if item is not None),
            key=lambda item: (bond_pair_key(item.a, item.b), item.a, item.b),
        )
    ]
    notes = [
        {"note_index": index, **deepcopy(note)}
        for index, note in enumerate(
            cast("list[dict[str, object]]", state.get("notes", []))
        )
    ]
    return {
        "format": "chemvas-document-inspection",
        "version": 1,
        "next_atom_id": model.next_atom_id,
        "atom_count": len(atoms),
        "bond_count": len(bonds),
        "atoms": atoms,
        "bonds": bonds,
        "notes": notes,
        "note_count": len(notes),
        "next_note_index": len(notes),
        "components": [
            {
                "index": component.index,
                "atom_ids": list(component.atom_ids),
                "formal_charge": component.formal_charge,
                "radical_electrons": component.radical_electrons,
            }
            for component in components
        ],
        "dependencies": {
            "ring_fill_count": len(cast("list[object]", state.get("ring_fills", []))),
            "attached_mark_count": sum(len(items) for items in attached_marks.values()),
            "group_count": len(cast("list[object]", state.get("groups", []))),
            "perspective_present": state.get("perspective") is not None,
            "calculation_plan_present": state.get("calculation_plan") is not None,
        },
        "patch_contract": {
            "format": DOCUMENT_PATCH_FORMAT,
            "version": DOCUMENT_PATCH_VERSION,
            "supported_operations": list(_SUPPORTED_OPERATIONS),
            "atom_ids_are_stable": True,
            "bond_locator": "unordered_atom_endpoint_pair",
            "note_locator": "zero_based_document_note_index",
            "note_indices_require_source_sha256": True,
            "update_note_replaces_content_and_style": True,
            "remove_bond_removes_bare_atoms": True,
            "automatic_chemical_inference": False,
        },
    }


def apply_document_patch(
    state: Mapping[str, object],
    patch: object,
    *,
    source_sha256: str,
    document_version: int,
) -> DocumentPatchResult:
    """Apply a strict graph patch to a private copy and validate all invariants."""
    operations = _validated_patch_operations(patch, source_sha256=source_sha256)
    model = _document_model(state)
    # Edits target the detached model. Keep the original coordinates read-only
    # for linked charge images until serialization replaces the model entry.
    candidate: dict[str, Any] = deepcopy({**state, "model": None})
    candidate["model"] = state["model"]
    # A structurally valid drawing may need this patch to repair an invalid
    # alias attachment. Count topology without interpreting source chemistry.
    before = _counts(model, candidate)
    collapsed = zero_length_bonds(model)
    evidence: list[dict[str, object]] = []
    conflicts = (
        native_label_conflicts(candidate)
        if any(op["op"] == "update_atom" for op in operations)
        else {}
    )
    context = _PatchContext(candidate, model, conflicts)
    for index, operation in enumerate(operations):
        try:
            item = _apply_operation(context, operation)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"operation {index} failed: {exc}") from exc
        evidence.append({"index": index, **item})

    reject_new_zero_length_bonds(model, existing=collapsed)
    translate_linked_charge_images(candidate, model)
    candidate["model"] = serialize_model_state(model)
    try:
        payload = build_normalized_document_payload(candidate, document_version)
        # Validate the complete result, including alias attachment contracts
        # and dual mark/model annotation consistency, even without a plan.
        inventory = inspect_component_inventory(candidate)
        if candidate.get("calculation_plan") is not None:
            validate_inventory_plan(inventory, candidate["calculation_plan"])
    except ValueError as exc:
        raise ValueError(
            "patched document would violate a document or Calculation Plan invariant: "
            f"{exc}"
        ) from exc
    after = _counts(model, candidate, component_count=len(inventory.components))
    return DocumentPatchResult(
        payload=payload,
        operations=tuple(evidence),
        before=before,
        after=after,
        calculation_plan_present=candidate.get("calculation_plan") is not None,
    )


def _validated_patch_operations(
    patch: object, *, source_sha256: str
) -> list[Mapping[str, object]]:
    if not isinstance(patch, Mapping) or set(patch) != _PATCH_KEYS:
        raise ValueError(
            "patch must contain exactly format, version, source_sha256, operations"
        )
    if patch.get("format") != DOCUMENT_PATCH_FORMAT:
        raise ValueError(f"patch format must be {DOCUMENT_PATCH_FORMAT!r}")
    if type(patch.get("version")) is not int or patch.get("version") != 1:
        raise ValueError("patch version must be 1")
    validate_source_digest(patch.get("source_sha256"), source_sha256)
    raw_operations = patch.get("operations")
    if not isinstance(raw_operations, list) or not raw_operations:
        raise ValueError("operations must be a non-empty JSON array")
    if len(raw_operations) > MAX_PATCH_OPERATIONS:
        raise ValueError(
            f"operations may contain at most {MAX_PATCH_OPERATIONS} entries"
        )
    operations: list[Mapping[str, object]] = []
    for index, operation in enumerate(raw_operations):
        if not isinstance(operation, Mapping):
            raise ValueError(f"operation {index} must be a JSON object")
        op = operation.get("op")
        if not isinstance(op, str) or op not in _SUPPORTED_OPERATIONS:
            raise ValueError(f"operation {index} has an unsupported op")
        operations.append(operation)
    return operations


@dataclass
class _PatchContext:
    state: dict[str, Any]
    model: MoleculeModel
    conflicts: Mapping[int, str]

    _ring_points: dict[int, list[tuple[list[object], int]]] | None = None

    def move_ring_points(self, atom_id: int, x: float, y: float) -> None:
        if self._ring_points is None:
            self._ring_points = {}
            for ring in self.state.get("ring_fills", []):
                points = ring.get("points", [])
                for index, raw_id in enumerate(ring.get("atom_ids", [])):
                    member = _state_atom_id(raw_id)
                    if member is not None:
                        self._ring_points.setdefault(member, []).append((points, index))
        for points, index in self._ring_points.get(atom_id, ()):
            points[index] = [x, y]

    def remove_broken_ring_fills(self) -> int:
        ring_fills = cast(
            "list[dict[str, Any]]", self.state.setdefault("ring_fills", [])
        )
        if not ring_fills:
            return 0
        atom_ids = self.model.atoms.keys()
        bond_pairs = model_bond_pairs(self.model)
        intact = [
            ring
            for ring in ring_fills
            if ring_fill_is_intact(
                ring.get("atom_ids"), atom_ids=atom_ids, bond_pairs=bond_pairs
            )
        ]
        removed = len(ring_fills) - len(intact)
        if removed:
            self.state["ring_fills"] = intact
            self._ring_points = None
        return removed

    @cached_property
    def marks_by_atom(self) -> dict[int, list[dict[str, Any]]]:
        # Patch operations move marks but never change their attachment IDs.
        attached: dict[int, list[dict[str, Any]]] = {}
        for mark in self.state.get("marks", []):
            atom_id = _state_atom_id(mark.get("atom_id"))
            if atom_id is not None:
                attached.setdefault(atom_id, []).append(mark)
        return attached


def _apply_operation(
    context: _PatchContext, operation: Mapping[str, object]
) -> dict[str, object]:
    model = context.model
    op = cast("str", operation["op"])
    if op in {"add_note", "move_note", "update_note"}:
        return _apply_note_operation(context.state, operation)
    if op == "add_atom":
        return _add_atom(model, operation)
    if op == "update_atom":
        return _update_atom(model, operation, context.conflicts)
    if op == "move_atom":
        return _move_atom(context, operation)
    if op == "set_terminal_angle":
        return _set_terminal_angle(context, operation)
    if op == "add_bond":
        return _add_bond(model, operation)
    if op == "update_bond":
        return _update_bond(model, operation)
    return _remove_bond(context, operation)


def _apply_note_operation(
    state: dict[str, Any], operation: Mapping[str, object]
) -> dict[str, object]:
    op = cast("str", operation["op"])
    fields = {
        "add_note": {"op", "note_index", "note"},
        "move_note": {"op", "note_index", "x", "y"},
        "update_note": {"op", "note_index", "content"},
    }
    _require_exact_keys(operation, fields[op], op)
    note_index = _atom_id(operation.get("note_index"), "note_index")
    notes = cast("list[dict[str, object]]", state["notes"])
    if op == "add_note":
        if note_index != len(notes):
            raise ValueError(f"note_index must equal next_note_index {len(notes)}")
        from chemvas.domain.document.cdxml_source import append_unbound_note

        appended = append_unbound_note(state, _compose_note(operation["note"]))
        if appended != note_index:
            raise ValueError(f"note_index must equal next_note_index {appended}")
        return {"op": op, "note_index": note_index}
    if note_index >= len(notes):
        raise ValueError(f"note {note_index} does not exist")
    note = notes[note_index]
    if op == "move_note":
        x, y = _number(operation["x"], "x"), _number(operation["y"], "y")
        if (x, y) == (note["x"], note["y"]):
            raise ValueError("move_note must change the note position")
        # Keep the original serialized text/HTML, rotation, order and group
        # references. A move never needs to interpret rich text.
        note.update(x=x, y=y)
        return {"op": op, "note_index": note_index, "x": x, "y": y}
    content = _changes(
        operation["content"],
        frozenset(("text", "runs", "style")),
        "update_note content",
    )
    replacement = _compose_note(
        {
            **content,
            "x": note["x"],
            "y": note["y"],
            **({"rotation": note["rotation"]} if "rotation" in note else {}),
        }
    )
    if replacement == note:
        raise ValueError("update_note must change note content or style")
    notes[note_index] = replacement
    return {"op": op, "note_index": note_index}


def _compose_note(value: object) -> dict[str, object]:
    # The composition owner validates text/runs/style and produces sanitized
    # note HTML. Do not introduce a second rich-text serializer for patches.
    composed = compose_document_state(
        {
            "format": "chemvas-document-composition",
            "version": 2,
            "atoms": [],
            "bonds": [],
            "notes": [value],
        }
    )
    return cast("dict[str, object]", composed["notes"][0])


def _add_atom(
    model: MoleculeModel, operation: Mapping[str, object]
) -> dict[str, object]:
    expected = {"op", "atom_id", *_ATOM_FIELDS}
    if "isotope" in operation:
        expected.add("isotope")
    _require_exact_keys(operation, expected, "add_atom")
    atom_id = _atom_id(operation.get("atom_id"), "atom_id")
    if atom_id != model.next_atom_id:
        raise ValueError(f"atom_id must equal next_atom_id {model.next_atom_id}")
    label, isotope = isotope_input(_element(operation.get("element")), operation)
    explicit = _boolean(operation.get("explicit_label"), "explicit_label")
    atom = Atom(
        element=label,
        x=_number(operation.get("x"), "x"),
        y=_number(operation.get("y"), "y"),
        color=_color(operation.get("color")),
        explicit_label=isotope or explicit,
    )
    model.atoms[atom_id] = atom
    model.next_atom_id += 1
    return {"op": "add_atom", "atom_id": atom_id}


def _update_atom(
    model: MoleculeModel, operation: Mapping[str, object], conflicts: Mapping[int, str]
) -> dict[str, object]:
    _require_exact_keys(operation, {"op", "atom_id", "changes"}, "update_atom")
    atom_id = _atom_id(operation.get("atom_id"), "atom_id")
    atom = _existing_atom(model, atom_id)
    changes = _changes(operation.get("changes"), _ATOM_UPDATE_FIELDS, "update_atom")
    normalized: dict[str, object] = {}
    if "color" in changes:
        normalized["color"] = _color(changes["color"])
    if "explicit_label" in changes:
        normalized["explicit_label"] = _boolean(
            changes["explicit_label"], "explicit_label"
        )
    if "element" in changes or "isotope" in changes:
        if "element" not in changes and atom.element == conflicts.get(atom_id):
            raise ValueError(
                f"Atom {atom_id} label {atom.element!r} conflicts with native CDXML "
                "identity. Specify element explicitly with isotope to retype the atom."
            )
        element = _element(changes["element"]) if "element" in changes else atom.element
        label, isotope = isotope_input(element, changes, update=True)
        normalized["element"] = label
    else:
        isotope = (
            atom.element != conflicts.get(atom_id)
            and parse_isotope_label(atom.element) is not None
        )
    if isotope:
        normalized["explicit_label"] = True
    changed_fields = [
        field for field, value in normalized.items() if getattr(atom, field) != value
    ]
    if not changed_fields:
        raise ValueError("update_atom must change at least one value")
    for field in changed_fields:
        setattr(atom, field, normalized[field])
    return {
        "op": "update_atom",
        "atom_id": atom_id,
        "changed_fields": sorted(changed_fields),
    }


def _move_atom(
    context: _PatchContext, operation: Mapping[str, object]
) -> dict[str, object]:
    _require_exact_keys(operation, {"op", "atom_id", "x", "y"}, "move_atom")
    atom_id = _atom_id(operation.get("atom_id"), "atom_id")
    atom = _existing_atom(context.model, atom_id)
    x = _number(operation.get("x"), "x")
    y = _number(operation.get("y"), "y")
    _set_atom_position(context, atom_id, atom, x, y)
    return {"op": "move_atom", "atom_id": atom_id, "x": x, "y": y}


def _set_atom_position(
    context: _PatchContext, atom_id: int, atom: Atom, x: float, y: float
) -> None:
    """Move an atom and all document records anchored to its position."""
    dx, dy = x - atom.x, y - atom.y
    if dx == 0.0 and dy == 0.0:
        raise ValueError("move_atom must change the atom position")
    atom.x, atom.y = x, y
    context.move_ring_points(atom_id, x, y)
    for mark in context.marks_by_atom.get(atom_id, ()):
        mark["x"] = float(mark["x"]) + dx
        mark["y"] = float(mark["y"]) + dy
    _move_perspective_coordinate(context.state, atom_id, dx, dy)


def _set_terminal_angle(
    context: _PatchContext, operation: Mapping[str, object]
) -> dict[str, object]:
    state, model = context.state, context.model
    _require_exact_keys(
        operation,
        {"op", "pivot_id", "reference_id", "terminal_id", "angle_degrees"},
        "set_terminal_angle",
    )
    pivot_id, reference_id, terminal_id = (
        _atom_id(operation.get(key), key)
        for key in ("pivot_id", "reference_id", "terminal_id")
    )
    if len({pivot_id, reference_id, terminal_id}) != 3:
        raise ValueError("pivot, reference, and terminal must be distinct atoms")
    pivot, reference, terminal = (
        _existing_atom(model, atom_id)
        for atom_id in (pivot_id, reference_id, terminal_id)
    )
    angle = _number(operation.get("angle_degrees"), "angle_degrees")
    if not -180.0 < angle < 180.0 or angle == 0.0:
        raise ValueError(
            "angle_degrees must be nonzero and strictly between -180 and 180"
        )
    incident = []
    terminal_degree = 0
    for bond in model.bonds:
        if bond is None:
            continue
        if pivot_id == bond.a or pivot_id == bond.b:
            incident.append(bond)
        if terminal_id == bond.a or terminal_id == bond.b:
            terminal_degree += 1
        if len(incident) > 2 or terminal_degree > 1:
            break
    if len(incident) != 2 or terminal_degree != 1:
        raise ValueError(
            "set_terminal_angle requires pivot degree 2 and terminal degree 1"
        )
    for other_id in (reference_id, terminal_id):
        _, bond = _existing_bond(incident, pivot_id, other_id)
        if bond.order != 1 or bond.style != "single":
            raise ValueError(
                "set_terminal_angle requires two plain single bonds, without stereo or reaction styles"
            )
    perspective = state.get("perspective")
    if isinstance(perspective, Mapping):
        coordinates = perspective.get("atom_coords_3d", {})
        if isinstance(coordinates, Mapping) and any(
            atom_id in coordinates or str(atom_id) in coordinates
            for atom_id in (pivot_id, reference_id, terminal_id)
        ):
            raise ValueError("set_terminal_angle does not edit perspective coordinates")
    length = math.hypot(terminal.x - pivot.x, terminal.y - pivot.y)
    reference_length = math.hypot(reference.x - pivot.x, reference.y - pivot.y)
    if (
        length == 0.0
        or reference_length == 0.0
        or not math.isfinite(length + reference_length)
    ):
        raise ValueError(
            "set_terminal_angle requires finite nonzero source bond lengths"
        )
    target = math.atan2(reference.y - pivot.y, reference.x - pivot.x) + math.radians(
        angle
    )
    x, y = pivot.x + length * math.cos(target), pivot.y + length * math.sin(target)
    actual_length = math.hypot(x - pivot.x, y - pivot.y)
    angle_error = math.remainder(
        math.atan2(y - pivot.y, x - pivot.x) - target, 2 * math.pi
    )
    if (
        not math.isclose(actual_length, length, rel_tol=1e-12)
        or abs(angle_error) > 1e-10
    ):
        raise ValueError(
            "target angle cannot preserve the bond length at these coordinate magnitudes"
        )
    if math.hypot(x - terminal.x, y - terminal.y) <= length * 1e-12:
        raise ValueError("set_terminal_angle must change the terminal position")
    _set_atom_position(context, terminal_id, terminal, _number(x, "x"), _number(y, "y"))
    return {
        "op": "set_terminal_angle",
        "pivot_id": pivot_id,
        "reference_id": reference_id,
        "terminal_id": terminal_id,
        "angle_degrees": angle,
        "bond_length": length,
        "x": x,
        "y": y,
    }


def _add_bond(
    model: MoleculeModel, operation: Mapping[str, object]
) -> dict[str, object]:
    _require_exact_keys(
        operation, {"op", "a", "b", "order", "style", "color"}, "add_bond"
    )
    a = _atom_id(operation.get("a"), "a")
    b = _atom_id(operation.get("b"), "b")
    _existing_atom(model, a)
    _existing_atom(model, b)
    order, style, color = _bond_values(
        operation.get("order"), operation.get("style"), operation.get("color")
    )
    bond_id = model.add_bond(a, b, order)
    bond = cast("Bond", model.bonds[bond_id])
    bond.style = style
    bond.color = color
    return {"op": "add_bond", "a": a, "b": b}


def _update_bond(
    model: MoleculeModel, operation: Mapping[str, object]
) -> dict[str, object]:
    _require_exact_keys(operation, {"op", "a", "b", "changes"}, "update_bond")
    a = _atom_id(operation.get("a"), "a")
    b = _atom_id(operation.get("b"), "b")
    _, bond = _existing_bond(model.bonds, a, b)
    changes = _changes(operation.get("changes"), _BOND_UPDATE_FIELDS, "update_bond")
    order = changes.get("order", bond.order)
    style = changes.get("style", bond.style)
    color = changes.get("color", bond.color)
    normalized_order, normalized_style, normalized_color = _bond_values(
        order, style, color
    )
    normalized = {
        "order": normalized_order,
        "style": normalized_style,
        "color": normalized_color,
    }
    changed_fields = [
        field for field in changes if getattr(bond, field) != normalized[field]
    ]
    if not changed_fields:
        raise ValueError("update_bond must change at least one value")
    for field in changed_fields:
        setattr(bond, field, normalized[field])
    return {
        "op": "update_bond",
        "a": bond.a,
        "b": bond.b,
        "changed_fields": sorted(changed_fields),
    }


def _remove_bond(
    context: _PatchContext, operation: Mapping[str, object]
) -> dict[str, object]:
    state, model = context.state, context.model
    _require_exact_keys(operation, {"op", "a", "b"}, "remove_bond")
    a = _atom_id(operation.get("a"), "a")
    b = _atom_id(operation.get("b"), "b")
    bond_id, bond = _existing_bond(model.bonds, a, b)
    del model.bonds[bond_id]
    # The same rules the desktop editor applies: an endpoint left with no
    # bond, no label and no mark is removed with the bond, and a ring fill
    # that no longer describes a bonded cycle goes with it.
    marked_atom_ids = context.marks_by_atom.keys()
    removed_atom_ids = orphaned_atom_ids(
        model.bonds,
        candidate_atom_ids=(bond.a, bond.b),
        keeps_visible=lambda atom_id: (
            atom_shows_itself(model.atoms[atom_id]) or atom_id in marked_atom_ids
        ),
    )
    if removed_atom_ids:
        _remove_atom_dependents(state, removed_atom_ids)
    for atom_id in removed_atom_ids:
        del model.atoms[atom_id]
        model.atom_annotations.pop(atom_id, None)
    return {
        "op": "remove_bond",
        "a": bond.a,
        "b": bond.b,
        "removed_atom_ids": list(removed_atom_ids),
        "removed_ring_fill_count": context.remove_broken_ring_fills(),
    }


def _remove_atom_dependents(state: dict[str, Any], atom_ids: tuple[int, ...]) -> None:
    """Drop what the desktop editor drops with a bare atom: its stored
    perspective coordinate and its group membership (an emptied group goes).
    Marks cannot be attached, since an attached mark keeps the atom."""
    # Collections emptied here are dropped, as the desktop omits them when it
    # writes a file, so both paths publish the same document.
    perspective = state.get("perspective")
    if isinstance(perspective, dict):
        coordinates = perspective.get("atom_coords_3d")
        if isinstance(coordinates, dict):
            for atom_id in atom_ids:
                coordinates.pop(atom_id, None)
                coordinates.pop(str(atom_id), None)
            if not coordinates:
                del state["perspective"]
    groups = state.get("groups")
    if isinstance(groups, list):
        remaining_groups = []
        for group in cast("list[dict[str, Any]]", groups):
            atoms = [
                member
                for member in cast("list[object]", group.get("atoms", []))
                if _state_atom_id(member) not in atom_ids
            ]
            if atoms or group.get("items"):
                remaining_groups.append({**group, "atoms": atoms})
        if remaining_groups:
            state["groups"] = remaining_groups
        else:
            del state["groups"]


def _move_perspective_coordinate(
    state: dict[str, Any], atom_id: int, dx: float, dy: float
) -> None:
    perspective = state.get("perspective")
    if not isinstance(perspective, dict):
        return
    coordinates = perspective.get("atom_coords_3d")
    if not isinstance(coordinates, dict):
        return
    key: object | None = atom_id if atom_id in coordinates else str(atom_id)
    coords = coordinates.get(key)
    if not isinstance(coords, (list, tuple)) or len(coords) != 3:
        return
    center = perspective.get("projection_center_3d")
    coordinates[key] = list(
        translate_projected_point_3d(
            (float(coords[0]), float(coords[1]), float(coords[2])),
            dx,
            dy,
            bond_length_px=float(state["settings"]["bond_length_px"]),
            center_3d=(
                (float(center[0]), float(center[1]), float(center[2]))
                if center is not None
                else None
            ),
        )
    )


def _document_model(state: Mapping[str, object]) -> MoleculeModel:
    model_state = state.get("model")
    if not isinstance(model_state, Mapping):
        raise ValueError("document state is missing its model")
    return deserialize_model_state(cast("Mapping[str, object]", model_state))


def _counts(
    model: MoleculeModel,
    state: Mapping[str, object],
    *,
    component_count: int | None = None,
) -> dict[str, int]:
    if component_count is None:
        component_count = len(model_atom_components(model))
    return {
        "notes": len(cast("list[object]", state.get("notes", []))),
        "atoms": len(model.atoms),
        # Patch models start compact and removals delete slots outright.
        "bonds": len(model.bonds),
        "components": component_count,
    }


def _existing_atom(model: MoleculeModel, atom_id: int) -> Atom:
    try:
        return model.atoms[atom_id]
    except KeyError as exc:
        raise ValueError(f"atom {atom_id} does not exist") from exc


def _existing_bond(bonds: Sequence[Bond | None], a: int, b: int) -> tuple[int, Bond]:
    if a == b:
        raise ValueError("bond endpoints must be distinct")
    bond_id = first_matching_bond_id(bonds, a, b)
    if bond_id is None:
        raise ValueError(
            f"bond between atoms {min(a, b)} and {max(a, b)} does not exist"
        )
    bond = bonds[bond_id]
    assert bond is not None
    return bond_id, bond


def _changes(
    value: object, allowed: frozenset[str], operation: str
) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or not value or not set(value) <= allowed:
        names = ", ".join(sorted(allowed))
        raise ValueError(f"{operation} changes must be a non-empty subset of: {names}")
    return cast("Mapping[str, object]", value)


def _require_exact_keys(
    value: Mapping[str, object], expected: set[str], operation: str
) -> None:
    if set(value) != expected:
        raise ValueError(f"{operation} has missing or unknown keys")


def _atom_id(value: object, field: str) -> int:
    if type(value) is not int or cast("int", value) < 0:
        raise ValueError(f"{field} must be a nonnegative integer")
    return cast("int", value)


def _state_atom_id(value: object) -> int | None:
    if type(value) is int:
        return cast("int", value)
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def _element(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("element must be a non-empty string")
    return value.strip()


def _number(value: object, field: str) -> float:
    if not is_document_number(value):
        raise ValueError(f"{field} must be a finite JSON-safe number")
    return float(cast("Any", value))


def _color(value: object) -> str:
    if not is_hex_color(value):
        raise ValueError("color must be #rgb or #rrggbb hexadecimal")
    return cast("str", value)


def _boolean(value: object, field: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{field} must be a boolean")
    return cast("bool", value)


def _bond_values(
    order_value: object, style_value: object, color_value: object
) -> tuple[int, str, str]:
    if type(order_value) is not int or order_value not in VALID_BOND_ORDERS:
        raise ValueError("bond order must be 1, 2, or 3")
    if not isinstance(style_value, str) or style_value not in VALID_BOND_STYLES:
        raise ValueError("bond style is not supported")
    reason = incompatible_bond_style_reason(style_value, order_value)
    if reason is not None:
        raise ValueError(f"bond {reason}")
    return cast("int", order_value), style_value, _color(color_value)
