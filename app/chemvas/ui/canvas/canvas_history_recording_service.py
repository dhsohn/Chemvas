from __future__ import annotations

from typing import TYPE_CHECKING

from chemvas.core.history import (
    CompositeCommand,
    HistoryCommand,
)
from chemvas.core.model_commands import (
    AddAtomsCommand,
    AddBondCommand,
    AddBondsCommand,
    UpdateBondCommand,
)
from chemvas.ui.annotations.state import (
    atom_state_dict_for,
    bond_state_dict,
    scene_item_state_for,
)
from chemvas.ui.history.history_commands import (
    AddSceneItemsCommand,
    GroupSceneItemsCommand,
    RestoreAddedBondStackingCommand,
    RestorePastedSelectionCommand,
)
from chemvas.ui.scene.scene_group_operations import (
    group_extensions_for_added_bonds,
    group_updates_for_atom_merge,
)

if TYPE_CHECKING:
    from chemvas.ui.canvas.canvas_history_service import CanvasHistoryService
    from chemvas.ui.canvas.canvas_view import CanvasView


class CanvasHistoryRecordingService:
    """Record an edit that its caller has already applied.

    Every caller runs the edit inside its own document savepoint, which
    restores the edit when recording fails; recording does not invert it.
    """

    def __init__(
        self, canvas: CanvasView, history_service: CanvasHistoryService
    ) -> None:
        self.canvas = canvas
        self.history = history_service

    def push_history(
        self,
        command: HistoryCommand,
        *,
        merged_atom_id: int | None = None,
        merged_atom_ids=(),
    ) -> None:
        self._push_history(
            command, merged_atom_id=merged_atom_id, merged_atom_ids=merged_atom_ids
        )

    def _push_history(
        self,
        command: HistoryCommand,
        *,
        added_bond_ids=(),
        merged_atom_id: int | None = None,
        merged_atom_ids=(),
    ) -> None:
        group_updates = []
        if added_bond_ids:
            group_updates.extend(
                group_extensions_for_added_bonds(self.canvas, added_bond_ids)
            )
        if merged_atom_id is not None and merged_atom_ids:
            group_updates.extend(
                group_updates_for_atom_merge(
                    self.canvas, merged_atom_id, set(merged_atom_ids)
                )
            )
        if group_updates:
            command = CompositeCommand([command, *group_updates])
            for update in group_updates:
                update.redo(self.history.operations)
        self.history.push(command)

    def record_additions(
        self,
        before_next_atom_id: int,
        before_bond_count: int,
        added_scene_items: list | None = None,
        added_groups: list[GroupSceneItemsCommand] | None = None,
        source_command: HistoryCommand | None = None,
        pasted_atom_ids: set[int] | None = None,
    ) -> None:
        commands: list[HistoryCommand] = []
        after_next_atom_id = int(self.canvas.model.next_atom_id)
        if after_next_atom_id > before_next_atom_id:
            atom_states = {
                atom_id: atom_state_dict_for(self.canvas, atom_id)
                for atom_id in range(before_next_atom_id, after_next_atom_id)
                if self.canvas.model.atom_for_id(atom_id) is not None
            }
            if atom_states:
                stored_coords_3d = (
                    self.canvas.runtime_state.atom_coords_3d_state.atom_coords_3d
                )
                atom_coords_3d = {
                    atom_id: stored_coords_3d[atom_id]
                    for atom_id in atom_states
                    if atom_id in stored_coords_3d
                }
                commands.append(
                    AddAtomsCommand(
                        atom_states=atom_states,
                        before_next_atom_id=before_next_atom_id,
                        after_next_atom_id=after_next_atom_id,
                        atom_coords_3d=atom_coords_3d or None,
                    )
                )
        bond_states = {
            bond_id: bond_state_dict(bond)
            for bond_id in range(before_bond_count, len(self.canvas.model.bonds))
            if (bond := self.canvas.model.bond_for_id(bond_id)) is not None
        }
        if len(bond_states) > 1:
            commands.append(AddBondsCommand(bond_states, before_bond_count))
        else:
            commands.extend(
                AddBondCommand(
                    bond_id=bond_id,
                    bond_state=state,
                    previous_bond_count=bond_id,
                )
                for bond_id, state in bond_states.items()
            )
        item_ids: list[int] = []
        if added_scene_items:
            states = [
                scene_item_state_for(self.canvas, item)
                for item in added_scene_items
                if item is not None
            ]
            if states:
                additions = AddSceneItemsCommand.from_items(
                    item_states=states, items=list(added_scene_items)
                )
                commands.append(additions)
                item_ids = additions.item_ids
        if added_groups:
            commands.extend(added_groups)
        if source_command is not None:
            # Replay with native styles already installed when graphics are built.
            # Undo removes the pasted graph before reverting those styles.
            commands.insert(0, source_command)
        metadata = self.canvas.runtime_state.document_metadata_state
        if bond_states and metadata.cdxml_source is not None:
            # Forward tools can redraw neighbours after the new bonds. Model
            # replay alone loses that insertion order among equal-Z siblings.
            siblings = self.history.operations.capture_added_bond_stacking(
                list(bond_states)
            )
            if siblings:
                commands.append(RestoreAddedBondStackingCommand(siblings))
        if not commands:
            return
        if pasted_atom_ids is not None:
            # Undo captures before removal. Redo selects after groups and
            # projections have been restored.
            commands.append(
                RestorePastedSelectionCommand(
                    set(pasted_atom_ids), set(bond_states), list(item_ids)
                )
            )
        command = commands[0] if len(commands) == 1 else CompositeCommand(commands)
        self._push_history(
            command,
            added_bond_ids=range(before_bond_count, len(self.canvas.model.bonds)),
        )

    def record_bond_update(
        self, bond_id: int, before_state: dict, after_state: dict
    ) -> None:
        if before_state == after_state:
            return
        self._push_history(
            UpdateBondCommand(
                bond_id=bond_id,
                before_state=before_state,
                after_state=after_state,
            )
        )


__all__ = ["CanvasHistoryRecordingService"]
