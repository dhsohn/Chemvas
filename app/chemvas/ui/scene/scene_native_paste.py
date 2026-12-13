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

if TYPE_CHECKING:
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
    canvas, payload: dict, id_map: dict[int, int]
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
    # Prove that the complete destination, including existing annotations, is
    # representable before publishing the paste. Serialization writes no file.
    serialize_cdxml_document(canvas, snapshot_canvas_document_state(canvas))
    return command
