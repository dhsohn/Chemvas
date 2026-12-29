"""Validation of clipboard selection payloads against the document schema."""

from __future__ import annotations

from collections.abc import Mapping

from chemvas.domain.document.schema import (
    CLIPBOARD_SELECTION_PAYLOAD_KEYS,
    CLIPBOARD_SELECTION_REQUIRED_KEYS,
    SUPPORTED_CLIPBOARD_VERSIONS,
    VALID_ARROW_KINDS,
)
from chemvas.domain.document.state_validation import (
    _perspective_coordinates,
    _validate_atom_annotation,
    _validate_atom_fields,
    _validate_group_states,
    _validate_mark_fields,
    _validate_note_fields,
    _validate_orbital_fields,
    _validate_ring_fields,
    _validated_bond_pairs,
    _validated_scene_state_list,
    validate_arrow_fields,
    validate_shape_fields,
    validate_ts_bracket_fields,
)
from chemvas.domain.document.state_values import (
    AtomPosition,
    _is_point_3d,
    _validated_clipboard_id,
)

from .images import validate_image_states

_REQUIRED_ATOM_KEYS = frozenset({"id", "element", "x", "y", "color", "explicit_label"})
_ALLOWED_ATOM_KEYS = _REQUIRED_ATOM_KEYS | {"annotation"}


def validate_clipboard_selection_payload(payload: Mapping[str, object]) -> bool:
    """Whitelist-validate a decoded clipboard selection payload.

    Clipboard MIME data sits outside the application's trust boundary (any other
    app or script can inject it), so paste input is held to the same standard as
    internal snapshot loading. This verifies the envelope and structural content.
    Returns ``True`` only when every section is well-formed, otherwise ``False``
    so the caller can reject the whole paste rather than build invalid scene state.
    """
    try:
        version = _validate_clipboard_envelope(payload)
        atom_ids, atom_positions = _validate_clipboard_atoms(payload.get("atoms"))
        bond_pairs = _validated_bond_pairs(
            payload.get("bonds"), atom_ids, clipboard=True
        )
        for ring_state in _validated_scene_state_list(payload.get("rings")):
            _validate_clipboard_ring(ring_state, atom_ids, bond_pairs, atom_positions)
        for mark_state in _validated_scene_state_list(payload.get("marks")):
            _validate_clipboard_mark(mark_state, atom_ids)
        _validate_clipboard_scene_items(payload.get("scene_items"), version)
        if "native_structure" in payload:
            from .clipboard_structure import validate_clipboard_structure

            validate_clipboard_structure(payload)
        _validate_clipboard_perspective(payload.get("perspective"), atom_ids)
        _validate_group_states(
            payload, atom_ids, item_keys=frozenset(("marks", "scene_items"))
        )
    except ValueError:
        return False
    return True


def _validate_clipboard_envelope(payload: Mapping[str, object]) -> int:
    if not isinstance(payload, Mapping) or payload.get("format") != "chemvas-selection":
        raise ValueError("Invalid clipboard payload.")
    version = payload.get("version")
    if type(version) is not int or version not in SUPPORTED_CLIPBOARD_VERSIONS:
        raise ValueError("Invalid clipboard payload.")
    if (
        not CLIPBOARD_SELECTION_REQUIRED_KEYS
        <= set(payload)
        <= CLIPBOARD_SELECTION_PAYLOAD_KEYS
    ):
        raise ValueError("Invalid clipboard payload.")
    return version


def _validate_clipboard_atoms(
    atoms: object,
) -> tuple[set[int], dict[int, AtomPosition]]:
    if not isinstance(atoms, list):
        raise ValueError("Invalid clipboard payload.")
    atom_ids: set[int] = set()
    atom_positions: dict[int, AtomPosition] = {}
    for atom_state in atoms:
        if not isinstance(atom_state, Mapping):
            raise ValueError("Invalid clipboard payload.")
        if not _REQUIRED_ATOM_KEYS <= set(atom_state) <= _ALLOWED_ATOM_KEYS:
            raise ValueError("Invalid clipboard payload.")
        atom_id = _validated_clipboard_id(atom_state.get("id"))
        if atom_id in atom_ids:
            raise ValueError("Invalid clipboard payload.")
        atom_positions[atom_id] = _validate_atom_fields(
            atom_state, error="Invalid clipboard payload."
        )
        if "annotation" in atom_state:
            _validate_atom_annotation(atom_state["annotation"])
        atom_ids.add(atom_id)

    return atom_ids, atom_positions


def _validate_clipboard_perspective(state: object, atom_ids: set[int]) -> None:
    if state is None:
        return
    atom_coords_3d = _perspective_coordinates(state)
    if not isinstance(atom_coords_3d, list):
        raise ValueError("Invalid clipboard payload.")
    seen_atom_ids: set[int] = set()
    for entry in atom_coords_3d:
        if not isinstance(entry, Mapping) or set(entry) != {"atom_id", "coords"}:
            raise ValueError("Invalid clipboard payload.")
        atom_id = _validated_clipboard_id(entry.get("atom_id"))
        if (
            atom_id in seen_atom_ids
            or atom_id not in atom_ids
            or not _is_point_3d(entry.get("coords"))
        ):
            raise ValueError("Invalid clipboard payload.")
        seen_atom_ids.add(atom_id)


def _validate_clipboard_ring(
    ring_state: Mapping[str, object],
    atom_ids: set[int],
    bond_pairs: set[tuple[int, int]],
    atom_positions: Mapping[int, AtomPosition],
) -> None:
    if ring_state.get("kind") != "ring":
        raise ValueError("Invalid clipboard payload.")
    _validate_ring_fields(
        ring_state,
        atom_ids,
        bond_pairs,
        atom_positions,
        clipboard=True,
        error="Invalid clipboard payload.",
    )


def _validate_clipboard_mark(
    mark_state: Mapping[str, object], atom_ids: set[int]
) -> None:
    if mark_state.get("kind") != "mark":
        raise ValueError("Invalid clipboard payload.")
    _validate_mark_fields(
        mark_state,
        atom_ids,
        kind_key="mark_kind",
        error="Invalid clipboard payload.",
    )


def _validate_clipboard_scene_items(states: object, version: int) -> None:
    scene_items = _validated_scene_state_list(states)
    validate_image_states([item for item in scene_items if item.get("kind") == "image"])
    for item in scene_items:
        _validate_clipboard_scene_item(item)
        if version == 2:
            kind = item.get("kind")
            if (kind == "note" and "rotation" in item) or (
                kind in {"image", "shape"} and "z" in item
            ):
                raise ValueError("Clipboard transforms require version 3.")


def _validate_clipboard_scene_item(item_state: Mapping[str, object]) -> None:
    kind = item_state.get("kind")
    if not isinstance(kind, str):
        raise ValueError("Invalid clipboard payload.")
    if kind == "note":
        _validate_note_fields(
            item_state,
            clipboard=True,
            error="Invalid clipboard payload.",
        )
        return
    if kind in VALID_ARROW_KINDS:
        validate_arrow_fields(item_state, error="Invalid clipboard payload.")
        return
    if kind == "ts_bracket":
        validate_ts_bracket_fields(item_state, error="Invalid clipboard payload.")
        return
    if kind == "shape":
        validate_shape_fields(item_state, error="Invalid clipboard payload.")
        return
    if kind == "image":
        # The complete image set was validated together before scene traversal.
        return
    if kind == "orbital":
        _validate_orbital_fields(
            item_state,
            kind_key="orbital_kind",
            error="Invalid clipboard payload.",
        )
        return
    raise ValueError("Invalid clipboard payload.")


__all__ = [
    "validate_clipboard_selection_payload",
]
