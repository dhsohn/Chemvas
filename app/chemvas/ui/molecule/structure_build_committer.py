from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from chemvas.domain.document import bond_pair_key
from chemvas.features.graph import (
    first_matching_bond_id,
    geometry_bond_sets_for_atom_ids,
)
from chemvas.ui.canvas.canvas_scene_items_state import SCENE_ITEM_COLLECTION_ATTRS
from chemvas.ui.molecule.bond_renderer_access import update_bond_geometry_for
from chemvas.ui.molecule.structure_mutation_access import add_bond_for

if TYPE_CHECKING:
    from collections.abc import Callable, MutableMapping, Sequence

    from chemvas.domain.document import Bond, MoleculeModel
    from chemvas.domain.points import PointLike
    from chemvas.ui.canvas.canvas_view import CanvasView
    from chemvas.ui.transactions.document import DocumentSavepoint


@dataclass(slots=True, kw_only=True)
class StructureBuildHistorySnapshot:
    before_next_atom_id: int
    before_bond_count: int
    before_scene_items: dict[str, tuple[Any, ...]]
    exact_transaction: DocumentSavepoint


@dataclass(frozen=True, kw_only=True)
class StructureEditPorts[RingItem]:
    """What the structure edits read and write, named instead of a canvas.

    ``for_canvas`` builds them from the desktop canvas; tests pass their own
    so structure edits run without a scene.
    """

    model: Callable[[], MoleculeModel]
    bond_length: Callable[[], float]
    atom_bond_ids: Callable[[], MutableMapping[int, set[int]]]
    add_atom: Callable[[str, float, float], int]
    add_bond: Callable[[int, int, int], int]
    add_bond_graphics: Callable[[int], object]
    # Refresh an existing bond's geometry, allowing its topology to rebuild.
    update_bond_geometry: Callable[[int], object]
    add_or_update_atom_label: Callable[..., object]
    # The ring fill item is the editor's own: a Qt item or a document record.
    create_ring_fill_item: Callable[[list, list[int]], RingItem]
    attach_scene_item: Callable[[RingItem], object]

    @classmethod
    def for_canvas(cls, canvas: CanvasView) -> StructureEditPorts[Any]:
        # Services are read at call time: the committer is built while the
        # canvas wires its services together.
        services = lambda: canvas.services  # noqa: E731 - late-bound accessor
        return cls(
            model=lambda: canvas.model,
            bond_length=lambda: canvas.renderer.style.bond_length_px,
            atom_bond_ids=lambda: canvas.runtime_state.graph_state.atom_bond_ids,
            add_atom=lambda element, x, y: (
                services().canvas_atom_mutation_service.add_atom(element, x, y)
            ),
            add_bond=lambda a_id, b_id, order: add_bond_for(canvas, a_id, b_id, order),
            add_bond_graphics=lambda bond_id: canvas.bond_renderer.add_bond_graphics(
                bond_id
            ),
            update_bond_geometry=lambda bond_id: update_bond_geometry_for(
                canvas, bond_id, allow_topology_rebuild=True
            ),
            add_or_update_atom_label=lambda *args, **kwargs: (
                services().atom_label_service.add_or_update_atom_label(*args, **kwargs)
            ),
            create_ring_fill_item=lambda points, atom_ids: (
                services().canvas_ring_fill_scene_service.create_ring_fill_item(
                    points, atom_ids
                )
            ),
            attach_scene_item=lambda item: (
                services().scene_item_controller.attach_scene_item(item)
            ),
        )


class StructureBuildCommitter:
    """Structure edits through explicit ports, plus desktop history recording.

    Only the recorded-change and scene-render methods need the canvas; the
    edits run through the ports alone.
    """

    def __init__(
        self, ports: StructureEditPorts[Any], *, canvas: CanvasView | None = None
    ) -> None:
        self.ports = ports
        self._canvas = canvas

    @classmethod
    def for_canvas(cls, canvas: CanvasView) -> StructureBuildCommitter:
        return cls(StructureEditPorts.for_canvas(canvas), canvas=canvas)

    @property
    def canvas(self) -> CanvasView:
        """The recording canvas; edits never read it."""
        if self._canvas is None:
            raise RuntimeError(
                "This structure committer records no desktop history or scene."
            )
        return self._canvas

    def begin_recorded_change(self) -> StructureBuildHistorySnapshot:
        from chemvas.ui.transactions.document import DocumentSavepoint

        return StructureBuildHistorySnapshot(
            before_next_atom_id=int(self.canvas.model.next_atom_id),
            before_bond_count=len(self.canvas.model.bonds),
            before_scene_items=self._scene_item_snapshot(),
            exact_transaction=DocumentSavepoint.capture(
                self.canvas, history_service=self.canvas.services.history_service
            ),
        )

    def run_recorded_change[T](
        self,
        action: Callable[[StructureBuildHistorySnapshot], T | None],
        *,
        subject: str = "structure edit",
    ) -> T | None:
        """Run a build and its history publication under one savepoint."""
        from chemvas.ui.molecule.native_edit_guard import (
            UnsavableNativeEditError,
            refuse_unsavable_native_edit,
        )

        snapshot = self.begin_recorded_change()
        try:
            result = action(snapshot)
            if result is not None:
                self.release_recorded_change(snapshot)
                return result
        except UnsavableNativeEditError as error:
            self.abort_recorded_change(snapshot, original_error=error)
            refuse_unsavable_native_edit(self.canvas, subject, error)
            return None
        except Exception as error:
            self.abort_recorded_change(snapshot, original_error=error)
            raise
        self.abort_recorded_change(snapshot)
        return None

    def record_additions(
        self,
        snapshot: StructureBuildHistorySnapshot,
        *,
        added_scene_items: list | None = None,
    ) -> None:
        from chemvas.ui.molecule.native_edit_guard import require_savable_native_edit
        from chemvas.ui.molecule.structure_insert_access import (
            record_insert_additions_for,
        )

        require_savable_native_edit(self.canvas, check_stacking=True)
        kwargs: dict[str, Any] = {
            "before_next_atom_id": snapshot.before_next_atom_id,
            "before_bond_count": snapshot.before_bond_count,
        }
        merged_scene_items = self._merged_added_scene_items(snapshot, added_scene_items)
        if merged_scene_items is not None:
            kwargs["added_scene_items"] = merged_scene_items
        record_insert_additions_for(self.canvas, **kwargs)

    def release_recorded_change(
        self,
        snapshot: StructureBuildHistorySnapshot,
    ) -> None:
        snapshot.exact_transaction.release()

    def abort_recorded_change(
        self,
        snapshot: StructureBuildHistorySnapshot,
        *,
        original_error: BaseException | None = None,
    ) -> None:
        """Restore the document to the savepoint taken before the build.

        While the build's own error propagates, restore failures become notes
        on ``original_error`` and the caller re-raises it. Otherwise a restore
        that is not authoritative raises its first error.
        """

        snapshot.exact_transaction.rollback(
            original_error, phase="restoring the recorded build"
        )

    def _scene_item_snapshot(self) -> dict[str, tuple[Any, ...]]:
        return {
            name: tuple(self.canvas.runtime_state.scene_items(name))
            for name in SCENE_ITEM_COLLECTION_ATTRS
        }

    def _new_scene_items_since(
        self, snapshot: StructureBuildHistorySnapshot
    ) -> list[Any]:
        items: list[Any] = []
        seen_ids: set[int] = set()
        before_ids = {
            id(item)
            for collection in snapshot.before_scene_items.values()
            for item in collection
        }
        for name in SCENE_ITEM_COLLECTION_ATTRS:
            for item in self.canvas.runtime_state.scene_items(name):
                item_id = id(item)
                if item_id in before_ids or item_id in seen_ids:
                    continue
                seen_ids.add(item_id)
                items.append(item)
        return items

    def _merged_added_scene_items(
        self,
        snapshot: StructureBuildHistorySnapshot,
        added_scene_items: list | None,
    ) -> list | None:
        merged: list[Any] = []
        seen_ids: set[int] = set()
        for item in [
            *(added_scene_items or []),
            *self._new_scene_items_since(snapshot),
        ]:
            item_id = id(item)
            if item_id in seen_ids:
                continue
            seen_ids.add(item_id)
            merged.append(item)
        if added_scene_items is None and not merged:
            return None
        return merged

    def add_bond_graphics(self, bond_id: int) -> None:
        self.ports.add_bond_graphics(bond_id)

    def add_atom(self, element: str, x: float, y: float) -> int:
        return self.ports.add_atom(element, x, y)

    def add_bond(
        self, a_id: int, b_id: int, order: int = 1, *, style: str = "single"
    ) -> int:
        bond_id = self.ports.add_bond(a_id, b_id, order)
        bond = self.ports.model().bond_for_id(bond_id)
        if bond is not None:
            bond.style = style
        return bond_id

    def bond_id_between(self, a_id: int, b_id: int) -> int | None:
        return first_matching_bond_id(self.ports.model().bonds, a_id, b_id)

    def add_bond_graphics_range(self, start_bond_id: int) -> None:
        model = self.ports.model()
        atom_ids: set[int] = set()
        for bond_id in model.bond_ids_from(start_bond_id):
            self.add_bond_graphics(bond_id)
            bond = model.bond_for_id(bond_id)
            if bond is not None:
                atom_ids.update((bond.a, bond.b))
        # Complete the whole insertion before refreshing pre-existing joins.
        # Ring membership/fill and all new neighbours must already be present.
        internal, dependent = geometry_bond_sets_for_atom_ids(
            atom_ids,
            self.ports.atom_bond_ids(),
            model.bonds,
            bond_for_id=model.bond_for_id,
        )
        for bond_id in internal | dependent:
            if bond_id < start_bond_id:
                self.ports.update_bond_geometry(bond_id)

    def add_atom_label(
        self,
        atom_id: int,
        element: str,
        *,
        record: bool = True,
        show_carbon: bool = False,
    ) -> None:
        kwargs = {"record": record, "allow_merge": False}
        if show_carbon:
            kwargs["show_carbon"] = True
        self.ports.add_or_update_atom_label(atom_id, element, **kwargs)

    def label_non_carbon_atoms(self, atom_ids: list[int], elements: list[str]) -> None:
        for atom_id, element in zip(atom_ids, elements, strict=False):
            if element != "C":
                atom = self.ports.model().atom_for_id(atom_id)
                if atom is None:
                    continue
                self.ports.add_or_update_atom_label(
                    atom_id,
                    atom.element,
                    record=False,
                    allow_merge=False,
                    show_carbon=False,
                )

    def add_atom_with_merge(self, point: PointLike, element: str, merge: list) -> int:
        x, y = point.x(), point.y()
        existing = self._match_ring_coordinates(x, y, merge)
        if existing is not None:
            return existing
        atom_id = self.add_atom(element, x, y)
        merge.append((atom_id, x, y))
        return atom_id

    def match_ring_atom(self, point: PointLike, merge: list) -> int | None:
        return self._match_ring_coordinates(point.x(), point.y(), merge)

    def _match_ring_coordinates(self, x: float, y: float, merge: list) -> int | None:
        tol = self.ports.bond_length() * 0.2
        for atom_id, atom_x, atom_y in merge:
            if abs(x - atom_x) < tol and abs(y - atom_y) < tol:
                return atom_id
        return None

    def planned_ring_atom_ids(
        self, points: Sequence[PointLike], merge: list
    ) -> list[int]:
        candidates = list(merge)
        next_id = self.ports.model().next_atom_id
        atom_ids = []
        for point in points:
            x, y = point.x(), point.y()
            atom_id = self._match_ring_coordinates(x, y, candidates)
            if atom_id is None:
                atom_id = next_id
                next_id += 1
                candidates.append((atom_id, x, y))
            atom_ids.append(atom_id)
        return atom_ids

    def add_ring_from_points(
        self,
        points,
        elements: list[str] | None = None,
        merge: list | None = None,
        bond_orders: list[int] | None = None,
    ) -> list[int]:
        if merge is None:
            merge = []
        first_new_id = self.ports.model().next_atom_id
        atom_ids = []
        for idx, point in enumerate(points):
            element = elements[idx] if elements else "C"
            atom_ids.append(self.add_atom_with_merge(point, element, merge))
        resolved_bond_orders = self.resolved_ring_bond_orders(atom_ids, bond_orders)
        bonds_start = self.add_missing_ring_bonds(
            atom_ids,
            resolved_bond_orders,
            first_new_id=first_new_id,
            bond_exists=lambda a, b: self.bond_id_between(a, b) is not None,
        )
        self.add_ring_fill(points, atom_ids)
        self.add_bond_graphics_range(bonds_start)
        self.label_non_carbon_atoms(atom_ids, elements or ["C"] * len(atom_ids))
        return atom_ids

    def add_missing_ring_bonds(
        self,
        atom_ids: list[int],
        orders: list[int],
        *,
        first_new_id: int,
        bond_exists: Callable[[int, int], bool],
    ) -> int:
        """Append missing edges in ring order and return the graphics range start."""
        start = len(self.ports.model().bonds)
        seen: set[tuple[int, int]] = set()
        for index, order in enumerate(orders):
            a = atom_ids[index]
            b = atom_ids[(index + 1) % len(atom_ids)]
            # Merged vertices can make the same edge occur twice in one ring.
            pair = bond_pair_key(a, b)
            if pair in seen:
                continue
            seen.add(pair)
            if a < first_new_id and b < first_new_id and bond_exists(a, b):
                continue
            self.add_bond(a, b, order)
        return start

    def add_ring_fill(self, points, atom_ids: list[int]):
        if len(points) < 3:
            return None
        ring_item = self.ports.create_ring_fill_item(list(points), list(atom_ids))
        self.ports.attach_scene_item(ring_item)
        return ring_item

    def resolved_ring_bond_orders(
        self,
        atom_ids: list[int],
        bond_orders: list[int] | None,
        *,
        retain_existing: bool = False,
    ) -> list[int]:
        """Choose a pattern, optionally including actual orders on shared edges."""
        if not bond_orders and not retain_existing:
            return [1] * len(atom_ids)
        orders = bond_orders or []
        resolved = [
            orders[index] if index < len(orders) else 1
            for index in range(len(atom_ids))
        ]
        alternating = self._is_alternating_single_double_pattern(resolved)
        if not alternating and not retain_existing:
            return resolved
        sums, existing = self._ring_bond_context(atom_ids)
        if alternating:
            resolved = self._preferred_ring_orientation(
                atom_ids, resolved, sums, existing
            )
        if retain_existing:
            for index, a in enumerate(atom_ids):
                b = atom_ids[(index + 1) % len(atom_ids)]
                bond = existing.get(bond_pair_key(a, b))
                if bond is not None:
                    resolved[index] = int(bond.order)
        return resolved

    def _preferred_ring_orientation(
        self,
        atom_ids: list[int],
        resolved: list[int],
        sums: dict[int, int],
        existing: dict[tuple[int, int], Bond],
    ) -> list[int]:
        inverted = [1 if order == 2 else 2 for order in resolved]
        best = resolved
        best_rank: tuple[bool, int] | None = None
        for candidate in (resolved, inverted):
            count = self._projected_ring_double_bond_count(
                atom_ids, candidate, sums, existing
            )
            if count is None:
                continue
            if count == 3:
                return candidate
            # Prefer fewer than three double bonds to an excess, then the
            # closest count. Keep the original orientation on ties.
            rank = (count > 3, abs(count - 3))
            if best_rank is None or rank < best_rank:
                best, best_rank = candidate, rank
        return best

    @staticmethod
    def _is_alternating_single_double_pattern(bond_orders: list[int]) -> bool:
        return all(order in (1, 2) for order in bond_orders) and all(
            bond_orders[index] != bond_orders[(index + 1) % len(bond_orders)]
            for index in range(len(bond_orders))
        )

    def _ring_bond_context(
        self, atom_ids: list[int]
    ) -> tuple[dict[int, int], dict[tuple[int, int], Bond]]:
        """Collect incident bond orders and the first bond per internal pair once."""
        sums = dict.fromkeys(atom_ids, 0)
        existing: dict[tuple[int, int], Bond] = {}
        for bond in self.ports.model().bonds:
            if bond is None:
                continue
            if bond.a in sums:
                sums[bond.a] += max(1, int(bond.order or 1))
                if bond.b in sums:
                    existing.setdefault(bond_pair_key(bond.a, bond.b), bond)
            if bond.b in sums:
                sums[bond.b] += max(1, int(bond.order or 1))
        return sums, existing

    @staticmethod
    def _projected_ring_double_bond_count(
        atom_ids: list[int],
        bond_orders: list[int],
        current_sums: dict[int, int],
        existing: dict[tuple[int, int], Bond],
    ) -> int | None:
        """Count ring double bonds, rejecting candidates that exceed valence four."""
        sums = current_sums.copy()
        double_count = 0
        for index, order in enumerate(bond_orders):
            a = atom_ids[index]
            b = atom_ids[(index + 1) % len(atom_ids)]
            bond = existing.get(bond_pair_key(a, b))
            if bond is None:
                sums[a] += order
                sums[b] += order
                double_count += order == 2
            else:
                double_count += bond.order >= 2
        return double_count if max(sums.values(), default=0) <= 4 else None

    def render_model(self) -> None:
        from chemvas.ui.canvas.molecule_scene_renderer import (
            prepare_molecule_for_scene,
            render_molecule,
        )

        context = self.canvas.render_context
        self.canvas.services.graph_service.rebuild_bond_adjacency()
        prepare_molecule_for_scene(context.model)
        render_molecule(context)


__all__ = [
    "StructureBuildCommitter",
    "StructureBuildHistorySnapshot",
    "StructureEditPorts",
]
