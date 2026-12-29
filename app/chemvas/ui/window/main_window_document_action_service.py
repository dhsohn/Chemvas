from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QStandardPaths
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from chemvas.core.document_io import (
    DiskBaseline,
    DocumentChangedOnDiskError,
    PinnedOutputPath,
    absolute_document_path,
    validate_output_path_text,
)
from chemvas.core.molfile import fit_molfile_model, read_molfile
from chemvas.domain.document import (
    MoleculeModel,
    atom_shows_itself,
    orphaned_atom_ids,
    serialize_model_state,
)
from chemvas.features.cdxml_copy_paths import suggested_cdxml_copy_path
from chemvas.features.document_files import (
    read_desktop_cdxml_document,
)
from chemvas.features.document_files import (
    read_document as default_read_document,
)
from chemvas.features.export import (
    default_export_path,
    export_error_message,
    file_filter_for_format,
    normalize_export_path,
    open_error_message,
    read_cdxml_label_bindings,
    save_error_message,
    suffix_for_format,
)
from chemvas.features.insertion import (
    annotation_mark_direction,
    annotation_mark_kinds,
    normalized_atom_annotation,
)
from chemvas.features.session import request_snapshot
from chemvas.shell.window_registry import open_windows
from chemvas.ui.canvas.canvas_document_metadata_state import (
    document_is_dirty_for,
    mark_document_dirty_for,
)
from chemvas.ui.canvas.canvas_document_state import (
    require_preserved_calculation_plan_for,
)
from chemvas.ui.canvas.canvas_view import CanvasView
from chemvas.ui.dialogs.action_prompt import confirm_action, wait_cursor
from chemvas.ui.export.reviewed_cdxml_snapshot import ReviewedCdxmlSnapshot
from chemvas.ui.selection.selection_queries import (
    selected_structure_ids_for,
    selection_items_for_copy_for,
)
from chemvas.ui.session.open_document_lookup import (
    checked_output_destination,
    document_path_has_multiple_links,
    find_open_document,
    paths_refer_to_same_document,
)
from chemvas.ui.window.main_window_cdxml_pages_actions import offer_multipage_open
from chemvas.ui.window.main_window_document_dialogs import (
    focused_note_for_canvas,
    keep_note_editor_during_dialog,
    prompt_export_options,
)
from chemvas.ui.window.main_window_path_logic import (
    is_desktop_document_path,
    is_saved_document_path,
    require_mol_extension,
    suggested_partial_import_copy_path,
)
from chemvas.ui.window.main_window_path_logic import (
    resolve_load_path as default_resolve_load_path,
)
from chemvas.ui.window.main_window_path_logic import (
    resolve_save_as_path as default_resolve_save_as_path,
)
from chemvas.ui.window.main_window_path_logic import (
    resolve_save_path as default_resolve_save_path,
)
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    active_canvas_or_none_for_window,
    document_session_service_for_window,
    finish_bond_length_edit_for_window,
    status_bar_for,
)
from chemvas.ui.window.recent_documents_store import load_recent, record_recent

if TYPE_CHECKING:
    from chemvas.ui.window.main_window_like import MainWindowLike


# Absolute paths whose open is in progress (possibly inside a modal prompt).
_OPENING_PATHS: list[str] = []


def _new_file_dialog_options(create_only: bool) -> dict[str, QFileDialog.Option]:
    if create_only:
        return {
            "options": QFileDialog.Option.DontUseNativeDialog
            | QFileDialog.Option.DontConfirmOverwrite
        }
    return {}


def _default_directory() -> str:
    """The latest recent document's folder, else Documents, else home."""
    recent = load_recent()
    documents = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.DocumentsLocation
    )
    for folder in (os.path.dirname(recent[0]) if recent else "", documents):
        if folder and os.path.isdir(folder):
            return folder
    return str(Path.home())


def _suggested_dialog_path(directory: str, display_name: str, suffix: str) -> str:
    # Shorten only the stem. Losing the recovery tag can suggest the original.
    recovered = re.search(r" \(recovered copy\)$", display_name, re.IGNORECASE)
    if recovered:
        display_name = display_name[: recovered.start()]
    # In "sample.mol (reviewed).MOL" the first ".mol" is data.
    stem = re.sub(r"\.(cdxml|mol)$", "", display_name, flags=re.IGNORECASE)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem).strip(" .")
    # Leave room for the suffix within the 255-byte file name limit.
    stem = stem.encode("utf-8", "ignore")[:200].decode("utf-8", "ignore").rstrip(" .")
    base = os.path.join(directory, stem or "Untitled")
    if recovered:
        if suffix == ".cdxml":
            return suggested_cdxml_copy_path(base + suffix, recovered.group().strip())
        suffix = recovered.group() + suffix
    suggestion = base + suffix
    if suffix == ".cdxml" and os.path.lexists(suggestion):
        return suggested_cdxml_copy_path(suggestion, "(copy)")
    return suggestion


def _save_failure_text(error: Exception, path: str) -> str:
    if isinstance(error, OSError):
        return (
            f"{save_error_message(error, path)} Your drawing is still open; "
            "choose File > Save As to save it somewhere else."
        )
    return f"Failed to save file:\n{error}"


def _warn_about_external_cdxml(window: MainWindowLike) -> None:
    QMessageBox.warning(
        window,
        "External CDXML",
        "Chemvas supports a subset of ChemDraw drawing features.",
    )


def _annotation_mark_states(model: MoleculeModel) -> list[dict[str, object]]:
    """Represent parsed atom annotations in the document's mark state.

    Structure export derives charge/radical annotations from scene marks, so
    restoring only ``model.atom_annotations`` would silently drop the same
    data on the next export.
    """
    marks: list[dict[str, object]] = []
    for atom_id in sorted(model.atom_annotations):
        atom = model.atoms.get(atom_id)
        if atom is None:
            continue
        annotation = normalized_atom_annotation(model.atom_annotations[atom_id])
        for index, kind in enumerate(annotation_mark_kinds(annotation)):
            direction_x, direction_y = annotation_mark_direction(
                index, model=model, atom_id=atom_id
            )
            marks.append(
                {
                    "kind": kind,
                    "text": {"plus": "+", "minus": "-"}.get(kind),
                    "atom_id": atom_id,
                    "dx": None,
                    "dy": None,
                    "x": atom.x + direction_x,
                    "y": atom.y + direction_y,
                    "_auto_position": True,
                }
            )
    return marks


def _drop_status(message: str) -> None:
    return None


class MainWindowDocumentActionService:
    def current_file_path(
        self, window: MainWindowLike, *, canvas: CanvasView | None = None
    ) -> str | None:
        target = active_canvas_for_window(window) if canvas is None else canvas
        return window.services.canvas_document_service.file_path(target)

    @staticmethod
    def normalize_mol_export_path(dialog_path: str | None) -> str | None:
        if not dialog_path:
            return None
        path = Path(dialog_path)
        if not path.suffix:
            return str(path.with_suffix(".mol"))
        # Never keep another extension: a typed ``.cdxml`` name would otherwise
        # make MOL text replace a Chemvas document.
        require_mol_extension(dialog_path)
        return str(path)

    def default_mol_export_path(self, window: MainWindowLike) -> str:
        current_path = self.current_file_path(window)
        if current_path:
            return str(Path(current_path).with_suffix(".mol"))
        return self._untitled_dialog_path(window, ".mol")

    def _untitled_dialog_path(
        self, window: MainWindowLike, suffix: str, *, canvas: CanvasView | None = None
    ) -> str:
        target = active_canvas_for_window(window) if canvas is None else canvas
        name = window.services.canvas_document_service.display_name(target)
        return _suggested_dialog_path(_default_directory(), name, suffix)

    def _default_figure_path(self, window: MainWindowLike, fmt: str) -> str:
        current = self.current_file_path(window)
        metadata = active_canvas_for_window(
            window
        ).runtime_state.document_metadata_state
        original = metadata.protected_import_source_path or current
        if fmt == "cdxml" and original:
            # An export may not replace the open document or its import source.
            return suggested_partial_import_copy_path(original)
        return default_export_path(current, fmt) or self._untitled_dialog_path(
            window, suffix_for_format(fmt) or ".svg"
        )

    def default_save_dialog_path(
        self, window: MainWindowLike, *, canvas: CanvasView | None = None
    ) -> str:
        target = active_canvas_for_window(window) if canvas is None else canvas
        current = self.current_file_path(window, canvas=target)
        if current:
            return current
        protected = (
            target.runtime_state.document_metadata_state.protected_import_source_path
        )
        if protected:
            return suggested_partial_import_copy_path(protected)
        return self._untitled_dialog_path(window, ".cdxml", canvas=target)

    def save_canvas_to_path(
        self,
        window: MainWindowLike,
        path: str,
        *,
        canvas: CanvasView | None = None,
        message_box=None,
    ) -> bool:
        message_box = QMessageBox if message_box is None else message_box
        # Judge the raw text first: every later step normalizes it with Path.
        try:
            validate_output_path_text(path)
        except ValueError as exc:
            message_box.warning(window, "Save Error", f"Failed to save file:\n{exc}")
            return False
        if not is_saved_document_path(path):
            message_box.warning(
                window,
                "Save Error",
                "Chemvas documents must use the .cdxml filename extension.",
            )
            return False
        target = active_canvas_for_window(window) if canvas is None else canvas
        with keep_note_editor_during_dialog(target):
            return self._save_document(window, target, path, message_box)

    def _save_document(
        self, window: MainWindowLike, target: CanvasView, chosen: str, message_box
    ) -> bool:
        # Store an absolute path so session and recent entries survive a later
        # working-directory change. ``..`` follows directory symlinks, while a
        # final symlink component keeps the name the user saved.
        path = absolute_document_path(chosen)
        protected = (
            target.runtime_state.document_metadata_state.protected_import_source_path
        )
        owner = find_open_document(path, exclude_canvas=target)
        if owner is not None:
            message_box.warning(
                window,
                "Save Error",
                "This file is already open in another Chemvas window.\n"
                "Close that document before saving here.",
            )
            return False
        if document_path_has_multiple_links(path):
            message_box.warning(
                window,
                "Save Error",
                "This file has multiple hard-link names.\n"
                "Use Save As with a new path to preserve atomic saves.",
            )
            return False
        # Write through the strict destination so a final symlink is updated
        # rather than replaced, while ``missing/..`` and ``file/..`` cannot
        # collapse onto another file. A symlink loop raises here and is shown
        # as a save error. ``path`` stays the user-facing document path.
        try:
            metadata = target.runtime_state.document_metadata_state
            destination = checked_output_destination(
                path, "cdxml", metadata, saving=True
            )
            write_path = chosen if isinstance(chosen, PinnedOutputPath) else path
            finish_bond_length_edit_for_window(window, target)
            target.services.tool_controller.prepare_for_document_edit()
            # Refuse before the overwrite prompt: this save cannot succeed.
            require_preserved_calculation_plan_for(target)
            current_path = self.current_file_path(window, canvas=target)
            same_file = bool(
                current_path and paths_refer_to_same_document(current_path, write_path)
            )
            baseline: DiskBaseline | None = None
            # A protected import's new destination is create-only. Otherwise,
            # building the CDXML can take a while; the writer re-hashes the
            # file just before replacing it so an external write that lands in
            # the meantime is refused instead of overwritten.
            if same_file or not protected:
                pinned = PinnedOutputPath.pin(write_path, destination)
                write_path = str(pinned.destination)
                baseline = pinned.baseline
                if same_file:
                    expected = (
                        target.runtime_state.document_metadata_state.source_sha256
                    )
                    if expected is None or baseline.sha256 != expected:
                        reason = (
                            "This recovered document has no verified saved-file baseline."
                            if expected is None
                            else "This file changed or was removed outside Chemvas."
                        )
                        if not confirm_action(
                            message_box,
                            window,
                            "File Changed",
                            reason + "\nReplace the file with this drawing?\n"
                            "To keep both versions, choose Cancel, then File > Save As.",
                            "Replace",
                        ):
                            return False
            if (
                checked_output_destination(path, "cdxml", metadata, saving=True)
                != destination
            ):
                raise DocumentChangedOnDiskError(path)
            with wait_cursor():
                warnings = target.services.canvas_document_session_service.save_to_file(
                    write_path, baseline=baseline
                )
        except DocumentChangedOnDiskError:
            message_box.warning(
                window,
                "File Changed",
                "This file changed outside Chemvas while it was being saved.\n"
                "Chemvas did not replace it, and your drawing is unchanged.\n"
                "Choose Save As and use a new name to keep both versions.",
            )
            return False
        except Exception as exc:
            message_box.warning(window, "Save Error", _save_failure_text(exc, path))
            return False
        documents = window.services.canvas_document_service
        source_digest = target.runtime_state.document_metadata_state.source_sha256
        documents.set_file_path(target, path)
        # The session writer captured its staged bytes before publication.
        # Re-reading here could adopt a concurrent writer's newer file.
        target.runtime_state.document_metadata_state.set_source_sha256(source_digest)
        documents.set_display_name(
            target, documents.display_name_for_path(path) or path
        )
        documents.mark_clean(target)
        # Qt merges adjacent typing into one Undo step across a save unless
        # the editor records its own clean point. Keep both sides undoable.
        note = focused_note_for_canvas(target)
        if note is not None and (document := note.document()) is not None:
            document.setModified(False)
        documents.refresh_tab_title(window, target)
        record_recent(path)
        # Refresh the autosave manifest now that this document has a (new) path,
        # so a Save chosen from the quit close-prompt is reflected before the
        # clean-exit flag is written.
        request_snapshot()
        status_bar_for(window).showMessage(f"Saved: {Path(path).name}", 4000)
        if warnings:
            message_box.warning(
                window,
                "Save Adjusted Document",
                "Saved file, but Chemvas adjusted document data before writing:\n\n- "
                + "\n- ".join(warnings),
            )
        return True

    def save_canvas(
        self,
        window: MainWindowLike,
        *,
        canvas: CanvasView | None = None,
        resolve_save_path=None,
    ) -> bool:
        resolve_save_path = (
            default_resolve_save_path
            if resolve_save_path is None
            else resolve_save_path
        )
        path = resolve_save_path(
            current_path=self.current_file_path(window, canvas=canvas)
        )
        if path is None:
            return self.save_canvas_as(window, canvas=canvas)
        return self.save_canvas_to_path(window, path, canvas=canvas)

    def _confirm_normalized_overwrite(
        self, parent, dialog_path: str, path: PinnedOutputPath, message_box
    ) -> bool:
        """Confirm replacing a file that suffix normalization retargeted.

        The save dialog's own overwrite prompt covers the name the user typed;
        when normalization then redirects the write to a different, existing
        file, that file was never confirmed and would be replaced silently.
        Compare path identity, not strings: the normalizers round-trip through
        Path(), which can change separators without changing the target.
        """
        if Path(path) == Path(dialog_path) or path.baseline.sha256 is None:
            return True
        if not confirm_action(
            message_box,
            parent,
            "Confirm Overwrite",
            f"{os.path.basename(path)} already exists.\nDo you want to replace it?",
            "Replace",
        ):
            return False
        path.verify()
        return True

    def save_canvas_as(
        self,
        window: MainWindowLike,
        *,
        canvas: CanvasView | None = None,
        file_dialog=None,
        resolve_save_as_path=None,
        message_box=None,
    ) -> bool:
        file_dialog = QFileDialog if file_dialog is None else file_dialog
        message_box = QMessageBox if message_box is None else message_box
        resolve_save_as_path = (
            default_resolve_save_as_path
            if resolve_save_as_path is None
            else resolve_save_as_path
        )
        target = active_canvas_for_window(window) if canvas is None else canvas
        # Appending .cdxml can open a second overwrite prompt.
        with keep_note_editor_during_dialog(target):
            return self._prompt_save_as(
                window, target, file_dialog, resolve_save_as_path, message_box
            )

    def _prompt_save_as(
        self,
        window: MainWindowLike,
        target: CanvasView,
        file_dialog,
        resolve_save_as_path,
        message_box,
    ) -> bool:
        protected = (
            target.runtime_state.document_metadata_state.protected_import_source_path
        )
        try:
            finish_bond_length_edit_for_window(window, target)
            target.services.tool_controller.prepare_for_document_edit()
        except Exception as exc:
            message_box.warning(window, "Save Error", f"Failed to save file:\n{exc}")
            return False
        dialog_path, selected_filter = file_dialog.getSaveFileName(
            window,
            "Save Drawing As",
            self.default_save_dialog_path(window, canvas=target),
            "ChemDraw XML (*.cdxml);;All Files (*)",
            **_new_file_dialog_options(bool(protected)),
        )
        if dialog_path:
            try:
                validate_output_path_text(dialog_path)
            except ValueError as exc:
                message_box.warning(
                    window, "Save Error", f"Failed to save file:\n{exc}"
                )
                return False
        candidate_path = dialog_path
        if (
            candidate_path
            and not Path(candidate_path).suffix
            and "*.cdxml" in selected_filter
        ):
            candidate_path += ".cdxml"
        path = resolve_save_as_path(candidate_path)
        if path is None:
            return False
        try:
            destination = checked_output_destination(
                path, "cdxml", target.runtime_state.document_metadata_state, saving=True
            )
            if not protected:
                path = PinnedOutputPath.pin(path, destination)
                if not self._confirm_normalized_overwrite(
                    window, dialog_path, path, message_box
                ):
                    return False
        except (OSError, ValueError, DocumentChangedOnDiskError) as exc:
            message = (
                _save_failure_text(exc, path) if isinstance(exc, OSError) else str(exc)
            )
            message_box.warning(window, "Save Error", message)
            return False
        return self.save_canvas_to_path(
            window, path, canvas=target, message_box=message_box
        )

    def export_mol(
        self,
        window: MainWindowLike,
        *,
        file_dialog=None,
        message_box=None,
        selected_only: bool = False,
        dialog_parent=None,
        status_sink=None,
    ) -> None:
        file_dialog = QFileDialog if file_dialog is None else file_dialog
        message_box = QMessageBox if message_box is None else message_box
        dialog_parent = window if dialog_parent is None else dialog_parent

        with keep_note_editor_during_dialog(active_canvas_for_window(window)):
            self._export_mol(
                window,
                file_dialog=file_dialog,
                message_box=message_box,
                selected_only=selected_only,
                dialog_parent=dialog_parent,
                report=_drop_status if status_sink is None else status_sink,
            )

    def _export_mol(
        self,
        window: MainWindowLike,
        *,
        file_dialog,
        message_box,
        selected_only: bool,
        dialog_parent,
        report,
    ) -> None:
        if selected_only:
            try:
                selected_structure_ids_for(
                    active_canvas_for_window(window), require_non_empty=True
                )
            except ValueError as exc:
                message = str(exc)
                message_box.warning(dialog_parent, "Export Error", message)
                report(f"Export failed: {message}")
                return
        elif not active_canvas_for_window(window).model.atoms:
            message = "There is no structure to export. Draw a molecule first."
            message_box.warning(dialog_parent, "Export Error", message)
            report(f"Export failed: {message}")
            return

        dialog_path, _ = file_dialog.getSaveFileName(
            dialog_parent,
            "Export MOL",
            self.default_mol_export_path(window),
            "MDL Molfile (*.mol);;All Files (*)",
        )
        if not dialog_path:
            return
        try:
            validate_output_path_text(dialog_path)
            path = self.normalize_mol_export_path(dialog_path)
            if path is None:
                return
            # Check both before the prompt and in the service after it returns.
            metadata = active_canvas_for_window(
                window
            ).runtime_state.document_metadata_state
            path = PinnedOutputPath.pin(
                path, checked_output_destination(path, "mol", metadata)
            )
            if not self._confirm_normalized_overwrite(
                dialog_parent, dialog_path, path, message_box
            ):
                return
            with wait_cursor():
                document_session_service_for_window(window).export_mol(
                    path, selected_only=selected_only
                )
        except Exception as exc:
            message = (
                export_error_message(exc)
                if isinstance(exc, OSError)
                else str(exc) or "Failed to export MOL."
            )
            message_box.warning(
                dialog_parent, "Export Error", f"Failed to export MOL:\n{message}"
            )
            report(f"Export failed: {message}")
            return
        status_bar_for(window).showMessage(f"Exported MOL: {path}", 4000)
        report(f"Exported MOL: {path}")

    def export_figure(
        self, window: MainWindowLike, *, file_dialog=None, message_box=None
    ) -> None:
        with keep_note_editor_during_dialog(active_canvas_for_window(window)):
            self._export_figure(
                window,
                file_dialog=QFileDialog if file_dialog is None else file_dialog,
                message_box=QMessageBox if message_box is None else message_box,
            )

    def _export_figure(
        self, window: MainWindowLike, *, file_dialog, message_box
    ) -> None:
        options = prompt_export_options(window)
        if options is None:
            return
        fmt = options.fmt
        metadata = active_canvas_for_window(
            window
        ).runtime_state.document_metadata_state
        create_only = fmt == "cdxml" and bool(metadata.protected_import_source_path)
        dialog_path, _ = file_dialog.getSaveFileName(
            window,
            "Export Figure",
            self._default_figure_path(window, fmt),
            file_filter_for_format(fmt),
            **_new_file_dialog_options(create_only),
        )
        if dialog_path:
            try:
                validate_output_path_text(dialog_path)
            except ValueError as exc:
                message_box.warning(
                    window, "Export Error", f"Failed to export figure:\n{exc}"
                )
                return
        path = normalize_export_path(dialog_path, fmt)
        if path is None:
            return
        try:
            destination = checked_output_destination(path, fmt, metadata)
            if not create_only:
                path = PinnedOutputPath.pin(path, destination)
                if not self._confirm_normalized_overwrite(
                    window, dialog_path, path, message_box
                ):
                    return
            binding_options = {}
            if options.cdxml_label_bindings_path:
                if fmt != "cdxml":
                    raise ValueError("Label meanings apply only to CDXML export.")
                binding_options["reviewed_cdxml_snapshot"] = (
                    self._reviewed_cdxml_snapshot(
                        window, options.cdxml_label_bindings_path, scope=options.scope
                    )
                )
            with wait_cursor():
                document_session_service_for_window(window).export_figure(
                    path,
                    fmt=fmt,
                    scope=options.scope,
                    dpi=options.dpi,
                    background=options.background,
                    sizing=options.sizing,
                    target_width_mm=options.target_width_mm,
                    max_height_mm=options.max_height_mm,
                    min_font_pt=options.min_font_pt,
                    **binding_options,
                )
        except Exception as exc:
            message_box.warning(
                window,
                "Export Error",
                f"Failed to export figure:\n{export_error_message(exc)}",
            )
            return
        status_bar_for(window).showMessage(f"Exported: {path}", 4000)

    def _reviewed_cdxml_snapshot(
        self, window: MainWindowLike, path: str, *, scope: str
    ) -> ReviewedCdxmlSnapshot:
        canvas = active_canvas_for_window(window)
        metadata = canvas.runtime_state.document_metadata_state
        source_path = self.current_file_path(window)
        if (
            source_path is None
            or not is_saved_document_path(source_path)
            or metadata.source_sha256 is None
            or metadata.clean_digest is None
        ):
            raise ValueError(
                "Save the drawing before selecting reviewed label meanings."
            )
        state, warnings = document_session_service_for_window(
            window
        ).snapshot_state_with_warnings()
        if warnings or document_is_dirty_for(canvas, state):
            raise ValueError(
                "The drawing has unsaved changes. Save it and review the label "
                "bindings for that saved version before exporting."
            )
        assert source_path is not None
        saved = default_read_document(source_path)
        if saved.source_sha256 != metadata.source_sha256:
            raise ValueError(
                "The saved drawing changed outside Chemvas. Reopen it and review "
                "the label bindings before exporting."
            )
        bindings = read_cdxml_label_bindings(Path(path), metadata.source_sha256)
        return ReviewedCdxmlSnapshot.capture(
            canvas.render_context,
            saved.state,
            bindings,
            scope=scope,
            selection=selection_items_for_copy_for(canvas)
            if scope == "selection"
            else None,
        )

    def load_canvas(
        self,
        window: MainWindowLike,
        *,
        file_dialog=None,
        message_box=None,
        read_document=None,
        resolve_load_path=None,
        target_provider=None,
    ) -> bool:
        # The modal picker can take the canvas's pending mouse release,
        # even if the user cancels Open or the file opens in another window.
        canvas = active_canvas_or_none_for_window(window)
        if canvas is not None:
            try:
                canvas.services.tool_controller.prepare_for_document_edit()
            except Exception as exc:
                message_box = QMessageBox if message_box is None else message_box
                message_box.warning(
                    window, "Open Error", f"Failed to open file:\n{exc}"
                )
                return False
        file_dialog = QFileDialog if file_dialog is None else file_dialog
        with keep_note_editor_during_dialog(canvas):
            dialog_path, _ = file_dialog.getOpenFileName(
                window,
                "Open Drawing",
                _default_directory(),
                "CDXML / MDL Molfile (*.cdxml *.mol);;ChemDraw XML (*.cdxml);;MDL Molfile (*.mol);;All Files (*)",
            )
        path = (
            resolve_load_path(dialog_path)
            if resolve_load_path is not None
            else default_resolve_load_path(dialog_path)
        )
        if path is None:
            return False
        return self.load_canvas_from_path(
            window,
            path,
            message_box=message_box,
            read_document=read_document,
            target_provider=target_provider,
        )

    def load_canvas_from_path(
        self,
        window: MainWindowLike,
        path: str,
        *,
        message_box=None,
        read_document=None,
        target_provider=None,
    ) -> bool:
        message_box = QMessageBox if message_box is None else message_box
        if not is_desktop_document_path(path):
            message_box.warning(
                window,
                "Open Error",
                "Unsupported file type. Open a .cdxml or .mol file.",
            )
            return False
        # Only the built-in reader is routed through the multipage offer; a
        # caller that supplies its own reader controls how the file is read.
        offer_multipage = read_document is None
        read_document = (
            read_desktop_cdxml_document if read_document is None else read_document
        )
        # Bind the document to an absolute path up front: a relative path (e.g. a
        # CLI "chemvas ./file.cdxml") would otherwise be stored as the file
        # path and autosaved into the session, then fail to resolve on restore
        # from a different working directory. ``..`` follows directory symlinks;
        # a final symlink component keeps the name the user opened.
        path = absolute_document_path(path)
        # The lookup also serves Save As and allows nonexistent paths.
        # Check traversal before its fallback can collapse missing/../file.
        if ".." in Path(path).parts:
            try:
                Path(path).stat()
            except OSError as error:
                message_box.warning(
                    window, "Open Error", open_error_message(error, path)
                )
                return False
        # If this exact file is already open, switch to that window instead of
        # spawning a second, independently-editable copy.
        already_open = find_open_document(path)
        if already_open is not None:
            open_window, open_canvas = already_open
            self._activate_open_document(open_window, open_canvas, path)
            record_recent(path)
            return True
        # A modal warning or question below spins a nested event loop, so the
        # same open request (a repeated double-click or a second launch) can
        # re-enter before this document is registered. Refuse the repeat.
        if any(paths_refer_to_same_document(p, path) for p in _OPENING_PATHS):
            return False
        _OPENING_PATHS.append(path)
        try:
            return self._open_path_unguarded(
                window,
                path,
                message_box=message_box,
                read_document=read_document,
                target_provider=target_provider,
                offer_multipage=offer_multipage,
            )
        finally:
            _OPENING_PATHS.remove(path)

    def _open_path_unguarded(
        self,
        window: MainWindowLike,
        path: str,
        *,
        message_box,
        read_document,
        target_provider,
        offer_multipage: bool = False,
    ) -> bool:
        # Resolve the destination window only after the file reads successfully so
        # a missing or unreadable file never spawns an empty window.
        target = window
        previous_windows = tuple(open_windows())
        state_opened = False
        try:
            if Path(path).suffix.lower() == ".mol":
                with wait_cursor():
                    state = self._imported_molfile_state(window, path)
                target = target_provider() if target_provider is not None else window
                # An imported MOL has no backing .cdxml document: open it
                # unbound (no file path, not in recents) so it reads as a new
                # untitled drawing and Save can never overwrite the .mol.
                target.services.canvas_document_service.open_state(
                    target,
                    state=state,
                    file_path=None,
                    display_name=Path(path).name,
                )
                state_opened = True
                status_bar_for(target).showMessage(f"Imported MOL: {path}", 4000)
                request_snapshot()
                return True
            if offer_multipage:
                # A multipage file cannot be edited whole; offer to extract one
                # page. ``None`` means "not multipage": open normally.
                handled = offer_multipage_open(
                    window,
                    path,
                    open_path=lambda page_path: self.load_canvas_from_path(
                        window,
                        page_path,
                        message_box=message_box,
                        target_provider=target_provider,
                    ),
                    message_box=message_box,
                )
                if handled is not None:
                    return handled
            with wait_cursor():
                loaded = read_document(path)
            protected = getattr(loaded, "protected_import_source_path", None)
            if protected:
                answer = message_box.question(
                    window,
                    "Open External CDXML",
                    "Chemvas will omit some drawing elements. "
                    "Save this drawing under a new name to keep the original.",
                    QMessageBox.StandardButton.Open | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                if answer != QMessageBox.StandardButton.Open:
                    return False
            elif getattr(loaded, "bare_external", False):
                _warn_about_external_cdxml(window)
            target = target_provider() if target_provider is not None else window
            file_path = None if protected else path
            display_name = Path(path).name
            canvas = target.services.canvas_document_service.open_state(
                target,
                state=loaded.state,
                file_path=file_path,
                display_name=display_name,
            )
            state_opened = True
            if protected:
                canvas.runtime_state.document_metadata_state.protected_import_source_path = protected
                mark_document_dirty_for(canvas)
                target.services.canvas_document_service.refresh_tab_title(
                    target, canvas
                )
            else:
                canvas.runtime_state.document_metadata_state.set_source_sha256(
                    loaded.source_sha256
                )
        except Exception as exc:
            if (
                not state_opened
                and target is not window
                and target not in previous_windows
            ):
                target.close_after_confirmation()
            message_box.warning(
                window,
                "Open Error",
                open_error_message(exc, path)
                if isinstance(exc, OSError)
                else f"Failed to open file:\n{exc}",
            )
            return False
        if protected:
            status_bar_for(target).showMessage("Save under a new name.", 6000)
        else:
            status_bar_for(target).showMessage(f"Opened: {Path(path).name}", 6000)
            record_recent(path)
        # Capture the newly-opened document in the session now, so opening a file
        # and quitting before the next timer tick does not drop it from restore.
        request_snapshot()
        return True

    def _imported_molfile_state(self, window: MainWindowLike, path: str) -> dict:
        """Build a fresh canvas state holding the molecule parsed from ``path``.

        The molecule is laid out at the active canvas's bond length and
        centred on the sheet (the sheet is centred on the scene origin); the
        rest of the state carries the active canvas's settings, like a new
        document would.
        """
        model = read_molfile(path)
        template_state = active_canvas_for_window(
            window
        ).services.canvas_document_session_service.snapshot_state()
        settings = dict(template_state["settings"])
        bond_length = float(settings["bond_length_px"])
        fit_molfile_model(model, bond_length=bond_length)
        # MOL has no explicit-label setting. An isolated carbon needs its
        # symbol even when it carries a charge or a radical.
        for atom_id in orphaned_atom_ids(
            model.bonds,
            candidate_atom_ids=model.atoms,
            keeps_visible=lambda key: atom_shows_itself(model.atoms[key]),
        ):
            model.atoms[atom_id].explicit_label = True
        return {
            "model": serialize_model_state(model),
            "ring_fills": [],
            "notes": [],
            "marks": _annotation_mark_states(model),
            "arrows": [],
            "ts_brackets": [],
            "shapes": [],
            "orbitals": [],
            "settings": settings,
            "last_smiles_input": None,
        }

    def _activate_open_document(
        self, window: MainWindowLike, canvas: CanvasView, path: str
    ) -> None:
        """Bring the window already showing ``path`` to the front and select its
        tab, then note it — used instead of opening a duplicate."""
        # ``window`` comes from find_open_document, which only yields windows
        # that carry tab_references; it is always a real MainWindow.
        window.tab_references.canvas_tabs.setCurrentWidget(canvas)
        window.show()
        window.raise_()
        window.activateWindow()
        status_bar_for(window).showMessage(f"Already open: {path}", 4000)

    def close_canvas_tab(self, window: MainWindowLike, index: int) -> bool:
        tab_refs = window.tab_references
        widget = tab_refs.canvas_tabs.widget(index)
        if not isinstance(widget, CanvasView):
            return False
        if not self.confirm_close_canvas(window, widget):
            return False
        window.services.canvas_document_service.remove_canvas(window, widget)
        # The open-document set changed: drop the closed document from the session
        # so a clean quit does not reopen it. (This explicit close path is never
        # taken during Cmd+Q, which closes whole windows, so it cannot truncate a
        # multi-window quit.)
        request_snapshot()
        return True

    def confirm_close_window(self, window: MainWindowLike) -> bool:
        finish_bond_length_edit_for_window(window)
        # Check the visible gesture before switching tabs triggers Hide.
        current = window.tab_references.canvas_tabs.currentWidget()
        canvases = window.tab_references.all_canvases()
        for canvas in sorted(canvases, key=lambda tab: tab is not current):
            index = window.tab_references.active_canvas_tab_index(canvas)
            if index >= 0:
                window.tab_references.canvas_tabs.setCurrentIndex(index)
            if not self.confirm_close_canvas(window, canvas):
                return False
        return True

    def confirm_close_canvas(
        self, window: MainWindowLike, canvas: CanvasView, *, message_box=None
    ) -> bool:
        message_box = QMessageBox if message_box is None else message_box
        documents = window.services.canvas_document_service
        try:
            canvas.services.tool_controller.prepare_for_document_edit()
        except Exception as exc:
            message_box.warning(
                window, "Close Error", f"Failed to close document:\n{exc}"
            )
            return False
        if not documents.is_dirty(canvas):
            return True
        name = documents.display_name(canvas)
        window.raise_()
        window.activateWindow()
        with keep_note_editor_during_dialog(canvas):
            choice = message_box.question(
                window,
                "Save Changes",
                f"Save changes to {name} before closing?",
                (
                    QMessageBox.StandardButton.Save
                    | QMessageBox.StandardButton.Discard
                    | QMessageBox.StandardButton.Cancel
                ),
                QMessageBox.StandardButton.Save,
            )
        if choice == QMessageBox.StandardButton.Save:
            return self.save_canvas(window, canvas=canvas)
        if choice == QMessageBox.StandardButton.Discard:
            return True
        return False


__all__ = ["MainWindowDocumentActionService"]
