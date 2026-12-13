"""Refuse an edit that leaves native chemistry the CDXML save cannot write.

A working drawing that received native clipboard chemistry saves the pasted
components through the native writer. A bridge, relabel, merge or charge can
pull working atoms into those components or change atoms already in them, so a
recorded user edit runs the same writer on the edited components before its
transaction commits.

Structural additions need a replayable stacking order. Check the complete
page for growth and pasted components. Other direct edits check chemistry
and references without depending on unrelated stacking in the drawing.

A refused edit rolls back with its history untouched.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from chemvas.ui.canvas.canvas_window_access import notify_error_for

if TYPE_CHECKING:
    from collections.abc import Iterator

    from chemvas.core.history import HistoryCommand
    from chemvas.ui.canvas.canvas_history_service import CanvasHistoryService
    from chemvas.ui.canvas.canvas_view import CanvasView


class UnsavableNativeEditError(ValueError):
    """The edit leaves native chemistry that the CDXML writer rejects."""


def require_savable_native_edit(
    canvas: CanvasView, *, check_stacking: bool = False
) -> None:
    """Raise inside the edit's transaction so its rollback restores everything."""
    source = canvas.runtime_state.document_metadata_state.cdxml_source
    if source is None:
        return

    from chemvas.domain.document.cdxml_source import parse_native_xml
    from chemvas.features.cdxml_native_writer import (
        UnknownAttachmentError,
        native_document_tree,
    )
    from chemvas.ui.export.cdxml_document_writer import prepare_native_page
    from chemvas.ui.export.cdxml_native_text import write_native_caption

    state = canvas.services.canvas_document_session_service.snapshot_state()
    if "cdxml_source" not in state:
        return
    try:
        if (
            check_stacking
            or parse_native_xml(source["xml"]).get("ChemvasClipboard") == "yes"
        ):
            prepare_native_page(canvas, state)
        else:
            native_document_tree(state, note_writer=write_native_caption)
    except UnknownAttachmentError as error:
        raise UnsavableNativeEditError(
            f"{error.reason}. The edit was cancelled."
        ) from error
    except ValueError as error:
        raise UnsavableNativeEditError(str(error)) from error


def push_savable_native_geometry(
    canvas: CanvasView, history_service: CanvasHistoryService, command: HistoryCommand
) -> None:
    """Publish a finished geometry gesture only if the document stays savable.

    The gesture owns its pre-gesture rollback, so a refusal raises before the
    push: the caller restores, then reports it, with history untouched.
    """
    require_savable_native_edit(canvas)
    history_service.push(command)


def refuse_unsavable_native_edit(
    canvas: CanvasView, subject: str, error: UnsavableNativeEditError
) -> None:
    """Tell the user why the edit did not apply.

    A rollback that could not restore the document notes the error; that
    failure must not be swallowed as an ordinary refusal.
    """
    if getattr(error, "__notes__", None):
        raise error
    notify_error_for(canvas, f"Cannot save this {subject} in CDXML: {error}")


@dataclass(slots=True)
class GuardedNativeEdit:
    """Whether the guarded edit was refused and rolled back."""

    refused: bool = False


@contextmanager
def guarded_native_edit(
    canvas: CanvasView,
    subject: str,
    *,
    history_service: object | None = None,
    check_stacking: bool = False,
) -> Iterator[GuardedNativeEdit]:
    """Run a recorded user edit so it can never leave unsavable native chemistry.

    The edit, its history push and the native-writer check share one document
    transaction: a refusal restores the model, scene and both history stacks
    exactly, then tells the user. Callers must check ``refused`` before using
    anything the body produced.
    """
    from chemvas.core.history import history_transaction_scope
    from chemvas.ui.transactions.document import document_transaction

    outcome = GuardedNativeEdit()
    operations = getattr(history_service, "operations", None)
    try:
        with document_transaction(canvas, history_service=history_service):
            if operations is None:
                yield outcome
            else:
                with history_transaction_scope(operations):
                    yield outcome
            require_savable_native_edit(canvas, check_stacking=check_stacking)
    except UnsavableNativeEditError as error:
        outcome.refused = True
        refuse_unsavable_native_edit(canvas, subject, error)


__all__ = [
    "GuardedNativeEdit",
    "UnsavableNativeEditError",
    "guarded_native_edit",
    "push_savable_native_geometry",
    "refuse_unsavable_native_edit",
    "require_savable_native_edit",
]
