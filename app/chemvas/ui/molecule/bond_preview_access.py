from __future__ import annotations

import math

from PyQt6.QtCore import QPointF

from chemvas.features.rendering import style_for_existing_bond_overlay
from chemvas.ui.canvas.native_document_layout import bond_paint_style
from chemvas.ui.molecule.bond_preview_renderer import (
    add_bond_preview_items,
    build_bond_preview_items,
    update_bond_preview_items,
)
from chemvas.ui.molecule.structure_geometry_access import default_bond_endpoint_for


def _preview_atom_ids(atom_ids: tuple) -> tuple[int | None, int | None]:
    a_id = atom_ids[0] if len(atom_ids) >= 1 else None
    b_id = atom_ids[1] if len(atom_ids) >= 2 else None
    return a_id, b_id


def _bond_preview_style_for(
    canvas,
    *,
    style: str | None = None,
    order: int | None = None,
) -> tuple[str, int]:
    settings = canvas.runtime_state.tool_settings_state
    return (
        style or settings.active_bond_style,
        settings.active_bond_order if order is None else order,
    )


def _preview_geometry(canvas, start, end, a_id, b_id, style, order):
    """A drag over an existing bond retains that bond's directed endpoints."""
    if a_id is not None and b_id is not None and a_id != b_id:
        graph = canvas.runtime_state.graph_state
        for index in graph.atom_bond_ids.get(a_id, ()):
            bond = canvas.model.bond_for_id(index)
            if bond is None or {bond.a, bond.b} != {a_id, b_id}:
                continue
            if bond.a != a_id:
                start, end = end, start
            requested = style
            style, order = style_for_existing_bond_overlay(
                bond.style, bond.order, style, order
            )
            if requested == "double":
                style = canvas.runtime_state.bond_graphics_state.explicit_style(
                    bond.a, bond.b, style
                )
            return start, end, bond.a, bond.b, style, order
    return start, end, a_id, b_id, style, order


def build_bond_preview_items_for(
    canvas, start: QPointF, end: QPointF, *atom_ids
) -> list:
    a_id, b_id = _preview_atom_ids(atom_ids)
    style, order = _bond_preview_style_for(canvas)
    start, end, a_id, b_id, style, order = _preview_geometry(
        canvas, start, end, a_id, b_id, style, order
    )
    with bond_paint_style(
        canvas.bond_renderer.context,
        a_id,
        b_id,
        order,
        style,
        math.hypot(end.x() - start.x(), end.y() - start.y()),
    ):
        return build_bond_preview_items(
            start,
            end,
            style=style,
            order=order,
            a_id=a_id,
            b_id=b_id,
            canvas_renderer=canvas.renderer,
            bond_renderer=canvas.bond_renderer,
        )


def add_bond_preview_items_for(canvas, items: list) -> list:
    return add_bond_preview_items(canvas.scene(), items)


def update_bond_preview_items_for(
    canvas,
    items: list,
    start: QPointF,
    end: QPointF,
    *,
    a_id: int | None = None,
    b_id: int | None = None,
    style: str | None = None,
    order: int | None = None,
) -> bool:
    resolved_style, resolved_order = _bond_preview_style_for(
        canvas, style=style, order=order
    )
    start, end, a_id, b_id, resolved_style, resolved_order = _preview_geometry(
        canvas, start, end, a_id, b_id, resolved_style, resolved_order
    )
    with bond_paint_style(
        canvas.bond_renderer.context,
        a_id,
        b_id,
        resolved_order,
        resolved_style,
        math.hypot(end.x() - start.x(), end.y() - start.y()),
    ):
        return update_bond_preview_items(
            items,
            start,
            end,
            style=resolved_style,
            order=resolved_order,
            a_id=a_id,
            b_id=b_id,
            canvas_renderer=canvas.renderer,
            bond_renderer=canvas.bond_renderer,
        )


def bond_hover_endpoint_for(
    canvas,
    start: QPointF,
    pos: QPointF,
    start_atom_id: int | None = None,
) -> QPointF:
    if start_atom_id is not None:
        return default_bond_endpoint_for(canvas, start, start_atom_id)
    dx = pos.x() - start.x()
    dy = pos.y() - start.y()
    length = math.hypot(dx, dy)
    angle = 0.0 if length <= 1e-6 else math.degrees(math.atan2(dy, dx))
    step = canvas.runtime_state.tool_settings_state.snap_angle_step or 30
    snap_angle = round(angle / step) * step
    bond_len = canvas.renderer.style.bond_length_px
    rad = math.radians(snap_angle)
    return QPointF(
        start.x() + math.cos(rad) * bond_len, start.y() + math.sin(rad) * bond_len
    )


__all__ = [
    "add_bond_preview_items_for",
    "bond_hover_endpoint_for",
    "build_bond_preview_items_for",
    "update_bond_preview_items_for",
]
