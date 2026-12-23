from __future__ import annotations

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from chemvas.domain.transactions import (
    RestoreOutcome,
    add_recovery_error_note,
    restore_snapshot,
)
from chemvas.ui.transactions.object_graph_snapshot import (
    ContainerGraphSnapshot as _ContainerGraphSnapshot,
)
from chemvas.ui.transactions.object_graph_snapshot import (
    ObjectStateSnapshot as _ObjectStateSnapshot,
)
from chemvas.ui.transactions.object_graph_snapshot import (
    SceneItemExactSnapshot as _SceneItemExactSnapshot,
)
from chemvas.ui.transactions.object_graph_snapshot import (
    collect_restore_errors,
)
from chemvas.ui.transactions.scene_rect import (
    SceneRectSnapshot,
    scene_rect_is_automatic,
)
from chemvas.ui.transactions.scene_runtime import (
    BondPrimitiveGraphicsSnapshot,
    SceneRuntimeSnapshot,
    capture_atom_primitive_graphics,
    capture_scene_runtime,
    restore_primitive_graphics,
)
from chemvas.ui.transactions.scene_runtime_restore import (
    restore_scene_runtime,
    verify_scene_runtime_identity,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

_MISSING_RENDERER_STYLE = object()


@dataclass(frozen=True)
class MoveGestureScope:
    """The mutation footprint of a pure-move drag gesture.

    A selection move mutates only atom coordinates, their 3D coordinates,
    the runtime state objects, and the positions/geometry/data of a closed
    set of scene items (atom labels/dots, marks, incident bond items,
    affected ring polygons, independently moved selection items, active
    handles, and selection outlines). Capturing a savepoint restricted to
    that footprint keeps the fail-closed restore exact for everything the
    gesture can touch while skipping the per-item snapshots of the rest of
    the document. Gestures whose footprint is not closed (handle drags,
    direct item drags that redraw bonds) must keep the whole-document
    capture by passing no scope.
    """

    atom_ids: frozenset[int]
    bond_ids: frozenset[int]
    scene_items: tuple[Any, ...]


def runtime_state_object_for(canvas: object, name: str) -> object | None:
    """One runtime field of a canvas, or None when the canvas has no container.

    Savepoints and rollback snapshots capture canvas doubles that were built
    without a runtime container; they omit runtime state instead of failing.
    """
    runtime_state = getattr(canvas, "runtime_state", None)
    if runtime_state is None:
        return None
    return getattr(runtime_state, name, None)


_DELETE_MUTATED_RUNTIME_FIELDS = (
    "graph_state",
    "atom_coords_3d_state",
    "atom_graphics_state",
    "bond_graphics_state",
    "mark_registry",
    "spatial_index_state",
    "handle_state",
    "hover_preview_state",
    "selection_state",
    "selection_info_state",
    "scene_items_state",
    "shape_state",
    "arrow_state",
    "ts_bracket_state",
    "ring_state",
    "note_state",
    "mark_state",
    "group_state",
    "scene_clipboard_state",
    "insert_state",
    "rotation_state",
    "calculation_plan_state",
    "tool_settings_state",
    "text_style_state",
    "sheet_setup_state",
)


def _delete_scene_for_capture(canvas: object) -> object | None:
    scene_method = getattr(canvas, "scene", None)
    if not callable(scene_method):
        return None
    # ``getattr`` hands back Any; the scene is only ever handled opaquely from
    # here on, so narrow it to object at the boundary instead of leaking Any.
    scene: object = scene_method()
    return scene


def _delete_scene_items_for_capture(
    scene: object | None,
) -> tuple[object, ...]:
    if scene is None:
        return ()
    items = getattr(scene, "items", None)
    if not callable(items):
        return ()
    return tuple(items())


@dataclass(slots=True, kw_only=True)
class DocumentSavepoint:
    canvas: Any
    canvas_model: object
    renderer: object | None
    renderer_style: object
    history_service: object | None
    containers: _ContainerGraphSnapshot
    objects: tuple[_ObjectStateSnapshot, ...]
    scene_runtime: SceneRuntimeSnapshot
    atom_primitive_graphics: tuple[Any, ...]
    scene_items: tuple[_SceneItemExactSnapshot, ...]
    scene: Any | None
    scene_rect_snapshot: SceneRectSnapshot | None
    scene_items_bounding_rect_getter: Any | None
    notify_history_change: Callable[[], object] | None
    move_scope: MoveGestureScope | None = None
    history_notification_published: bool = False
    active: bool = True

    @classmethod
    def capture(
        cls,
        canvas: object,
        *,
        history_service: object | None = None,
        guard_scene_rect: bool = False,
        move_scope: MoveGestureScope | None = None,
    ) -> DocumentSavepoint:
        containers = _ContainerGraphSnapshot()
        primitive_snapshots: dict[int, BondPrimitiveGraphicsSnapshot] = {}

        notify_history_change_value = getattr(history_service, "notify_change", None)
        notify_history_change = (
            notify_history_change_value
            if callable(notify_history_change_value)
            else None
        )

        objects: list[_ObjectStateSnapshot] = []
        snapshots_by_target: dict[int, _ObjectStateSnapshot] = {}

        def append(
            target: object | None,
            *,
            names: tuple[str, ...] | None = None,
        ) -> _ObjectStateSnapshot | None:
            if target is None:
                return None
            existing = snapshots_by_target.get(id(target))
            if existing is not None:
                return existing
            snapshot = _ObjectStateSnapshot.capture(
                target,
                containers,
                names=names,
            )
            if snapshot is None:
                return None
            snapshots_by_target[id(target)] = snapshot
            objects.append(snapshot)
            return snapshot

        model = getattr(canvas, "model", None)
        # Savepoints also support deliberately model-only/headless canvases.
        renderer = getattr(canvas, "renderer", None)
        renderer_style = (
            getattr(renderer, "style", _MISSING_RENDERER_STYLE)
            if renderer is not None
            else _MISSING_RENDERER_STYLE
        )
        append(
            model,
            names=("next_atom_id", "atom_annotations", "atoms", "bonds"),
        )
        atoms = getattr(model, "atoms", None)
        if isinstance(atoms, dict):
            for atom_id, atom in tuple(atoms.items()):
                if move_scope is not None and atom_id not in move_scope.atom_ids:
                    continue
                append(atom)
        bonds = getattr(model, "bonds", None)
        if isinstance(bonds, (list, tuple)):
            for bond_id, bond in enumerate(tuple(bonds)):
                if move_scope is not None and bond_id not in move_scope.bond_ids:
                    continue
                append(bond)

        runtime_states: dict[str, object | None] = {}
        for name in _DELETE_MUTATED_RUNTIME_FIELDS:
            state = runtime_state_object_for(canvas, name)
            runtime_states[name] = state
            append(state)
        # Native paste swaps the source as one immutable reference. In particular,
        # it must roll back if recording the edit or publishing history fails.
        metadata = runtime_state_object_for(canvas, "document_metadata_state")
        if metadata is not None and hasattr(metadata, "cdxml_source"):
            objects.append(
                _ObjectStateSnapshot(metadata, {"cdxml_source": metadata.cdxml_source})
            )
        groups = getattr(runtime_states["group_state"], "groups", None)
        if isinstance(groups, dict):
            for group in groups.values():
                append(group)
        append(getattr(history_service, "state", None))

        object_snapshots = tuple(objects)

        scene_item_snapshots: list[_SceneItemExactSnapshot] = []
        scene_item_seen: set[int] = set()

        def capture_scene_item(scene_item: object) -> None:
            if scene_item is None or id(scene_item) in scene_item_seen:
                return
            scene_item_seen.add(id(scene_item))
            snapshot = _SceneItemExactSnapshot.capture(
                scene_item, containers, primitive_snapshots=primitive_snapshots
            )
            if snapshot is not None:
                scene_item_snapshots.append(snapshot)

        scene = _delete_scene_for_capture(canvas)
        if move_scope is None:
            for scene_item in _delete_scene_items_for_capture(scene):
                capture_scene_item(scene_item)

        scene_runtime = capture_scene_runtime(
            canvas,
            detail_items=(None if move_scope is None else move_scope.scene_items),
            detail_bond_ids=(None if move_scope is None else move_scope.bond_ids),
            primitive_snapshots=primitive_snapshots,
        )
        if scene is None:
            scene = getattr(scene_runtime, "scene", None)
        if move_scope is None:
            for scene_item in scene_runtime.scene_items or ():
                capture_scene_item(scene_item)

            registered_ring_items = getattr(
                runtime_states["scene_items_state"], "ring_items", None
            )
            if isinstance(registered_ring_items, dict):
                for scene_item in registered_ring_items.values():
                    capture_scene_item(scene_item)
        else:
            # The scope owner enumerated the gesture's mutation footprint;
            # exact per-item snapshots are restricted to it.
            for scene_item in move_scope.scene_items:
                capture_scene_item(scene_item)

        atom_primitive_graphics = capture_atom_primitive_graphics(
            canvas,
            atom_ids=(None if move_scope is None else move_scope.atom_ids),
            primitive_snapshots=primitive_snapshots,
        )

        # The rect guard is the only mutation capture performs, so take it
        # last: every step above is a pure read and needs no unwind.
        scene_rect_snapshot: SceneRectSnapshot | None = None
        scene_items_bounding_rect_getter = None
        if scene is not None:
            items_bounding_rect = getattr(scene, "itemsBoundingRect", None)
            scene_items_bounding_rect_getter = (
                items_bounding_rect if callable(items_bounding_rect) else None
            )
            scene_rect_snapshot = SceneRectSnapshot.capture(
                scene,
                guard_growth=guard_scene_rect,
                scene_items_bounding_rect_getter=scene_items_bounding_rect_getter,
            )

        return cls(
            canvas=canvas,
            canvas_model=model,
            renderer=renderer,
            renderer_style=renderer_style,
            history_service=history_service,
            containers=containers,
            objects=object_snapshots,
            scene_runtime=scene_runtime,
            atom_primitive_graphics=atom_primitive_graphics,
            scene_items=tuple(scene_item_snapshots),
            scene=scene,
            scene_rect_snapshot=scene_rect_snapshot,
            scene_items_bounding_rect_getter=scene_items_bounding_rect_getter,
            notify_history_change=notify_history_change,
            move_scope=move_scope,
        )

    def verify(
        self,
        *,
        include_rect: bool = True,
    ) -> list[BaseException]:
        errors: list[BaseException] = []
        rect_snapshot = self.scene_rect_snapshot
        if include_rect and rect_snapshot is not None:
            try:
                if rect_snapshot.live_rect() != rect_snapshot.baseline_rect:
                    raise RuntimeError("delete rollback scene rect was re-mutated")
                if (
                    scene_rect_is_automatic(rect_snapshot.tracker.scene)
                    is not rect_snapshot.automatic
                ):
                    raise RuntimeError("delete rollback scene-rect mode was re-mutated")
                if rect_snapshot.tracker.depth != 0:
                    raise RuntimeError(
                        "delete rollback scene-rect guard remained active"
                    )
            except Exception as exc:
                errors.append(exc)
        errors.extend(self.containers.verify())
        for snapshot in self.objects:
            errors.extend(snapshot.verify())
        if self.canvas.model is not self.canvas_model:
            errors.append(
                RuntimeError("delete rollback canvas-model identity was re-mutated")
            )
        if self.renderer_style is not _MISSING_RENDERER_STYLE:
            try:
                if (
                    self.renderer is None
                    or cast("Any", self.renderer).style is not self.renderer_style
                ):
                    raise RuntimeError(
                        "document rollback renderer style was not restored"
                    )
            except Exception as exc:
                errors.append(exc)
        for scene_item in self.scene_items:
            errors.extend(scene_item.verify())
        try:
            verify_scene_runtime_identity(self.scene_runtime)
        except Exception as exc:
            errors.append(exc)
        return errors

    def _refresh_bond_geometry(
        self,
        secondary_errors: list[BaseException],
    ) -> None:
        # Ring removal can refresh surviving bond primitives in place. The
        # restored model, ring collection, and original graphics mappings are
        # now live again, so refresh those same item objects canonically.
        try:
            try:
                renderer = self.canvas.bond_renderer
            except AttributeError:
                # A savepoint also supports model-only/headless canvases, where
                # there is no bond graphics collaborator to refresh.
                return
            # Absolute rollback rewinds graph_version in place. A later edit
            # may reuse the failed edit's version, so discard derived topology
            # before redraw even if every restored bond is single.
            context = getattr(renderer, "context", None)
            if context is not None:
                context.geometry.invalidate_ring_cache()
            bonds = getattr(self.canvas_model, "bonds", ()) or ()
            labels = getattr(context, "atom_labels", None)
            defer = getattr(labels, "defer_collision_resolution", None)
            with defer() if callable(defer) else nullcontext():
                for bond_id, bond in enumerate(cast("Any", bonds)):
                    if bond is None:
                        continue
                    if (
                        self.move_scope is not None
                        and bond_id not in self.move_scope.bond_ids
                    ):
                        # A canonical redraw of a bond outside the gesture's
                        # footprint would be a terminal writer with no exact
                        # snapshot to stay authoritative over it — it must not
                        # rewrite graphics the gesture never touched (a prior
                        # drag legitimately leaves interior bond items translated
                        # via moveBy rather than in canonical form).
                        continue
                    try:
                        renderer.update_bond_geometry(bond_id)
                    except Exception as exc:
                        secondary_errors.append(exc)
        except Exception as exc:
            secondary_errors.append(exc)

    def _restore_raw_authorities(
        self,
        errors: list[BaseException],
        *,
        secondary_errors: list[BaseException] | None = None,
    ) -> None:
        collect_restore_errors(self.containers.restore, errors)
        for snapshot in self.objects:
            collect_restore_errors(snapshot.restore, errors)
        try:
            self.canvas.model = self.canvas_model
        except Exception as exc:
            errors.append(exc)
        try:
            errors.extend(
                restore_scene_runtime(
                    self.scene_runtime,
                    collect_errors=True,
                    defer_scene_identity_errors=True,
                )
            )
        except Exception as exc:
            errors.append(exc)
        if secondary_errors is not None:
            # Canonical redraw is a dependent repair between the model
            # restore and the final raw graphics authority: it recomputes
            # geometry that ring removal rewrote in place, and the exact
            # pre-transaction primitive snapshots below stay authoritative
            # over anything it produces.
            self._refresh_bond_geometry(secondary_errors)
        collect_restore_errors(
            lambda: restore_primitive_graphics(
                self.atom_primitive_graphics,
            ),
            errors,
        )
        # Restore each captured scene item once after canonical redraw so its
        # exact primitive state is the final writer.
        for scene_item in self.scene_items:
            collect_restore_errors(scene_item.restore, errors)
        if self.renderer_style is not _MISSING_RENDERER_STYLE:
            try:
                assert self.renderer is not None
                cast("Any", self.renderer).style = self.renderer_style
            except Exception as exc:
                errors.append(exc)

    def _restore_scene_rect_last(
        self,
        errors: list[BaseException],
    ) -> None:
        # Restore the rect only after every raw geometry authority has run:
        # the canonical redraw can transiently move a primitive far away, and
        # releasing the guard earlier would let Qt's cached automatic rect
        # keep that transient growth.
        rect_snapshot = self.scene_rect_snapshot
        if rect_snapshot is None:
            return
        try:
            if rect_snapshot.active:
                rect_snapshot.restore()
        except Exception as exc:
            errors.append(exc)

    def restore(self) -> RestoreOutcome:
        """Run the full absolute restore and classify its failures.

        Core model/container/scene/raw-graphics failures make the snapshot
        non-authoritative, but they do not make relative inverse commands
        safe: the full pass has already touched independent state. Canonical
        redraw and history notification failures are secondary once the raw
        savepoint has been restored.
        """

        if not self.active:
            return RestoreOutcome(
                authoritative=False,
                fallback_to_inverse=False,
                errors=(RuntimeError("Document savepoint has already been consumed"),),
            )
        self.active = False
        critical_errors: list[BaseException] = []
        secondary_errors: list[BaseException] = []

        self._restore_raw_authorities(
            critical_errors,
            secondary_errors=secondary_errors,
        )
        self._restore_scene_rect_last(critical_errors)
        critical_errors.extend(self.verify())

        notify_history_change = self.notify_history_change
        if (
            not critical_errors
            and callable(notify_history_change)
            and not self.history_notification_published
        ):
            # Consume publication before entering callback code: a callback
            # that raises is still one observable publication.
            self.history_notification_published = True
            try:
                notify_history_change()
            except Exception as exc:
                secondary_errors.append(exc)
        return RestoreOutcome(
            authoritative=not critical_errors,
            fallback_to_inverse=False,
            errors=tuple((*critical_errors, *secondary_errors)),
        )

    def rollback(
        self,
        original_error: BaseException | None = None,
        *,
        phase: str = "restoring the document savepoint",
    ) -> None:
        """Restore an edit; preserve its error, or report a failed cancellation."""
        result = restore_snapshot(self.restore, description="document savepoint")
        if original_error is not None:
            for error in result.errors:
                add_recovery_error_note(original_error, error, phase=phase)
            return
        if result.authoritative:
            return
        first_error, *additional_errors = result.errors
        for error in additional_errors:
            add_recovery_error_note(first_error, error, phase=phase)
        raise first_error

    def release(self) -> None:
        if not self.active:
            return
        if self.scene_rect_snapshot is not None:
            self.scene_rect_snapshot.release(
                authoritative_scene_bounds_getter=(
                    self.scene_items_bounding_rect_getter
                    if callable(self.scene_items_bounding_rect_getter)
                    else None
                )
            )
        # A failed lower-level release leaves the savepoint available to the
        # transaction's exception path, which can still restore every captured
        # authority. Consume it only after release has completed successfully.
        self.active = False


@contextmanager
def document_transaction(
    canvas: object,
    *,
    history_service: object | None = None,
) -> Iterator[None]:
    snapshot = DocumentSavepoint.capture(
        canvas,
        history_service=history_service,
        guard_scene_rect=True,
    )
    try:
        yield
        snapshot.release()
    except Exception as original_error:
        snapshot.rollback(original_error)
        raise


__all__ = [
    "DocumentSavepoint",
    "MoveGestureScope",
    "document_transaction",
    "runtime_state_object_for",
]
