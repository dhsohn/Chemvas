from __future__ import annotations

from typing import TYPE_CHECKING

from chemvas.domain.document import Bond
from chemvas.features.graph import geometry_bond_sets_for_atom_ids
from chemvas.ui.scene.scene_graphics_operations import detach_graphics_item

if TYPE_CHECKING:
    from collections.abc import Callable

    from chemvas.ui.canvas.canvas_graph_service import CanvasGraphService
    from chemvas.ui.canvas.canvas_hit_testing_service import CanvasHitTestingService
    from chemvas.ui.scene.scene_render_context import SceneRenderContext


class CanvasBondMutationService:
    def __init__(
        self,
        context: SceneRenderContext,
        *,
        hit_testing_service: CanvasHitTestingService,
        graph_service: CanvasGraphService,
        atom_label_relayout: Callable[[set[int], set[int]], None],
    ) -> None:
        self.context = context
        self.hit_testing_service = hit_testing_service
        self.graph_service = graph_service
        self._atom_label_relayout = atom_label_relayout

    def add_bond(self, a: int, b: int, order: int = 1) -> int:
        graph_service = self.graph_service
        # This is the one write site where a stale index entry would let a
        # duplicate bond into the model and poison every later save, so use
        # the graph service's self-repairing lookup instead of the fast path.
        existing_id = graph_service.bond_id_between_with_repair(a, b)
        if existing_id is not None:
            return existing_id
        bond_id = self.context.model.add_bond(a, b, order)
        graph_service.add_bond_neighbors(a, b)
        graph_service.add_bond_index(bond_id, a, b)
        self._relayout_atom_labels(
            {a, b}, refresh_ring_bonds=graph_service.bond_in_cycle(bond_id)
        )
        self.hit_testing_service.mark_spatial_index_dirty()
        return bond_id

    def add_pasted_bonds(self, bonds: list[Bond]) -> None:
        """Index the new component before layout. Paste draws after depth is set."""
        bond_ids = self.context.model.add_bonds(bonds)
        atom_ids: set[int] = set()
        for bond_id, bond in zip(bond_ids, bonds, strict=True):
            self.graph_service.add_bond_neighbors(bond.a, bond.b)
            self.graph_service.add_bond_index(bond_id, bond.a, bond.b)
            atom_ids.update((bond.a, bond.b))
        self._atom_label_relayout(atom_ids, set(bond_ids))
        self.hit_testing_service.mark_spatial_index_dirty()

    def restore_bond_from_state(self, bond_id: int, bond_state: dict) -> None:
        if not bond_state:
            return
        graph_service = self.graph_service
        existing_bond = self.context.model.bond_for_id(bond_id)
        bond = self._bond_from_state(bond_state)
        old_atom_ids = (
            {existing_bond.a, existing_bond.b} if existing_bond is not None else set()
        )
        new_atom_ids = {bond.a, bond.b}
        # Reversing a directional bond updates the indexes without changing cycles.
        endpoints_changed = existing_bond is None or (
            existing_bond.a != bond.a or existing_bond.b != bond.b
        )
        topology_changed = old_atom_ids != new_atom_ids
        refresh_rings = (
            existing_bond is not None
            and topology_changed
            and graph_service.bond_in_cycle(bond_id)
        )
        if existing_bond is not None and endpoints_changed:
            graph_service.remove_bond_index(bond_id, existing_bond.a, existing_bond.b)
            graph_service.remove_bond_neighbors(
                existing_bond.a, existing_bond.b, skip_bond_id=bond_id
            )
        self.context.model.set_bond(bond_id, bond)
        if endpoints_changed:
            graph_service.add_bond_neighbors(bond.a, bond.b)
            graph_service.add_bond_index(bond_id, bond.a, bond.b)
        # Reuse the forward-edit refresh: it transfers the live selected flag
        # before discarding old graphics. Chemistry exports consume that flag.
        self.context.bonds.redraw_bond(bond_id)
        if topology_changed:
            refresh_rings = graph_service.bond_in_cycle(bond_id) or refresh_rings
        self._relayout_atom_labels(
            old_atom_ids | new_atom_ids, refresh_ring_bonds=refresh_rings
        )
        self.hit_testing_service.mark_spatial_index_dirty()

    @staticmethod
    def _bond_from_state(bond_state: dict) -> Bond:
        return Bond(
            a=bond_state.get("a", 0),
            b=bond_state.get("b", 0),
            order=bond_state.get("order", 1),
            style=bond_state.get("style", "single"),
            color=bond_state.get("color", "#000000"),
        )

    def restore_appended_bonds(self, bond_states: dict[int, dict]) -> None:
        """Restore every slot and the whole topology before drawing any bond."""
        atom_ids: set[int] = set()
        for bond_id, bond_state in bond_states.items():
            bond = self._bond_from_state(bond_state)
            self.context.model.set_bond(bond_id, bond)
            atom_ids.update((bond.a, bond.b))
        # One rebuild also repairs whatever a failed removal left in the indexes.
        self.graph_service.rebuild_bond_adjacency()
        # Refreshes labels and surviving neighbours; undrawn bonds are skipped.
        self._relayout_atom_labels(atom_ids, refresh_ring_bonds=True)
        with self.context.atom_labels.defer_collision_resolution():
            for bond_id in bond_states:
                self.context.bonds.redraw_bond(bond_id)
        self.hit_testing_service.mark_spatial_index_dirty()

    def remove_appended_bonds(self, start: int) -> None:
        """Drop the tail slots from ``start`` without a lookup per removed bond."""
        model = self.context.model
        atom_ids: set[int] = set()
        for bond_id in model.bond_ids_from(start):
            bond = model.bond_for_id(bond_id)
            if bond is not None:
                atom_ids.update((bond.a, bond.b))
            self._clear_bond_graphics(bond_id)
        model.trim_bonds(start)
        # Derived from the survivors, so parallel bonds keep their adjacency.
        self.graph_service.rebuild_bond_adjacency()
        self._relayout_atom_labels(atom_ids, refresh_ring_bonds=True)
        self.hit_testing_service.mark_spatial_index_dirty()

    def remove_bond_by_id(self, bond_id: int) -> None:
        if not self.context.model.has_bond_slot(bond_id):
            return
        bond = self.context.model.bond_for_id(bond_id)
        refresh_rings = bond is not None and self.graph_service.bond_in_cycle(bond_id)
        self._clear_bond_graphics(bond_id)
        if bond is not None:
            graph_service = self.graph_service
            graph_service.remove_bond_index(bond_id, bond.a, bond.b)
            graph_service.remove_bond_neighbors(bond.a, bond.b, skip_bond_id=bond_id)
        self.context.model.clear_bond(bond_id)
        if bond is not None:
            self._relayout_atom_labels(
                {bond.a, bond.b}, refresh_ring_bonds=refresh_rings
            )
        self.hit_testing_service.mark_spatial_index_dirty()

    def trim_bonds_to_length(self, length: int) -> None:
        if length < 0 or length >= len(self.context.model.bonds):
            return
        graph_service = self.graph_service
        trimmed_bonds = [
            (bond_id, self.context.model.bond_for_id(bond_id))
            for bond_id in self.context.model.bond_ids_from(length)
        ]
        affected_atom_ids = {
            atom_id
            for _bond_id, bond in trimmed_bonds
            if bond is not None
            for atom_id in (bond.a, bond.b)
        }
        self.context.model.trim_bonds(length)
        for bond_id, bond in trimmed_bonds:
            if bond is not None:
                graph_service.remove_bond_index(bond_id, bond.a, bond.b)
                graph_service.remove_bond_neighbors(
                    bond.a, bond.b, skip_bond_id=bond_id
                )
            self._clear_bond_graphics(bond_id)
        self._relayout_atom_labels(affected_atom_ids, refresh_ring_bonds=True)
        self.hit_testing_service.mark_spatial_index_dirty()

    def _relayout_atom_labels(
        self, atom_ids: set[int], *, refresh_ring_bonds: bool = False
    ) -> None:
        if atom_ids:
            graph = self.context.state.graph_state
            model = self.context.model
            internal, dependent = geometry_bond_sets_for_atom_ids(
                atom_ids,
                graph.atom_bond_ids,
                model.bonds,
                bond_for_id=model.bond_for_id,
            )
            bond_ids = internal | dependent
            # Closing/opening a cycle changes the side of double bonds even far
            # from the edited endpoints. Refresh live ring-dependent graphics;
            # creation/restoration still owns any not-yet-built bond items.
            # A double bond that changes sides also changes how the bonds at its
            # atoms join.
            if refresh_ring_bonds:
                for bond_id, bond in enumerate(self.context.model.bonds):
                    if bond is None:
                        continue
                    if bond.order == 2:
                        bond_ids.update(graph.atom_bond_ids.get(bond.a, ()))
                        bond_ids.update(graph.atom_bond_ids.get(bond.b, ()))
                    elif bond.style in {"bold_in", "bold_out"}:
                        bond_ids.add(bond_id)
            self._atom_label_relayout(atom_ids, bond_ids)
            for bond_id in sorted(bond_ids):
                if self.context.state.bond_graphics_state.bond_items.get(bond_id, []):
                    self.context.bonds.update_bond_geometry(
                        bond_id, allow_topology_rebuild=True
                    )

    def _clear_bond_graphics(self, bond_id: int) -> None:
        try:
            scene = self.context.scene
        except RuntimeError:
            scene = None
        items = self.context.state.bond_graphics_state.bond_items
        for item in list(items.get(bond_id, [])):
            detach_graphics_item(scene, item)
        items.pop(bond_id, None)


__all__ = ["CanvasBondMutationService"]
