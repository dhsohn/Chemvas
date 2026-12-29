"""Project a verified route onto native CDXML connector segments."""

import math
import xml.etree.ElementTree as ET
from itertools import count
from pathlib import Path

from route_connectors import connectors
from scheme_guard import _load, _page_origin, _parse_3d_attr

from chemvas.bootstrap.document_cli_shared import offscreen_canvas
from chemvas.ui.dialogs.scheme_layout_service import _LayoutGeometry, _molecular_bounds


def _check_group(group, arrow, origin):
    if len(group) != 3 or any(child.tag != "arrow" or len(child) for child in group):
        raise ValueError("Expected a shaft and two arrowhead segments")
    shaft = group[0]
    for attr, field in (("Tail3D", "start"), ("Head3D", "end")):
        actual = _parse_3d_attr(shaft.get(attr, ""), attr)
        x, y = arrow[field]
        expected = (x + origin[0], y + origin[1], 0.0)
        if any(
            not math.isclose(a, b, rel_tol=0, abs_tol=2e-8)
            for a, b in zip(actual, expected, strict=True)
        ):
            raise ValueError(f"Native shaft {attr} does not match saved arrow")


def _ports(state, plan, origin, bond):
    dx, dy = origin
    margin = 0.45 * bond
    inputs, outputs = [], []
    with offscreen_canvas(state, command="repair-route") as (canvas, _):
        geometry = _LayoutGeometry(canvas)
        for block in plan["blocks"]:
            rect = _molecular_bounds(geometry, set(block["atoms"]))
            y = round(rect.center().y() + dy, 6)
            inputs.append((round(rect.left() - margin + dx, 6), y))
            outputs.append((round(rect.right() + margin + dx, 6), y))

    # Plan order can differ from the snapshot and native group order.
    edges = sorted(plan["edges"], key=lambda edge: edge["arrow"])
    if [edge["arrow"] for edge in edges] != list(range(len(state["arrows"]))):
        raise ValueError("Expected one route edge per arrow")
    return [(outputs[edge["from"]], inputs[edge["to"]]) for edge in edges]


def publication(path: Path, plan: dict) -> bytes:
    """Return snapshot-free native CDXML after verify_route has succeeded."""
    state, root = _load(path)
    pages = root.findall("page")
    if len(pages) != 1:
        raise ValueError("Expected one route page")
    page = pages[0]
    origin = _page_origin(page)
    bond = float(root.get("BondLength", "0"))
    if not math.isfinite(bond) or bond <= 0:
        raise ValueError("Expected a positive native bond length")

    arrows = state["arrows"]
    if any(arrow.get("labels") for arrow in arrows):
        raise ValueError("Publication does not support arrow labels")
    groups = page.findall("group")
    if len(groups) != len(arrows):
        raise ValueError("Expected one native group per route arrow")
    for group, arrow in zip(groups, arrows, strict=True):
        _check_group(group, arrow, origin)

    routes = connectors(_ports(state, plan, origin, bond), bond)
    ids = count(1 + max(int(el.get("id", "0")) for el in root.iter()))
    layers = count(1 + max(int(el.get("Z", "0")) for el in page.iter()))
    replacements = {}
    for group, segments in zip(groups, routes, strict=True):
        if not segments:
            raise ValueError("Missing native connector segments")
        color = group[0].get("color")
        replacements[group] = []
        for attrs in segments:
            segment = ET.Element("arrow", attrs, id=str(next(ids)), Z=str(next(layers)))
            if color is not None:
                segment.set("color", color)
            replacements[group].append(segment)
        replacements[group][-1].tail = group.tail

    page[:] = [item for child in page for item in replacements.get(child, (child,))]
    return ET.tostring(root, encoding="utf-8")
