"""Bounded clipboard records for native chemistry absent from the editor graph."""

from __future__ import annotations

from collections import Counter
from typing import Any

from .state_values import _is_number


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("Invalid native clipboard structure.")


def validate_clipboard_structure(payload: Any) -> None:
    """Check the projected graph as well as local definition indices. No raw XML."""
    data = payload["native_structure"]
    _require(
        payload["version"] == 3
        and isinstance(data, dict)
        and set(data) == {"orders", "definitions"}
    )
    orders, definitions = data["orders"], data["definitions"]
    _require(
        isinstance(orders, dict)
        and isinstance(definitions, dict)
        and bool(orders or definitions)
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
    for key, definition in definitions.items():
        _require(key in atoms and degree[atoms[key]["id"]] == 1)
        _require(
            isinstance(definition, dict)
            and set(definition) == {"nodes", "edges", "kind"}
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
