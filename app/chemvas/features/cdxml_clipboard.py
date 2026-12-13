"""Transfer selected chemistry without copying a source document onto the clipboard."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING, Any

from chemvas.domain.document.cdxml_source import validate_cdxml_source
from chemvas.domain.document.cdxml_stereo_descriptors import (
    ATOM_STEREO_DESCRIPTORS,
    ATTACHMENT_ENDPOINTS,
    BOND_QUERIES,
    BOND_STEREO_DESCRIPTORS,
    ENHANCED_STEREO,
    OUTER_ATOM_ATTRIBUTES,
    baseline_mark_charges,
    bond_edit_invalidates_hydrogens,
    bond_edit_keeps_stereo,
    live_attachments,
    stereo_edit_seeds,
)
from chemvas.domain.document.clipboard_structure import (
    ATOM_QUERY_PROPERTIES,
    ATOM_QUERY_VALUES,
    MAX_STEREO_GROUP,
    enhanced_group,
    validate_clipboard_structure,
)
from chemvas.domain.document.marks import CHARGE_MARK_POLARITY
from chemvas.features.cdxml_live_membership import (
    LiveNativeMembership,
    copied_circular_ordering,
)
from chemvas.features.cdxml_native_transfer_policy import CUT_SUFFIX as _CUT_SUFFIX
from chemvas.features.cdxml_native_transfer_policy import (
    refuse_broken_as_drawn_rings,
    refuse_unsupported_atom,
    refuse_unsupported_bond,
    trailing_label,
)
from chemvas.features.cdxml_native_writer import (
    _NativeWriter,
    explicit_ambiguous_number,
    incompatible_hydrogen_sites,
    native_element_identity,
    native_generic_nickname,
)
from chemvas.features.cdxml_preservation import PreservingImporter

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


def _pair(a: int, b: int) -> str:
    return f"{min(a, b)}:{max(a, b)}"


def _validated_atom_query(node: ET.Element) -> dict[str, str]:
    found: dict[str, str] = {}
    for name in ATOM_QUERY_PROPERTIES:
        if name not in node.attrib:
            continue
        value = node.attrib[name]
        if value not in ATOM_QUERY_VALUES[name]:
            raise ValueError(f"Cannot copy this atom query ({name}). {_CUT_SUFFIX}")
        found[name] = value
    return found


def _store_retyped_atom(
    atom: dict[str, Any],
    key: str,
    query: dict[str, str],
    *,
    incompatible: set[int],
    atom_attrs: dict[str, Any],
    labels: list[int],
) -> None:
    """Keep the new label. Baseline isotope and stereo stay behind."""
    label_identity = native_element_identity(atom["element"])
    record: dict[str, Any] = {}
    if label_identity is not None and label_identity[1] is not None:
        if atom["id"] in incompatible:
            raise ValueError("Native bonds conflict with the hydrogen label.")
        record["NumHydrogens"] = label_identity[1]
    elif native_generic_nickname(atom["element"]):
        labels.append(atom["id"])
    record.update(query)
    if record:
        atom_attrs[key] = record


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


def discard_partial_attributes(
    payload: dict[str, Any],
    boundary: set[int],
    document_bonds: Iterable[tuple[int, int]],
) -> None:
    """A newly attached, unselected neighbor is invisible in both serialized graphs.

    ``document_bonds`` is every live bond, selected or not. It lets an
    ``As Drawn`` ring count notice a ring broken away from the atom itself.
    """
    data = payload.get("native_structure")
    if not data:
        return
    as_drawn = [
        int(key)
        for key, attrs in data.get("atom_attributes", {}).items()
        if attrs.get("RingBondCount") == "As Drawn"
    ]
    if as_drawn:
        refuse_broken_as_drawn_rings(
            as_drawn,
            ((b["a"], b["b"]) for b in payload["bonds"]),
            document_bonds,
        )
    if not boundary:
        return
    affected = _affected_atoms(boundary.copy(), payload["bonds"])
    atoms = data.get("atom_attributes", {})
    for key in affected:
        if key in boundary:
            data.get("coordination", {}).pop(str(key), None)
        attrs = atoms.get(str(key), {})
        if enhanced_group(attrs):
            raise ValueError("Select the complete enhanced stereo structure.")
        if key in boundary and any(name in attrs for name in ATOM_QUERY_PROPERTIES):
            raise ValueError(
                "Cannot copy this atom query without the bonds attached to it. "
                + _CUT_SUFFIX
            )
        for name in ATOM_STEREO_DESCRIPTORS:
            attrs.pop(name, None)
        if key in boundary and attrs.get("trailing_label"):
            raise ValueError(
                "Select the complete trailing label attachment. " + _CUT_SUFFIX
            )
        if key in boundary or not attrs:
            atoms.pop(str(key), None)
        definition = data["definitions"].get(str(key), {})
        definition.pop("node_attributes", None)
        definition.pop("edge_attributes", None)
    for bond in payload["bonds"]:
        if bond["a"] in affected:
            records = data.get("bond_attributes", {})
            pair = _pair(bond["a"], bond["b"])
            attrs = records.get(pair, {})
            for name in BOND_STEREO_DESCRIPTORS:
                attrs.pop(name, None)
            if not attrs:
                records.pop(pair, None)
    for field in ("atom_attributes", "bond_attributes", "coordination"):
        if not data.get(field):
            data.pop(field, None)
    _scope_native_components(payload)


def _scope_native_components(payload: dict[str, Any]) -> None:
    """Keep whole connected components only where native records survive."""
    data = payload["native_structure"]
    seeds = set(data.get("native_labels", []))
    for field in ("definitions", "atom_attributes", "coordination", "atomic_numbers"):
        seeds.update(map(int, data.get(field, {})))
    for field in ("orders", "bond_attributes"):
        seeds.update(int(pair.split(":")[0]) for pair in data.get(field, {}))
    # A crossing can point into a disconnected component with no attributes
    # of its own. Both bonds need IDs from the native writer.
    for record in data.get("bond_attributes", {}).values():
        seeds.update(int(ref.split(":")[0]) for ref in record.get("CrossingBonds", []))
    owned = _affected_atoms(seeds, payload["bonds"])
    if not owned:
        del payload["native_structure"]
    elif len(owned) < len(payload["atoms"]):
        data["native_atoms"] = sorted(owned)


def _changed_atoms(
    payload: dict[str, Any], source: dict[str, Any], by_id: dict[str, ET.Element]
) -> tuple[set[int], set[int], set[int]]:
    """Identify stale stereo components, hydrogen sites and coordination sites."""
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
    coordination = local.copy()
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
            coordination.update(map(int, endpoints))
            identity = source["bonds"].get(pair)
            if bond_edit_invalidates_hydrogens(
                old.get(pair),
                new.get(pair),
                by_id[identity].get("Order") if identity else None,
            ):
                local.update(map(int, endpoints))
    return _affected_atoms(changed | local, model["bonds"]), local, coordination


def _transfer_bonds(
    payload: dict[str, Any],
    source: dict[str, Any],
    by_id: dict[str, ET.Element],
    changed: set[int],
    pairs: dict[str, str],
    membership: LiveNativeMembership,
    parents: Mapping[ET.Element, ET.Element],
) -> tuple[dict[str, list[Any]], dict[str, dict[str, Any]], set[int]]:
    """Use the same effective order for transfer and hydrogen validation."""
    model = source["baseline"]["model"]
    bond_attrs = {}
    old_bonds = {_pair(b["a"], b["b"]): b for b in model["bonds"]}
    selected = {_pair(b["a"], b["b"]) for b in payload["bonds"]}
    retyped = set(membership.retyped_atoms)
    # A crossing owned outside the selection would dangle after Cut.
    # A deleted owner is only still named by the baseline XML.
    for identity, pair in pairs.items():
        if identity not in membership.live_bonds:
            continue
        if pair not in selected and any(
            pairs.get(ref) in selected
            for ref in by_id[identity].get("CrossingBonds", "").split()
        ):
            raise ValueError("Select all bonds linked by CrossingBonds.")
    orders = {}
    chemical_bonds: list[tuple[int, int, float]] = []
    for bond in payload["bonds"]:
        key = _pair(bond["a"], bond["b"])
        chemical_order = bond["order"]
        identity = source["bonds"].get(key)
        attrs: dict[str, Any] = {}
        if identity:
            node = by_id[identity]
            refuse_unsupported_bond(node, parents)
            offsets = live_attachments(node, retyped)
            # Encode against payload a/b, independent of source XML direction.
            for side, (_, name) in zip(("a", "b"), ATTACHMENT_ENDPOINTS, strict=True):
                endpoint = source["atoms"][str(bond[side])]
                if endpoint in offsets:
                    attrs[name] = offsets[endpoint]
            if "CrossingBonds" in node.attrib:
                try:
                    attrs["CrossingBonds"] = [
                        pairs[ref]
                        for ref in node.attrib["CrossingBonds"].split(None, 64)
                    ]
                except KeyError as exc:
                    raise ValueError("Invalid native CrossingBonds.") from exc
        if identity and bond_edit_keeps_stereo(old_bonds[key], bond):
            attrs.update(_attributes(node, ("Display2", *BOND_QUERIES)))
            if "BondCircularOrdering" in node.attrib:
                raw_refs = node.attrib["BondCircularOrdering"].split(None, 16)
                try:
                    resolved = [pairs[ref] for ref in raw_refs]
                except KeyError as exc:
                    raise ValueError("Invalid native BondCircularOrdering.") from exc
                kept = copied_circular_ordering(
                    raw_refs,
                    resolved,
                    endpoints=(bond["a"], bond["b"]),
                    selected=selected,
                    membership=membership,
                )
                if kept is not None:
                    attrs["BondCircularOrdering"] = kept
            if bond["a"] not in changed:
                attrs.update(_attributes(node, BOND_STEREO_DESCRIPTORS))
            order = node.get("Order")
            if order in ("1.5", "2.5"):
                chemical_order = float(order)
                orders[key] = [
                    order,
                    by_id[identity].get("Display", "Solid") == "Solid",
                ]
        if attrs:
            bond_attrs[key] = attrs
        chemical_bonds.append((bond["a"], bond["b"], chemical_order))
    incompatible = incompatible_hydrogen_sites(chemical_bonds)
    return orders, bond_attrs, incompatible


def _implicit_hydrogen_label(
    node: ET.Element, identity: tuple[int, int | None], changed_valence: bool
) -> bool:
    """Validate the element and distinguish an omitted count from a stored one."""
    number, count = identity
    if (
        node.get("NodeType", "Element") != "Element"
        or "GenericNickname" in node.attrib
        or node.get("Element", "6") != str(number)
    ):
        kind = "hydrogen" if count is not None else "element"
        raise ValueError(f"Native atom conflicts with its {kind} label.")
    if count is None:
        return False
    stored = _attributes(node, ("NumHydrogens",))
    if changed_valence or stored.get("NumHydrogens", count) != count:
        raise ValueError("Native atom conflicts with its hydrogen label.")
    return "NumHydrogens" not in stored


def _check_enhanced_selection(
    selected: dict[ET.Element, bool],
    by_id: dict[str, ET.Element],
    membership: LiveNativeMembership,
) -> None:
    groups = set()
    for node, intact in selected.items():
        if group := enhanced_group(node.attrib):
            if (
                not intact
                or node.get("NodeType", "Element") != "Element"
                or any(child.tag != "t" for child in node)
                or set(node.attrib)
                - {
                    "id",
                    "p",
                    "Z",
                    "color",
                    "BoundingBox",
                    "AtomID",
                    "NodeType",
                    "Element",
                    "Charge",
                    "Geometry",
                    "BondOrdering",
                    *OUTER_ATOM_ATTRIBUTES,
                    *ENHANCED_STEREO,
                    *ATOM_QUERY_PROPERTIES,
                }
            ):
                raise ValueError("Cannot safely copy this enhanced stereo atom.")
            groups.add(group)
    if groups:
        # A single enhanced group can span disconnected fragments.
        for node in by_id.values():
            if not membership.still_in_enhanced_group(node.get("id")):
                continue
            if node not in selected and enhanced_group(node.attrib) in groups:
                raise ValueError("Select all members of the enhanced stereo group.")


def retain_structure(
    payload: dict[str, Any],
    source: dict[str, Any],
    by_id: dict[str, ET.Element],
    membership: LiveNativeMembership,
    root: ET.Element,
) -> None:
    """A native binding can outlive a retype or bond edit. Transfer only live data."""
    parents = {child: parent for parent in root.iter() for child in parent}
    changed, local, stale_coordination = _changed_atoms(payload, source, by_id)
    pairs = {identity: pair for pair, identity in source["bonds"].items()}
    coordination: dict[str, dict[str, Any]] = {}
    orders, bond_attrs, incompatible = _transfer_bonds(
        payload, source, by_id, changed, pairs, membership, parents
    )
    atom_attrs: dict[str, dict[str, Any]] = {}
    definitions = {}
    labels: list[int] = []
    numbers = {}
    selected: dict[ET.Element, bool] = {}
    for atom in payload["atoms"]:
        key = str(atom["id"])
        native = source["atoms"].get(key)
        if not native:
            continue
        node = by_id[native]
        refuse_unsupported_atom(node, parents)
        query = _validated_atom_query(node)
        if membership.dropped_baseline_chemistry(native):
            # A retype owns its new count. Stale isotope and stereo stay behind.
            _store_retyped_atom(
                atom,
                key,
                query,
                incompatible=incompatible,
                atom_attrs=atom_attrs,
                labels=labels,
            )
            continue
        label_identity = native_element_identity(atom["element"])
        nickname = native_generic_nickname(atom["element"])
        intact = atom["id"] not in changed
        selected[node] = intact
        number = explicit_ambiguous_number(node, atom["element"])
        if number is not None:
            numbers[key] = number
        if (
            node.get("NodeType") in ("Fragment", "Nickname")
            or node.find("fragment") is not None
        ):
            definitions[key] = _definition(node, intact)
        elif nickname:
            labels.append(atom["id"])
            if (
                node.get("NodeType") != "GenericNickname"
                or node.get("GenericNickname") != nickname
                or "Element" in node.attrib
            ):
                raise ValueError("Native atom conflicts with its generic label.")
            if "BondOrdering" in node.attrib and atom["id"] in stale_coordination:
                raise ValueError(
                    "Select the complete generic attachment before copying."
                )
        elif label_identity is not None:
            # A previously isolated, explicitly labelled site may gain its
            # first single bond. Use the same written count as the native save.
            count = label_identity[1]
            attached = atom["id"] in membership.added_sites and count is not None
            implicit = _implicit_hydrogen_label(
                node,
                label_identity,
                atom["id"] in incompatible or (atom["id"] in local and not attached),
            )
            if attached:
                atom_attrs[key] = {"NumHydrogens": count}
            elif implicit:
                labels.append(atom["id"])
        if key not in definitions and atom["id"] not in stale_coordination:
            record = _attributes(node, ("Geometry",))
            if "BondOrdering" in node.attrib:
                try:
                    record["BondOrdering"] = [
                        0 if ref == "0" else pairs[ref]
                        for ref in node.attrib["BondOrdering"].split(None, 16)
                    ]
                except KeyError as exc:
                    raise ValueError("Invalid native BondOrdering.") from exc
            if record:
                coordination[key] = record
        names = (
            (*OUTER_ATOM_ATTRIBUTES, *ENHANCED_STEREO) if intact else ("NumHydrogens",)
        )
        if atom["id"] not in local and (attrs := _attributes(node, names)):
            atom_attrs[key] = attrs
        if any(trailing_label(text) for text in node.findall("t")):
            atom_attrs.setdefault(key, {})["trailing_label"] = True
        if query and key not in definitions:
            atom_attrs.setdefault(key, {}).update(query)
    _check_enhanced_selection(selected, by_id, membership)
    if any(
        (orders, definitions, atom_attrs, bond_attrs, coordination, labels, numbers)
    ):
        data: dict[str, Any] = {
            "orders": orders,
            "definitions": definitions,
        }
        payload["native_structure"] = data
        if numbers:
            data["atomic_numbers"] = numbers
        if labels:
            data["native_labels"] = labels
        if coordination:
            data["coordination"] = coordination
        if atom_attrs:
            data["atom_attributes"] = atom_attrs
        if bond_attrs:
            data["bond_attributes"] = bond_attrs
        _scope_native_components(payload)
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
    data = payload["native_structure"]
    new_ids = {id_map[i] for i in data.get("native_atoms", id_map)}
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
    writer.add_atoms(
        atomic_numbers={
            str(id_map[int(k)]): v for k, v in data.get("atomic_numbers", {}).items()
        }
    )
    writer.update_bonds()
    for key, definition in definitions.items():
        _restore_definition(writer, str(key), additions[key]["element"], definition)
    by_id = {e.get("id"): e for e in writer.root.iter("b")}
    used: set[int] = set()
    available = (i for i in range(1, MAX_STEREO_GROUP + 1) if i not in used)
    assigned: dict[tuple[str, int], int] = {}
    for key, attrs in data.get("atom_attributes", {}).items():
        node = writer.byid[writer.atom_native[str(id_map[int(key)])]]
        if group := enhanced_group(attrs):
            if not assigned:
                used.update(
                    existing[1]
                    for other in writer.root.iter()
                    if (existing := enhanced_group(other.attrib))
                )
            if group not in assigned:
                number = group[1] if group[1] not in used else next(available, None)
                if number is None:
                    raise ValueError("No enhanced stereo group number available.")
                used.add(number)
                assigned[group] = number
            attrs = dict(attrs, EnhancedStereoGroup=str(assigned[group]))
        if attrs.get("trailing_label"):
            text = node.find("t")
            if text is None:
                raise ValueError("A trailing label needs visible text.")
            text.attrib.update(LabelAlignment="Right", LabelJustification="Right")
            attrs = {k: v for k, v in attrs.items() if k != "trailing_label"}
        node.attrib.update({k: str(v) for k, v in attrs.items()})

    def native_bond(pair: str) -> str:
        a, b = map(int, pair.split(":"))
        identity: str = writer.bond_native[_pair(id_map[a], id_map[b])]
        return identity

    for key, record in data.get("coordination", {}).items():
        node = writer.byid[writer.atom_native[str(id_map[int(key)])]]
        if "Geometry" in record:
            node.set("Geometry", record["Geometry"])
        if "BondOrdering" in record:
            refs = []
            for pair in record["BondOrdering"]:
                if pair == 0:
                    refs.append("0")
                else:
                    refs.append(native_bond(pair))
            node.set("BondOrdering", " ".join(refs))
    payload_bonds = {_pair(b["a"], b["b"]): b for b in payload["bonds"]}
    for pair, attrs in data.get("bond_attributes", {}).items():
        bond = by_id[native_bond(pair)]
        for name, value in attrs.items():
            if name in ("BeginAttach", "EndAttach"):
                side = "a" if name == "BeginAttach" else "b"
                endpoint = writer.atom_native[str(id_map[payload_bonds[pair][side]])]
                name = "BeginAttach" if endpoint == bond.attrib["B"] else "EndAttach"
            if name in ("BondCircularOrdering", "CrossingBonds"):
                value = " ".join(native_bond(ref) for ref in value)
            bond.set(name, value)
    for pair, (order, solid) in data["orders"].items():
        bond = by_id[native_bond(pair)]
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
    # Validate the writer's inferred counts first, then restore source omission.
    for atom_id in data.get("native_labels", []):
        node = writer.byid[writer.atom_native[str(id_map[atom_id])]]
        if node in writer.label_hydrogens:
            node.attrib.pop("NumHydrogens", None)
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
