from __future__ import annotations

from contextlib import contextmanager, nullcontext
from functools import partial
from typing import TYPE_CHECKING

from PyQt6.QtWidgets import QGraphicsTextItem

from chemvas.domain.document import Shape, TSBracket
from chemvas.domain.document.orbitals import Orbital, orbital_to_state
from chemvas.domain.transactions import run_rollback_step
from chemvas.features.annotations import (
    CHARGE_MARK_TEXT,
    cleaned_arrow_labels,
    normalized_bracket_kind,
)
from chemvas.ui.annotations.materialize import create_orbital_item_from_state
from chemvas.ui.annotations.records import (
    discard_shape_record_for,
    discard_ts_bracket_record_for,
    set_shape_record_for,
    set_ts_bracket_record_for,
    shape_id_for_item,
    ts_bracket_id_for_item,
)
from chemvas.ui.annotations.shape_geometry import (
    normalized_shape_kind,
    normalized_stroke_style,
)
from chemvas.ui.annotations.state import (
    arrow_state_dict_for,
    mark_state_dict_for,
    orbital_state_dict_for,
    shape_state_dict_for,
    ts_bracket_state_dict_for,
)
from chemvas.ui.canvas.canvas_scene_items_state import require_scene_record_id
from chemvas.ui.dialogs.arrow_label_dialog import prompt_arrow_labels
from chemvas.ui.history.history_commands import (
    AddSceneItemsCommand,
    UpdateSceneItemCommand,
)
from chemvas.ui.molecule.native_edit_guard import (
    GuardedNativeEdit,
    guarded_native_edit,
)
from chemvas.ui.scene.scene_decoration_build_access import (
    build_arrow_item_for,
    build_shape_item_for,
    build_ts_bracket_item_for,
)
from chemvas.ui.scene.scene_item_access import (
    remove_scene_item,
)
from chemvas.ui.transactions.scene_item_attach import SceneItemAttachSnapshot

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from PyQt6.QtCore import QPointF, QRectF

    from chemvas.ui.canvas.canvas_view import CanvasView


class SceneDecorationService:
    def __init__(self, canvas: CanvasView, *, history_service=None) -> None:
        self.canvas = canvas
        self.history = history_service

    def add_mark(
        self,
        pos: QPointF,
        *,
        kind: str | None = None,
        atom_id: int | None = None,
        offset: QPointF | None = None,
        record: bool = True,
    ):
        if record and atom_id is None:
            # A free mark is a user insert; an atom-bound one is guarded by
            # CanvasMarkSceneService with the atom edit it implies.
            with self._guarded_add("mark") as edit:
                item = self._add_mark(pos, kind=kind, atom_id=None, offset=offset)
            return None if edit.refused else item
        return self._add_mark(
            pos, kind=kind, atom_id=atom_id, offset=offset, record=record
        )

    def _add_mark(
        self,
        pos: QPointF,
        *,
        kind: str | None = None,
        atom_id: int | None = None,
        offset: QPointF | None = None,
        record: bool = True,
    ):
        # Builds, attaches and (when recorded) pushes the scene item only. The
        # chemistry an atom-bound mark implies is owned by
        # CanvasMarkSceneService, which decides whether the model follows.
        with self._scene_add_transaction() as track:
            kind = kind or self.canvas.runtime_state.tool_settings_state.mark_kind
            item = self.canvas.services.scene_decoration_build_service.build_mark_item(
                kind
            )
            if item is None:
                return None
            data: dict[str, object] = {"kind": kind, "atom_id": atom_id}
            if offset is not None:
                data["dx"] = offset.x()
                data["dy"] = offset.y()
            if isinstance(item, QGraphicsTextItem):
                data["text"] = CHARGE_MARK_TEXT[kind]
            item.setData(0, "mark")
            item.setData(1, data)
            track(item)
            self.canvas.services.scene_item_controller.attach_scene_item(item)
            self.canvas.services.scene_decoration_build_service.set_mark_center(
                item, pos
            )
            if record:
                self._push_add_scene_item(item, mark_state_dict_for(self.canvas, item))
        return item

    def add_arrow(self, start: QPointF, end: QPointF, kind: str):
        """Add an arrow unless a native document could not save it."""
        with self._guarded_add("arrow") as edit:
            item = self._add_arrow(start, end, kind)
        return None if edit.refused else item

    def _add_arrow(self, start: QPointF, end: QPointF, kind: str):
        item = None
        try:
            with self._scene_add_transaction() as track:
                item = build_arrow_item_for(self.canvas, start, end, kind)
                track(item)
                self.canvas.services.scene_item_controller.attach_scene_item(item)
                self._push_add_scene_item(item, arrow_state_dict_for(self.canvas, item))
        except Exception:
            if item is not None:
                self.canvas.render_context.arrows.discard_record(item)
            raise
        return item

    def edit_arrow_labels(self, item, *, initial_side: str = "above") -> bool:
        current = arrow_state_dict_for(self.canvas, item).get("labels") or {}
        selection = prompt_arrow_labels(
            self.canvas,
            above=str(current.get("above", "")),
            below=str(current.get("below", "")),
            initial_side=initial_side,
        )
        if selection is None:
            return False
        return self.set_arrow_labels(item, selection)

    def set_arrow_labels(self, item, labels: Mapping[str, str]) -> bool:
        cleaned = cleaned_arrow_labels(labels)
        with guarded_native_edit(
            self.canvas, "arrow label", history_service=self.history
        ) as edit:
            before = arrow_state_dict_for(self.canvas, item)
            after = {key: value for key, value in before.items() if key != "labels"}
            if cleaned:
                after["labels"] = cleaned
            if after == before:
                return False
            self.canvas.services.scene_item_controller.apply_scene_item_state(
                item, after
            )
            self.history.push(
                UpdateSceneItemCommand(require_scene_record_id(item), before, after)
            )
        if edit.refused:
            return False
        self.canvas.services.selection.update_selection_outline()
        return True

    def add_ts_bracket(self, rect: QRectF, *, bracket_kind: str | None = None):
        """Add a bracket unless a native document could not save it."""
        with self._guarded_add("bracket") as edit:
            item = self._add_ts_bracket(rect, bracket_kind=bracket_kind)
        return None if edit.refused else item

    def _add_ts_bracket(self, rect: QRectF, *, bracket_kind: str | None = None):
        record_id = None
        try:
            with self._scene_add_transaction() as track:
                bracket_kind = (
                    bracket_kind
                    or self.canvas.runtime_state.tool_settings_state.active_bracket_type
                )
                item = build_ts_bracket_item_for(self.canvas, rect, bracket_kind)
                set_ts_bracket_record_for(
                    self.canvas,
                    item,
                    TSBracket(
                        left=rect.left(),
                        top=rect.top(),
                        right=rect.right(),
                        bottom=rect.bottom(),
                        bracket_kind=normalized_bracket_kind(bracket_kind),
                    ),
                )
                record_id = ts_bracket_id_for_item(item)
                track(item)
                self.canvas.services.scene_item_controller.attach_scene_item(item)
                self._push_add_scene_item(
                    item, ts_bracket_state_dict_for(self.canvas, item)
                )
        except Exception:
            # The record is set before the item is attached; a failed add takes
            # it back out.
            if record_id is not None:
                discard_ts_bracket_record_for(self.canvas, record_id)
            raise
        return item

    def add_shape(
        self,
        rect: QRectF,
        *,
        shape_kind: str | None = None,
        stroke_style: str | None = None,
    ):
        """Add a shape unless a native document could not save it."""
        with self._guarded_add("shape") as edit:
            item = self._add_shape(
                rect, shape_kind=shape_kind, stroke_style=stroke_style
            )
        return None if edit.refused else item

    def _add_shape(
        self,
        rect: QRectF,
        *,
        shape_kind: str | None = None,
        stroke_style: str | None = None,
    ):
        record_id = None
        try:
            with self._scene_add_transaction() as track:
                settings = self.canvas.runtime_state.tool_settings_state
                shape_kind = shape_kind or settings.active_shape_type
                stroke_style = stroke_style or settings.active_shape_stroke
                item = build_shape_item_for(self.canvas, rect, shape_kind, stroke_style)
                if item is None:
                    return None
                set_shape_record_for(
                    self.canvas,
                    item,
                    Shape(
                        left=rect.left(),
                        top=rect.top(),
                        right=rect.right(),
                        bottom=rect.bottom(),
                        shape_kind=normalized_shape_kind(shape_kind),
                        stroke_style=normalized_stroke_style(stroke_style),
                    ),
                )
                record_id = shape_id_for_item(item)
                track(item)
                self.canvas.services.scene_item_controller.attach_scene_item(item)
                self._push_add_scene_item(item, shape_state_dict_for(self.canvas, item))
        except Exception:
            # The record is set before the item is attached; a failed add takes
            # it back out.
            if record_id is not None:
                discard_shape_record_for(self.canvas, record_id)
            raise
        return item

    def add_orbital(self, center: QPointF):
        """Add an orbital unless a native document could not save it."""
        with self._guarded_add("orbital") as edit:
            group = self._add_orbital(center)
        return None if edit.refused else group

    def _add_orbital(self, center: QPointF):
        with self._scene_add_transaction() as track:
            group = create_orbital_item_from_state(
                orbital_to_state(
                    Orbital(
                        self.canvas.runtime_state.tool_settings_state.active_orbital_type,
                        (center.x(), center.y()),
                    )
                ),
                document=self.canvas.render_context.state.orbital_state,
                build_orbital_items=self.canvas.services.scene_decoration_build_service.build_orbital_items,
                orbital_base_handle_dist=self.canvas.renderer.style.bond_length_px
                * 0.8,
            )
            if group is None:
                return None
            track(group)
            self.canvas.services.scene_item_controller.attach_scene_item(group)
            self._push_add_scene_item(group, orbital_state_dict_for(self.canvas, group))
        return group

    def _guarded_add(self, subject: str):
        """One transaction for the add, its history push and the native check.

        A native document refuses an item its writer cannot save, restoring
        scene, records and both history stacks, so the rejected item never
        poisons later unrelated edits.
        """
        if self.canvas.runtime_state.document_metadata_state.cdxml_source is None:
            return nullcontext(GuardedNativeEdit())
        return guarded_native_edit(
            self.canvas, subject, history_service=self.history, check_stacking=True
        )

    def _push_add_scene_item(self, item, state: dict) -> None:
        command = AddSceneItemsCommand.from_items(item_states=[state], items=[item])
        self.history.push(command)

    @contextmanager
    def _scene_add_transaction(
        self,
    ) -> Iterator[Callable[[object], object]]:
        item_snapshot: SceneItemAttachSnapshot | None = None

        def track(item: object) -> object:
            nonlocal item_snapshot
            item_snapshot = SceneItemAttachSnapshot.capture(self.canvas, item)
            return item

        try:
            yield track
            if item_snapshot is not None:
                item_snapshot.release()
        except Exception as original_error:
            self._rollback_failed_add(
                item_snapshot,
                original_error=original_error,
            )
            raise

    def _rollback_failed_add(
        self,
        item_snapshot: SceneItemAttachSnapshot | None,
        *,
        original_error: BaseException,
    ) -> None:
        if item_snapshot is not None:
            run_rollback_step(
                original_error,
                "removing the item created by a failed scene add",
                partial(remove_scene_item, self.canvas, item_snapshot.item),
            )
            item_snapshot.restore(original_error, phase="a failed scene add")


__all__ = ["SceneDecorationService"]
