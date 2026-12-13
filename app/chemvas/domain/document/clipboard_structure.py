"""Bounded clipboard records for native chemistry absent from the editor graph."""

from __future__ import annotations

from collections import Counter
from typing import Any

from .cdxml_stereo_descriptors import (
    ATOM_STEREO_DESCRIPTORS,
    BOND_STEREO_DESCRIPTORS,
    OUTER_ATOM_ATTRIBUTES,
)
from .state_values import _is_number


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("Invalid native clipboard structure.")


def _attributes(
    records: Any, targets: dict[str, Any], allowed: tuple[str, ...]
) -> None:
    _require(isinstance(records, dict) and bool(records))
    for key, attrs in records.items():
        _require(key in targets and isinstance(attrs, dict) and bool(attrs))
        for name, value in attrs.items():
            _require(name in allowed)
            if name == "NumHydrogens":
                _require(type(value) is int and 0 <= value <= 255)
            else:
                _require(
                    isinstance(value, str)
                    and value
                    in (
                        ("N", "U", "R", "S", "r", "s", "u")
                        if "AS" in allowed
                        else ("N", "U", "E", "Z", "e", "z", "u")
                    )
                )


def validate_clipboard_structure(payload: Any) -> None:
    """Check the projected graph as well as local definition indices. No raw XML."""
    data = payload["native_structure"]
    _require(
        payload["version"] == 3
        and isinstance(data, dict)
        and {"orders", "definitions"}
        <= set(data)
        <= {"orders", "definitions", "atom_attributes", "bond_attributes"}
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
        )
    )
    degree: Counter[int] = Counter()
    bonds = {}
    for bond in payload["bonds"]:
        a, b = bond["a"], bond["b"]
        degree.update((a, b))
        bonds[f"{min(a, b)}:{max(a, b)}"] = bond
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
                style in ("dotted_double", "dotted_double_outer")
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
                    "dotted_double_outer",
                    "double_either",
                )
            )
    atoms = {str(atom["id"]): atom for atom in payload["atoms"]}
    if "atom_attributes" in data:
        _attributes(data["atom_attributes"], atoms, OUTER_ATOM_ATTRIBUTES)
    if "bond_attributes" in data:
        _attributes(data["bond_attributes"], bonds, BOND_STEREO_DESCRIPTORS)
    for key, definition in definitions.items():
        _require(key in atoms and degree[atoms[key]["id"]] == 1)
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
        ports = []
        for i, node in enumerate(nodes):
            _require(isinstance(node, list) and len(node) == 4)
            x, y, number, hydrogens = node
            _require(all(_is_number(v) and abs(v) <= 1_000_000 for v in (x, y)))
            _require(type(number) is int and 0 <= number <= 118)
            _require(
                hydrogens is None or (type(hydrogens) is int and 0 <= hydrogens <= 255)
            )
            if not number:
                _require(hydrogens is None)
                ports.append(i)
        neighbors: list[set[int]] = [set() for _ in nodes]
        for edge in edges:
            _require(isinstance(edge, list) and len(edge) == 3)
            a, b, token = edge
            _require(all(type(v) is int and 0 <= v < len(nodes) for v in (a, b)))
            _require(
                a != b
                and b not in neighbors[a]
                and token in ("1", "2", "3", "1.5", "2.5")
            )
            neighbors[a].add(b)
            neighbors[b].add(a)
        _require(len(ports) == 1 and len(neighbors[ports[0]]) == 1)
        seen = set(ports)
        while ports:
            for n in neighbors[ports.pop()] - seen:
                ports.append(n)
                seen.add(n)
        _require(len(seen) == len(nodes))

        if "node_attributes" in definition:
            _attributes(
                definition["node_attributes"],
                {str(i): n for i, n in enumerate(nodes) if n[2]},
                ATOM_STEREO_DESCRIPTORS,
            )
        if "edge_attributes" in definition:
            _attributes(
                definition["edge_attributes"],
                {str(i): e for i, e in enumerate(edges)},
                BOND_STEREO_DESCRIPTORS,
            )
