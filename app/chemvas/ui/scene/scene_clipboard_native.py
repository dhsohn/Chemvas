"""Connect live selection and image identities to the native transfer policies."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, NoReturn

from chemvas.domain.document.cdxml_source import (
    native_objects_with_ids,
    parse_native_xml,
)
from chemvas.domain.document.clipboard_structure import validate_clipboard_structure
from chemvas.domain.document.clipboard_validation import (
    validate_clipboard_selection_payload,
)
from chemvas.domain.document.inspection import document_annotations, document_model
from chemvas.features.cdxml_clipboard import retain_structure
from chemvas.features.cdxml_clipboard_charges import transfer_charges
from chemvas.features.cdxml_live_membership import current_live_native_membership
from chemvas.ui.canvas.canvas_document_state import snapshot_canvas_document_state
from chemvas.ui.scene.scene_delete_native_policy import (
    NativeDeletionError,
    require_native_deletion,
)

_SUFFIX = "Nothing was copied, so Cut will not delete the selection."


def require_safe_native_cut(canvas, atom_ids: set[int], bond_ids: set[int]) -> None:
    """Cut removes incident bonds even when the clipboard contains only an atom."""
    try:
        require_native_deletion(canvas, atom_ids, bond_ids)
    except NativeDeletionError as error:
        _refuse_selection(str(error))


def preserve_native_clipboard_selection(
    canvas, payload: dict | None, image_records: list[int]
) -> dict | None:
    if not payload or not payload.get("atoms"):
        return payload
    metadata = getattr(
        getattr(canvas, "runtime_state", None), "document_metadata_state", None
    )
    if metadata is None:
        return payload
    live_source = metadata.cdxml_source
    if not live_source:
        return payload
    if not any(_native_for(live_source, atom["id"]) for atom in payload["atoms"]):
        # A selection of entirely new atoms can still inherit a native gap.
        runtime = canvas.runtime_state
        if not any(
            runtime.bond_graphics_state.metrics_for(
                b["a"], b["b"], runtime.graph_state.atom_neighbors
            )
            for b in payload.get("bonds", ())
        ):
            return payload
    state = snapshot_canvas_document_state(canvas)
    source = state.get("cdxml_source")
    if not isinstance(source, dict):
        return payload
    try:
        root = parse_native_xml(source["xml"])
        model = document_model(state)
        by_id = dict(native_objects_with_ids(root))
        annotations = document_annotations(
            state, model, native_root=root, native_objects=by_id
        )
    except ValueError as exc:
        _refuse_selection(str(exc))
    images = _images_by_native(source, state.get("images") or [])
    membership = current_live_native_membership(source, model)
    retain_structure(
        canvas.runtime_state.graph_state.atom_neighbors,
        payload,
        source,
        by_id,
        membership,
        root,
        annotations,
    )
    replacements = transfer_charges(
        payload, source, by_id, annotations, images, membership
    )
    if replacements:
        bindings = metadata.cdxml_item_bindings.get("images", {})
        _remap_charge_items(
            payload, replacements, (bindings.get(record) for record in image_records)
        )
    # Signed element labels become neutral symbols and separate charge marks first.
    if not validate_clipboard_selection_payload(payload):
        # The full validator includes native structure. Only diagnose it
        # separately on failure to retain the more specific copy refusal.
        if "native_structure" in payload:
            try:
                validate_clipboard_structure(payload)
            except ValueError as exc:
                raise ValueError(
                    "Cannot copy this native structure safely. Select the complete single-port group and its attached bond."
                ) from exc
        _refuse_selection(
            "the native charge could not be stored in a valid clipboard payload."
        )
    return payload


def preflight_pasted_structure(payload: dict) -> None:
    """Run the actual paste transaction without touching the clipboard or live view."""
    if "native_structure" not in payload:
        return
    import json

    from PyQt6.QtCore import QCoreApplication, QEvent

    from chemvas.adapters.qt.renderer import Renderer
    from chemvas.ui.canvas.canvas_view import CanvasView

    destination = CanvasView(renderer=Renderer())
    try:
        encoded = json.dumps(payload)
        controller = destination.services.scene_clipboard_controller
        if not controller.paste_selection_from_clipboard(
            payload_provider=lambda: (json.loads(encoded), encoded)
        ):
            raise ValueError("Empty paste plan")
    except ValueError as exc:
        _refuse_selection(f"Paste could not restore it ({exc}).")
    finally:
        destination.deleteLater()
        QCoreApplication.sendPostedEvents(destination, QEvent.Type.DeferredDelete)


def _native_for(source: Mapping[str, Any], atom_id: object) -> str | None:
    if type(atom_id) is not int:
        return None
    atoms = source.get("atoms") or {}
    native = atoms.get(str(atom_id), atoms.get(atom_id))
    return native if isinstance(native, str) else None


def _images_by_native(
    source: Mapping[str, Any], images: list
) -> dict[str, Mapping[str, Any]]:
    bindings = (source.get("items") or {}).get("images") or []
    if len(bindings) != len(images):
        _refuse_selection("native image bindings do not match the drawing.")
    return {
        native: image
        for native, image in zip(bindings, images, strict=True)
        if isinstance(native, str) and isinstance(image, Mapping)
    }


def _remap_charge_items(
    payload: dict, key_to_mark: dict[str, int], image_ids: Iterable[str | None]
) -> None:
    scene_items = payload.get("scene_items") or ()
    image_indices = (
        i for i, item in enumerate(scene_items) if item.get("kind") == "image"
    )
    drop_to_mark = {
        index: ("marks", key_to_mark[native])
        for index, native in zip(image_indices, image_ids, strict=True)
        if native is not None and native in key_to_mark
    }
    if not drop_to_mark:
        return
    groups = payload.get("groups")
    kept: dict[int, int] = {}
    rewritten_items: list[dict] = []
    for index, item in enumerate(scene_items):
        if index in drop_to_mark:
            continue
        if groups:
            kept[index] = len(rewritten_items)
        rewritten_items.append(item)
    payload["scene_items"] = rewritten_items
    if not groups:
        return
    payload["groups"] = _rewrite_groups(groups, drop_to_mark, kept)
    if not payload["groups"]:
        del payload["groups"]


def _rewrite_groups(groups, drop_to_mark, kept) -> list[dict]:
    rewritten = []
    owners: dict[tuple[str, int], int] = {}
    for group_index, group in enumerate(groups):
        items = []
        for ref in group.get("items") or []:
            section, index = ref[0], ref[1]
            if section == "scene_items" and index in drop_to_mark:
                mapped = drop_to_mark[index]
            elif section == "scene_items":
                if index not in kept:
                    _refuse_selection(
                        "a grouped drawing object was not in the copied selection."
                    )
                mapped = ("scene_items", kept[index])
            else:
                mapped = (section, index)
            # Multiple references may converge on one mark within a group.
            owner = owners.get(mapped)
            if owner == group_index:
                continue
            if owner is not None:
                _refuse_selection("a native charge glyph is grouped more than once.")
            owners[mapped] = group_index
            items.append(mapped)
        atoms = list(group.get("atoms") or [])
        if atoms or items:
            rewritten.append({"atoms": atoms, "items": items})
    return rewritten


def _refuse_selection(detail: str) -> NoReturn:
    raise ValueError(f"Cannot copy this selection: {detail} {_SUFFIX}")


__all__ = ["preserve_native_clipboard_selection"]
