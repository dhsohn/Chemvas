"""Validate a source-pinned template request before creating an editor scene."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

from chemvas.domain.document import (
    MoleculeModel,
    deserialize_model_state,
    is_document_number,
)
from chemvas.domain.document.graphics_records import graphics_record_count
from chemvas.domain.document.inspection import component_inventory
from chemvas.domain.document.source_digest import is_source_digest
from chemvas.features.graph import first_matching_bond_id
from chemvas.features.rendering import PLAIN_DOUBLE_STYLES

from .template import TemplateInsertRequest

MAX_RING_SIZE = 12
MAX_TEMPLATE_POSITION = 1_000_000.0
_REQUEST_KEYS = {
    "format",
    "version",
    "source_sha256",
    "ring_size",
    "style",
    "position",
    "anchor",
}


def parse_template_request(
    state: dict[str, Any], raw: object, *, source_sha256: str, max_graphics_records: int
) -> TemplateInsertRequest:
    if not isinstance(raw, Mapping) or set(raw) != _REQUEST_KEYS:
        raise ValueError("template request has missing or unknown keys")
    if (
        raw["format"] != "chemvas-template-insertion"
        or type(raw["version"]) is not int
        or raw["version"] != 1
    ):
        raise ValueError(
            "template request must use chemvas-template-insertion version 1"
        )
    pin = raw["source_sha256"]
    if not is_source_digest(pin) or pin != source_sha256:
        raise ValueError("source_sha256 does not match the exact input document bytes")
    size, style = raw["ring_size"], raw["style"]
    if type(size) is not int or not 3 <= size <= MAX_RING_SIZE:
        raise ValueError(f"ring_size must be an integer from 3 to {MAX_RING_SIZE}")
    if not isinstance(style, str) or style not in {
        "regular",
        "benzene",
        "chair",
        "chair_flip",
        "boat",
    }:
        raise ValueError("style must be regular, benzene, chair, chair_flip, or boat")
    if style != "regular" and size != 6:
        raise ValueError("benzene, chair, chair_flip, and boat require ring_size 6")
    position = raw["position"]
    if (
        not isinstance(position, list)
        or len(position) != 2
        or any(
            not is_document_number(value) or abs(float(value)) > MAX_TEMPLATE_POSITION
            for value in position
        )
    ):
        raise ValueError(
            f"position must be two finite numbers within +/-{MAX_TEMPLATE_POSITION:g}"
        )
    if state.get("calculation_plan") is not None or state.get("perspective"):
        raise ValueError(
            "template insertion does not edit Calculation Plan or perspective documents"
        )
    if graphics_record_count(state) + 2 * size + 1 > max_graphics_records:
        raise ValueError(
            f"template insertion exceeds the {max_graphics_records}-graphics-record limit"
        )
    model = deserialize_model_state(state["model"])
    if (
        any(
            abs(value) > MAX_TEMPLATE_POSITION
            for atom in model.atoms.values()
            for value in (atom.x, atom.y)
        )
        or state["settings"]["bond_length_px"] > MAX_TEMPLATE_POSITION
    ):
        raise ValueError(
            "source geometry exceeds the supported template coordinate bounds"
        )
    component_inventory(state, model)
    atom_id, bond_id = _anchor(raw["anchor"], model)
    if atom_id is not None and style in {"chair", "chair_flip", "boat"}:
        raise ValueError(
            "chair and boat templates support free or bond anchors, not atom anchors"
        )
    anchor_ids = {atom_id} if atom_id is not None else set()
    if bond_id is not None:
        bond = model.bonds[bond_id]
        assert bond is not None
        anchor_ids = {bond.a, bond.b}
    # Report stereo on the anchor itself as well as on adjacent bonds before
    # the narrower CLI style allowlist can hide it behind a generic message.
    if anchor_ids and any(
        bond is not None
        and bond.style in {"wedge", "hash"}
        and (bond.a in anchor_ids or bond.b in anchor_ids)
        for bond in model.bonds
    ):
        raise ValueError("template anchors must not touch wedge/hash stereochemistry")
    if bond_id is not None:
        bond = model.bonds[bond_id]
        assert bond is not None
        allowed_orders = {1, 2} if style in {"regular", "benzene"} else {1}
        if bond.order not in allowed_orders or bond.style not in {
            "single",
            *PLAIN_DOUBLE_STYLES,
        }:
            raise ValueError(
                "template bond anchor must be plain single, or plain double "
                "for regular rings and benzene"
            )
    for group in state.get("groups", []):
        if not anchor_ids.isdisjoint(group.get("atoms", [])):
            raise ValueError("template anchors must not split an existing native group")
    return TemplateInsertRequest(
        ring_size=size,
        ring_style=style,
        cursor_pos=(float(position[0]), float(position[1])),
        atom_id=atom_id,
        bond_id=bond_id,
    )


def _anchor(raw: object, model: MoleculeModel) -> tuple[int | None, int | None]:
    if not isinstance(raw, Mapping):
        raise ValueError("anchor must be an explicit free, atom, or bond object")
    kind = raw.get("kind")
    keys = {"free": {"kind"}, "atom": {"kind", "atom_id"}, "bond": {"kind", "a", "b"}}
    if not isinstance(kind, str) or kind not in keys or set(raw) != keys[kind]:
        raise ValueError("anchor has missing or unknown keys")
    ids = [raw[key] for key in sorted(keys[kind] - {"kind"})]
    if any(type(atom_id) is not int or atom_id not in model.atoms for atom_id in ids):
        raise ValueError("anchor atom IDs must reference existing atoms")
    if kind == "atom":
        return cast("int", raw["atom_id"]), None
    if kind == "bond":
        if raw["a"] == raw["b"]:
            raise ValueError("anchor bond endpoints must be distinct")
        bond_id = first_matching_bond_id(model.bonds, raw["a"], raw["b"])
        if bond_id is None:
            raise ValueError("anchor bond does not exist")
        return None, bond_id
    return None, None
