"""Edit commands offered when the canvas is right-clicked."""

from __future__ import annotations

import sys
from functools import partial
from typing import TYPE_CHECKING

from PyQt6.QtGui import QKeySequence

from chemvas.domain.document import VALID_ARROW_KINDS
from chemvas.ui.scene.image_actions import image_properties_for_window
from chemvas.ui.scene.scene_group_operations import selection_forms_group_for
from chemvas.ui.scene.stacking_actions import stack_selection_for_window
from chemvas.ui.window.main_window_config import ALIGN_MENU_SPECS, DISTRIBUTE_MENU_SPECS
from chemvas.ui.window.main_window_ports import (
    active_canvas_for_window,
    align_selection_for_window,
    copy_selection_for_window,
    cut_selection_for_window,
    delete_selection_for_window,
    distribute_selection_for_window,
    edit_command_availability_for_window,
    fit_canvas_to_view_for_window,
    flip_selection_for_window,
    group_selection_for_window,
    paste_selection_for_window,
    select_all_for_window,
    selected_scene_items_for_window,
    ungroup_selection_for_window,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from PyQt6.QtWidgets import QMenu

    from chemvas.ui.window.main_window_like import MainWindowLike

_Key = QKeySequence.StandardKey
# The key marked "delete" on a Mac keyboard is Backspace to Qt.
_DELETE_KEY = "Backspace" if sys.platform == "darwin" else "Del"


def _add(
    menu: QMenu, text: str, run: Callable[[], object], key: _Key | str | None = None
) -> None:
    if key is not None:
        # Text after a tab is drawn in the shortcut column. A real shortcut
        # would take the key away from the canvas and from text fields.
        shown = QKeySequence(key).toString(QKeySequence.SequenceFormat.NativeText)
        text = f"{text}\t{shown}"
    action = menu.addAction(text)
    assert action is not None
    action.triggered.connect(lambda _checked=False: run())


def add_edit_commands(menu: QMenu, window: MainWindowLike) -> None:
    """Append the commands that apply to what is selected right now."""
    if not menu.isEmpty():
        menu.addSeparator()
    items = selected_scene_items_for_window(window, excluded_kinds=set())
    if not items:
        _add(menu, "Paste", lambda: paste_selection_for_window(window), _Key.Paste)
        _add(menu, "Select All", lambda: select_all_for_window(window), _Key.SelectAll)
        menu.addSeparator()
        _add(menu, "Fit to Window", lambda: fit_canvas_to_view_for_window(window))
        return
    _add(menu, "Cut", lambda: cut_selection_for_window(window), _Key.Cut)
    _add(menu, "Copy", lambda: copy_selection_for_window(window), _Key.Copy)
    _add(menu, "Paste", lambda: paste_selection_for_window(window), _Key.Paste)
    _add(menu, "Delete", lambda: delete_selection_for_window(window), _DELETE_KEY)

    available = edit_command_availability_for_window(window)
    canvas = active_canvas_for_window(window)
    transforms = canvas.services.scene_transform_controller
    object_count = len(transforms.alignment_objects())
    menu.addSeparator()
    if len(items) == 1 and items[0].data(0) in VALID_ARROW_KINDS:
        decorations = canvas.services.scene_decoration_service
        _add(menu, "Arrow Labels...", lambda: decorations.edit_arrow_labels(items[0]))
    if available.image_properties:
        _add(menu, "Image Properties...", lambda: image_properties_for_window(window))
    if selection_forms_group_for(canvas):
        _add(menu, "Group", lambda: group_selection_for_window(window), "Ctrl+G")
    if available.ungroup:
        _add(
            menu,
            "Ungroup",
            lambda: ungroup_selection_for_window(window),
            "Ctrl+Shift+G",
        )

    menu.addSeparator()
    if available.transform:
        for text, horizontal, key in (
            ("Flip Horizontal", True, "Ctrl+Shift+H"),
            ("Flip Vertical", False, "Ctrl+Shift+V"),
        ):
            _add(
                menu,
                text,
                partial(flip_selection_for_window, window, horizontal=horizontal),
                key,
            )
    if available.stack:
        for text, front in (("Bring to Front", True), ("Send to Back", False)):
            _add(
                menu,
                text,
                partial(stack_selection_for_window, window, front=front),
            )
    _add_layout_menus(menu, window, object_count)


def _add_layout_menus(menu: QMenu, window: MainWindowLike, count: int) -> None:
    for title, minimum, specs, run in (
        ("Align", 2, ALIGN_MENU_SPECS, align_selection_for_window),
        ("Distribute", 3, DISTRIBUTE_MENU_SPECS, distribute_selection_for_window),
    ):
        if count < minimum:
            continue
        submenu = menu.addMenu(title)
        assert submenu is not None
        for text, value in specs:
            _add(submenu, text, partial(run, window, value))


__all__ = ["add_edit_commands"]
