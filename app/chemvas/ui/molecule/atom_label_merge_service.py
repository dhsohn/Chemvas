from __future__ import annotations

from typing import TYPE_CHECKING, cast

from chemvas.domain.document import bond_pair_key
from chemvas.features.rendering import STANDARD_BOND_STYLES
from chemvas.ui.canvas.canvas_atom_graphics_state import (
    pop_atom_dot_for,
    pop_atom_item_for,
)
from chemvas.ui.canvas.canvas_bond_graphics_state import pop_bond_items_for
from chemvas.ui.molecule.atom_coords_access import pop_atom_coords_3d_for

if TYPE_CHECKING:
    from collections.abc import KeysView

    from chemvas.domain.document import Bond

_STEREO_BOND_STYLES = frozenset({"wedge", "hash"})
STEREO_CONFLICT_MESSAGE = (
    "These overlapping atoms have conflicting wedge or hash bonds."
)


class AtomLabelMergeService:
    def __init__(self, canvas, *, graph_service, capture_history: bool = True) -> None:
        self.capture_history = capture_history
        self.canvas = canvas
        self.graph_service = graph_service

    def merge_overlapping_atoms(
        self, atom_id: int, candidates: list[int] | None = None
    ) -> tuple[list[int], dict]:
        if self.canvas.model.atom_for_id(atom_id) is None:
            return [], {}
        if candidates is None:
            candidates = self._overlapping_atom_ids(atom_id)
            if candidates and self.stereo_conflict(atom_id, candidates):
                return [], {}
        if not candidates:
            return [], {}
        merge_ids = candidates
        removed = set(merge_ids)
        atom_states = {}
        if self.capture_history:
            from chemvas.ui.annotations.state import atom_state_dict_for

            atom_states = {
                mid: atom_state_dict_for(self.canvas, mid) for mid in merge_ids
            }
        merge_info = {
            "atom_states": atom_states,
            "bond_before_states": {},
            "deleted_bond_ids": [],
        }
        stored_coords_3d = self.canvas.runtime_state.atom_coords_3d_state.atom_coords_3d
        atom_coords_3d = {
            atom_id: stored_coords_3d[atom_id]
            for atom_id in merge_ids
            if atom_id in stored_coords_3d
        }
        if atom_coords_3d:
            merge_info["atom_coords_3d"] = atom_coords_3d
        if self.capture_history:
            self._capture_bond_states_touching_merged_atoms(removed, merge_info)
        self._remove_merged_atom_items(merge_ids)
        for bond_id in self._retarget_bonds(removed, atom_id):
            self._delete_bond(bond_id, merge_info)
        bond_pairs = self._delete_duplicate_bonds(merge_info)
        self._reconcile_ring_fills(removed, atom_id, merge_info, bond_pairs)
        del bond_pairs  # Release the pair index before rebuilding graph adjacency.
        for other_id in merge_ids:
            self.canvas.model.pop_atom(other_id)
            pop_atom_coords_3d_for(self.canvas, other_id)
        self.graph_service.rebuild_bond_adjacency()
        return merge_ids, merge_info

    def _overlapping_atom_ids(self, atom_id: int) -> list[int]:
        atom = self.canvas.model.atom_for_id(atom_id)
        if atom is None:
            return []
        return [
            other for other in self._atom_ids_near(atom.x, atom.y) if other != atom_id
        ]

    def stereo_conflict(self, survivor: int, merge_ids: list[int]) -> bool:
        """True when collapsing these atoms would disagree on wedge/hash direction."""
        merged = set(merge_ids)
        grouped: dict[tuple[int, int], tuple[int, int, str]] = {}
        for bond in self.canvas.model.bonds:
            if bond is None or bond.style not in _STEREO_BOND_STYLES:
                continue
            a = survivor if bond.a in merged else bond.a
            b = survivor if bond.b in merged else bond.b
            if a == b:
                continue
            key = bond_pair_key(a, b)
            entry = (a, b, bond.style)
            if grouped.setdefault(key, entry) != entry:
                return True
        return False

    def _atom_ids_near(self, x: float, y: float) -> list[int]:
        tol = max(0.5, self.canvas.renderer.style.bond_length_px * 0.05)
        tol_sq = tol * tol
        near = []
        for atom_id, other in self.canvas.model.atoms.items():
            dx = other.x - x
            dy = other.y - y
            if dx * dx + dy * dy <= tol_sq:
                near.append(atom_id)
        return near

    def _capture_bond_states_touching_merged_atoms(
        self, merge_ids: set[int], merge_info: dict
    ) -> None:
        from chemvas.ui.annotations.state import bond_state_dict

        for bond_id, bond in enumerate(self.canvas.model.bonds):
            if bond is None:
                continue
            if bond.a in merge_ids or bond.b in merge_ids:
                merge_info["bond_before_states"][bond_id] = bond_state_dict(bond)

    def _remove_merged_atom_items(self, merge_ids: list[int]) -> None:
        for other_id in merge_ids:
            label = pop_atom_item_for(self.canvas, other_id)
            if label is not None:
                from chemvas.ui.scene.scene_item_access import (
                    remove_item_from_canvas_scene,
                )

                remove_item_from_canvas_scene(self.canvas, label)
            dot = pop_atom_dot_for(self.canvas, other_id)
            if dot is not None:
                from chemvas.ui.scene.scene_item_access import (
                    remove_item_from_canvas_scene,
                )

                remove_item_from_canvas_scene(self.canvas, dot)

    def _retarget_bonds(self, merge_ids: set[int], atom_id: int) -> list[int]:
        """Return loops in slot order so graphics removal follows all endpoint edits."""
        loops = []
        for bond_id, bond in enumerate(self.canvas.model.bonds):
            if bond is None:
                continue
            if bond.a in merge_ids:
                bond.a = atom_id
            if bond.b in merge_ids:
                bond.b = atom_id
            if bond.a == bond.b:
                loops.append(bond_id)
        return loops

    def _delete_duplicate_bonds(self, merge_info: dict) -> KeysView[tuple[int, int]]:
        """Keep the highest-ranked bond per pair and expose the surviving edges."""
        pair_keep: dict[tuple[int, int], int] = {}
        duplicate_ids: set[int] = set()
        for bond_id, bond in enumerate(self.canvas.model.bonds):
            if bond is None:
                continue
            key = bond_pair_key(bond.a, bond.b)
            keep_id = pair_keep.get(key)
            if keep_id is None:
                pair_keep[key] = bond_id
                continue
            keep_bond = cast("Bond", self.canvas.model.bond_for_id(keep_id))
            if self._bond_rank(bond, bond_id) > self._bond_rank(keep_bond, keep_id):
                duplicate_ids.add(keep_id)
                pair_keep[key] = bond_id
            else:
                duplicate_ids.add(bond_id)
        for bond_id in sorted(duplicate_ids):
            self._delete_bond(bond_id, merge_info)
        return pair_keep.keys()

    def _delete_bond(self, bond_id: int, merge_info: dict) -> None:
        bond = cast("Bond", self.canvas.model.bond_for_id(bond_id))
        if self.capture_history and bond_id not in merge_info["bond_before_states"]:
            from chemvas.ui.annotations.state import bond_state_dict

            merge_info["bond_before_states"][bond_id] = bond_state_dict(bond)
        items = self.canvas.runtime_state.bond_graphics_state.bond_items.get(
            bond_id, []
        )
        if items:
            from chemvas.ui.scene.scene_item_access import (
                remove_items_from_canvas_scene,
            )

            remove_items_from_canvas_scene(self.canvas, items)
        pop_bond_items_for(self.canvas, bond_id)
        self.canvas.model.clear_bond(bond_id)
        merge_info["deleted_bond_ids"].append(bond_id)

    def _reconcile_ring_fills(
        self,
        removed: set[int],
        survivor_id: int,
        merge_info: dict,
        bond_pairs: KeysView[tuple[int, int]],
    ) -> None:
        runtime = getattr(self.canvas, "runtime_state", None)
        if runtime is None:
            return
        document = getattr(runtime, "ring_state", None)
        if document is None or not document.order:
            return
        from chemvas.domain.document import ring_fill_is_intact
        from chemvas.domain.document.ring_fills import RingFill

        affected = [
            record_id
            for record_id in document.order
            if not removed.isdisjoint(document.records[record_id].atom_ids)
        ]
        if not affected:
            return
        # Ring removal looks up retargeted bonds before merged atoms are gone.
        self.graph_service.rebuild_bond_adjacency()
        live = set(self.canvas.model.atoms) - removed
        views = runtime.scene_items_state.ring_items
        broken: list = []
        for record_id in affected:
            ring = document.records[record_id]
            remapped = tuple(
                survivor_id if atom_id in removed else atom_id
                for atom_id in ring.atom_ids
            )
            intact = ring_fill_is_intact(
                list(remapped), atom_ids=live, bond_pairs=bond_pairs
            )
            if intact:
                if remapped == ring.atom_ids:
                    continue
                document.records[record_id] = RingFill(remapped, ring.color, ring.alpha)
                item = views.get(record_id)
                if item is not None:
                    item.render_geometry()
                if self.capture_history:
                    merge_info.setdefault("ring_membership", []).append(
                        (record_id, ring.atom_ids, remapped)
                    )
                continue
            item = views.get(record_id)
            if item is None:
                document.remove(record_id)
            else:
                broken.append(item)
        if not broken:
            return
        if self.capture_history:
            from chemvas.ui.annotations.state import ring_state_dict_for
            from chemvas.ui.history.history_commands import DeleteSceneItemsCommand

            merge_info.setdefault("ring_deletions", []).append(
                DeleteSceneItemsCommand.capture(
                    self.canvas.services.history_service.operations,
                    [ring_state_dict_for(self.canvas, item) for item in broken],
                    broken,
                )
            )
        from chemvas.ui.scene.scene_item_access import remove_scene_item

        for item in broken:
            remove_scene_item(self.canvas, item)

    @staticmethod
    def _bond_rank(bond: Bond, bond_id: int) -> tuple[int, int, int]:
        order = int(bond.order or 1)
        if bond.style in _STEREO_BOND_STYLES:
            # Wedge/hash outrank bold. The kept bond object is not reversed,
            # so its endpoint order (stereo direction) survives the merge.
            style_rank = 3
        elif bond.style == "double_either":
            style_rank = 2
        elif bond.style not in STANDARD_BOND_STYLES:
            style_rank = 1
        else:
            style_rank = 0
        return (order, style_rank, -bond_id)


__all__ = ["AtomLabelMergeService"]
