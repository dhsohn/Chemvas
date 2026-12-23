"""The File > Multipage CDXML submenu, kept apart from the main menu assembly."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QMenu

from chemvas.ui.window.main_window_cdxml_pages_actions import (
    extract_page_for_window,
    replace_page_for_window,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from chemvas.ui.window.main_window_like import MainWindowLike


def build_multipage_cdxml_menu(
    window: MainWindowLike, *, open_path: Callable[[str], bool]
) -> QMenu:
    """Build the submenu; ``open_path`` opens a file with the normal Open rules."""
    menu = QMenu("Multipage CDXML", window)
    menu.setObjectName("multipageCdxmlMenu")

    extract_action = QAction("Extract Page and Edit...", window)
    extract_action.setStatusTip(
        "Save one page of a multipage CDXML file as a new single-page file and open it"
    )
    extract_action.triggered.connect(
        lambda _checked=False: extract_page_for_window(window, open_path=open_path)
    )
    menu.addAction(extract_action)

    replace_action = QAction("Replace Page from Edited File...", window)
    replace_action.setStatusTip(
        "Put an edited single-page file into a multipage CDXML file, "
        "saving the result as a new file"
    )
    replace_action.triggered.connect(
        lambda _checked=False: replace_page_for_window(window)
    )
    menu.addAction(replace_action)
    return menu


__all__ = ["build_multipage_cdxml_menu"]
