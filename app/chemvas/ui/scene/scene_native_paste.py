"""Native source changes belong to the same transaction as the pasted graph."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from chemvas.core.history import HistoryCommand
from chemvas.features.cdxml_clipboard import extend_native_source
from chemvas.ui.canvas.canvas_document_state import snapshot_canvas_document_state
from chemvas.ui.canvas.sheet_setup_access import sheet_rect_for
from chemvas.ui.export.cdxml_document_writer import serialize_cdxml_document
from chemvas.ui.selection.selection_update_batch import batch_selection_updates

if TYPE_CHECKING:
    from collections.abc import Callable

    from chemvas.ui.history.history_operations import CanvasHistoryOperations


@dataclass
class PasteNativeSourceCommand(HistoryCommand):
    history_transaction_snapshot_covers_state = True
    history_transaction_owns_exact_state = True
    before: dict | None
    after: dict

    @override
    def undo(self, operations: CanvasHistoryOperations) -> None:
        operations.set_native_source_for_history(self.before)

    @override
    def redo(self, operations: CanvasHistoryOperations) -> None:
        operations.set_native_source_for_history(self.after)


def install_pasted_structure(
    canvas,
    payload: dict,
    id_map: dict[int, int],
    *,
    position_copy: Callable[[], None] | None = None,
) -> PasteNativeSourceCommand:
    metadata = canvas.runtime_state.document_metadata_state
    state = snapshot_canvas_document_state(canvas)
    rect = sheet_rect_for(canvas)
    source = extend_native_source(
        state.get("cdxml_source"), payload, id_map, state, (rect.width(), rect.height())
    )
    if "cdxml_source" not in state:
        # This private baseline owns clipboard chemistry only. Keep that distinction
        # through subsequent pastes, undo/redo and the embedded document snapshot.
        root = ET.fromstring(source["xml"])
        root.set("ChemvasClipboard", "yes")
        source["xml"] = ET.tostring(root, encoding="unicode")
    command = PasteNativeSourceCommand(metadata.cdxml_source, source)
    command.redo(canvas.services.history_service.operations)
    # Initial paste has already drawn and selected the graph. Native labels
    # can replace those items, and metric-only bonds also need a fresh draw.
    atom_ids = set(id_map.values())
    graphics = canvas.runtime_state.atom_graphics_state
    labels = atom_ids.intersection(graphics.native_labels)
    selected = {
        key
        for key in labels
        if key in graphics.atom_items and graphics.atom_items[key].isSelected()
    }
    with batch_selection_updates(canvas):
        canvas.services.atom_label_service.relayout_atom_labels(labels)
        canvas.services.move_controller.redraw_bonds_for_atoms(atom_ids)
        canvas.services.selection.set_items_selected(
            [graphics.atom_items[key] for key in selected], True, block_signals=False
        )
        canvas.services.hit_testing_service.mark_spatial_index_dirty()
    if position_copy is not None:
        # Contracted labels and native bond metrics change the selection bounds.
        position_copy()
    # Prove that the complete destination, including existing annotations, is
    # representable before publishing the paste. Serialization writes no file.
    serialize_cdxml_document(canvas, snapshot_canvas_document_state(canvas))
    return command
