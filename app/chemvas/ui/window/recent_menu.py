"""The "Open Recent" submenu for the File dropdown.

The menu repopulates itself from the recent-documents store every time it is
shown (via ``aboutToShow``), so it reflects files opened/saved since the window
was built and prunes ones that have since been deleted.
"""

from __future__ import annotations

import os
from collections import Counter
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QFontMetrics
from PyQt6.QtWidgets import QMenu, QWidget

from chemvas.ui.window.recent_documents_logic import recent_menu_entries
from chemvas.ui.window.recent_documents_store import clear_recent, load_recent

if TYPE_CHECKING:
    from collections.abc import Callable


def _fit_label(metrics: QFontMetrics, label: str, path: str, width: int) -> str:
    """Keep the extension and the distinguishing end of a long folder path."""
    if metrics.horizontalAdvance(label) <= width:
        return label
    name = os.path.basename(path)
    if name == label:
        return metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, width)
    separator = " — "
    room = width - metrics.horizontalAdvance(separator)
    folder = os.path.dirname(path)
    folder_width = min(metrics.horizontalAdvance(folder), room // 2)
    name = metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, room - folder_width)
    folder = metrics.elidedText(
        folder, Qt.TextElideMode.ElideLeft, room - metrics.horizontalAdvance(name)
    )
    return name + separator + folder


def build_recent_menu(
    parent: QWidget,
    *,
    open_path: Callable[[str], None],
    load_recent_paths: Callable[[], list[str]] = load_recent,
    clear: Callable[[], None] = clear_recent,
) -> QMenu:
    menu = QMenu("Open Recent", parent)
    menu.setToolTipsVisible(True)

    def repopulate() -> None:
        menu.clear()
        entries = recent_menu_entries(load_recent_paths())
        if not entries:
            empty = QAction("No Recent Files", menu)
            empty.setEnabled(False)
            menu.addAction(empty)
            return
        screen = parent.screen()
        width = min(600, screen.availableGeometry().width() * 3 // 4) if screen else 600
        metrics = menu.fontMetrics()
        labels = [_fit_label(metrics, label, path, width) for label, path in entries]
        counts = Counter(labels)
        for index, (label, (_, path)) in enumerate(
            zip(labels, entries, strict=True), 1
        ):
            if counts[label] > 1:
                label = f"{index}. {label}"
            # Qt treats a lone ampersand as a keyboard mnemonic.
            action = QAction(label.replace("&", "&&"), menu)
            action.setToolTip(path)
            action.setStatusTip(path)
            action.triggered.connect(
                lambda _checked=False, target=path: open_path(target)
            )
            menu.addAction(action)
        menu.addSeparator()
        clear_action = QAction("Clear Recent Files", menu)
        clear_action.triggered.connect(lambda _checked=False: clear())
        menu.addAction(clear_action)

    menu.aboutToShow.connect(repopulate)
    return menu


__all__ = ["build_recent_menu"]
