"""Window actions for multipage CDXML: extract a page, replace a page.

Extracting saves one page of a multipage file as a new single-page file and
opens it for editing. Replacing puts a saved single-page file back into a
chosen page of the multipage file and writes the result as a NEW file. Neither
action ever writes to the multipage source, and neither replaces an existing
file. Every failure is reported in a dialog.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from chemvas.core.document_io import validate_output_path_text
from chemvas.features.cdxml_page_files import (
    PAGE_FILE_SUFFIX,
    page_choice_labels,
    read_bounded_document,
    read_document_pages,
    replace_page_checked,
    same_file,
    split_multipage,
    suggested_extracted_page_path,
    suggested_replaced_document_path,
    write_new_document,
)
from chemvas.features.export import open_error_message, save_error_message
from chemvas.ui.dialogs.action_prompt import confirm_action, wait_cursor
from chemvas.ui.session.open_document_lookup import (
    checked_output_destination,
    find_open_document,
)
from chemvas.ui.window.cdxml_page_dialog import prompt_cdxml_page
from chemvas.ui.window.main_window_ports import status_bar_for

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from PyQt6.QtWidgets import QWidget

    from chemvas.ui.window.main_window_like import MainWindowLike

_CDXML_FILTER = "ChemDraw XML (*.cdxml);;All Files (*)"
_SHOW_IN_FOLDER = "Show in Folder"


class PageChooser(Protocol):
    def __call__(
        self,
        parent: QWidget | None,
        *,
        title: str,
        message: str,
        labels: Sequence[str],
        accept_text: str,
    ) -> int | None: ...


def _ask_existing_path(
    window: MainWindowLike,
    file_dialog: type[QFileDialog],
    title: str,
    directory: str = "",
) -> str | None:
    path, _ = file_dialog.getOpenFileName(window, title, directory, _CDXML_FILTER)
    return path or None


def _ask_new_path(
    window: MainWindowLike,
    file_dialog: type[QFileDialog],
    message_box: type[QMessageBox],
    *,
    title: str,
    error_title: str,
    suggested: str,
) -> str | None:
    """Ask for a file name to create; the dialog does not offer to overwrite."""
    path, selected_filter = file_dialog.getSaveFileName(
        window,
        title,
        suggested,
        _CDXML_FILTER,
        options=QFileDialog.Option.DontUseNativeDialog
        | QFileDialog.Option.DontConfirmOverwrite,
    )
    if not path:
        return None
    try:
        validate_output_path_text(path)
        suffix = Path(path).suffix
        if not suffix and "*.cdxml" in selected_filter:
            path += PAGE_FILE_SUFFIX
        elif suffix.lower() != PAGE_FILE_SUFFIX:
            raise ValueError(
                "Chemvas documents must use the .cdxml filename extension."
            )
        # A file moved outside Chemvas can still belong to a live window.
        # Check the final name, but keep the chosen path for create-only writing.
        checked_output_destination(path, "cdxml")
    except OSError as exc:
        message_box.warning(window, error_title, save_error_message(exc, path))
        return None
    except ValueError as exc:
        message_box.warning(window, error_title, f"Failed to save file:\n{exc}")
        return None
    return path


def _read_pages(
    window: MainWindowLike, message_box: type[QMessageBox], path: str, error_title: str
) -> tuple[bytes, list[bytes]] | None:
    try:
        with wait_cursor():
            return read_document_pages(path)
    except OSError as exc:
        message_box.warning(window, error_title, open_error_message(exc, path))
        return None
    except ValueError as exc:
        message_box.warning(
            window, error_title, f"Cannot read the pages of {Path(path).name}:\n{exc}"
        )
        return None


def _confirm_replaced_file(
    window: MainWindowLike,
    message_box: type[QMessageBox],
    open_url: Callable[[QUrl], bool],
    *,
    title: str,
    saved: str,
) -> None:
    """Confirm the new file; open its folder only if the user asks for it."""
    box = message_box(window)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(f"Saved {Path(saved).name}.")
    box.setInformativeText("The original multipage file was not changed.")
    accept = box.addButton(QMessageBox.StandardButton.Ok)
    reveal = box.addButton(_SHOW_IN_FOLDER, QMessageBox.ButtonRole.ActionRole)
    box.setDefaultButton(accept)
    box.setEscapeButton(accept)
    try:
        box.exec()
        requested = box.clickedButton() is reveal
    finally:
        box.deleteLater()
    if not requested:
        return
    folder = QUrl.fromLocalFile(str(Path(saved).absolute().parent))
    if not open_url(folder):
        message_box.warning(
            window,
            f"{title} Error",
            "Could not open the folder. Open it from your file manager instead.",
        )


def extract_page_for_window(
    window: MainWindowLike,
    *,
    open_path: Callable[[str], bool],
    source_path: str | None = None,
    preloaded_pages: Sequence[bytes] | None = None,
    file_dialog: type[QFileDialog] | None = None,
    message_box: type[QMessageBox] | None = None,
    choose_page: PageChooser | None = None,
) -> bool:
    """Save one page of a multipage file as a new file, then open it.

    ``source_path`` skips the file prompt and ``preloaded_pages`` skips the
    read when the caller already split that file. Returns whether the
    extracted page was opened.
    """
    file_dialog = QFileDialog if file_dialog is None else file_dialog
    message_box = QMessageBox if message_box is None else message_box
    title = "Extract Page"

    if source_path is None:
        source_path = _ask_existing_path(window, file_dialog, "Choose Multipage CDXML")
        if source_path is None:
            return False
    name = Path(source_path).name
    if preloaded_pages is None:
        loaded = _read_pages(window, message_box, source_path, f"{title} Error")
        if loaded is None:
            return False
        pages = loaded[1]
    else:
        pages = list(preloaded_pages)
    if len(pages) < 2:
        message_box.information(
            window,
            title,
            f"{name} has only one page. Use File > Open to edit it directly.",
        )
        return False

    if choose_page is None:
        choose_page = partial(prompt_cdxml_page, pages=pages)
    index = choose_page(
        window,
        title=title,
        message=(
            f"{name} has {len(pages)} pages. Choose the page to save as a new "
            "single-page file and open for editing. The original file is not changed."
        ),
        labels=page_choice_labels(pages),
        accept_text="Extract and Open",
    )
    if index is None:
        return False
    destination = _ask_new_path(
        window,
        file_dialog,
        message_box,
        title="Save Extracted Page As",
        error_title=f"{title} Error",
        suggested=suggested_extracted_page_path(source_path, index),
    )
    if destination is None:
        return False
    try:
        with wait_cursor():
            saved = write_new_document(destination, pages[index])
    except OSError as exc:
        message_box.warning(
            window, f"{title} Error", save_error_message(exc, destination)
        )
        return False
    except ValueError as exc:
        message_box.warning(
            window, f"{title} Error", f"Failed to save the page:\n{exc}"
        )
        return False
    status_bar_for(window).showMessage(f"Extracted page {index + 1} to {saved}", 6000)
    return open_path(saved)


def replace_page_for_window(
    window: MainWindowLike,
    *,
    file_dialog: type[QFileDialog] | None = None,
    message_box: type[QMessageBox] | None = None,
    choose_page: PageChooser | None = None,
    open_url: Callable[[QUrl], bool] | None = None,
) -> bool:
    """Put an edited single-page file into a page of a multipage file.

    The result is written to a new file; the multipage source and the edited
    page file are only read. Once it is written, a confirmation offers to show
    the new file's folder; ``open_url`` replaces the desktop opener. Returns
    whether the new file was written.
    """
    file_dialog = QFileDialog if file_dialog is None else file_dialog
    message_box = QMessageBox if message_box is None else message_box
    open_url = QDesktopServices.openUrl if open_url is None else open_url
    title = "Replace Page"
    error_title = f"{title} Error"

    source_path = _ask_existing_path(window, file_dialog, "Choose Multipage CDXML")
    if source_path is None:
        return False
    loaded = _read_pages(window, message_box, source_path, error_title)
    if loaded is None:
        return False
    raw, pages = loaded
    name = Path(source_path).name

    if choose_page is None:
        choose_page = partial(prompt_cdxml_page, pages=pages)
    index = choose_page(
        window,
        title=title,
        message=(
            f"Choose the page of {name} to replace with your edited single-page "
            "file. The result is saved as a new file; the original is not changed."
        ),
        labels=page_choice_labels(pages),
        accept_text="Choose Edited File...",
    )
    if index is None:
        return False
    edited_path = _ask_existing_path(
        window,
        file_dialog,
        f"Choose Edited Page for Page {index + 1}",
        str(Path(source_path).parent),
    )
    if edited_path is None:
        return False
    if same_file(edited_path, source_path):
        message_box.warning(
            window,
            error_title,
            "The edited page file is the multipage file itself. "
            "Choose the single-page file saved after editing.",
        )
        return False
    try:
        owner = find_open_document(edited_path)
        if owner is not None:
            editor, canvas = owner
            if editor.services.canvas_document_service.is_dirty(canvas):
                message_box.warning(
                    window,
                    error_title,
                    f"{Path(edited_path).name} has unsaved changes. "
                    "Save the edited page in Chemvas first, then try Replace Page again.",
                )
                return False
        with wait_cursor():
            combined = replace_page_checked(
                raw, index, read_bounded_document(edited_path)
            )
    except OSError as exc:
        message_box.warning(window, error_title, open_error_message(exc, edited_path))
        return False
    except ValueError as exc:
        message_box.warning(
            window,
            error_title,
            f"Cannot replace page {index + 1} with {Path(edited_path).name}:\n{exc}",
        )
        return False
    destination = _ask_new_path(
        window,
        file_dialog,
        message_box,
        title="Save New Multipage File As",
        error_title=error_title,
        suggested=suggested_replaced_document_path(source_path),
    )
    if destination is None:
        return False
    try:
        with wait_cursor():
            saved = write_new_document(destination, combined)
    except OSError as exc:
        message_box.warning(window, error_title, save_error_message(exc, destination))
        return False
    except ValueError as exc:
        message_box.warning(window, error_title, f"Failed to save the new file:\n{exc}")
        return False
    status_bar_for(window).showMessage(
        f"Replaced page {index + 1}; saved {saved}", 6000
    )
    _confirm_replaced_file(window, message_box, open_url, title=title, saved=saved)
    return True


def offer_multipage_open(
    window: MainWindowLike,
    path: str,
    *,
    open_path: Callable[[str], bool],
    message_box: type[QMessageBox] | None = None,
    file_dialog: type[QFileDialog] | None = None,
    choose_page: PageChooser | None = None,
) -> bool | None:
    """Offer page extraction when a normal Open targets a multipage CDXML file.

    Returns ``None`` when ``path`` is not a readable multipage document, so the
    caller carries on with its ordinary open (single-page files, MOL files and
    unreadable files are all left to it). Otherwise returns whether a page was
    extracted and opened.
    """
    message_box = QMessageBox if message_box is None else message_box
    try:
        with wait_cursor():
            pages = split_multipage(read_bounded_document(path))
    except (OSError, ValueError):
        return None
    if pages is None:
        return None
    if not confirm_action(
        message_box,
        window,
        "Multipage CDXML",
        f"{Path(path).name} has {len(pages)} pages, but Chemvas edits one page "
        "at a time.\n\nExtract one page into a new file and open it? "
        "The original file is not changed.",
        "Extract Page...",
        default_action=True,
    ):
        return False
    return extract_page_for_window(
        window,
        open_path=open_path,
        source_path=path,
        preloaded_pages=pages,
        file_dialog=file_dialog,
        message_box=message_box,
        choose_page=choose_page,
    )


__all__ = [
    "PageChooser",
    "extract_page_for_window",
    "offer_multipage_open",
    "replace_page_for_window",
]
