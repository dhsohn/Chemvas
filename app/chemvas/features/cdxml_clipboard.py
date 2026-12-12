"""Transfer selected chemistry without copying a source document onto the clipboard."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

from chemvas.domain.document.cdxml_source import validate_cdxml_source
from chemvas.domain.document.cdxml_stereo_descriptors import bond_edit_keeps_stereo
from chemvas.domain.document.clipboard_structure import validate_clipboard_structure
from chemvas.features.cdxml_native_writer import _NativeWriter
from chemvas.features.cdxml_preservation import PreservingImporter


def _pair(a: int, b: int) -> str:
    return f"{min(a, b)}:{max(a, b)}"


def _definition(node: ET.Element) -> dict[str, Any]:
    """Encode a single-port neutral contraction using local indices and offsets."""
    error = "Cannot copy this contracted atom without losing its native definition. Expand it first."
    fragment = node.find("fragment")
    if (
        fragment is None
        or len(node.findall("fragment")) != 1
        or set(fragment.attrib) - {"id", "BoundingBox", "Z"}
        or set(node.attrib)
        - {"NodeType", "id", "p", "Z", "color", "BoundingBox", "AtomID"}
        or any(child.tag not in ("fragment", "t") for child in node)
    ):
        raise ValueError(error)
    indices: dict[str, int] = {}
    nodes: list[list[float | None]] = []
    edges = []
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
                "NumHydrogens",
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
            nodes.append([px - x, py - y, number, None if h is None else int(h)])
        for bond in fragment.findall("b"):
            if set(bond.attrib) - {"id", "B", "E", "Order", "Z"}:
                raise ValueError(error)
            edges.append(
                [
                    indices[bond.attrib["B"]],
                    indices[bond.attrib["E"]],
                    bond.get("Order", "1"),
                ]
            )
    except (KeyError, ValueError) as exc:
        raise ValueError(error) from exc
    return {"kind": node.get("NodeType"), "nodes": nodes, "edges": edges}


def retain_structure(
    payload: dict[str, Any], source: dict[str, Any], by_id: dict[str, ET.Element]
) -> None:
    """A native binding can outlive a retype or bond edit. Transfer only live data."""
    model = source["baseline"]["model"]
    old_atoms = {str(k): v for k, v in model["atoms"].items()}
    definitions = {}
    for atom in payload["atoms"]:
        key = str(atom["id"])
        native = source["atoms"].get(key)
        if not native or old_atoms[key]["element"] != atom["element"]:
            continue
        node = by_id[native]
        if (
            node.get("NodeType") in ("Fragment", "Nickname")
            or node.find("fragment") is not None
        ):
            definitions[key] = _definition(node)
    old_bonds = {_pair(b["a"], b["b"]): b for b in model["bonds"]}
    orders = {}
    for bond in payload["bonds"]:
        key = _pair(bond["a"], bond["b"])
        identity = source["bonds"].get(key)
        if identity and bond_edit_keeps_stereo(old_bonds[key], bond):
            order = by_id[identity].get("Order")
            if order in ("1.5", "2.5"):
                orders[key] = [
                    order,
                    by_id[identity].get("Display", "Solid") == "Solid",
                ]
    if orders or definitions:
        payload["native_structure"] = {"orders": orders, "definitions": definitions}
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
    for dx, dy, number, h in definition["nodes"]:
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
    for a, b, order in definition["edges"]:
        ET.SubElement(fragment, "b", id=writer.fresh(), B=ids[a], E=ids[b], Order=order)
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
    for pair, (order, solid) in data["orders"].items():
        a, b = map(int, pair.split(":"))
        identity = writer.bond_native[_pair(id_map[a], id_map[b])]
        bond = by_id[identity]
        bond.set("Order", order)
        if solid and bond.get("Display") == "Dash":
            bond.set("Display", "Solid")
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
