from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from PyQt6.QtCore import QProcess, QUrl
from PyQt6.QtGui import QAction, QDesktopServices, QKeySequence
from PyQt6.QtWidgets import QApplication, QMenu, QMenuBar

from chemvas.branding import APP_NAME
from chemvas.ui.scene.image_actions import (
    image_properties_for_window,
    insert_image_for_window,
)
from chemvas.ui.scene.stacking_actions import stack_selection_for_window
from chemvas.ui.scene.structure_template_actions import (
    insert_structure_template_for_window,
)
from chemvas.ui.session.session_recovery_service import recover_unsaved_work_for_window
from chemvas.ui.window.cdxml_pages_menu import build_multipage_cdxml_menu
from chemvas.ui.window.main_window_about_dialog import GITHUB_URL, show_about_dialog
from chemvas.ui.window.main_window_config import (
    ALIGN_MENU_SPECS,
    DELETE_KEY,
    DISTRIBUTE_MENU_SPECS,
    text_with_key,
)
from chemvas.ui.window.main_window_document_dialogs import prompt_sheet_setup
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    active_canvas_or_none_for_window,
    align_selection_for_window,
    copy_selection_for_window,
    cut_selection_for_window,
    delete_selection_for_window,
    distribute_selection_for_window,
    fit_canvas_to_view_for_window,
    flip_selection_for_window,
    group_selection_for_window,
    note_appearance_for_window,
    paste_selection_for_window,
    redo_for_window,
    reset_zoom_for_window,
    select_all_for_window,
    set_grid_snap_for_window,
    set_sheet_setup_for_window,
    set_valence_checking_for_window,
    sheet_orientation_for_window,
    sheet_size_for_window,
    undo_for_window,
    ungroup_selection_for_window,
    zoom_in_for_window,
    zoom_out_for_window,
)
from chemvas.ui.window.main_window_shortcuts_dialog import (
    SHORTCUTS_TITLE,
    show_shortcuts_dialog,
)
from chemvas.ui.window.recent_menu import build_recent_menu

if TYPE_CHECKING:
    from chemvas.ui.window.main_window_like import MainWindowLike
    from chemvas.ui.window.main_window_panel_toolbar import (
        MainWindowPanelToolbarCallbacks,
    )


@dataclass(frozen=True)
class MainWindowMenuBarAssembly:
    menu_bar: QMenuBar
    undo_action: QAction
    redo_action: QAction
    grid_snap_action: QAction
    edit_actions: dict[str, QAction] = field(default_factory=dict)


def _add_menu(menu_bar: QMenuBar, title: str) -> QMenu:
    menu = menu_bar.addMenu(title)
    if menu is None:
        raise RuntimeError(f"Could not create the {title} menu.")
    return menu


def run_sheet_setup_dialog(window: MainWindowLike) -> None:
    selection = prompt_sheet_setup(
        window,
        current_size=sheet_size_for_window(window),
        current_orientation=sheet_orientation_for_window(window),
        current_custom_size_mm=active_canvas_for_window(
            window
        ).runtime_state.sheet_setup_state.custom_size_mm,
    )
    if selection is not None:
        set_sheet_setup_for_window(
            window, selection.size, selection.orientation, selection.custom_size_mm
        )


def _add_action(
    menu,
    window: MainWindowLike,
    text: str,
    *,
    status_tip: str,
    triggered,
    shortcut: QKeySequence | QKeySequence.StandardKey | None = None,
    shortcuts: tuple[str, ...] = (),
    shown_key: QKeySequence.StandardKey | str | None = None,
    checkable: bool = False,
) -> QAction:
    action = QAction(
        text if shown_key is None else text_with_key(text, shown_key), window
    )
    action.setStatusTip(status_tip)
    if shortcut is not None:
        action.setShortcut(shortcut)
    if shortcuts:
        # The menu shows the first one.
        action.setShortcuts([QKeySequence(keys) for keys in shortcuts])
    if checkable:
        action.setCheckable(True)
        action.triggered.connect(lambda checked=False: triggered(checked))
    else:
        action.triggered.connect(lambda _checked=False: triggered())
    menu.addAction(action)
    return action


def _build_file_menu(
    menu_bar: QMenuBar,
    window: MainWindowLike,
    callbacks: MainWindowPanelToolbarCallbacks,
) -> None:
    file_menu = _add_menu(menu_bar, "File")
    _add_action(
        file_menu,
        window,
        "New Canvas",
        status_tip="Create a new canvas",
        shortcut=QKeySequence.StandardKey.New,
        triggered=lambda: callbacks.new_canvas(window),
    )
    file_menu.addSeparator()
    _add_action(
        file_menu,
        window,
        "Open...",
        status_tip="Open a drawing",
        shortcut=QKeySequence.StandardKey.Open,
        triggered=lambda: callbacks.load_canvas(window),
    )
    file_menu.addMenu(
        build_recent_menu(
            window,
            open_path=lambda path: callbacks.open_recent_path(window, path),
        )
    )
    file_menu.addMenu(
        build_multipage_cdxml_menu(
            window, open_path=lambda path: callbacks.open_recent_path(window, path)
        )
    )
    _add_action(
        file_menu,
        window,
        "Recover Unsaved Work...",
        status_tip="Recover unsaved drawings from interrupted sessions",
        triggered=lambda: recover_unsaved_work_for_window(window),
    )
    file_menu.addSeparator()
    _add_action(
        file_menu,
        window,
        "Save",
        status_tip="Save the current drawing",
        shortcut=QKeySequence.StandardKey.Save,
        triggered=lambda: callbacks.save_canvas(window),
    )
    _add_action(
        file_menu,
        window,
        "Save As...",
        status_tip="Save the current drawing to a new file",
        shortcut=QKeySequence.StandardKey.SaveAs,
        triggered=lambda: callbacks.save_canvas_as(window),
    )
    file_menu.addSeparator()
    _add_action(
        file_menu,
        window,
        "Canvas Size...",
        status_tip="Change the canvas sheet size and orientation",
        triggered=lambda: run_sheet_setup_dialog(window),
    )
    file_menu.addSeparator()
    _add_action(
        file_menu,
        window,
        "Export Figure...",
        status_tip="Export the drawing as SVG, PDF, PNG, or TIFF",
        triggered=lambda: callbacks.export_figure(window),
    )
    _add_action(
        file_menu,
        window,
        "Export MOL...",
        status_tip="Export the selected structure as an MDL Molfile (.mol)",
        triggered=lambda: callbacks.export_mol(window),
    )

    file_menu.addSeparator()
    close_action = _add_action(
        file_menu,
        window,
        "Close Window",
        status_tip="Close this window, asking to save any unsaved drawings",
        triggered=window.close,
    )
    close_action.setShortcuts(QKeySequence.StandardKey.Close)


def _build_edit_menu(
    menu_bar: QMenuBar,
    window: MainWindowLike,
    callbacks: MainWindowPanelToolbarCallbacks,
) -> tuple[QAction, QAction, dict[str, QAction]]:
    edit_actions: dict[str, QAction] = {}
    edit_menu = _add_menu(menu_bar, "Edit")
    edit_menu.aboutToShow.connect(
        lambda: window.services.action_availability_service.update_action_availability(
            window
        )
    )
    undo_action = _add_action(
        edit_menu,
        window,
        "Undo",
        status_tip="Undo the last edit",
        shortcut=QKeySequence.StandardKey.Undo,
        triggered=lambda: undo_for_window(window),
    )
    redo_action = _add_action(
        edit_menu,
        window,
        "Redo",
        status_tip="Redo the last undone edit",
        shortcut=QKeySequence.StandardKey.Redo,
        triggered=lambda: redo_for_window(window),
    )
    edit_menu.addSeparator()
    # Cut/Copy/Paste/Select All/Group keys are handled by the canvas key-press
    # path (and by native text fields while they have focus). Registering the
    # same sequences on these window-level actions would intercept them before
    # the focused widget sees them, so the menu items only show the key.
    edit_actions["cut"] = _add_action(
        edit_menu,
        window,
        "Cut",
        status_tip="Cut selected text or objects",
        shown_key=QKeySequence.StandardKey.Cut,
        triggered=lambda: cut_selection_for_window(window),
    )
    edit_actions["copy"] = _add_action(
        edit_menu,
        window,
        "Copy",
        status_tip="Copy selected text or objects",
        shown_key=QKeySequence.StandardKey.Copy,
        triggered=lambda: copy_selection_for_window(window),
    )
    _add_action(
        edit_menu,
        window,
        "Paste",
        status_tip="Paste into the text editor or canvas",
        shown_key=QKeySequence.StandardKey.Paste,
        triggered=lambda: paste_selection_for_window(window),
    )
    edit_actions["delete"] = _add_action(
        edit_menu,
        window,
        "Delete",
        status_tip="Delete selected text or objects",
        shown_key=DELETE_KEY,
        triggered=lambda: delete_selection_for_window(window),
    )
    edit_menu.addSeparator()
    _add_action(
        edit_menu,
        window,
        "Select All",
        status_tip="Select all text or canvas objects",
        shown_key=QKeySequence.StandardKey.SelectAll,
        triggered=lambda: select_all_for_window(window),
    )
    edit_menu.addSeparator()
    edit_actions["group"] = _add_action(
        edit_menu,
        window,
        "Group",
        status_tip="Group the selected items",
        shown_key="Ctrl+G",
        triggered=lambda: group_selection_for_window(window),
    )
    edit_actions["ungroup"] = _add_action(
        edit_menu,
        window,
        "Ungroup",
        status_tip="Ungroup the selected group",
        shown_key="Ctrl+Shift+G",
        triggered=lambda: ungroup_selection_for_window(window),
    )
    _add_action(
        edit_menu,
        window,
        "Note Appearance...",
        status_tip="Set document-wide note backgrounds, borders, padding and line spacing",
        triggered=lambda: note_appearance_for_window(window),
    )
    edit_actions["image_properties"] = _add_action(
        edit_menu,
        window,
        "Image Properties...",
        status_tip="Set the selected image's position, size, aspect ratio and opacity",
        triggered=lambda: image_properties_for_window(window),
    )
    edit_menu.addSeparator()
    edit_actions["flip_horizontal"] = _add_action(
        edit_menu,
        window,
        "Flip Horizontal",
        status_tip="Flip the current selection horizontally",
        shown_key="Ctrl+Shift+H",
        triggered=lambda: flip_selection_for_window(window, horizontal=True),
    )
    edit_actions["flip_vertical"] = _add_action(
        edit_menu,
        window,
        "Flip Vertical",
        status_tip="Flip the current selection vertically",
        shown_key="Ctrl+Shift+V",
        triggered=lambda: flip_selection_for_window(window, horizontal=False),
    )
    edit_actions["rotate"] = _add_action(
        edit_menu,
        window,
        "Rotate...",
        status_tip="Enter an angle to rotate the current selection",
        triggered=lambda: callbacks.show_rotate_options(window),
    )
    for key, label, front in (
        ("bring_to_front", "Bring to Front", True),
        ("send_to_back", "Send to Back", False),
    ):
        edit_actions[key] = _add_action(
            edit_menu,
            window,
            label,
            status_tip="Change the stacking order of selected images and shapes",
            triggered=lambda front=front: stack_selection_for_window(
                window, front=front
            ),
        )
    align_menu = edit_menu.addMenu("Align")
    for text, mode in ALIGN_MENU_SPECS:
        action = _add_action(
            align_menu,
            window,
            text,
            status_tip=f"Align the selected structures and objects by their {text.lower()}",
            triggered=lambda mode=mode: align_selection_for_window(window, mode),
        )
        window.ui_references.layout_controls.append((action, 2, action.statusTip()))
    distribute_menu = edit_menu.addMenu("Distribute")
    for text, axis in DISTRIBUTE_MENU_SPECS:
        action = _add_action(
            distribute_menu,
            window,
            text,
            status_tip=f"Spread the selected structures and objects {text.lower()} with equal gaps",
            triggered=lambda axis=axis: distribute_selection_for_window(window, axis),
        )
        window.ui_references.layout_controls.append((action, 3, action.statusTip()))
    return undo_action, redo_action, edit_actions


def _build_insert_menu(
    menu_bar: QMenuBar,
    window: MainWindowLike,
) -> None:
    insert_menu = _add_menu(menu_bar, "Insert")
    _add_action(
        insert_menu,
        window,
        "Image...",
        status_tip="Embed an original PNG or JPEG image in the current drawing",
        triggered=lambda: insert_image_for_window(window),
    )
    _add_action(
        insert_menu,
        window,
        "Structure Template...",
        status_tip=(
            "Insert a named heterocycle, ligand or protecting group reagent "
            "at the center of the view"
        ),
        triggered=lambda: insert_structure_template_for_window(window),
    )


def _build_view_menu(
    menu_bar: QMenuBar,
    window: MainWindowLike,
) -> QAction:
    view_menu = _add_menu(menu_bar, "View")
    _add_action(
        view_menu,
        window,
        "Actual Size",
        status_tip="Reset the zoom to 100%",
        shortcuts=("Ctrl+0", "F5"),
        triggered=lambda: reset_zoom_for_window(window),
    )
    _add_action(
        view_menu,
        window,
        "Fit to Window",
        status_tip="Fit the canvas sheet to the window",
        shortcut=QKeySequence("F6"),
        triggered=lambda: fit_canvas_to_view_for_window(window),
    )
    _add_action(
        view_menu,
        window,
        "Zoom In",
        status_tip="Magnify the canvas",
        shortcuts=("Ctrl++", "F7"),
        triggered=lambda: zoom_in_for_window(window),
    )
    _add_action(
        view_menu,
        window,
        "Zoom Out",
        status_tip="Reduce the canvas",
        shortcuts=("Ctrl+-", "F8"),
        triggered=lambda: zoom_out_for_window(window),
    )
    view_menu.addSeparator()
    grid_snap_action = _add_action(
        view_menu,
        window,
        "Snap to Grid",
        status_tip=(
            "Show a grid on the sheet and snap drawn arrows, lines and their "
            "endpoint handles to it"
        ),
        triggered=lambda checked: set_grid_snap_for_window(window, checked),
        checkable=True,
    )
    valence_action = _add_action(
        view_menu,
        window,
        "Valence Checking",
        status_tip="Underline common overvalent atoms; aliases, radicals and metal coordination are not assessed",
        triggered=lambda checked: set_valence_checking_for_window(window, checked),
        checkable=True,
    )
    valence_action.setObjectName("valenceCheckingAction")
    valence_action.setChecked(True)

    def sync_valence_checking() -> None:

        canvas = active_canvas_or_none_for_window(window)
        valence_action.setChecked(
            canvas is not None
            and canvas.runtime_state.tool_settings_state.valence_checking
        )

    view_menu.aboutToShow.connect(sync_valence_checking)
    return grid_snap_action


def _open_project_repository() -> bool:
    if os.environ.get("WSL_DISTRO_NAME"):
        wslview = shutil.which("wslview")
        if wslview is not None:
            started, _pid = QProcess.startDetached(wslview, [GITHUB_URL])
            if started:
                return True
    return QDesktopServices.openUrl(QUrl(GITHUB_URL))


def _build_help_menu(menu_bar: QMenuBar, window: MainWindowLike) -> None:
    help_menu = _add_menu(menu_bar, "Help")

    _add_action(
        help_menu,
        window,
        SHORTCUTS_TITLE,
        status_tip="List the keys for tools, atoms, bonds and the selection",
        triggered=lambda: show_shortcuts_dialog(window),
    )
    help_menu.addSeparator()

    about_action = QAction(f"About {APP_NAME}", window)
    about_action.setMenuRole(QAction.MenuRole.AboutRole)
    about_action.setStatusTip(f"Show version and license information for {APP_NAME}")
    about_action.triggered.connect(lambda _checked=False: show_about_dialog(window))
    help_menu.addAction(about_action)

    about_qt_action = QAction("About Qt", window)
    about_qt_action.setMenuRole(QAction.MenuRole.AboutQtRole)
    about_qt_action.triggered.connect(lambda _checked=False: QApplication.aboutQt())
    help_menu.addAction(about_qt_action)

    help_menu.addSeparator()

    github_action = QAction(f"{APP_NAME} on GitHub", window)
    github_action.setStatusTip("Open the project repository in your browser")
    github_action.triggered.connect(lambda _checked=False: _open_project_repository())
    help_menu.addAction(github_action)


def build_menu_bar(
    window: MainWindowLike, *, callbacks: MainWindowPanelToolbarCallbacks
) -> MainWindowMenuBarAssembly:
    """Attach the File/Edit/Insert/View/Help menus to ``window``'s menu bar.

    The About/About-Qt entries carry the standard menu roles, so on macOS Qt
    relocates them into the application menu (the native home for "About"),
    while Windows/Linux show them under a top-level Help menu.
    """
    menu_bar = window.menuBar()
    if menu_bar is None:
        raise RuntimeError("Main window has no menu bar.")
    _build_file_menu(menu_bar, window, callbacks)
    undo_action, redo_action, edit_actions = _build_edit_menu(
        menu_bar, window, callbacks
    )
    _build_insert_menu(menu_bar, window)
    grid_snap_action = _build_view_menu(menu_bar, window)
    _build_help_menu(menu_bar, window)
    return MainWindowMenuBarAssembly(
        menu_bar=menu_bar,
        undo_action=undo_action,
        redo_action=redo_action,
        grid_snap_action=grid_snap_action,
        edit_actions=edit_actions,
    )


__all__ = [
    "MainWindowMenuBarAssembly",
    "build_menu_bar",
    "run_sheet_setup_dialog",
]
