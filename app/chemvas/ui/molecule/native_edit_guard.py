"""Refuse an edit that leaves pasted native chemistry the CDXML save cannot write.

A working drawing that received native clipboard chemistry saves the pasted
components through the native writer. A bridge, relabel, merge or charge can
pull working atoms into those components or change atoms already in them, so a
recorded user edit runs the same writer on the edited components before its
transaction commits. A refused edit rolls back with its history untouched.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from chemvas.ui.canvas.canvas_window_access import notify_error_for

if TYPE_CHECKING:
    from chemvas.ui.canvas.canvas_view import CanvasView


class UnsavableNativeEditError(ValueError):
    """The edit leaves pasted native chemistry that the CDXML writer rejects."""


def require_savable_native_edit(canvas: CanvasView) -> None:
    """Raise inside the edit's transaction so its rollback restores everything."""
    source = canvas.runtime_state.document_metadata_state.cdxml_source
    if source is None:
        return

    from chemvas.domain.document.cdxml_source import parse_native_xml

    # A native document saves through its own writer; only a pasted
    # clipboard baseline mixes native and working serialization.
    if parse_native_xml(source["xml"]).get("ChemvasClipboard") != "yes":
        return

    from chemvas.features.cdxml_native_writer import UnknownAttachmentError
    from chemvas.ui.export.cdxml_document_writer import prepare_native_page

    state = canvas.services.canvas_document_session_service.snapshot_state()
    if "cdxml_source" not in state:
        return
    try:
        prepare_native_page(canvas, state)
    except UnknownAttachmentError as error:
        raise UnsavableNativeEditError(
            f"{error.reason}. The edit was cancelled."
        ) from error
    except ValueError as error:
        raise UnsavableNativeEditError(str(error)) from error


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


__all__ = [
    "UnsavableNativeEditError",
    "refuse_unsavable_native_edit",
    "require_savable_native_edit",
]
