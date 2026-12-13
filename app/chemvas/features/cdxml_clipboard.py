"""Transfer selected chemistry without copying a source document onto the clipboard."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

from chemvas.domain.document.cdxml_source import validate_cdxml_source
from chemvas.domain.document.cdxml_stereo_descriptors import (
    ATOM_STEREO_DESCRIPTORS,
    BOND_STEREO_DESCRIPTORS,
    OUTER_ATOM_ATTRIBUTES,
    baseline_mark_charges,
    bond_edit_invalidates_hydrogens,
    bond_edit_keeps_stereo,
    stereo_edit_seeds,
)
from chemvas.domain.document.clipboard_structure import validate_clipboard_structure
from chemvas.domain.document.marks import CHARGE_MARK_POLARITY
from chemvas.features.cdxml_native_writer import (
    _NativeWriter,
    incompatible_hydrogen_sites,
    native_element_identity,
)
from chemvas.features.cdxml_preservation import PreservingImporter


def _pair(a: int, b: int) -> str:
    return f"{min(a, b)}:{max(a, b)}"


def _attributes(node: ET.Element, names: tuple[str, ...]) -> dict[str, Any]:
    attrs: dict[str, Any] = {k: node.attrib[k] for k in names if k in node.attrib}
    if "NumHydrogens" in attrs:
        value = attrs["NumHydrogens"]
        if not value.isascii() or not value.isdecimal() or len(value) > 3:
            raise ValueError("Invalid native NumHydrogens.")
        attrs["NumHydrogens"] = int(value)
    return attrs


def _definition(node: ET.Element, intact: bool) -> dict[str, Any]:
    """Encode a single-port neutral contraction using local indices and offsets."""
    error = "Cannot copy this contracted atom without losing its native definition. Expand it first."
    fragment = node.find("fragment")
    if (
        fragment is None
        or len(node.findall("fragment")) != 1
        or set(fragment.attrib) - {"id", "BoundingBox", "Z"}
        or set(node.attrib)
        - {
            "NodeType",
            "id",
            "p",
            "Z",
            "color",
            "BoundingBox",
            "AtomID",
            *OUTER_ATOM_ATTRIBUTES,
        }
        or any(child.tag not in ("fragment", "t") for child in node)
    ):
        raise ValueError(error)
    indices: dict[str, int] = {}
    nodes: list[list[float | None]] = []
    edges: list[list[int | str]] = []
    node_attrs = {}
    edge_attrs = {}
    try:
        x, y = map(float, node.attrib["p"].split())
        for child in fragment:
            if len(child) or child.tag not in ("n", "b"):
                raise ValueError(error)
            if child.tag == "b":
                continue
            if set(child.attrib) - {
                "id",
                "p",
                "NodeType",
                "Element",
                *OUTER_ATOM_ATTRIBUTES,
                "Z",
            }:
                raise ValueError(error)
            kind = child.get("NodeType", "Element")
            if kind not in ("Element", "ExternalConnectionPoint"):
                raise ValueError(error)
            px, py = map(float, child.attrib["p"].split())
            number = int(child.get("Element", "6")) if kind == "Element" else 0
            h = child.get("NumHydrogens")
            indices[child.attrib["id"]] = len(nodes)
            if intact and (attrs := _attributes(child, ATOM_STEREO_DESCRIPTORS)):
                node_attrs[str(len(nodes))] = attrs
            nodes.append([px - x, py - y, number, None if h is None else int(h)])
        for bond in fragment.findall("b"):
            if set(bond.attrib) - {
                "id",
                "B",
                "E",
                "Order",
                "Z",
                *BOND_STEREO_DESCRIPTORS,
            }:
                raise ValueError(error)
            if intact and (attrs := _attributes(bond, BOND_STEREO_DESCRIPTORS)):
                edge_attrs[str(len(edges))] = attrs
            edges.append(
                [
                    indices[bond.attrib["B"]],
                    indices[bond.attrib["E"]],
                    bond.get("Order", "1"),
                ]
            )
    except (KeyError, ValueError) as exc:
        raise ValueError(error) from exc
    result: dict[str, Any] = {
        "kind": node.get("NodeType"),
        "nodes": nodes,
        "edges": edges,
    }
    if node_attrs:
        result["node_attributes"] = node_attrs
    if edge_attrs:
        result["edge_attributes"] = edge_attrs
    return result


def _affected_atoms(changed: set[int], bonds: list[dict[str, Any]]) -> set[int]:
    neighbors: dict[int, set[int]] = {}
    for bond in bonds:
        a, b = bond["a"], bond["b"]
        neighbors.setdefault(a, set()).add(b)
        neighbors.setdefault(b, set()).add(a)
    pending = list(changed)
    while pending:
        for other in neighbors.get(pending.pop(), set()) - changed:
            changed.add(other)
            pending.append(other)
    return changed


def discard_partial_attributes(payload: dict[str, Any], boundary: set[int]) -> None:
    """A newly attached, unselected neighbor is invisible in both serialized graphs."""
    data = payload.get("native_structure")
    if not data or not boundary:
        return
    affected = _affected_atoms(boundary.copy(), payload["bonds"])
    atoms = data.get("atom_attributes", {})
    for key in affected:
        attrs = atoms.get(str(key), {})
        for name in ATOM_STEREO_DESCRIPTORS:
            attrs.pop(name, None)
        if key in boundary or not attrs:
            atoms.pop(str(key), None)
        definition = data["definitions"].get(str(key), {})
        definition.pop("node_attributes", None)
        definition.pop("edge_attributes", None)
    for bond in payload["bonds"]:
        if bond["a"] in affected:
            data.get("bond_attributes", {}).pop(_pair(bond["a"], bond["b"]), None)
    for field in ("atom_attributes", "bond_attributes"):
        if not data.get(field):
            data.pop(field, None)
    if not any(data.values()):
        del payload["native_structure"]


def _changed_atoms(
    payload: dict[str, Any], source: dict[str, Any], by_id: dict[str, ET.Element]
) -> tuple[set[int], set[int]]:
    """Return original components with stale stereo and local hydrogen edits."""
    model = source["baseline"]["model"]
    selected = {
        str(a["id"]): {k: v for k, v in a.items() if k not in ("id", "annotation")}
        for a in payload["atoms"]
    }
    pasted = baseline_mark_charges(source)
    marks = {
        m.get("atom_id"): CHARGE_MARK_POLARITY[m["mark_kind"]]
        for m in payload["marks"]
        if m["mark_kind"] in CHARGE_MARK_POLARITY
    }
    removed = set(source["baseline_items"].get("images", [])) - set(
        source["items"].get("images", [])
    )
    cleared = {
        ref.get("object")
        for identity in removed
        if identity
        for ref in by_id[identity].findall("represent")
        if ref.get("attribute") == "Charge"
    }
    changed = set(map(int, stereo_edit_seeds(model, selected)))
    local = set()
    for key in model["atoms"]:
        aid = int(key)
        native = source["atoms"].get(str(key))
        if not native or native in cleared or marks.get(aid) != pasted.get(str(key)):
            local.add(aid)
    old = {_pair(b["a"], b["b"]): b for b in model["bonds"]}
    new = {_pair(b["a"], b["b"]): b for b in payload["bonds"]}
    for pair in old.keys() | new.keys():
        if (
            pair not in old
            or pair not in new
            or not bond_edit_keeps_stereo(old[pair], new[pair])
        ):
            endpoints = pair.split(":")
            changed.update(map(int, endpoints))
            identity = source["bonds"].get(pair)
            if bond_edit_invalidates_hydrogens(
                old.get(pair),
                new.get(pair),
                by_id[identity].get("Order") if identity else None,
            ):
                local.update(map(int, endpoints))
    return _affected_atoms(changed | local, model["bonds"]), local


def retain_structure(
    payload: dict[str, Any], source: dict[str, Any], by_id: dict[str, ET.Element]
) -> None:
    """A native binding can outlive a retype or bond edit. Transfer only live data."""
    model = source["baseline"]["model"]
    old_atoms = {str(k): v for k, v in model["atoms"].items()}
    changed, local = _changed_atoms(payload, source, by_id)
    # Reopened files may no longer have the original bond order.
    incompatible = incompatible_hydrogen_sites(payload["bonds"])
    atom_attrs = {}
    bond_attrs = {}
    definitions = {}
    for atom in payload["atoms"]:
        key = str(atom["id"])
        native = source["atoms"].get(key)
        if not native:
            continue
        label_identity = native_element_identity(atom["element"])
        if old_atoms[key]["element"] != atom["element"]:
            # A retype owns its new count even if no source attributes survive.
            if label_identity is not None and label_identity[1] is not None:
                if atom["id"] in incompatible:
                    raise ValueError("Native bonds conflict with the hydrogen label.")
                atom_attrs[key] = {"NumHydrogens": label_identity[1]}
            continue
        node = by_id[native]
        intact = atom["id"] not in changed
        if (
            node.get("NodeType") in ("Fragment", "Nickname")
            or node.find("fragment") is not None
        ):
            definitions[key] = _definition(node, intact)
        elif label_identity is not None:
            number, count = label_identity
            if (
                node.get("NodeType", "Element") != "Element"
                or "GenericNickname" in node.attrib
                or node.get("Element", "6") != str(number)
            ):
                kind = "hydrogen" if count is not None else "element"
                raise ValueError(f"Native atom conflicts with its {kind} label.")
            if count is not None and (
                atom["id"] in local
                or atom["id"] in incompatible
                or _attributes(node, ("NumHydrogens",)).get("NumHydrogens", count)
                != count
            ):
                raise ValueError("Native atom conflicts with its hydrogen label.")
        names = OUTER_ATOM_ATTRIBUTES if intact else ("NumHydrogens",)
        if atom["id"] not in local and (attrs := _attributes(node, names)):
            atom_attrs[key] = attrs
    old_bonds = {_pair(b["a"], b["b"]): b for b in model["bonds"]}
    orders = {}
    for bond in payload["bonds"]:
        key = _pair(bond["a"], bond["b"])
        identity = source["bonds"].get(key)
        if identity and bond_edit_keeps_stereo(old_bonds[key], bond):
            if bond["a"] not in changed and (
                attrs := _attributes(by_id[identity], BOND_STEREO_DESCRIPTORS)
            ):
                bond_attrs[key] = attrs
            order = by_id[identity].get("Order")
            if order in ("1.5", "2.5"):
                orders[key] = [
                    order,
                    by_id[identity].get("Display", "Solid") == "Solid",
                ]
    if orders or definitions or atom_attrs or bond_attrs:
        data = payload["native_structure"] = {
            "orders": orders,
            "definitions": definitions,
        }
        if atom_attrs:
            data["atom_attributes"] = atom_attrs
        if bond_attrs:
            data["bond_attributes"] = bond_attrs
        try:
            validate_clipboard_structure(payload)
        except ValueError as exc:
            raise ValueError(
                "Cannot copy this native structure safely. Select the complete single-port group and its attached bond."
            ) from exc


def _restore_definition(
    writer: _NativeWriter, key: str, label: str, definition: dict[str, Any]
) -> None:
    node = writer.byid[writer.atom_native[key]]
    node.attrib.pop("Element", None)
    node.set("NodeType", definition["kind"])
    fragment = ET.SubElement(node, "fragment", id=writer.fresh())
    x, y = map(float, node.attrib["p"].split())
    ids = []
    for index, (dx, dy, number, h) in enumerate(definition["nodes"]):
        ids.append(writer.fresh())
        child = ET.SubElement(
            fragment, "n", id=ids[-1], p=f"{x + dx:.12g} {y + dy:.12g}"
        )
        if number:
            child.set("Element", str(number))
        else:
            child.set("NodeType", "ExternalConnectionPoint")
        if h is not None:
            child.set("NumHydrogens", str(h))
        child.attrib.update(definition.get("node_attributes", {}).get(str(index), {}))
    for index, (a, b, order) in enumerate(definition["edges"]):
        bond = ET.SubElement(
            fragment, "b", id=writer.fresh(), B=ids[a], E=ids[b], Order=order
        )
        bond.attrib.update(definition.get("edge_attributes", {}).get(str(index), {}))
    writer.append_label(node, label)


def extend_native_source(
    source: dict[str, Any] | None,
    payload: dict[str, Any],
    id_map: dict[int, int],
    state: dict[str, Any],
    page_size: tuple[float, float],
) -> dict[str, Any]:
    """Append a disjoint graph to a private baseline, leaving prior edits pending."""
    validate_clipboard_structure(payload)
    if source is None:
        w, h = page_size
        source = PreservingImporter(
            f'<CDXML><page id="1" BoundingBox="0 0 {w} {h}"/></CDXML>'
        ).state()["cdxml_source"]
    # Keep unedited baseline records shared across history entries. Only new
    # containers and the private XML tree below receive writes.
    result = dict(source)
    baseline = result["baseline"] = dict(source["baseline"])
    model = baseline["model"] = dict(baseline["model"])
    model["bonds"] = list(model["bonds"])
    current = state["model"]
    new_ids = set(id_map.values())
    data = payload["native_structure"]
    definitions = {id_map[int(k)]: v for k, v in data["definitions"].items()}
    additions = {
        int(k): dict(v) for k, v in current["atoms"].items() if int(k) in new_ids
    }
    if new_ids.intersection(map(int, model["atoms"])):
        raise ValueError("Cannot reuse existing native atom identities.")
    bonds = [
        dict(b) for b in current["bonds"] if b["a"] in new_ids and b["b"] in new_ids
    ]
    # Reuse native allocation, color tables, bond displays and component logic.
    # Contracted nodes are populated only after the writer has wired their ports.
    model["atoms"] = {int(k): v for k, v in model["atoms"].items()}
    staged = {**model, "atoms": dict(model["atoms"]), "bonds": list(model["bonds"])}
    for key, atom in additions.items():
        staged["atoms"][key] = (
            dict(atom, element="C", explicit_label=False)
            if key in definitions
            else atom
        )
    staged["bonds"].extend(bonds)
    staged["next_atom_id"] = max(current["next_atom_id"], model["next_atom_id"])
    writer = _NativeWriter(
        {
            **baseline,
            "model": staged,
            "cdxml_source": {**source, "items": source["baseline_items"]},
        },
        None,
    )
    writer.add_atoms()
    writer.update_bonds()
    for key, definition in definitions.items():
        _restore_definition(writer, str(key), additions[key]["element"], definition)
    by_id = {e.get("id"): e for e in writer.root.iter("b")}
    for key, attrs in data.get("atom_attributes", {}).items():
        node = writer.byid[writer.atom_native[str(id_map[int(key)])]]
        node.attrib.update({k: str(v) for k, v in attrs.items()})
    for pair, attrs in data.get("bond_attributes", {}).items():
        a, b = map(int, pair.split(":"))
        by_id[writer.bond_native[_pair(id_map[a], id_map[b])]].attrib.update(attrs)
    for pair, (order, solid) in data["orders"].items():
        a, b = map(int, pair.split(":"))
        identity = writer.bond_native[_pair(id_map[a], id_map[b])]
        bond = by_id[identity]
        bond.set("Order", order)
        if solid and bond.get("Display") == "Dash":
            bond.set("Display", "Solid")
    charges = [
        dict(m)
        for m in state.get("marks", [])
        if m.get("atom_id") in new_ids and m["kind"] in CHARGE_MARK_POLARITY
    ]
    charged = {writer.atom_native[str(m["atom_id"])] for m in charges}
    writer.apply_label_hydrogens(clipboard_charges=charged)
    if charges:
        baseline["marks"] = [*baseline.get("marks", []), *charges]
        result["baseline_items"] = {
            **source["baseline_items"],
            "marks": [
                *source["baseline_items"].get("marks", []),
                *([None] * len(charges)),
            ],
        }
    model["atoms"].update(additions)
    model["bonds"].extend(bonds)
    model["next_atom_id"] = max(current["next_atom_id"], model["next_atom_id"])
    result.update(
        xml=ET.tostring(writer.root, encoding="unicode"),
        atoms=writer.atom_native,
        bonds=writer.bond_native,
    )
    result["items"] = state.get("cdxml_source", {}).get("items", {}) or {
        k: [None] * len(state.get(k, [])) for k in result["baseline_items"]
    }
    validate_cdxml_source(result, state)
    return result
