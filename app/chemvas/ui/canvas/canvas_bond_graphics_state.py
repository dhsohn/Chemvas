from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from chemvas.features.cdxml_bond_metrics import native_anchor


@dataclass(slots=True)
class CanvasBondGraphicsState:
    bond_items: dict[int, list[Any]] = field(default_factory=dict)
    native_orders: dict[tuple[int, int], str] = field(default_factory=dict)
    automatic_sides: dict[tuple[int, int], str] = field(default_factory=dict)
    native_defaults: dict[int | None, dict[str, float]] = field(default_factory=dict)
    native_metrics: dict[tuple[int, int], dict[str, float]] = field(
        default_factory=dict
    )

    painting_style: tuple[int | None, int | None, str] | None = None

    def explicit_style(self, a: int, b: int, style: str) -> str:
        """Distinguish an explicit tool choice from an imported Auto side."""
        if style == "double" and self.automatic_sides.get((a, b)) == "double":
            return "double_left"
        return style

    def metrics_for(
        self, a: int, b: int, neighbors: dict[int, set[int]]
    ) -> dict[str, float] | None:
        pair = min(a, b), max(a, b)
        if pair in self.native_metrics or not self.native_defaults:
            return self.native_metrics.get(pair)
        return self.native_defaults.get(
            native_anchor(a, b, self.native_defaults, neighbors)
        )


def set_bond_items_for(canvas: Any, items: dict[int, list[Any]]) -> None:
    state = canvas.runtime_state.bond_graphics_state
    state.bond_items = items


def pop_bond_items_for(canvas: Any, bond_id: int) -> list[Any] | None:
    bond_items = canvas.runtime_state.bond_graphics_state.bond_items
    items = bond_items.pop(bond_id, None)
    return items


def clear_bond_graphics_for(canvas: Any) -> None:
    set_bond_items_for(canvas, {})
    canvas.runtime_state.bond_graphics_state.native_metrics.clear()
    canvas.runtime_state.bond_graphics_state.native_defaults.clear()
    canvas.runtime_state.bond_graphics_state.native_orders.clear()
    canvas.runtime_state.bond_graphics_state.automatic_sides.clear()


__all__ = [
    "CanvasBondGraphicsState",
    "clear_bond_graphics_for",
    "pop_bond_items_for",
    "set_bond_items_for",
]
