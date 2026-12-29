"""Bounded clipboard records for native chemistry absent from the editor graph."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from chemvas.domain.atom_aliases import (
    AMBIGUOUS_ELEMENT_LABELS,
    ATOM_ALIAS_DEFINITIONS,
)
from chemvas.domain.elements import ATOMIC_NUMBERS

from .cdxml_labels import NEUTRAL_HYDROGEN_LABELS, native_generic_nickname
from .cdxml_source import native_bond_key
from .cdxml_stereo_descriptors import (
    ATOM_STEREO_DESCRIPTORS,
    ATTACHMENT_ENDPOINTS,
    BOND_QUERIES,
    BOND_STEREO_DESCRIPTORS,
    ENHANCED_STEREO,
    OUTER_ATOM_ATTRIBUTES,
)
from .graph import AtomComponents
from .state_values import _is_number, bond_pair_key


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("Invalid native clipboard structure.")


LABEL_ATTRIBUTES = frozenset(
    {
        "trailing_label",
        "plain_label",
        "label_size",
        "label_offset",
        "label_font",
        "justification_only",
    }
)
MAX_STEREO_GROUP = 255
BOND_METRICS = (
    "LineWidth",
    "HashSpacing",
    "BondSpacing",
    "BondSpacingAbs",
    "BoldWidth",
)


def valid_bond_metric(value: Any) -> bool:
    """Match the native renderer's limits for percentages and point widths."""
    return _is_number(value) and 0 < value <= 1000


# Query tokens supported by Chemvas clipboard transfer.
ATOM_QUERY_VALUES = {
    "Substituents": frozenset({"Unspecified", "0", "1", "2", "3", "4", "5", "6"}),
    "RingBondCount": frozenset({"Unspecified", "As Drawn", "0", "1", "2", "3", "4"}),
    "Unsaturated": frozenset({"yes", "no"}),
}
ATOM_QUERY_PROPERTIES = tuple(ATOM_QUERY_VALUES)


def enhanced_group(attrs: dict[str, Any]) -> tuple[str, int] | None:
    if not any(name in attrs for name in ENHANCED_STEREO):
        return None
    kind = attrs.get("EnhancedStereoType")
    group = attrs.get("EnhancedStereoGroup")
    if (
        kind not in ("And", "Or")
        or not isinstance(group, str)
        or not re.fullmatch(r"[1-9][0-9]{0,2}", group)
        or int(group) > MAX_STEREO_GROUP
    ):
        raise ValueError("Invalid enhanced stereo group.")
    return kind, int(group)


def _validate_stereo_attribute(name: str, value: Any, allowed: tuple[str, ...]) -> None:
    _require(name in allowed)
    if name == "NumHydrogens":
        _require(type(value) is int and 0 <= value <= 255)
        return
    letters = (
        ("N", "U", "R", "S", "r", "s", "u")
        if "AS" in allowed
        else ("N", "U", "E", "Z", "e", "z", "u")
    )
    _require(isinstance(value, str) and value in letters)


def _definition_attributes(
    records: Any, targets: set[str], allowed: tuple[str, ...]
) -> None:
    _require(isinstance(records, dict) and bool(records))
    for key, attrs in records.items():
        _require(key in targets and isinstance(attrs, dict) and bool(attrs))
        for name, value in attrs.items():
            _validate_stereo_attribute(name, value, allowed)


_GEOMETRIES = {
    "Unknown",
    "1Ligand",
    "Linear",
    "Bent",
    "TrigonalPlanar",
    "TrigonalPyramidal",
    "Tetrahedral",
    "SquarePlanar",
    "TrigonalBipyramidal",
    "SquarePyramidal",
    "Octahedral",
    "PentagonalBipyramidal",
    "SquareAntiprismatic",
}


def _coordination(
    records: Any,
    atoms: dict[str, Any],
    definitions: dict[str, Any],
    bonds: dict[str, Any],
    degree: Counter[int],
) -> None:
    """Only ordinary nodes may order their own incident bonds, once each."""
    _require(isinstance(records, dict) and bool(records))
    for key, attrs in records.items():
        _require(key in atoms and key not in definitions)
        _require(
            isinstance(attrs, dict)
            and bool(attrs)
            and set(attrs) <= {"Geometry", "BondOrdering"}
        )
        if "Geometry" in attrs:
            geometry = attrs["Geometry"]
            _require(isinstance(geometry, str) and geometry in _GEOMETRIES)
        if "BondOrdering" not in attrs:
            continue
        ordering = attrs["BondOrdering"]
        _require(isinstance(ordering, list) and 1 <= len(ordering) <= 16)
        aid = atoms[key]["id"]
        seen = set()
        for pair in ordering:
            if type(pair) is int and pair == 0:
                continue
            _require(isinstance(pair, str) and pair in bonds and pair not in seen)
            _require(aid in (bonds[pair]["a"], bonds[pair]["b"]))
            seen.add(pair)
        _require(len(seen) == degree[aid])


def _bond_attributes(records: Any, bonds: dict[str, Any], degree: Counter[int]) -> None:
    """Circular order names each other bond at either endpoint exactly once."""
    _require(isinstance(records, dict) and bool(records))
    for key, attrs in records.items():
        _require(key in bonds and isinstance(attrs, dict) and bool(attrs))
        stereo = dict(attrs)
        if "DoublePosition" in stereo:
            _require(
                stereo.pop("DoublePosition") == "Auto"
                and bonds[key]["style"] in ("double", "dotted_double")
                and bonds[key]["order"] == 2
            )
        _require(not {"BondSpacing", "BondSpacingAbs"} <= stereo.keys())
        for name in BOND_METRICS:
            if name in stereo:
                _require(valid_bond_metric(stereo.pop(name)))
        for _, name in ATTACHMENT_ENDPOINTS:
            if name in stereo:
                offset = stereo.pop(name)
                _require(
                    isinstance(offset, str)
                    and re.fullmatch(r"[0-9]{1,3}", offset) is not None
                    and int(offset) <= 255
                )
        for name in BOND_QUERIES:
            if name in stereo:
                token = stereo.pop(name)
                _require(
                    isinstance(token, str)
                    and re.fullmatch(r"[A-Za-z0-9_+-]{1,32}", token) is not None
                )
        if "CrossingBonds" in stereo:
            crossings = stereo.pop("CrossingBonds")
            _require(isinstance(crossings, list) and 1 <= len(crossings) <= 64)
            _require(
                all(
                    isinstance(ref, str) and ref in bonds and ref != key
                    for ref in crossings
                )
            )
            _require(len(set(crossings)) == len(crossings))
        if "Display2" in stereo:
            display = stereo.pop("Display2")
            _require(
                isinstance(display, str)
                and display in ("Solid", "Dash", "Hash", "Bold", "Wavy")
            )
        if "BondCircularOrdering" in stereo:
            refs = stereo.pop("BondCircularOrdering")
            a, b = bonds[key]["a"], bonds[key]["b"]
            _require(isinstance(refs, list) and 1 <= len(refs) <= 16)
            _require(len(refs) == degree[a] + degree[b] - 2)
            seen = set()
            for ref in refs:
                _require(isinstance(ref, str) and ref in bonds and ref != key)
                other = bonds[ref]
                _require(other["a"] in (a, b) or other["b"] in (a, b))
                _require(ref not in seen)
                seen.add(ref)
        for name, value in stereo.items():
            _validate_stereo_attribute(name, value, BOND_STEREO_DESCRIPTORS)


def _validate_stored_atom_attributes(attrs: dict[str, Any]) -> None:
    """Stereo letters and hydrogen counts stay separate from query tokens."""
    for name, value in attrs.items():
        if name in ("trailing_label", "plain_label"):
            _require(value is True)
        elif name == "justification_only":
            _require(value is True and attrs.get("trailing_label") is True)
        elif name == "label_offset":
            _require(
                isinstance(value, list)
                and len(value) == 2
                and all(_is_number(v) and abs(v) <= 1_000_000 for v in value)
            )
        elif name == "label_font":
            _require(
                isinstance(value, str)
                and 0 < len(value) <= 255
                and bool(value.strip())
                and value.isprintable()
            )
        elif name == "label_size":
            _require(_is_number(value) and 0 < value <= 1000)
        elif name in ATOM_QUERY_VALUES:
            _require(isinstance(value, str) and value in ATOM_QUERY_VALUES[name])
        else:
            _validate_stereo_attribute(name, value, OUTER_ATOM_ATTRIBUTES)


def _native_atom_index(
    records: list[dict[str, Any]], data: dict[str, Any]
) -> dict[str, Any]:
    """Resolve the native subset and check label identities against its atoms."""
    atoms = {str(atom["id"]): atom for atom in records}
    if "native_atoms" in data:
        ids = data["native_atoms"]
        _require(isinstance(ids, list) and 0 < len(ids) <= len(atoms))
        selected = {}
        for atom_id in ids:
            _require(type(atom_id) is int)
            key = str(atom_id)
            _require(key in atoms and key not in selected)
            selected[key] = atoms[key]
        atoms = selected

    definitions = data["definitions"]
    if "atomic_numbers" in data:
        numbers = data["atomic_numbers"]
        _require(isinstance(numbers, dict) and 0 < len(numbers) <= len(atoms))
        for key, number in numbers.items():
            _require(key in atoms and key not in definitions and type(number) is int)
            symbol = atoms[key]["element"]
            _require(
                symbol in AMBIGUOUS_ELEMENT_LABELS
                and symbol not in ATOM_ALIAS_DEFINITIONS
                and ATOMIC_NUMBERS.get(symbol) == number
            )
    if "native_labels" in data:
        labels = data["native_labels"]
        _require(isinstance(labels, list) and 0 < len(labels) <= len(atoms))
        for atom_id in labels:
            _require(type(atom_id) is int)
            key = str(atom_id)
            _require(key in atoms and key not in definitions)
            symbol = atoms[key]["element"]
            if symbol in NEUTRAL_HYDROGEN_LABELS:
                attrs = data.get("atom_attributes", {})
                _require(isinstance(attrs, dict))
                record = attrs.get(key, {})
                _require(isinstance(record, dict) and "NumHydrogens" not in record)
            else:
                _require(native_generic_nickname(symbol) is not None)
        _require(len(set(labels)) == len(labels))
    return atoms


def _native_bond_index(
    records: list[dict[str, Any]], atoms: dict[str, Any], data: dict[str, Any]
) -> tuple[dict[str, Any], Counter[int]]:
    """Always check the native boundary, indexing only what the records use."""
    links = "coordination" in data or "bond_attributes" in data
    need_degree = links or bool(data["definitions"])
    need_pairs = links or bool(data["orders"])
    degree: Counter[int] = Counter()
    bonds = {}
    for bond in records:
        a, b = bond["a"], bond["b"]
        native = str(a) in atoms
        _require(native == (str(b) in atoms))
        if not native:
            continue
        if need_degree:
            degree[a] += 1
            degree[b] += 1
        if need_pairs:
            bonds[native_bond_key(a, b)] = bond
    return bonds, degree


def validate_clipboard_structure(payload: Any) -> None:
    """Check the projected graph as well as local definition indices. No raw XML."""
    data = payload["native_structure"]
    _require(
        payload["version"] == 3
        and isinstance(data, dict)
        and {"orders", "definitions"}
        <= set(data)
        <= {
            "orders",
            "definitions",
            "atom_attributes",
            "bond_attributes",
            "coordination",
            "native_atoms",
            "native_labels",
            "atomic_numbers",
        }
    )
    orders, definitions = data["orders"], data["definitions"]
    _require(
        isinstance(orders, dict)
        and isinstance(definitions, dict)
        and bool(
            orders
            or definitions
            or "atom_attributes" in data
            or "bond_attributes" in data
            or "coordination" in data
            or "native_labels" in data
            or "atomic_numbers" in data
        )
    )
    atoms = _native_atom_index(payload["atoms"], data)
    bonds, degree = _native_bond_index(payload["bonds"], atoms, data)
    for key, record in orders.items():
        _require(
            isinstance(record, list) and len(record) == 2 and type(record[1]) is bool
        )
        order, solid = record
        _require(key in bonds and order in ("1.5", "2.5"))
        bond = bonds[key]
        style = bond["style"]
        if solid:
            _require(
                style
                in ("dotted_double", "dotted_double_center", "dotted_double_outer")
                if order == "1.5"
                else style == "triple"
            )
        elif style not in ("wedge", "hash"):
            _require(bond["order"] == (2 if order == "1.5" else 3))
            _require(
                style
                in (
                    "bold_in",
                    "bold_center",
                    "bold_out",
                    "dotted_double",
                    "dotted_double_center",
                    "dotted_double_outer",
                    "double_either",
                )
            )
    if "coordination" in data:
        _coordination(data["coordination"], atoms, definitions, bonds, degree)
    if "atom_attributes" in data:
        records = data["atom_attributes"]
        _require(isinstance(records, dict) and bool(records))
        for key, attrs in records.items():
            _require(key in atoms and isinstance(attrs, dict) and bool(attrs))
            if enhanced_group(attrs):
                symbol = atoms[key]["element"]
                _require(
                    key not in definitions
                    and symbol not in ATOM_ALIAS_DEFINITIONS
                    and (
                        symbol in NEUTRAL_HYDROGEN_LABELS
                        or (
                            symbol in ATOMIC_NUMBERS
                            and (
                                symbol not in AMBIGUOUS_ELEMENT_LABELS
                                or key in data.get("atomic_numbers", {})
                            )
                        )
                    )
                )
                attrs = {k: v for k, v in attrs.items() if k not in ENHANCED_STEREO}
            if attrs:
                _validate_stored_atom_attributes(attrs)
    if "bond_attributes" in data:
        _bond_attributes(data["bond_attributes"], bonds, degree)
    for key, definition in definitions.items():
        _require(key in atoms and degree[atoms[key]["id"]] == 1)
        _validate_definition(definition)


def _validate_definition(definition: Any) -> None:
    """A contracted label must be one connected graph with a single terminal port."""
    _require(
        isinstance(definition, dict)
        and {"nodes", "edges", "kind"}
        <= set(definition)
        <= {"nodes", "edges", "kind", "node_attributes", "edge_attributes"}
    )
    _require(definition["kind"] in ("Fragment", "Nickname"))
    nodes, edges = definition["nodes"], definition["edges"]
    _require(
        isinstance(nodes, list)
        and 2 <= len(nodes) <= 512
        and isinstance(edges, list)
        and len(edges) <= 1024
    )
    port = None
    for i, node in enumerate(nodes):
        _require(isinstance(node, list) and len(node) == 4)
        x, y, number, hydrogens = node
        _require(all(_is_number(v) and abs(v) <= 1_000_000 for v in (x, y)))
        _require(type(number) is int and 0 <= number <= 118)
        _require(
            hydrogens is None or (type(hydrogens) is int and 0 <= hydrogens <= 255)
        )
        if not number:
            _require(hydrogens is None and port is None)
            port = i
    if port is None:
        raise ValueError("Invalid native clipboard structure.")
    components = AtomComponents(range(len(nodes)))
    pairs: set[tuple[int, int]] = set()
    port_degree = 0
    for edge in edges:
        _require(isinstance(edge, list) and len(edge) == 3)
        a, b, token = edge
        _require(all(type(v) is int and 0 <= v < len(nodes) for v in (a, b)))
        pair = bond_pair_key(a, b)
        _require(
            a != b and pair not in pairs and token in ("1", "2", "3", "1.5", "2.5")
        )
        pairs.add(pair)
        components.join(a, b)
        if port in pair:
            port_degree += 1
    _require(port_degree == 1)
    root = components.root(port)
    _require(all(components.root(node_id) == root for node_id in components.atom_ids))

    if "node_attributes" in definition:
        _definition_attributes(
            definition["node_attributes"],
            {str(i) for i, n in enumerate(nodes) if n[2]},
            ATOM_STEREO_DESCRIPTORS,
        )
    if "edge_attributes" in definition:
        _definition_attributes(
            definition["edge_attributes"],
            {str(i) for i in range(len(edges))},
            BOND_STEREO_DESCRIPTORS,
        )
